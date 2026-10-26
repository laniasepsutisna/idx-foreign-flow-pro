"""Backtest walk-forward Watchlist: rencana premarket_data tanggal D (grade A/B, maks MAX_WL) disimulasikan ke
hari bursa D+1.. dengan aturan Monitor (live.action; mode KOREKSI → WAIT, tanpa entry). Hanya membaca data EOD +
cache broker; tidak mengubah rencana.

Pemakaian: python scripts/wl_backtest.py [--days 140] [--hold 10] [--json out.json]
Catatan: valuasi 5Y memakai data fundamental terkini (sedikit look-ahead pada poin Valuasi).
"""
from __future__ import annotations

import argparse
import json

import pandas as pd

import thresholds as TH

FILLED = ("TARGET", "STOP", "WAKTU")


def _px(v) -> float | None:
    return float(v) if v is not None and v == v and v > 0 else None


def simulate(plan: dict, bars: list[dict], hold: int = TH.BT_HOLD_DAYS) -> dict:
    """bars = OHLC hari D+1, D+2, ... Hari 1 meniru Monitor: open < stop → BATAL; low ≤ batas atas zona → fill di
    min(open, e_hi) (ENTRY / ENTRY bertahap). Setelah fill: stop dicek lebih dulu dari target (konservatif)."""
    if not bars:
        return {"res": "NODATA"}
    stop, tgt, e_hi = plan["stop"], plan["tgt"], plan["e_hi"]
    b0 = bars[0]
    o = _px(b0.get("open"))
    if o is not None and o < stop:
        return {"res": "BATAL"}
    if b0["low"] > e_hi:
        return {"res": "NOFILL"}
    entry = min(o, e_hi) if o is not None else e_hi
    out = lambda res, px, n: {"res": res, "entry": entry, "exit": px, "days": n,  # noqa: E731
                              "ret": round((px / entry - 1) * 100, 2),
                              "r": round((px - entry) / (entry - stop), 2) if entry > stop else None}
    if b0["low"] <= stop:
        return out("STOP", stop, 1)
    for i, b in enumerate(bars[1:hold], 2):
        oi = _px(b.get("open"))
        if oi is not None and oi <= stop:
            return out("STOP", oi, i)
        if b["low"] <= stop:
            return out("STOP", stop, i)
        if oi is not None and oi >= tgt:
            return out("TARGET", oi, i)
        if b["high"] >= tgt:
            return out("TARGET", tgt, i)
    last = bars[:hold][-1]
    return {**out("WAKTU", last["close"], len(bars[:hold])), **({"res": "OPEN"} if len(bars) < hold else {})}


def stats(trades: list[dict]) -> dict:
    sig = len(trades)
    f = [t for t in trades if t["res"] in FILLED]
    n = len(f)
    if not n:
        return {"sig": sig, "n": 0}
    rs = [t["r"] for t in f if t["r"] is not None]
    return {"sig": sig, "n": n, "fill": round(n / sig * 100, 1),
            "win": round(sum(t["ret"] > 0 for t in f) / n * 100, 1),
            "ret": round(sum(t["ret"] for t in f) / n, 2),
            "r": round(sum(rs) / len(rs), 2) if rs else None,
            "stop": round(sum(t["res"] == "STOP" for t in f) / n * 100, 1),
            "tgt": round(sum(t["res"] == "TARGET" for t in f) / n * 100, 1)}


BUCKETS = {
    "Grade": lambda t: t["grade"],
    "Mode pasar (EOD)": lambda t: t["mode"],
    f"IHSG 20H ≤ {TH.MKT_CORRECTION_PCT:g}%": lambda t: "ya" if (t["mkt20"] or 0) <= TH.MKT_CORRECTION_PCT else "tidak",
    "Broker 10H": lambda t: t["broker"] or "belum",
    "Fase": lambda t: t["phase"],
    f"Harga 5H > +{TH.BT_CHG5_RUN:g}%": lambda t: "ya" if (t["chg5"] or 0) > TH.BT_CHG5_RUN else "tidak",
    "Valuasi 5Y": lambda t: t["band"] or "n/a",
}


