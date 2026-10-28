"""IHSG Flow — kondisi pasar harian: candle IHSG (Yahoo ^JKSE) + Foreign Flow agregat (IDX, semua saham)
+ kelompok broker Stockbit agregat (Foreign & Co, Korban, XL, Semi Ritel) dari cache broker per saham."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import time
import urllib.parse
import urllib.request
from html.parser import HTMLParser

import numpy as np
import pandas as pd

import ff_charts as fc
import konglo as kg
import news_map as NM
import thresholds as TH

UNIVERSES = {"ihsg": "IHSG (semua saham)", "konglo": "Saham Konglo", "liquid": "Top 50 Likuid"}
LIQ_N = 50
PREFETCH_N, PREFETCH_DAYS = 30, 60
COV_MIN = 40.0
MIN_BDAYS = 3
BROKER_LAG = 5
STREAK_MIN = 3
EASE = 70.0
Z_EXT = 2.5
JKSE = fc.CACHE / "jkse_daily.json"
_jk = {"try": 0.0}


def jkse_period(rows: dict[str, dict], today: dt.date | None = None) -> str:
    """Unduh penuh HIST_YEARS bila cache belum menjangkau sejauh itu (toleransi 10 hari), selain itu refresh pendek."""
    today = today or dt.date.today()
    need = (today - dt.timedelta(days=round(365.25 * TH.HIST_YEARS) - 10)).isoformat()
    return TH.JKSE_PERIOD_TOP if rows and min(rows) <= need else f"{TH.HIST_YEARS}y"


def jkse(last: str) -> dict[str, dict]:
    """Candle IHSG harian dari Yahoo ^JKSE (cache data/jkse_daily.json; coba ulang maks tiap 15 menit)."""
    rows: dict[str, dict] = {}
    if JKSE.exists():
        try:
            rows = json.loads(JKSE.read_text())
        except ValueError:
            rows = {}
    stale = not rows or max(rows) < last or jkse_period(rows) != TH.JKSE_PERIOD_TOP
    if stale and time.time() - _jk["try"] > 900:
        _jk["try"] = time.time()
        try:
            import yfinance as yf
            d = yf.download("^JKSE", period=jkse_period(rows), interval="1d", progress=False, auto_adjust=False)
            if isinstance(d.columns, pd.MultiIndex):
                d.columns = d.columns.get_level_values(0)
            now = dt.datetime.now()
            open_day = now.date().isoformat() if now.hour < 17 else None
            new = {i.strftime("%Y-%m-%d"): {"open": float(r.Open), "high": float(r.High), "low": float(r.Low),
                                            "close": float(r.Close)}
                   for i, r in d.dropna(subset=["Open", "High", "Low", "Close"]).iterrows()}
            # bar harian Yahoo sering belum final (Close NaN) beberapa jam setelah tutup → susun dari bar 5 menit
            try:
                m = yf.download("^JKSE", period="5d", interval="5m", progress=False, auto_adjust=False)
                if isinstance(m.columns, pd.MultiIndex):
                    m.columns = m.columns.get_level_values(0)
                m = m.dropna(subset=["Open", "High", "Low", "Close"])
                if getattr(m.index, "tz", None) is not None:
                    m.index = m.index.tz_convert("Asia/Jakarta")
                for day, g in m.groupby(m.index.strftime("%Y-%m-%d")):
                    if day not in new and day not in rows:
                        new[day] = {"open": float(g.Open.iloc[0]), "high": float(g.High.max()),
                                    "low": float(g.Low.min()), "close": float(g.Close.iloc[-1])}
            except Exception as e:  # noqa: BLE001
                print(f"[ihsg] Yahoo ^JKSE 5m gagal: {e}", flush=True)
            new.pop(open_day, None)
            if new:
                rows.update(new)
                fc.CACHE.mkdir(parents=True, exist_ok=True)
                JKSE.write_text(json.dumps(rows))
        except Exception as e:  # noqa: BLE001
            print(f"[ihsg] Yahoo ^JKSE gagal: {e}", flush=True)
    return rows


HIST = fc.CACHE / "ihsg_hist.json"
_hist = {"busy": False}


def day_totals(rows: list[dict]) -> list[float] | None:
    """[Σ Net Foreign Rp M, Σ value Rp M] satu hari — rumus sama dengan load_idx (nf_sh × Close ÷ 1e9)."""
    if not rows:
        return None
    nf = sum(((r.get("ForeignBuy") or 0) - (r.get("ForeignSell") or 0)) * (r.get("Close") or 0) for r in rows)
    return [round(nf / 1e9, 2), round(sum(r.get("Value") or 0 for r in rows) / 1e9, 1)]


def hist_build() -> dict[str, list | None]:
    """Total harian dari arsip data/idx_YYYYMMDD.json, inkremental (hanya file baru dibaca); hari libur = None."""
    if _hist["busy"]:
        return {}
    _hist["busy"] = True
    try:
        try:
            out = json.loads(HIST.read_text()) if HIST.exists() else {}
        except ValueError:
            out = {}
        new, recent = 0, (dt.date.today() - dt.timedelta(days=TH.IDX_EMPTY_RECHECK_D)).isoformat()
        for f in sorted(fc.CACHE.glob("idx_*.json")):
            d = f"{f.stem[4:8]}-{f.stem[8:10]}-{f.stem[10:12]}"
            if d in out:
                continue
            try:
                t = day_totals(json.loads(f.read_text()))
            except ValueError:
                continue
            if t is None and d >= recent:
                continue  # file kosong baru bisa berarti IDX belum publish → baca ulang nanti
            out[d], new = t, new + 1
        if new:
            HIST.write_text(json.dumps(out, separators=(",", ":")))
        return out
    finally:
        _hist["busy"] = False


def hist_data(today: dt.date | None = None) -> dict:
    """Riwayat panjang universe IHSG (maks HIST_YEARS): tanggal, Net Foreign, value, candle ^JKSE."""
    try:
        rows = json.loads(HIST.read_text()) if HIST.exists() else {}
    except ValueError:
        rows = {}
    today = today or dt.date.today()
    cut = (today - dt.timedelta(days=round(365.25 * TH.HIST_YEARS))).isoformat()
    ds = sorted(d for d, v in rows.items() if v and d >= cut)
    jk = jkse(ds[-1]) if ds else {}
    return {"dates": ds, "ff": [rows[d][0] for d in ds], "value": [rows[d][1] for d in ds],
            "candles": [{"time": d, **jk[d]} for d in ds if d in jk], "busy": _hist["busy"]}


def universe(pv: dict, u: str) -> list[str]:
    cols = list(pv["close"].columns)
    if u == "konglo":
        s = set(cols)
        return list(dict.fromkeys(c for tks in kg.groups().values() for c in tks if c in s))
    if u == "liquid":
        return list(pv["val"].iloc[-20:].mean().sort_values(ascending=False).index[:LIQ_N])
    return cols


def proxy_index(pv: dict, cs: list[str]) -> pd.Series:
    """Indeks proxy tertimbang market cap (harga saja), basis 1000 di hari pertama."""
    c, li = pv["close"][cs], pv["listed"][cs]
    base = pv["prev"][cs].where(pv["prev"][cs] > 0).fillna(c.shift(1))
    now, prev = c * li, base * li
    ok = now.notna() & prev.notna()
    r = now.where(ok).sum(axis=1) / prev.where(ok).sum(axis=1).replace(0, np.nan)
    r.iloc[0] = 1.0
    return 1000 * r.fillna(1.0).cumprod()


def proxy_candles(pv: dict, cs: list[str], px: pd.Series, ds: list[str]) -> list[dict]:
    """Candle indeks proxy: level kemarin × Σ Open/High/Low×Listed ÷ Σ Previous×Listed (high/low = perkiraan)."""
    c, li = pv["close"][cs], pv["listed"][cs]
    base = pv["prev"][cs].where(pv["prev"][cs] > 0).fillna(c.shift(1))
    ok = (c * li).notna() & (base * li).notna()
    den = (base * li).where(ok).sum(axis=1).replace(0, np.nan)
    lv0 = px.shift(1).fillna(px)

    def lv(k, fb):
        x = pv[k][cs] if k in pv else fb
        return (lv0 * (x.where(x > 0).fillna(fb) * li).where(ok).sum(axis=1) / den).fillna(px)

    o, h, lo = lv("open", base), lv("high", c), lv("low", c)
    return [{"time": d, "open": _r(a), "high": _r(max(a, b, z)), "low": _r(min(a, l_, z)), "close": _r(z)}
            for d, a, b, l_, z in zip(ds, o, h, lo, px)]


def streak(xs: list) -> int:
    """Hari berturut-turut bertanda sama dari hari terakhir (bertanda: + beli / − jual)."""
    st = sg = 0
    for v in reversed(xs):
        if v is None or v == 0:
            break
        x = 1 if v > 0 else -1
        if sg and x != sg:
            break
        sg, st = x, st + 1
    return st * sg


def _id(v: float) -> str:
    return f"{v:,.0f}".replace(",", ".")


def _r(v, d=2):
    return None if v is None or (isinstance(v, float) and (np.isnan(v) or np.isinf(v))) else round(float(v), d)


def ihsg_data(pv: dict, u: str = "ihsg") -> dict:
    dates = list(pv["close"].index)
    ds = [d.strftime("%Y-%m-%d") for d in dates]
    cs = universe(pv, u)
    val = pv["val"][cs]
    tot_val = val.sum(axis=1)
    ff = pv["nf"][cs].sum(axis=1).tolist()

    # kelompok broker: hanya saham yang punya folder cache (hindari ribuan cek file kosong)
    bdir = fc.CACHE / "broker"
    have = sorted({p.name for p in bdir.iterdir() if p.is_dir()} & set(cs)) if bdir.exists() else []
    cfg = fc.broker_cfg()
    gof: dict[str, list[str]] = {}
    for g in fc.GROUPS:
        for b in cfg[g]:
            gof.setdefault(b, []).append(g)
    grp = {g: [0.0] * len(ds) for g in fc.GROUPS}
    cov_v = [0.0] * len(ds)
    for c in have:
        for i, d in enumerate(ds):
            net = fc._load(c, d)
            if net is None:
                continue
            cov_v[i] += float(val.iat[i, val.columns.get_loc(c)])
            for b, v in net.items():
                for g in gof.get(b, ()):
                    grp[g][i] += v
    cov = [_r(cv / tv * 100, 1) if tv else None for cv, tv in zip(cov_v, tot_val)]
    ok = [(c or 0) >= COV_MIN for c in cov]
    grp = {g: [_r(v) if k else None for v, k in zip(xs, ok)] for g, xs in grp.items()}

    # indeks: IHSG asli (Yahoo) untuk universe IHSG, selain itu proxy market cap universe
    src, candles = "proxy", None
    if u == "ihsg":
        jk = jkse(ds[-1])
        cd = [{"time": d, **jk[d]} for d in ds if d in jk]
        if len(cd) >= len(ds) * 0.8 and ds[-1] in jk:
            src, candles = "yahoo", cd
    px = proxy_index(pv, cs)
    line = [{"time": d, "value": _r(v)} for d, v in zip(ds, px)]
    if candles is None:
        candles = proxy_candles(pv, cs, px, ds)
    close = pd.Series([c["close"] for c in candles], index=[c["time"] for c in candles]) if candles \
        else pd.Series(px.values, index=ds)

    # ringkasan & highlight hari terakhir
    nf = pd.Series(ff, index=ds)
    ret = [None if k is None else k + (x or 0) for k, x in zip(grp["KORBAN"], grp["BATALION_XL"])]
    # broker sering tertinggal 1–2 hari dari EOD IDX: pakai hari terakhir yang cakupannya cukup (maks BROKER_LAG hari)
    bi = next((i for i in range(len(ds) - 1, max(-1, len(ds) - 1 - BROKER_LAG), -1) if ok[i]), None)
    bok = bi is not None and bi >= 4 and sum(ok[bi - 4:bi + 1]) >= MIN_BDAYS
    bsuf = f" (s/d {ds[bi]})" if bi is not None and bi < len(ds) - 1 else ""
    ff1, ff5, ff20 = nf.iloc[-1], nf.tail(5).sum(), nf.tail(20).sum()
    ret5 = sum(x or 0 for x in ret[bi - 4:bi + 1]) if bok else None
    ff5b = float(nf.iloc[bi - 4:bi + 1].sum()) if bok else ff5
    std = nf.iloc[-61:-1].std()
    z = (nf.iloc[-1] - nf.iloc[-61:-1].mean()) / std if std else 0.0
    hl: list[dict] = []

    def add(t, tone, k):
        hl.append({"t": t, "tone": tone, "k": k})

    st = streak(ff)
    if abs(st) >= STREAK_MIN:
        add(f"Foreign {'Inflow' if st > 0 else 'Outflow'} {abs(st)} hari berturut-turut", "up" if st > 0 else "dn", "FF")
    names = {"FOREIGN_CO": ("Foreign & Co", "Inflow", "Outflow"), "KORBAN": ("Retail (Korban)", "Buy", "Sell"),
             "BATALION_XL": ("XL", "Buy", "Sell"), "SEMI_RITEL": ("Semi Ritel", "Buy", "Sell")}
    for g, (nm, pos, neg) in names.items():
        if bi is None:
            break
        st = streak(grp[g][:bi + 1])
        if abs(st) >= STREAK_MIN:
            add(f"{nm} {pos if st > 0 else neg} {abs(st)} hari berturut-turut{bsuf}", "up" if st > 0 else "dn", g)
    if z >= Z_EXT:
        add(f"Inflow asing ekstrem hari ini (z = {z:.1f})", "up", "FF")
    elif z <= -Z_EXT:
        add(f"Outflow asing ekstrem hari ini (z = {z:.1f})", "dn", "FF")
    peak = min(ff[-6:-1])
    easing = False
    if peak < 0 and ff5 < 0 and ff1 > peak:
        shrink = (ff1 - peak) / -peak * 100
        if shrink >= EASE:
            easing = True
            add(("Asing berbalik net buy" if ff1 > 0 else f"Outflow asing menyusut {shrink:.0f}%")
                + f" dari puncak 5H (Rp {_id(peak)} M → Rp {_id(ff1)} M) — panic selling mereda", "neu", "FF")
    if bok and bi >= 5:
        rp, r1 = max(x or 0 for x in ret[bi - 5:bi]), ret[bi]
        if rp > 0 and r1 <= rp * (1 - EASE / 100):
            add(f"Panic buying ritel mereda (Korban+XL Rp {_id(rp)} M → Rp {_id(r1)} M){bsuf}", "neu", "KORBAN")
    if len(close) >= 20:
        c = close.iloc[-1]
        if c <= close.tail(20).min() * 1.02 and ff20 > 0:
            add("Divergensi positif: indeks dekat low 20H, asing akumulasi 20H", "up", "FF")
        elif c >= close.tail(20).max() * 0.98 and ff5 < 0:
            add("Divergensi negatif: indeks dekat high 20H, asing distribusi 5H", "dn", "FF")

    if ret5 is None:
        v = ("Akumulasi 5H", "acc") if ff5 > 0 else ("Distribusi 5H", "dist")
        act = "Arah asing 5H. Data ritel belum lengkap."
    elif ff5b < 0 < ret5:
        v = ("Belum aman", "dist")
        act = "Asing keluar, ritel menampung. Tahan entry, tunggu FF 5H positif."
    elif ff5b > 0 > ret5:
        v = ("Akumulasi", "acc")
        act = "Asing masuk, ritel melepas. Entry bertahap di saham yang diakumulasi asing."
    elif ff5b > 0 and ret5 > 0:
        v = ("Ramai", "neu")
        act = "Asing dan ritel sama-sama beli. Ikuti tren, siapkan stop."
    else:
        v = ("Likuiditas keluar", "dist")
        act = "Asing dan ritel sama-sama jual. Tahan entry baru."
    if easing and ff5 < 0:
        act += " Kepanikan mereda, arah belum berbalik."

    c1 = close.iloc[-1] / close.iloc[-2] - 1 if len(close) > 1 else np.nan
    pre = list(val.iloc[-20:].mean().sort_values(ascending=False).index[:PREFETCH_N])
    return {
        "u": u, "label": UNIVERSES[u], "n": len(cs), "date": ds[-1], "dates": ds,
        "src": src, "candles": candles, "line": line,
        "ff": [_r(x) for x in ff], "grp": grp, "cov": cov, "cov_min": COV_MIN,
        "broker_n": len(have), "value": [_r(x, 1) for x in tot_val],
        "kpi": {"close": _r(close.iloc[-1]), "chg": _r(c1 * 100), "ff1": _r(ff1), "ff5": _r(ff5), "ff20": _r(ff20),
                "ret5": _r(ret5), "cov": cov[bi] if bi is not None else cov[-1], "z": _r(z),
                "bdate": ds[bi] if bi is not None else None},
        "verdict": {"t": v[0], "tone": v[1], "act": act}, "highlights": hl, "prefetch": pre,
        "breadth": breadth(pv, cs, float(close.iloc[-1])),
    }


def breadth(pv: dict, cs: list[str], level: float) -> dict:
    """Naik/turun/flat hari terakhir + penggerak indeks: poin ≈ ΔMC saham ÷ Σ MC base universe × level indeks."""
    d = pv["close"].index[-1]
    c, li, val = pv["close"].loc[d, cs], pv["listed"].loc[d, cs], pv["val"].loc[d, cs]
    base = pv["prev"].loc[d, cs].where(pv["prev"].loc[d, cs] > 0).fillna(pv["close"].iloc[-2][cs])
    traded = val > 0
    chg = (c / base - 1) * 100
    dmc = (c - base) * li
    mc0 = (base * li).sum()
    pts = dmc / mc0 * level if mc0 else dmc * 0
    v20 = pv["val"][cs].iloc[-21:-1].sum(axis=1).mean()
    row = lambda k: {"code": k, "chg": _r(chg[k]), "pts": _r(pts[k]), "px": _r(c[k], 0)}  # noqa: E731
    ok = pts.dropna()
    return {"up": int(((chg > 0) & traded).sum()), "dn": int(((chg < 0) & traded).sum()),
            "flat": int(((chg == 0) & traded).sum()), "val": _r(val.sum(), 0), "val20": _r(v20, 0),
            "lift": [row(k) for k in ok.sort_values(ascending=False).index[:5] if ok[k] > 0],
            "drag": [row(k) for k in ok.sort_values().index[:5] if ok[k] < 0]}


def live(lv, pv: dict, u: str, r: dict) -> dict:
    """Overlay intraday dari poller Live Market: candle IHSG hari ini (Yahoo 5m), breadth & penggerak saham likuid,
    flow broker Stockbit intraday (saham yang sudah dipoll hari ini). Kosong bila belum ada data hari ini."""
    m = lv.meta()
    out = {"on": bool(m["live"]), "active": bool(m["active"]), "date": m["date"], "time": m["time"],
           "elapsed": m["elapsed"]}
    if not m["live"]:
        return out
    cs = universe(pv, u)
    qs, ix = dict(lv.quotes), dict(lv.index)
    li = pv["listed"].iloc[-1]
    q = {s: qs[s] for s in cs if s in qs and qs[s].get("prev") and li.get(s, 0) > 0}
    if not q:
        return out
    mc0 = sum(q[s]["prev"] * li[s] for s in q)
    ratio = sum(q[s]["last"] * li[s] for s in q) / mc0
    vs = [p["value"] for p in ix.get("series") or []]
    if r["src"] == "yahoo" and vs and ix.get("last"):
        level, chg = float(ix["last"]), ix.get("chg")
        out["candle"] = {"time": m["date"], "open": vs[0], "high": max(vs), "low": min(vs), "close": level}
    else:
        level, chg = r["line"][-1]["value"] * ratio, (ratio - 1) * 100
    out.update({"level": _r(level), "chg": _r(chg)})
    ch = {s: q[s]["chg"] for s in q if q[s]["chg"] is not None}
    pts = {s: (q[s]["last"] - q[s]["prev"]) * li[s] / mc0 * level for s in q}
    row = lambda k: {"code": k, "chg": _r(ch.get(k)), "pts": _r(pts[k]), "px": _r(q[k]["last"], 0)}  # noqa: E731
    srt = sorted(pts, key=lambda k: -pts[k])
    el = (m["elapsed"] or 100) / 100
    out["breadth"] = {"up": sum(v > 0 for v in ch.values()), "dn": sum(v < 0 for v in ch.values()),
                      "flat": sum(v == 0 for v in ch.values()), "n": len(ch),
                      "val": _r(sum(q[s]["value"] or 0 for s in q), 0),
                      "val20": _r((r["breadth"]["val20"] or 0) * el, 0) if el > 0.02 else None,
                      "lift": [row(k) for k in srt[:5] if pts[k] > 0],
                      "drag": [row(k) for k in srt[::-1][:5] if pts[k] < 0]}
    # flow broker intraday: hanya saham yang sudah dipoll Stockbit hari ini (watchlist Live / EOD broker hari ini)
    g = {k: 0.0 for k in fc.GROUPS}
    got, cv, t = [], 0.0, None
    bdir = fc.CACHE / "broker"
    cand = set(lv.flow) | ({p.name for p in bdir.iterdir() if p.is_dir()} if bdir.exists() else set())
    for s in cs:
        if s not in cand or (s not in lv.flow and not fc._cached(s, m["date"])):
            continue
        f = lv.flow_today(s)
        if not f or f.get("date") != m["date"]:
            continue
        got.append(s)
        cv += (qs.get(s) or {}).get("value") or 0
        t = max(t or "", f.get("t") or "")
        for k in g:
            g[k] += f["g"].get(k, 0)
    tv = sum(x["value"] or 0 for x in q.values())
    if got:
        fco, ret = g["FOREIGN_CO"], g["KORBAN"] + g["BATALION_XL"]
        out["flow"] = {"n": len(got), "codes": got[:12], "t": t, "cov": _r(cv / tv * 100, 1) if tv else None,
                       "g": {k: _r(v) for k, v in g.items()}, "fco": _r(fco), "ret": _r(ret),
                       "v": "AKUMULASI" if fco > 0 > ret else "DISTRIBUSI" if fco < 0 < ret
                       else "RAMAI" if fco > 0 else "PANIK"}
    return out


# ---------- makro / intermarket & sentimen berita (cache 30 menit, diambil di latar) ----------
CTX_TTL, CTX_TTL_MKT = 1800, 600
MACRO = [  # (simbol Yahoo, label, arah dampak ke IHSG bila naik: +1 positif / −1 negatif / 0 netral, satuan Δ)
    ("IDR=X", "USD/IDR", -1, "%"), ("DX-Y.NYB", "DXY (dolar AS)", -1, "%"), ("^TNX", "US 10Y yield", -1, "bp"),
    ("EIDO", "EIDO (ETF Indonesia)", 1, "%"), ("^GSPC", "S&P 500", 1, "%"), ("^HSI", "Hang Seng", 1, "%"),
    ("BZ=F", "Minyak Brent", 0, "%"), ("GC=F", "Emas (Rp/gram)", 0, "%"),
]
TROY_OZ_G = 31.1034768
MACRO_IDR_G = {"GC=F": "IDR=X"}  # USD/troy ons → Rp/gram memakai kurs USD/IDR hari yang sama
NEWS_Q = [  # (query Google News, bahasa) — fokus dampak ke pasar saham & ekonomi Indonesia
    ("IHSG", "id"), ('"investor asing" OR "net sell" OR "net buy" saham', "id"), ("MSCI saham Indonesia", "id"),
    ('"Bank Indonesia" OR "BI Rate" OR rupiah', "id"), ('OJK "pasar modal" OR BEI', "id"),
    ('APBN OR Menkeu OR defisit OR "penerimaan pajak"', "id"), ("Prabowo kebijakan ekonomi", "id"),
    ("Danantara saham OR investasi OR BUMN", "id"), ('BPS inflasi OR "pertumbuhan ekonomi" OR "neraca perdagangan"', "id"),
    ('"The Fed" OR "Wall Street" IHSG OR rupiah', "id"),
    ('Indonesia stocks OR "Jakarta Composite"', "en"), ('Indonesia rupiah OR "Bank Indonesia"', "en"), ("MSCI Indonesia", "en"),
]
NEWS_URL = {"id": "https://news.google.com/rss/search?q={q}+when:3d&hl=id&gl=ID&ceid=ID:id",
            "en": "https://news.google.com/rss/search?q={q}+when:3d&hl=en-ID&gl=ID&ceid=ID:en"}
NEWS_SRC = (  # portal kredibel (domain sumber Google News); selain ini dibuang
    "cnbcindonesia.com", "kontan.co.id", "bisnis.com", "kompas.com", "kompas.id", "detik.com", "katadata.co.id",
    "bloombergtechnoz.com", "investor.id", "idxchannel.com", "antaranews.com", "tempo.co", "cnnindonesia.com",
    "liputan6.com", "investing.com", "emitennews.com", "idnfinancials.com", "thejakartapost.com", "jakartaglobe.id",
    "okezone.com", "sindonews.com", "republika.co.id", "tirto.id", "beritasatu.com", "infobanknews.com",
    "idx.co.id", "ojk.go.id", "bi.go.id", "kemenkeu.go.id", "reuters.com", "bloomberg.com", "ft.com", "wsj.com",
    "cnbc.com", "asia.nikkei.com", "msci.com", "theedgemalaysia.com",
)
NEWS_CAT = [  # urutan = prioritas kategori
    ("MSCI", r"\bmsci\b|\bftse\b|rebalanc|free float"),
    ("Pasar Saham", r"\bihsg\b|\bsaham\b|\bbursa\b|\bbei\b|\bidx\b|emiten|\blq45\b|\bipo\b|investor asing|net (?:buy|sell)"
                    r"|\bstocks?\b|jakarta composite|\bjci\b|equit"),
    ("Moneter", r"bank indonesia|\bbi rate\b|\bbi\b|suku bunga|rupiah|\bkurs\b|\bsbn\b|obligasi|\byield\b|\bsrbi\b|inflasi"
                r"|cadangan devisa|central bank|\bbonds?\b|interest rate"),
    ("Kebijakan", r"\bapbn\b|pajak|menkeu|kemenkeu|defisit|subsidi|\bojk\b|regulasi|kebijakan|danantara|\bbumn\b|insentif"
                  r"|\bppn\b|tarif|stimulus|deregulasi|\bpolicy\b|\bbudget\b|\bfiscal"),
    ("Politik", r"prabowo|presiden|\bdpr\b|kabinet|reshuffle|\bmenteri\b|\bdemo\b|unjuk rasa|\bpartai\b|istana|politik"
                r"|gibran|minister|parliament|protest"),
    ("Ekonomi", r"\bpdb\b|\bgdp\b|pertumbuhan ekonomi|neraca (?:dagang|perdagangan)|ekspor|impor|\bbps\b|\bpmi\b|daya beli"
                r"|konsumsi|\bphk\b|investasi|econom|ekonomi"),
    ("Global", r"the fed|\bfed\b|wall street|trump|tiongkok|china|opec|minyak|batu ?bara|\bcpo\b|nikel|harga emas|perang"
               r"|geopolit|\bdxy\b"),
]
NEWS_ID = r"indonesia|\bri\b|ihsg|rupiah|jakarta|prabowo|\bbi\b|\bbei\b|\bjci\b|\bidx\b|danantara|\bojk\b|nusantara"
NEWS_LOCAL = (r"\bpemprov|\bpemkab|\bpemkot|\bdprd\b|bupati|wali ?kota|gubernur|kabupaten|\bkepri\b|\bbatam\b|\bdesa\b"
              r"|\bdki\b|jakpro|pramono|\blrt\b|\bmrt\b|transjakarta")
NEWS_NOISE = r"^(?:video|foto|infografis|live)\b|zodiak|lowongan|promo|giveaway|kuis|resep|sepak ?bola|\bliga\b|artis|seleb"
NEWS_HI = (r"\bmsci\b|\bftse\b|standalone|frontier market|bi rate|suku bunga acuan|the fed|\bfed\b|trading halt|moody|fitch"
           r"|s&p global|peringkat utang|\brating\b|reshuffle|anjlok|ambruk|ambles|terjun|\bdemo\b|unjuk rasa|free float"
           r"|net (?:sell|buy)[^|]*triliun|krisis|resesi|downgrade|sell-?off|plunge|tumble|intervensi")
NEWS_PER_CAT, NEWS_MAX = 10, 40
POS = ["menguat", "naik", "melonjak", "melesat", "rebound", "positif", "optimis", "menghijau", "reli", "rally",
       "net buy", "beli bersih", "asing beli", "asing borong", "inflow", "meroket", "pulih", "stimulus", "surplus", "akumulasi", "tembus",
       "rekor", "cetak laba", "dividen", "upgrade", "membaik", "stabil",
       " rise", " rises", " gain", " gains", " surge", " jump", " record", " rebound", " upbeat", " boost"]
NEG = ["melemah", "turun", "anjlok", "merosot", "ambruk", "jatuh", "koreksi", "negatif", "memerah", "net sell",
       "jual bersih", "asing jual", "asing lepas", "outflow", "tekanan", "tertekan", "krisis", "resesi", "panik", "sell-off", "trading halt",
       " arb ", "gejolak", "pelemahan", "defisit", "downgrade", "kabur", "longsor", "terjun", "waspada", "ketidakpastian",
       " fall", " falls", " drop", " slump", " plunge", " tumble", " slide", " weak", " losses", " selloff", " concern", " fears"]
_ctx: dict = {"ts": 0.0, "busy": False, "macro": [], "news": [], "err": {}}


def score(title: str) -> float:
    t = f" {title.lower()} "
    p = sum(t.count(w) for w in POS)
    n = sum(t.count(w) for w in NEG)
    return round((p - n) / (p + n), 2) if p + n else 0.0


TICKERS: set[str] = set()  # semua kode saham IDX; diisi ff_charts.serve()
_THEMES = [(n, re.compile(rx), *(re.compile(p) if p else None for p in (up, dn, hold)), g)
           for n, rx, up, dn, hold, g in NM.THEMES]
_ALIAS = [(re.compile(rx), k) for rx, k in NM.ALIAS.items()]
_ARROW = {1: "naik", -1: "turun", 0: "netral"}


def impact(title: str, s: float, tickers: set[str] | None = None) -> list[dict]:
    """Saham (g=0) & kelompok/sektor (g=1) terdampak satu judul. d = arah −1…+1 (≥ NEWS_IMP_MIN = potensi naik)."""
    tks = tickers if tickers is not None else TICKERS
    if not tks:
        tks = set(NM.ALIAS.values()) | {t for *_, g in NM.THEMES for _, ts, _ in g for t in ts}
    low = title.lower()
    out, seen = [], set()
    if not title.isupper():
        for m in re.finditer(r"(?<![A-Za-z])[A-Z]{4}(?![A-Za-z])", title):
            k = m.group()
            if k in tks and k not in NM.CODE_STOP and k not in seen:
                seen.add(k)
                out.append({"k": k, "g": 0, "d": s + 0.0, "why": f"kode {k} disebut di judul · arah = sentimen judul"})
    for rx, k in _ALIAS:
        m = rx.search(low)
        if m and k in tks and k not in seen:
            seen.add(k)
            out.append({"k": k, "g": 0, "d": s + 0.0, "why": f"“{m.group()}” disebut di judul · arah = sentimen judul"})
    for name, rx, up, dn, hold, groups in _THEMES:
        m = rx.search(low)
        if not m:
            continue
        w = low[max(0, m.start() - TH.NEWS_IMP_DIR_WIN): m.end() + TH.NEWS_IMP_DIR_WIN]
        e, how = next(((v, f"kata “{x.group()}”") for v, r in ((0, hold), (-1, dn), (1, up))
                       if r and (x := r.search(w))), (s, "sentimen judul"))
        for label, ts, sens in groups:
            if label in seen:
                continue
            seen.add(label)
            d = round(e * sens, 2) + 0.0
            why = (f"tema {name} {_ARROW[int(np.sign(e))]} ({how}) × sensitivitas "
                   f"{'searah' if sens > 0 else 'berlawanan'} → {label} {_ARROW[int(np.sign(d))]}")
            out.append({"k": label, "g": 1, "tk": ts, "d": d, "why": why})
            if how != "sentimen judul":
                for it in out:
                    if it["g"] == 0 and it["k"] in ts and not it.get("thm"):
                        it.update(d=d, thm=1, why=f"disebut di judul + {why}")
    return out


def impact_sum(news: list[dict], now: float) -> dict:
    """Agregat dampak berita NEWS_IMP_WIN_H jam: rata-rata d berbobot (dampak tinggi 2×) per kelompok & per saham."""
    agg: dict[tuple, dict] = {}
    for x in news:
        if now - x["ts"] > TH.NEWS_IMP_WIN_H * 3600:
            continue
        wt = 2 if x["hi"] else 1
        for it in x.get("imp", []):
            a = agg.setdefault((it["g"], it["k"]), {"k": it["k"], "tk": it.get("tk"), "n": 0, "sw": 0.0, "w": 0,
                                                    "pos": 0, "neg": 0, "ids": []})
            a["n"] += 1
            a["sw"] += it["d"] * wt
            a["w"] += wt
            a["pos"] += it["d"] >= TH.NEWS_IMP_MIN
            a["neg"] += it["d"] <= -TH.NEWS_IMP_MIN
            a["ids"].append(x["id"])
    res: dict[str, list] = {"grp": [], "stk": []}
    for (g, _), a in agg.items():
        avg = a.pop("sw") / a.pop("w")
        a["avg"] = round(avg, 2)
        a["dir"] = 1 if avg >= TH.NEWS_IMP_MIN else -1 if avg <= -TH.NEWS_IMP_MIN else 0
        res["grp" if g else "stk"].append(a)
    for k in res:
        res[k] = sorted(res[k], key=lambda a: (-a["n"], -abs(a["avg"])))[:TH.NEWS_IMP_TOP]
    return {**res, "min": TH.NEWS_IMP_MIN, "win": TH.NEWS_IMP_WIN_H}


def _macro() -> list[dict]:
    import yfinance as yf
    syms = [m[0] for m in MACRO]
    d = yf.download(syms, period="1mo", interval="1d", group_by="ticker", progress=False, auto_adjust=False, threads=True)
    out = []
    for s, lab, sign, unit in MACRO:
        try:
            cl = d[s]["Close"]
            if s in MACRO_IDR_G:
                cl = cl * d[MACRO_IDR_G[s]]["Close"].ffill() / TROY_OZ_G
            cl = cl.dropna()
        except KeyError:
            continue
        if len(cl) < 2:
            continue
        last, p1, p5 = float(cl.iloc[-1]), float(cl.iloc[-2]), float(cl.iloc[max(0, len(cl) - 6)])
        ch = (lambda b: (last - b) * 100) if unit == "bp" else (lambda b: (last / b - 1) * 100)
        c1, c5 = ch(p1), ch(p5)
        eff = sign * (c1 / 10 if unit == "bp" else c1)
        dp = 0 if s in MACRO_IDR_G else 2
        out.append({"sym": s, "label": lab, "last": _r(last, dp), "dp": dp, "c1": _r(c1, 2), "c5": _r(c5, 2), "unit": unit,
                    "date": cl.index[-1].strftime("%Y-%m-%d"), "sign": sign,
                    "tone": "neu" if sign == 0 or abs(eff) < 0.15 else ("up" if eff > 0 else "dn")})
    return out


def _news() -> list[dict]:
    import email.utils
    import urllib.parse
    import urllib.request
    import re
    import xml.etree.ElementTree as ET
    cats = [(c, re.compile(p)) for c, p in NEWS_CAT]
    rglob = dict(cats)["Global"]
    rid, rloc, rnoise, rhi = (re.compile(p) for p in (NEWS_ID, NEWS_LOCAL, NEWS_NOISE, NEWS_HI))
    seen, out, errs = set(), [], 0
    now = time.time()
    for q, lang in NEWS_Q:
        req = urllib.request.Request(NEWS_URL[lang].format(q=urllib.parse.quote(q)), headers={"User-Agent": "Mozilla/5.0"})
        try:
            root = ET.fromstring(urllib.request.urlopen(req, timeout=12).read())
        except Exception:  # noqa: BLE001
            errs += 1
            continue
        for it in root.iter("item"):
            title = (it.findtext("title") or "").strip()
            se = it.find("source")
            src = (se.text or "").strip() if se is not None else ""
            host = urllib.parse.urlparse(se.get("url", "") if se is not None else "").netloc.lower()
            if src and title.endswith(" - " + src):
                title = title[: -len(src) - 3]
            title = re.sub(r"\s+-\s+[\w.-]+\.(?:com|id|co\.id|net)$", "", title, flags=re.I)
            low = title.lower()
            key = re.sub(r"[^a-z0-9]", "", low)[:60]
            link = it.findtext("link") or ""
            if not title or key in seen or not link.startswith("https://"):
                continue
            if not any(host == d or host.endswith("." + d) for d in NEWS_SRC):
                continue
            if rnoise.search(low) or rloc.search(low):
                continue
            cat = next((c for c, rx in cats if rx.search(low)), None)
            if cat is None or ((lang == "en" or rglob.search(low)) and not rid.search(low)):
                continue
            seen.add(key)
            try:
                ts = email.utils.parsedate_to_datetime(it.findtext("pubDate") or "").timestamp()
            except (TypeError, ValueError):
                ts = 0
            hi = bool(rhi.search(low))
            w = (2 if hi else 1) * (0.5 ** (max(0.0, now - ts) / 3600 / 24))
            s = score(title)
            out.append({"id": hashlib.sha1(link.encode()).hexdigest()[:12], "t": title, "src": src, "host": host,
                        "link": link, "ts": ts, "s": s, "cat": cat, "hi": hi,
                        "w": round(w, 3), "lang": lang, "imp": impact(title, s)})
    if errs == len(NEWS_Q):
        raise RuntimeError("Google News tidak dapat diakses")
    out.sort(key=lambda x: -x["w"])
    per: dict[str, int] = {}
    keep = []
    for x in out:  # batasi per kategori agar satu isu (mis. MSCI) tidak menenggelamkan moneter/politik/ekonomi
        per[x["cat"]] = per.get(x["cat"], 0) + 1
        if per[x["cat"]] <= NEWS_PER_CAT:
            keep.append(x)
    return keep[:NEWS_MAX]


# ---------- pembaca artikel internal (hanya berita di daftar terkurasi, hanya portal whitelist) ----------
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
      "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
      "Accept-Language": "id-ID,id;q=0.9,en;q=0.8",
      "Upgrade-Insecure-Requests": "1",
      "Sec-Fetch-Dest": "document",
      "Sec-Fetch-Mode": "navigate"}
BOILER = re.compile(r"^(?:baca juga|lihat juga|simak|advertisement|scroll to|follow|ikuti|saksikan|dapatkan|download"
                    r"|copyright|©|editor\s*:|penulis\s*:|reporter\s*:|sumber\s*:|baca berita|tonton|klik|jangan lewatkan"
                    r"|disclaimer\s*:)"
                    r"|google news|whatsapp channel|telegram channel|artikel ini telah tayang|untuk masuk dan daftar|subscribe"
                    r"|berlangganan|catatan: artikel ini|tidak mencerminkan pandangan redaksi"
                    r"|ekspedisi kata|jagat literasi|donasi lewat|bayangkan seorang anak", re.I)
# zona terkait/iklan/paywall — paragraf di dalamnya tidak dipakai sebagai isi
SKIP_CLS = re.compile(
    r"related|terkait|baca-juga|baca_juga|bacajuga|read__other|most__|rekom|\bsidebar\b|widget|comment|"
    r"\bshare\b|\badvert|\biklan\b|paywall|kgmpwall|langganan|subscribe|trending|other-emiten|"
    r"news-card|news-list|home-ads|popular|most-pop|pagination|tags-news|share-news|breadcumb|"
    r"breadcrumb|\bsocial\b|\blatest\b|latest__", re.I)
BODY_CLS = re.compile(
    r"read__content|article-content|article-body|article__content|articleBody|detail__body|itp_body|"
    r"bodyteks|detail_text|post-content|entry-content|txt-article|td-post-content|content-article|"
    r"news-content|detail-in|#?detikdetailtext", re.I)
PAYWALL_CLS = re.compile(r"kgmpwall|premium-wall|paywall-content|metered-paywall|kcmplus-wall", re.I)
# rewrite query agar artikel berhalaman tampil utuh (bukan hanya halaman 1)
NEWS_PAGE_ALL = (
    ("kompas.com", "page", "all"), ("detik.com", "single", "1"), ("cnbcindonesia.com", "page", "all"),
    ("cnnindonesia.com", "page", "all"), ("liputan6.com", "page", "all"), ("okezone.com", "page", "all"),
    ("sindonews.com", "showpage", "all"), ("kontan.co.id", "page", "all"), ("bisnis.com", "readfull", "1"),
    ("tempo.co", "full", "1"), ("republika.co.id", "page", "all"),
)
_art: dict[str, tuple[float, dict]] = {}


def _get(url: str, data: bytes | None = None, headers: dict | None = None) -> tuple[str, str]:
    h = {**UA, **(headers or {})}
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    if "news.google.com" not in host:
        h.setdefault("Referer", "https://www.google.com/")
        h.setdefault("Sec-Fetch-Site", "cross-site")  # Bisnis.com 403 tanpa header navigasi Chrome
    req = urllib.request.Request(url, data=data, headers=h)
    with urllib.request.urlopen(req, timeout=15) as r:
        raw = r.read(3_000_000)
        cs = r.headers.get_content_charset() or "utf-8"
        return r.geturl(), raw.decode(cs, errors="replace")


def _gn_resolve(link: str) -> str:
    """URL artikel asli dari link Google News RSS (signature halaman artikel → batchexecute)."""
    u = urllib.parse.urlparse(link)
    if u.netloc != "news.google.com":
        return link
    gid = u.path.rstrip("/").rsplit("/", 1)[-1]
    _, page = _get(f"https://news.google.com/rss/articles/{gid}")
    sg = re.search(r'data-n-a-sg="([^"]+)"', page)
    ts = re.search(r'data-n-a-ts="([^"]+)"', page)
    if not sg or not ts:
        raise RuntimeError("tautan Google News tidak bisa diurai")
    inner = (f'["garturlreq",[["X","X",["X","X"],null,null,1,1,"US:en",null,1,null,null,null,null,null,0,1],'
             f'"X","X",1,[1,1,1],1,1,null,0,0,null,0],"{gid}",{ts.group(1)},"{sg.group(1)}"]')
    body = "f.req=" + urllib.parse.quote(json.dumps([[["Fbv4je", inner]]]))
    _, txt = _get("https://news.google.com/_/DotsSplashUi/data/batchexecute", body.encode(),
                  {"Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"})
    data = json.loads(txt.split("\n\n")[1])[:-2]
    return json.loads(data[0][2])[1]


def _set_q(url: str, key: str, val: str) -> str:
    u = urllib.parse.urlsplit(url)
    q = dict(urllib.parse.parse_qsl(u.query, keep_blank_values=True))
    if q.get(key) == val:
        return url
    q[key] = val
    return urllib.parse.urlunsplit((u.scheme, u.netloc, u.path, urllib.parse.urlencode(q), u.fragment))


def _full_page(url: str) -> str:
    """Tambah parameter satu-halaman (page=all / single=1 / …) sesuai portal."""
    host = urllib.parse.urlsplit(url).netloc.lower()
    for domain, key, val in NEWS_PAGE_ALL:
        if host == domain or host.endswith("." + domain):
            return _set_q(url, key, val)
    return url


def _page_urls(url: str, html: str) -> list[str]:
    """Halaman lanjutan artikel yang sama (bukan galeri/indeks/terkait)."""
    u = urllib.parse.urlsplit(url)
    path = u.path.rstrip("/")
    if any(x in path for x in ("/image/", "/foto/", "/indeks", "/index", "/tag/", "/topic/")):
        return []
    q0 = dict(urllib.parse.parse_qsl(u.query, keep_blank_values=True))
    if q0.get("page") == "all" or q0.get("single") == "1" or q0.get("showpage") == "all" or q0.get("readfull") == "1":
        return []
    seen, out = set(), []
    for href in re.findall(r'''href=["']([^"'#]+)''', html, re.I):
        absu = urllib.parse.urljoin(url, href)
        v = urllib.parse.urlsplit(absu)
        if (v.netloc or u.netloc).lower() != u.netloc.lower() or v.path.rstrip("/") != path:
            continue
        q = dict(urllib.parse.parse_qsl(v.query, keep_blank_values=True))
        pg = q.get("page") or q.get("p")
        if not (pg and str(pg).isdigit() and int(pg) >= 2):
            continue
        canon = urllib.parse.urlunsplit((v.scheme or u.scheme, v.netloc or u.netloc, v.path, v.query, ""))
        if canon not in seen and canon != urllib.parse.urlunsplit((u.scheme, u.netloc, u.path, u.query, "")):
            seen.add(canon)
            out.append((int(pg), canon))
    out.sort()
    return [x[1] for x in out][: TH.ART_MAX_PAGES]


def _whitelist(host: str) -> bool:
    host = (host or "").split("@")[-1].split(":")[0].lower().strip(".")
    return bool(host) and any(host == d or host.endswith("." + d) for d in NEWS_SRC)


class _Reader(HTMLParser):
    SKIP = {"script", "style", "noscript", "nav", "footer", "aside", "form", "figcaption",
            "button", "select", "iframe", "header", "template"}
    BLOCK = {"div", "section", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "table", "blockquote", "article"}
    VOID = {"br", "img", "input", "meta", "hr", "link", "source", "area", "col", "embed", "wbr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta: dict[str, str] = {}
        self.ps: list[tuple[str, str]] = []  # (zona body|other, teks)
        self.ld: list[str] = []
        self.paywall = False
        self.skip = 0
        self.buf: list[str] | None = None
        self._ld = False
        self._ldbuf: list[str] = []
        self.zone: list[str] = ["other"]  # inherit: inner div di dalam artikel tetap "body"
        self.tags: list[str] = ["#doc"]

    def _z(self) -> str:
        return self.zone[-1] if self.zone else "other"

    def flush(self):
        if self.buf is None:
            return
        t = re.sub(r"\s+", " ", "".join(self.buf)).strip()
        z = self._z()
        if t and not self.skip and z != "skip":
            self.ps.append(("body" if z == "body" else "other", t))
        self.buf = None

    def _close_p(self):
        """HTML: <p> baru atau elemen blok menutup <p> sebelumnya (portal sering tanpa </p>)."""
        self.flush()
        if self.tags and self.tags[-1] == "p":
            self.tags.pop()
            if self.zone:
                self.zone.pop()

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        blob = f"{a.get('class', '')} {a.get('id', '')} {a.get('itemprop', '')}"
        if tag == "meta":
            k = (a.get("property") or a.get("name") or "").lower()
            if k in ("og:title", "og:image", "og:description", "og:site_name", "article:published_time", "description") \
                    and a.get("content") and k not in self.meta:
                self.meta[k] = a["content"].strip()
            return
        if tag == "script" and "ld+json" in (a.get("type") or "").lower():
            self._ld, self._ldbuf = True, []
            return
        if tag == "p" or tag in self.BLOCK:
            self._close_p()
        if tag in self.SKIP:
            self.skip += 1
            if tag not in self.VOID:
                self.zone.append("skip")
                self.tags.append(tag)
            return
        if tag in self.VOID:
            if tag == "br" and self.buf is not None:
                self.buf.append(" ")
            return
        parent = self._z()
        if parent == "skip" or SKIP_CLS.search(blob):
            z = "skip"
        elif tag == "article" or BODY_CLS.search(blob) or (a.get("itemprop") or "").lower() == "articlebody":
            z = "body"
        else:
            z = parent
        self.zone.append(z)
        self.tags.append(tag)
        if z != "skip" and PAYWALL_CLS.search(blob):
            self.paywall = True
        if tag == "p" and z != "skip":
            self.buf = []

    def handle_endtag(self, tag):
        if tag == "script" and self._ld:
            self.ld.append("".join(self._ldbuf))
            self._ld = False
            return
        if tag in self.VOID:
            return
        if tag == "p":
            self._close_p()
            return
        if tag in self.BLOCK:
            self._close_p()
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        if tag not in self.tags:
            return
        while self.tags and self.tags[-1] != tag:
            self.tags.pop()
            if self.zone:
                self.zone.pop()
        if self.tags:
            self.tags.pop()
            if self.zone:
                self.zone.pop()

    def handle_data(self, data):
        if self._ld:
            self._ldbuf.append(data)
        elif self.buf is not None and not self.skip and self._z() != "skip":
            self.buf.append(data)


def _ld_parse(chunks: list[str]) -> tuple[str, bool | None]:
    """articleBody terpanjang + isAccessibleForFree (None bila tidak disebut)."""
    bodies, flags = [], []

    def walk(obj):
        if isinstance(obj, list):
            for x in obj:
                walk(x)
            return
        if not isinstance(obj, dict):
            return
        if obj.get("articleBody"):
            bodies.append(str(obj["articleBody"]))
        if "isAccessibleForFree" in obj:
            v = obj["isAccessibleForFree"]
            if v is False or (isinstance(v, str) and v.lower() == "false"):
                flags.append(False)
            elif v is True or (isinstance(v, str) and v.lower() == "true"):
                flags.append(True)
        for k in ("@graph", "hasPart", "mainEntity"):
            if k in obj:
                walk(obj[k])

    for raw in chunks:
        try:
            walk(json.loads(raw))
        except ValueError:
            continue
    body = max(bodies, key=len) if bodies else ""
    free = False if False in flags else (True if True in flags else None)
    return body, free


def _headline(t: str) -> bool:
    """Paragraf mirip judul berita (pendek, tanpa titik akhir) — bukan isi artikel."""
    if t.endswith((".", "?", "!", "…", '"', "”")):
        return False
    if re.search(r":\s*Rp?\s*\d", t):  # baris daftar "BBCA: Rp491 miliar"
        return False
    return len(t) <= TH.ART_HEADLINE_MAX


def _clean_paras(src: list[str], title: str) -> list[str]:
    seen, body = {title.strip()}, []
    for t in src:
        if (len(t) < 40 and not t.endswith((".", "?", "!", '"', "”"))) or BOILER.search(t) or t in seen:
            continue
        seen.add(t)
        body.append(t)
    return body


def _extract(html: str, title: str = "") -> dict:
    p = _Reader()
    p.feed(html)
    p.flush()
    ld_body, ld_free = _ld_parse(p.ld)
    locked = p.paywall or (ld_free is False)
    body_ps = [t for z, t in p.ps if z == "body"]
    other_ps = [t for z, t in p.ps if z == "other"]
    src = body_ps or other_ps  # jangan campur judul terkait di luar zona isi
    if title:
        seen_title = {(p.meta.get("og:title") or "").strip(), title.strip()}
        src = [t for t in src if t not in seen_title]
    body = _clean_paras(src, title)
    real_n = sum(len(t) for t in body if not _headline(t))
    if real_n < TH.ART_MIN_CHARS and ld_body:
        text = re.sub(r"<[^>]+>", "\n", ld_body)
        extra = _clean_paras([re.sub(r"\s+", " ", x).strip() for x in re.split(r"\n+", text) if x.strip()], title)
        if sum(len(t) for t in extra) > real_n:
            body, real_n = extra, sum(len(t) for t in extra if not _headline(t))
    img = p.meta.get("og:image", "")
    return {"title": p.meta.get("og:title"), "desc": p.meta.get("og:description") or p.meta.get("description"),
            "img": img if img.startswith("https://") else None, "site": p.meta.get("og:site_name"),
            "pub": p.meta.get("article:published_time"), "body": body[: TH.ART_MAX_PARAS], "locked": locked}


def _ok_body(ex: dict) -> tuple[bool, str | None]:
    if ex.get("locked"):
        return False, "Isi artikel berbayar (paywall)."
    body = ex.get("body") or []
    real = [t for t in body if not _headline(t)]
    if len(real) < TH.ART_MIN_PARAS or sum(len(t) for t in real) < TH.ART_MIN_CHARS:
        if body and sum(1 for t in body if _headline(t)) >= max(2, len(body) * 0.5):
            return False, "Isi yang terbaca adalah judul berita terkait, bukan artikel."
        return False, "Isi artikel tidak terbaca (konten berbayar / dimuat JavaScript)."
    return True, None


def article(nid: str) -> dict | None:
    """Isi artikel untuk dibaca di dalam aplikasi. None = id tidak ada di daftar berita terkurasi."""
    it = next((x for x in _ctx["news"] if x.get("id") == nid), None)
    if it is None:
        return None
    hit = _art.get(nid)
    if hit and time.time() - hit[0] < TH.ART_TTL:
        return hit[1]
    base = {k: it[k] for k in ("id", "t", "src", "ts", "s", "cat", "hi")}
    try:
        url = _full_page(_gn_resolve(it["link"]))
        host = urllib.parse.urlsplit(url).hostname or ""
        if not url.startswith("https://") or not _whitelist(host):
            raise RuntimeError(f"sumber {host or '?'} di luar daftar portal")
        final, html = _get(url)
        fh = urllib.parse.urlsplit(final).hostname or ""
        if not _whitelist(fh):
            raise RuntimeError(f"dialihkan ke {fh} di luar daftar portal")
        ex = _extract(html, it["t"])
        if not ex.get("locked"):
            seen = set(ex["body"])
            for u2 in _page_urls(final, html):
                try:
                    _, h2 = _get(u2)
                except Exception:  # noqa: BLE001
                    break
                e2 = _extract(h2, it["t"])
                if e2.get("locked"):
                    break
                for para in e2["body"]:
                    if para not in seen:
                        seen.add(para)
                        ex["body"].append(para)
                if len(ex["body"]) >= TH.ART_MAX_PARAS:
                    break
            ex["body"] = ex["body"][: TH.ART_MAX_PARAS]
        ok, err = _ok_body(ex)
        if not ok:
            ex["body"] = []  # jangan tampilkan teaser paywall / judul terkait sebagai isi
        res = {**base, **ex, "ok": ok, "url": final, "host": fh, "err": err}
    except Exception as e:  # noqa: BLE001
        res = {**base, "ok": False, "locked": False, "url": None, "host": it.get("host"), "body": [], "err": str(e)[:200]}
    if len(_art) >= TH.ART_CACHE:
        _art.pop(min(_art, key=lambda k: _art[k][0]))
    _art[nid] = (time.time(), res)
    return res


def _refresh() -> None:
    try:
        for k, fn in (("macro", _macro), ("news", _news)):
            try:
                _ctx[k] = fn() or _ctx[k]
                _ctx["err"].pop(k, None)
            except Exception as e:  # noqa: BLE001
                _ctx["err"][k] = str(e)[:160]
                print(f"[ihsg] {k} gagal: {e}", flush=True)
        _ctx["ts"] = time.time()
    finally:
        _ctx["busy"] = False


def context() -> dict:
    """Makro + berita dari cache; refresh di latar bila > 30 menit (request tidak menunggu)."""
    import threading
    n = dt.datetime.now()
    ttl = CTX_TTL_MKT if n.weekday() < 5 and 8 <= n.hour < 17 else CTX_TTL
    if not _ctx["busy"] and time.time() - _ctx["ts"] > ttl:
        _ctx["busy"] = True
        threading.Thread(target=_refresh, daemon=True).start()
    now = time.time()
    recent = [x for x in _ctx["news"] if now - x["ts"] <= 48 * 3600] or _ctx["news"][:10]
    wt = sum(2 if x["hi"] else 1 for x in recent)
    avg = sum(x["s"] * (2 if x["hi"] else 1) for x in recent) / wt if wt else None
    lab = None if avg is None else "POSITIF" if avg >= 0.15 else "NEGATIF" if avg <= -0.15 else "NETRAL"
    cats: dict[str, int] = {}
    for x in _ctx["news"]:
        cats[x["cat"]] = cats.get(x["cat"], 0) + 1
    return {"loading": _ctx["busy"] and not _ctx["ts"], "ts": _ctx["ts"], "ttl": ttl, "err": _ctx["err"],
            "macro": _ctx["macro"], "news": _ctx["news"], "cats": cats, "imp": impact_sum(_ctx["news"], now),
            "sent": {"avg": _r(avg), "label": lab, "n": len(recent), "hi": sum(x["hi"] for x in recent),
                     "pos": sum(x["s"] > 0 for x in recent), "neg": sum(x["s"] < 0 for x in recent)}}
