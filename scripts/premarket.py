"""Pre-Market Watchlist — kandidat akumulasi untuk sesi berikutnya (EOD IDX + cache broker + valuasi 5Y)."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

import ff_charts as fc
import konglo as kg
import thresholds as TH

PHASE_PTS = {"AKUMULASI": 16, "DIVERGENSI+": 14, "EXHAUSTION?": 8}
BAND_PTS = {"Deep Value": 15, "Murah": 10, "Wajar": 5, "Premium": 0}
BROKER_DAYS, BROKER_MIN = 10, 5
GAP_MAX = 3.0
GRADE = (("A", 65), ("B", 50), ("C", 35))
_f = kg._f


def tick(p: float) -> int:
    return 1 if p < 200 else 2 if p < 500 else 5 if p < 2000 else 10 if p < 5000 else 25


def rnd(p: float, up: bool = False) -> int:
    t = tick(p)
    return int((math.ceil(p / t - 1e-9) if up else math.floor(p / t + 1e-9)) * t)


def market(dfx: pd.DataFrame, mkt: dict) -> dict:
    last = dfx[dfx.Date == dfx.Date.max()]
    nf_d = dfx.groupby("Date").nf.sum()
    nf1, nf5 = float(nf_d.iloc[-1]), float(nf_d.tail(5).sum())
    m5, m20 = mkt.get(5), mkt.get(20)
    if m20 is not None and m20 <= TH.MKT_CORRECTION_PCT:
        mode, size = "KOREKSI", 0
    elif nf5 < 0 and m5 is not None and m5 <= -2:
        mode, size = "RISK-OFF", 50
    elif nf5 < 0 or (m5 is not None and m5 < 0):
        mode, size = "HATI-HATI", 75
    else:
        mode, size = "RISK-ON", 100
    return {"mode": mode, "size": size, "nf1": _f(nf1, 1), "nf5": _f(nf5, 1), "mkt1": mkt.get(1), "mkt5": m5,
            "mkt20": m20, "corr": TH.MKT_CORRECTION_PCT, "up": int((last.Close > last.Previous).sum()),
            "dn": int((last.Close < last.Previous).sum()), "n": int(len(last))}


def broker_read(sym: str, ds: list[str]) -> dict | None:
    nets = [n for d in ds[-BROKER_DAYS:] if (n := fc._cached(sym, d))]
    if len(nets) < BROKER_MIN:
        return None
    cfg = fc.broker_cfg()
    s = lambda g: sum(sum(n.get(c, 0) for c in cfg[g]) for n in nets)  # noqa: E731
    fco, ret = s("FOREIGN_CO"), s("KORBAN") + s("BATALION_XL")
    v = ("AKUMULASI" if fco > 0 > ret else "DISTRIBUSI" if fco < 0 < ret else "RAMAI" if fco > 0 else "PANIK")
    return {"v": v, "fco": _f(fco, 1), "ret": _f(ret, 1), "n": len(nets)}


def premarket_data(df: pd.DataFrame, date: str | None = None, min_value: float = 20, min_fp: float = 20,
                   top: int = 30, fund=None, pv: dict | None = None) -> dict:
    import ff_pro
    dates = sorted(df.Date.dt.strftime("%Y-%m-%d").unique())
    d = date if date in dates else dates[-1]
    dfx = df[df.Date <= pd.Timestamp(d)]
    ds = [x for x in dates if x <= d]

    kr = kg.konglo_data(None if pv else dfx, None, d, "1H", pv=pv or kg.pivots(dfx), top=5)
    hot = [{"g": g["g"], "x": g["vshare_x"], "w1": g["w1"]} for g in kr["groups"] if (g["vshare_x"] or 0) >= 1.5]
    hot.sort(key=lambda g: -g["x"])
    hot_set = {g["g"] for g in hot}
    symp = {s["code"]: s["leader"] for s in kr["sympathy"]}
    stk_grp = {c: s["groups"] for c, s in kr["stocks"].items()}

    rows, gated, pending = [], {}, []
    gate = lambda why: gated.__setitem__(why, gated.get(why, 0) + 1)  # noqa: E731
    for code, g in dfx.groupby("StockCode"):
        g = g.sort_values("Date").tail(60).reset_index(drop=True)
        if len(g) < 20 or g.Date.iloc[-1] != pd.Timestamp(d):
            continue
        val20, fp20 = g.Value.tail(20).mean() / 1e9, g.fp.tail(20).mean()
        if val20 < min_value or not fp20 >= min_fp:
            continue
        r = ff_pro.ff_indicators(g)
        ph = ff_pro.ff_phase(r)
        close, prev, hi = float(g.Close.iloc[-1]), float(g.Previous.iloc[-1] or 0), float(g.High.iloc[-1])
        chg1 = (close / prev - 1) * 100 if prev else 0.0
        if ph == "DISTRIBUSI":
            gate("Fase DISTRIBUSI asing")
            continue
        if r["nf5"] <= 0 and ph != "DIVERGENSI+":
            gate("NF 5H tidak positif")
            continue
        if prev and chg1 >= kg.ara_limit(prev) - 1.5 and close >= hi:
            gate("ARA kemarin (rawan gap)")
            continue
        br = broker_read(code, ds)
        if br and br["v"] == "DISTRIBUSI":
            gate("Broker: Foreign&Co jual, ritel beli")
            continue

        why = []
        nf5p = r["nf5"] / (val20 * 5) * 100 if val20 else 0.0
        flow = PHASE_PTS.get(ph, 0) + float(np.clip(nf5p, 0, 10)) * 1.2 + 6 * (r["buy5"] >= 3) + 6 * (r["fbs3"] >= 52)
        why.append({"ok": ph in PHASE_PTS, "t": f"Fase {ph}: NF 5H {r['nf5']:+,.1f} M ({nf5p:+.1f}% nilai), "
                                             f"{r['buy5']}/5 hari beli, FBS 3H {r['fbs3']:.0f}%"})
        if br is None:
            bpts = 0
            why.append({"ok": None, "t": "Broker belum terverifikasi (cache Stockbit < 5 hari — buka chart untuk mengambil)"})
        else:
            bpts = {"AKUMULASI": 25, "RAMAI": 12}.get(br["v"], 0)
            why.append({"ok": br["v"] == "AKUMULASI" or (None if br["v"] == "RAMAI" else False),
                        "t": f"Broker {br['n']}H: Foreign&Co {br['fco']:+,.1f} M vs Korban+XL {br['ret']:+,.1f} M ({br['v']})"})
        fd = fund(code) if fund else None
        if fund and fd is None:
            pending.append(code)
        band, z = kg.band(close, fd)
        vpts = BAND_PTS.get(band, 0)
        why.append({"ok": band in ("Deep Value", "Murah") or (None if band in (None, "Wajar") else False),
                    "t": f"Valuasi 5Y {band} (z {z:+.2f})" if band else "Valuasi 5Y belum tersedia"})

        low10, hi20 = float(g.Low.tail(10).min()), float(g.High.tail(20).max())
        avgv = g.Volume.iloc[-21:-1].mean()
        vol_x = float(g.Volume.iloc[-1] / avgv) if avgv else None
        dist = (close / low10 - 1) * 100 if low10 else 0.0
        c5 = r["chg5"]
        t1 = 10 if -8 <= c5 <= 2 else 5 if 2 < c5 <= 6 else 3 if c5 < -8 else 0
        t2 = 6 if dist <= 5 else 3 if dist <= 10 else 0
        t3 = 4 if vol_x is not None and vol_x <= 1.5 else -4 if vol_x is not None and vol_x >= 3 else 0
        timing = max(0, t1 + t2 + t3)
        why.append({"ok": t1 >= 10 or (None if t1 >= 3 else False),
                    "t": f"Harga 5H {c5:+.1f}%" + (" — belum lari" if t1 >= 10 else " — sudah naik" if c5 > 2 else " — turun dalam")})
        why.append({"ok": dist <= 5 or (None if dist <= 10 else False), "t": f"{dist:.1f}% di atas low 10H ({low10:,.0f})"})
        if vol_x is not None and vol_x >= 3:
            why.append({"ok": False, "t": f"Volume {vol_x:.1f}× rata-rata 20H — rawan FOMO/pucuk"})
        cc = r["corr_cum"]
        if cc == cc:
            why.append({"ok": cc >= 0.6 or (False if cc < 0.3 else None),
                        "t": f"Korelasi FF-harga {cc:.2f}" + (" — flow asing memimpin harga" if cc >= 0.6 else
                                                               " — digerakkan lokal, utamakan broker" if cc < 0.3 else "")})

        score = round(flow + bpts + vpts + timing, 1)
        grade = next((gr for gr, th in GRADE if score >= th), None)
        if grade == "A" and (br is None or br["v"] != "AKUMULASI" or c5 > 6):
            grade = "B"
        if not grade:
            gate("Skor < 35")
            continue

        e_lo, e_hi = rnd(max(low10, close * 0.97)), rnd(close)
        stop = rnd((low10 if dist <= 8 else e_lo) * 0.97)
        tgt = rnd(max(hi20, close * 1.05), up=True)
        risk = e_hi - stop
        grps = stk_grp.get(code, [])
        rows.append({
            "code": code, "grade": grade, "score": score, "phase": ph,
            "pts": {"flow": round(flow, 1), "broker": bpts, "val": vpts, "timing": timing},
            "close": close, "chg1": _f(chg1), "chg5": _f(c5), "nf1": _f(r["nf1"], 1), "nf5": _f(r["nf5"], 1),
            "nf5p": _f(nf5p, 1), "buy5": r["buy5"], "fbs3": _f(r["fbs3"], 1), "fp20": _f(fp20, 1), "val20": _f(val20, 1),
            "corr": _f(cc), "vol_x": _f(vol_x, 1), "broker": br, "band": band, "z": z,
            "groups": grps, "hot": [x for x in grps if x in hot_set], "symp": symp.get(code),
            "plan": {"e_lo": e_lo, "e_hi": e_hi, "stop": stop, "tgt": tgt, "gap": rnd(close * (1 + GAP_MAX / 100), up=True),
                     "rr": _f((tgt - e_hi) / risk, 2) if risk > 0 else None, "risk_pct": _f(risk / e_hi * 100, 1)},
            "why": why,
        })

    rows.sort(key=lambda x: (-x["score"], -x["nf5p"]))
    return {"date": d, "dates": dates[-60:], "params": {"min_value": min_value, "min_fp": min_fp, "top": top},
            "market": market(dfx, kr["mkt"]), "hot": hot[:8], "rows": rows[:top], "n_pass": len(rows),
            "gated": dict(sorted(gated.items(), key=lambda x: -x[1])),
            "fund_pending": [c for c in pending if c in {r["code"] for r in rows[:top]}]}