def report(trades: list[dict]) -> dict:
    out = {"Semua": {"": stats(trades)}}
    for name, key in BUCKETS.items():
        grp: dict[str, list] = {}
        for t in trades:
            grp.setdefault(str(key(t)), []).append(t)
        out[name] = {k: stats(v) for k, v in sorted(grp.items())}
    return out


def run(df: pd.DataFrame, hold: int = TH.BT_HOLD_DAYS, fund=None, max_wl: int = 12, log=print) -> list[dict]:
    import konglo as kg
    import premarket as pm
    pv = kg.pivots(df)
    pv = {k: v.reindex(index=pv["close"].index, columns=pv["close"].columns) for k, v in pv.items()}
    idx = list(pv["close"].index)
    cols = {c: j for j, c in enumerate(pv["close"].columns)}
    ohlc = {k: pv[k].to_numpy(dtype=float) for k in ("open", "high", "low", "close")}
    trades = []
    for i in range(TH.BT_WARMUP_DAYS, len(idx) - 1):
        d = idx[i].strftime("%Y-%m-%d")
        r = pm.premarket_data(df, d, fund=fund, pv=pv)
        m = r["market"]
        rows = [x for x in r["rows"] if x["grade"] in ("A", "B")][:max_wl]
        log(f"{d} {m['mode']:<9} IHSG20H {m['mkt20']}% · {len(rows)} kandidat")
        fwd = range(i + 1, min(i + 1 + hold, len(idx)))
        for x in rows:
            c = x["code"]
            bars = [{k: (float(v) if (v := ohlc[k][t, cols[c]]) == v else None) for k in ohlc} for t in fwd]
            bars = [b for b in bars if b["low"] and b["high"] and b["close"]]
            trades.append({"date": d, "code": c, "grade": x["grade"], "score": x["score"], "phase": x["phase"],
                           "broker": (x["broker"] or {}).get("v"), "chg5": x["chg5"], "band": x["band"],
                           "groups": x["groups"], "mode": m["mode"], "mkt5": m["mkt5"], "mkt20": m["mkt20"],
                           **({"res": "WAIT"} if m["mode"] == "KOREKSI" else simulate(x["plan"], bars, hold))})
    return trades


def _md(rep: dict) -> str:
    lines = ["| Ember | Nilai | Sinyal | Fill | Fill % | Win % | Rata ret % | Rata R | Stop % | Target % |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for name, rows in rep.items():
        for k, s in rows.items():
            flag = "*" if s["n"] < TH.BT_MIN_N else ""
            lines.append(f"| {name} | {k} | {s['sig']} | {s['n']}{flag} | {s.get('fill', '-')} | {s.get('win', '-')} "
                         f"| {s.get('ret', '-')} | {s.get('r', '-')} | {s.get('stop', '-')} | {s.get('tgt', '-')} |")
    return "\n".join(lines) + f"\n\n* fill < {TH.BT_MIN_N} trade — belum bermakna."


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--days", type=int, default=140)
    ap.add_argument("--hold", type=int, default=TH.BT_HOLD_DAYS)
    ap.add_argument("--json", help="simpan daftar trade + ringkasan ke file JSON")
    a = ap.parse_args()
    import ff_charts as fc
    import ff_pro
    df = ff_pro.load_idx(a.days)
    if pd.Timestamp.now().hour < 17:
        df = df[df.Date < pd.Timestamp.now().normalize()]
    trades = run(df, a.hold, lambda s: fc.fund_data(s, fetch=False))
    rep = report(trades)
    print(_md(rep))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump({"report": rep, "trades": trades}, fh, ensure_ascii=False, default=float, indent=1)


if __name__ == "__main__":
    main()
