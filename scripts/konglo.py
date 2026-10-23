"""Konglo Screener — rekap harian (EOD IDX) per grup konglomerasi: market cap, rotasi, sympathy, risk, funda."""
from __future__ import annotations

import json
import math
from statistics import median

import numpy as np
import pandas as pd

import ff_charts as fc

KONGLO = fc.ROOT / "konglo.json"
KS = (1, 5, 20)
PERIODS = {"1H": 1, "5H": 5, "20H": 20}


def groups() -> dict[str, list[str]]:
    try:
        return {k: v for k, v in json.loads(KONGLO.read_text(encoding="utf-8")).items() if not k.startswith("_")}
    except (OSError, ValueError):
        return {}


def pivots(df: pd.DataFrame) -> dict:
    g = df.sort_values("Date")
    pv = lambda c: g.pivot_table(index="Date", columns="StockCode", values=c, aggfunc="last")  # noqa: E731
    return {"close": pv("Close").ffill(), "prev": pv("Previous"), "high": pv("High"), "low": pv("Low"),
            "open": pv("OpenPrice") if "OpenPrice" in g else pv("Previous"),
            "listed": pv("ListedShares").ffill(), "val": pv("Value").fillna(0) / 1e9,
            "vol": pv("Volume").fillna(0), "nf": pv("nf").fillna(0)}


def _f(x, d=2):
    return None if x is None or (isinstance(x, float) and (math.isnan(x) or math.isinf(x))) else round(float(x), d)


def ara_limit(p: float) -> float:
    return 35.0 if p <= 200 else 25.0 if p <= 5000 else 20.0


def band(close: float, fd: dict | None) -> tuple[str | None, float | None]:
    """Posisi harga di band valuasi 5Y: harga @avg = 2*px1 - px2, 1 SD = px1 - px2 (PBV, fallback PER)."""
    if not fd:
        return None, None
    for k in ("pbv", "per"):
        p1, p2 = fd.get(f"px_{k}1"), fd.get(f"px_{k}2")
        if p1 and p2 is not None and p1 > p2:
            z = (close - (2 * p1 - p2)) / (p1 - p2)
            lb = "Deep Value" if z <= -2 else "Murah" if z <= -1 else "Premium" if z >= 1 else "Wajar"
            return lb, round(z, 2)
    return None, None


