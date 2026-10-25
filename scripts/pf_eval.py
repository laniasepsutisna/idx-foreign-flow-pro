"""Evaluasi portofolio (rapor): round-trip, cek kesehatan posisi terbuka atas vonis Why & How, dan checklist aturan.

Sinyal saham (vonis, tone, gate BoW) dihitung di ff_charts (wh_core/cicil_gate) dan hanya dibaca di sini.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict

import thresholds as TH


def _days(a: str, b: str) -> int:
    return (dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days


def episodes(rows: list[dict]) -> list[dict]:
    """Round-trip tertutup per (investor, ticker): dari BUY saat kosong sampai lot kembali 0. rows = replay()["rows"]."""
    cur: dict[tuple, dict] = {}
    out = []
    for r in rows:
        k = (r["investor"], r["ticker"])
        e = cur.get(k)
        if r["side"] == "BUY":
            if e is None:
                e = cur[k] = {"investor": k[0], "ticker": k[1], "open": r["date"], "cost": 0.0, "proceeds": 0.0,
                              "realized": 0.0, "n": 0}
            e["cost"] += r["gross"] + float(r["fee"])
        else:
            e["proceeds"] += r["gross"] - float(r["fee"])
            e["realized"] += r["realized"]
        e["n"] += 1
        if r["lots_after"] == 0 and r["side"] == "SELL":
            e.update(close=r["date"], hold=_days(e["open"], r["date"]),
                     pct=e["realized"] / e["cost"] * 100 if e["cost"] else 0.0)
            out.append(cur.pop(k))
    return out


def health(pos: dict, sig: dict | None) -> dict:
    """Saran aksi posisi terbuka dari tone & gate Why & How (sig) + unrealized posisi."""
    un = pos.get("unreal_pct") or 0.0
    out = {"ticker": pos["ticker"], "investor": pos["investor"], "lots": pos["lots"], "avg": pos["avg"], "bep": pos["bep"],
           "last": pos["last"], "unreal": pos["unreal"], "unreal_pct": un, "weight": pos["weight"], "sig": sig}
    if not sig:
        return {**out, "act": "DATA KURANG", "tone": "neu", "why": "Riwayat harga < 21 hari bursa; vonis algoritma belum tersedia."}
    g, tone = sig["gate"], sig["tone"]
    deep = un <= TH.PF_EV_CUT_PCT
    out.update(stop=g["stop"], stop_pct=(g["stop"] / pos["last"] - 1) * 100, target=g["target"],
               target_pct=(g["target"] / pos["last"] - 1) * 100, rr=g["rr"])
    if tone == "dist" and deep:
        act, t, why = "CUT LOSS", "dist", f"Vonis distribusi dan rugi {un:.1f}% sudah melewati batas cut {TH.PF_EV_CUT_PCT:g}%."
    elif tone == "dist":
        act, t, why = "KURANGI · JANGAN TAMBAH", "dist", "Vonis distribusi: bandar/asing keluar; averaging down berisiko."
    elif deep:
        act, t, why = "EVALUASI STOP", "warn", (f"Rugi {un:.1f}% melewati batas cut {TH.PF_EV_CUT_PCT:g}% walau vonis bukan distribusi; "
                                              f"pertahankan hanya bila close bertahan di atas stop Rp{g['stop']:,.0f}.")
    elif tone == "acc" and g["ok"]:
        act, t, why = "BOLEH TAMBAH (BoW)", "acc", "Vonis akumulasi + gate Buy on Weakness lolos; tambah bertahap (tranche)."
    elif tone == "acc":
        act, t, why = "HOLD", "acc", "Vonis akumulasi, tetapi gate BoW belum lolos: " + "; ".join(g["fails"]) + "."
    else:
        act, t, why = "HOLD · PANTAU", "neu", "Vonis transisi/netral; tunggu konfirmasi sebelum menambah."
    return {**out, "act": act, "tone": t, "why": why}


def report(eps: list[dict], opens: list[dict], kpi: dict, curve: dict | None, first: str | None, asof: str) -> dict:
    """Statistik round-trip + checklist aturan (lulus/gagal) dari buku transaksi, posisi, dan kurva TWR."""
    wins = [e for e in eps if e["realized"] > 0]
    loss = [e for e in eps if e["realized"] <= 0]
    gw, gl = sum(e["realized"] for e in wins), -sum(e["realized"] for e in loss)
    aw = sum(e["pct"] for e in wins) / len(wins) if wins else None
    al = sum(e["pct"] for e in loss) / len(loss) if loss else None
    st = {"n": len(eps), "wins": len(wins), "win_rate": len(wins) / len(eps) * 100 if eps else None,
          "avg_win": aw, "avg_loss": al, "payoff": aw / -al if aw is not None and al else None,
          "pf": gw / gl if gl else None, "expect": sum(e["realized"] for e in eps) / len(eps) if eps else None,
          "hold": sum(e["hold"] for e in eps) / len(eps) if eps else None,
          "worst": min(eps, key=lambda e: e["pct"]) if eps else None, "best": max(eps, key=lambda e: e["pct"]) if eps else None,
          "small": len(eps) < TH.PF_EV_MIN_TRADES}

    whip = []
    by: dict[tuple, list] = defaultdict(list)
    for e in eps:
        by[(e["investor"], e["ticker"])].append(e)
    for o in opens:
        by[(o["investor"], o["ticker"])].append({"open": o["first"], "realized": o["unreal"], "pct": o["unreal_pct"] or 0.0})
    for k, es in by.items():
        es.sort(key=lambda e: e["open"])
        for a, b in zip(es, es[1:]):
            if "close" in a and 0 <= _days(a["close"], b["open"]) <= TH.PF_EV_WHIPSAW_DAYS:
                whip.append({"ticker": k[1], "sell": a["close"], "buy": b["open"], "days": _days(a["close"], b["open"]),
                             "pct": b["pct"]})

    sold: dict[str, set] = defaultdict(set)
    for e in eps:
        sold[e["close"]].add(e["ticker"])
    clus = [{"date": d, "tickers": sorted(s)} for d, s in sorted(sold.items()) if len(s) >= TH.PF_EV_CLUSTER_N]

    over = [e for e in eps if e["pct"] <= TH.PF_EV_CUT_PCT]
    heavy = [o for o in opens if o["weight"] > TH.PF_EV_WEIGHT_MAX]
    alpha = curve["twr"] - curve["ihsg"] if curve and curve.get("twr") is not None and curve.get("ihsg") is not None else None
    span = _days(first, asof) if first else 0

    def rule(key, label, ok, detail, na=False):
        return {"key": key, "label": label, "ok": None if na else bool(ok), "detail": detail}

    exp = st["expect"]
    rules = [
        rule("expect", "Ekspektasi per transaksi positif", exp is not None and exp > 0,
             (f"{st['wins']}/{st['n']} untung (win rate {st['win_rate']:.0f}%) · rata-rata per round-trip Rp{exp:+,.0f}"
              + (f" · sampel < {TH.PF_EV_MIN_TRADES} round-trip, belum bermakna" if st["small"] else "")) if eps
             else "Belum ada posisi ditutup", na=not eps),
        rule("cut", f"Rugi per transaksi ≤ batas cut {TH.PF_EV_CUT_PCT:g}%", not over,
             ", ".join(f"{e['ticker']} {e['pct']:.1f}% ({e['close']})" for e in over) if over
             else "Semua round-trip rugi ditutup sebelum melewati batas", na=not eps),
        rule("whip", f"Tanpa re-entry cepat (≤ {TH.PF_EV_WHIPSAW_DAYS} hari)", not whip,
             ", ".join(f"{w['ticker']} jual {w['sell']} → beli lagi {w['buy']} ({w['days']} hari, hasil {w['pct']:+.1f}%)" for w in whip)
             or "Tidak ada jual-lalu-beli-lagi saham yang sama dalam waktu dekat", na=not eps),
        rule("cluster", f"Tanpa jual serentak (≥ {TH.PF_EV_CLUSTER_N} saham/hari)", not clus,
             ", ".join(f"{c['date']}: {', '.join(c['tickers'])}" for c in clus) or "Penjualan tersebar, bukan panik serentak",
             na=not eps),
        rule("alpha", f"TWR tidak kalah dari IHSG (toleransi {TH.PF_EV_ALPHA_TOL:g} poin)",
             alpha is not None and alpha >= -TH.PF_EV_ALPHA_TOL,
             f"TWR {curve['twr']:+.2f}% vs IHSG {curve['ihsg']:+.2f}% → selisih {alpha:+.2f} poin" if alpha is not None
             else "Kurva TWR belum tersedia", na=alpha is None),
        rule("weight", f"Bobot satu saham ≤ {TH.PF_EV_WEIGHT_MAX:g}%", not heavy,
             ", ".join(f"{o['ticker']} {o['weight']:.0f}%" for o in heavy) or "Posisi terbuka terdiversifikasi",
             na=not opens),
    ]
    done = [r for r in rules if r["ok"] is not None]
    return {"stats": st, "rules": rules, "score": sum(r["ok"] for r in done), "total": len(done),
            "eps": sorted(eps, key=lambda e: e["close"], reverse=True), "whip": whip, "cluster": clus,
            "xirr_note": span < TH.PF_EV_XIRR_RELIABLE_DAYS, "span": span}


def evaluate(s: dict, rows: list[dict], curve: dict | None, sigs: dict) -> dict:
    """s = portfolio.summary(); rows = replay()["rows"]; sigs = {ticker: sinyal Why & How} untuk posisi terbuka."""
    hs = [health(o, sigs.get(o["ticker"])) for o in s["positions"]]
    bad = [h for h in hs if h["tone"] == "dist"]
    rep = report(episodes(rows), s["positions"], s["kpi"], curve, rows[0]["date"] if rows else None, s["asof"])
    rep["rules"].append({"key": "flow", "label": "Posisi terbuka tidak bervonis distribusi",
                         "ok": None if not hs else not bad,
                         "detail": ", ".join(f"{h['ticker']}: {h['sig']['verdict']}" for h in bad)
                         or ("Tidak ada posisi terbuka" if not hs else "Semua posisi terbuka di luar vonis distribusi")})
    done = [r for r in rep["rules"] if r["ok"] is not None]
    rep.update(score=sum(r["ok"] for r in done), total=len(done))
    return {"health": hs, **rep}