def konglo_data(df: pd.DataFrame | None, grp: dict[str, list[str]] | None = None, date: str | None = None,
                period: str = "1H", own=None, fund=None, pv: dict | None = None, top: int = 5) -> dict:
    pv = pv or pivots(df)
    grp = grp if grp is not None else groups()
    cl, pr, li = pv["close"], pv["prev"], pv["listed"]
    dates = list(cl.index)
    ds = [d.strftime("%Y-%m-%d") for d in dates]
    i = ds.index(date) if date in ds else len(ds) - 1
    d = dates[i]
    kp = PERIODS.get(period, 1)

    def base(code, k):
        if k == 1:
            p = pr.at[d, code] if code in pr.columns else np.nan
            if p and not np.isnan(p):
                return float(p)
        j = max(0, i - k)
        p = cl.at[dates[j], code]
        return float(p) if p and not np.isnan(p) else None

    # proxy IHSG: perubahan total market cap semua saham (harga saja, listed hari ini)
    mc_now = (cl.loc[d] * li.loc[d]).dropna()
    mkt = {}
    for k in KS:
        b = (pr.loc[d] if k == 1 else cl.iloc[max(0, i - k)]).reindex(mc_now.index)
        if k == 1:
            b = b.fillna(cl.iloc[max(0, i - 1)].reindex(mc_now.index))
        m0 = (b * li.loc[d].reindex(mc_now.index)).dropna()
        mkt[k] = _f((mc_now[m0.index].sum() / m0.sum() - 1) * 100) if m0.sum() else None
    tot_val = pv["val"].loc[d].sum()
    v20 = pv["val"].iloc[max(0, i - 20):i]

    oms = None
    if own is not None and getattr(own, "state", "") == "ready" and own.months:
        oms = own.stats.get(own.months[-1], {})
    names = getattr(own, "names", {}) if own is not None else {}

    stocks: dict[str, dict] = {}
    for g, tks in grp.items():
        for c in tks:
            if c in stocks:
                stocks[c]["groups"].append(g)
                continue
            if c not in cl.columns or np.isnan(cl.at[d, c]):
                continue
            px = float(cl.at[d, c])
            ls = float(li.at[d, c]) if not np.isnan(li.at[d, c]) else 0.0
            r = {"code": c, "g": g, "groups": [g], "px": px, "mc": round(px * ls / 1e9, 1), "name": names.get(c, "")}
            for k in KS:
                b = base(c, k)
                r[f"chg{k}"] = _f((px / b - 1) * 100) if b else None
                r[f"dmc{k}"] = _f((px - b) * ls / 1e9, 1) if b else None
            vs = pv["vol"][c]
            v = float(pv["val"].at[d, c])
            avgv = float(vs.iloc[max(0, i - 20):i].mean()) if i else 0.0
            r.update(val=_f(v, 2), vol_x=_f(vs.iloc[i] / avgv, 1) if avgv else None,
                     nf1=_f(pv["nf"].at[d, c]), nf5=_f(pv["nf"][c].iloc[max(0, i - 4):i + 1].sum()),
                     traded=v > 0)
            fl = []
            c1, p0 = r["chg1"], base(c, 1)
            hi, lo = pv["high"].at[d, c], pv["low"].at[d, c]
            if c1 is not None and p0:
                if c1 >= ara_limit(p0) - 1.5 and px >= hi:
                    fl.append("ARA")
                if c1 <= -13.5 and px <= lo:
                    fl.append("ARB")
            if (r["vol_x"] or 0) >= 3:
                fl.append("VOL3x")
            s = (oms or {}).get(c)
            if s:
                r["ff"], r["big"] = _f(s.get("ff"), 1), _f(s.get("big"), 1)
                if s.get("ff") is not None and s["ff"] < 15:
                    fl.append("FF<15")
                if (s.get("big") or 0) >= 80:
                    fl.append("BIG≥80")
            r["flags"] = fl
            stocks[c] = r

    rows = []
    for g, tks in grp.items():
        rs = [stocks[c] for c in dict.fromkeys(tks) if c in stocks]
        if not rs:
            continue
        mc = sum(r["mc"] for r in rs)
        row = {"g": g, "n": len(rs), "mc": round(mc, 1)}
        for k in KS:
            ch = [r for r in rs if r[f"chg{k}"] is not None]
            dm = sum(r[f"dmc{k}"] or 0 for r in rs)
            mc0 = mc - dm
            row[f"dmc{k}"] = round(dm, 1)
            row[f"avg{k}"] = _f(sum(r[f"chg{k}"] for r in ch) / len(ch)) if ch else None
            row[f"w{k}"] = _f(dm / mc0 * 100) if mc0 else None
            row[f"rs{k}"] = _f(row[f"w{k}"] - mkt[k]) if row[f"w{k}"] is not None and mkt[k] is not None else None
        row["up"] = sum((r["chg1"] or 0) > 0 for r in rs)
        row["dn"] = sum((r["chg1"] or 0) < 0 for r in rs)
        row["flat"] = row["n"] - row["up"] - row["dn"]
        cs = [r["code"] for r in rs]
        gv = float(pv["val"].loc[d, cs].sum())
        row["val"] = round(gv, 1)
        row["vshare"] = _f(gv / tot_val * 100) if tot_val else None
        sh20 = (v20[cs].sum(axis=1) / v20.sum(axis=1).replace(0, np.nan)).mean() * 100 if len(v20) else np.nan
        row["vshare20"] = _f(sh20)
        row["vshare_x"] = _f(row["vshare"] / sh20, 2) if row["vshare"] is not None and sh20 and not np.isnan(sh20) else None
        row["nf1"] = _f(sum(r["nf1"] or 0 for r in rs))
        row["nf5"] = _f(sum(r["nf5"] or 0 for r in rs))
        # streak hari grup naik/turun (perubahan market cap tertimbang)
        gm = (cl[cs] * li[cs]).iloc[:i + 1].sum(axis=1)
        gm0 = (cl[cs].shift(1) * li[cs]).iloc[:i + 1].sum(axis=1)
        dchg = (gm / gm0.replace(0, np.nan) - 1).fillna(0)[::-1]
        st, sg = 0, np.sign(dchg.iloc[0])
        for x in dchg:
            if sg == 0 or np.sign(x) != sg:
                break
            st += 1
        row["streak"] = int(st * sg)
        best = sorted([r for r in rs if r["chg1"] is not None], key=lambda r: r["chg1"], reverse=True)
        row["best"] = [{"code": r["code"], "chg": r["chg1"]} for r in best[:2]]
        row["worst"] = [{"code": r["code"], "chg": r["chg1"]} for r in best[-2:][::-1]] if len(best) > 2 else []
        rows.append(row)

    # kartu
    kk = kp
    pick = lambda key, rev: (sorted([r for r in rows if r.get(key) is not None], key=lambda r: r[key], reverse=rev) or [None])[0]  # noqa: E731
    cards = {"best_mc": pick(f"dmc{kk}", True), "worst_mc": pick(f"dmc{kk}", False),
             "best_chg": pick(f"avg{kk}", True), "worst_chg": pick(f"avg{kk}", False)}
    cards = {k: v and {"g": v["g"], "n": v["n"], "dmc": v[f"dmc{kk}"], "avg": v[f"avg{kk}"]} for k, v in cards.items()}

    sl = [r for r in stocks.values() if r[f"chg{kk}"] is not None and (kk > 1 or r["traded"])]
    slim = lambda r: {x: r.get(x) for x in ("code", "g", "px", "mc", "val", "flags", "name")} | {  # noqa: E731
        "chg": r[f"chg{kk}"], "dmc": r[f"dmc{kk}"]}
    by_chg = sorted(sl, key=lambda r: r[f"chg{kk}"], reverse=True)
    by_dmc = sorted([r for r in sl if r[f"dmc{kk}"] is not None], key=lambda r: r[f"dmc{kk}"], reverse=True)
    tops = {"gainer": [slim(r) for r in by_chg[:top] if r[f"chg{kk}"] > 0],
            "loser": [slim(r) for r in by_chg[::-1][:top] if r[f"chg{kk}"] < 0],
            "mc_up": [slim(r) for r in by_dmc[:top] if r[f"dmc{kk}"] > 0],
            "mc_dn": [slim(r) for r in by_dmc[::-1][:top] if r[f"dmc{kk}"] < 0]}

    # sympathy: induk naik >=5%, saudara likuid belum ikut (<= 1/3 kenaikan induk)
    symp = []
    for g, tks in grp.items():
        rs = [stocks[c] for c in dict.fromkeys(tks) if c in stocks and stocks[c]["chg1"] is not None]
        if len(rs) < 2:
            continue
        anchor = max(rs, key=lambda r: r["mc"])
        lead = max(rs, key=lambda r: r["chg1"])
        for ld in dict.fromkeys([anchor["code"], lead["code"]]):
            L = stocks[ld]
            if L["chg1"] < 5:
                continue
            for r in rs:
                if r["code"] == ld or not -3 <= r["chg1"] <= L["chg1"] / 3 or (r["val"] or 0) < 1:
                    continue
                symp.append({"g": g, "leader": ld, "leader_chg": L["chg1"], "anchor": ld == anchor["code"],
                             "code": r["code"], "chg1": r["chg1"], "chg5": r["chg5"], "chg20": r["chg20"],
                             "val": r["val"], "nf1": r["nf1"], "vol_x": r["vol_x"], "flags": r["flags"]})
    symp = list({(s["g"], s["code"]): s for s in symp}.values())
    symp.sort(key=lambda s: s["leader_chg"] - s["chg1"], reverse=True)
    risk = sorted([{x: r.get(x) for x in ("code", "g", "px", "chg1", "chg5", "val", "vol_x", "ff", "big", "flags")}
                   for r in stocks.values() if r["flags"]], key=lambda r: (-len(r["flags"]), -(r["val"] or 0)))

    # funda
    funda, pending = [], []
    if fund is not None:
        for g, tks in grp.items():
            rs = []
            for c in dict.fromkeys(tks):
                if c not in stocks:
                    continue
                fd = fund(c)
                if not fd:
                    pending.append(c)
                    rs.append({"code": c, "px": stocks[c]["px"], "mc": stocks[c]["mc"], "pending": True})
                    continue
                lb, z = band(stocks[c]["px"], fd)
                # emiten berlaporan USD: Yahoo membagi harga IDR dengan book/EPS USD -> rasio tak masuk akal
                ok = lambda v, hi: v if v is not None and 0 < v < hi else None  # noqa: E731
                rs.append({"code": c, "px": stocks[c]["px"], "mc": stocks[c]["mc"], "per": ok(fd.get("per_now"), 1000),
                           "per_avg": ok(fd.get("per_avg"), 1000), "pbv": ok(fd.get("pbv_now"), 100),
                           "pbv_avg": ok(fd.get("pbv_avg"), 100),
                           "roe": fd.get("roe"), "der": fd.get("der"), "dy": fd.get("dy"), "band": lb, "z": z,
                           "sector": fd.get("sector", ""), "name": fd.get("name", "")})
            if not rs:
                continue
            safe = lambda k: _f(median(vs)) if (vs := [r[k] for r in rs if r.get(k) is not None]) else None  # noqa: E731
            cnt = {b: sum(r.get("band") == b for r in rs) for b in ("Deep Value", "Murah", "Wajar", "Premium")}
            funda.append({"g": g, "n": len(rs), "per": safe("per"), "pbv": safe("pbv"), "roe": safe("roe"),
                          "der": safe("der"), "dy": safe("dy"), "bands": cnt, "rows": sorted(rs, key=lambda r: -r["mc"])})

    return {"date": ds[i], "dates": ds[-60:], "period": period, "k": kk, "mkt": mkt,
            "own_ready": oms is not None, "cards": cards, "groups": rows, "tops": tops,
            "sympathy": symp, "risk": risk, "funda": funda, "fund_pending": sorted(set(pending)),
            "stocks": {c: {x: r.get(x) for x in ("g", "groups", "px", "mc", "chg1", "chg5", "chg20", "dmc1", "val",
                                                  "vol_x", "nf1", "nf5", "flags", "ff", "big", "name")}
                       for c, r in stocks.items()}}
