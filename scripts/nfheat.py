"""Heatmap Net Foreign per sektor IDX-IC & grup konglo (EOD IDX): Σ Net Foreign 1H/5H/20H, intensitas = Σ NF ÷ Σ value."""
from __future__ import annotations

import datetime as dt
import json
import threading

import numpy as np

import ff_charts as fc
import thresholds as TH

SECTORS = fc.CACHE / "sectors.json"
PROFILE_PAGE = "https://www.idx.co.id/id/perusahaan-tercatat/profil-perusahaan-tercatat/"
PROFILE_API = "https://www.idx.co.id/primary/ListedCompany/GetCompanyProfiles"
KS = (1, 5, 20)
_lock = threading.Lock()


def _r(v, d=2):
    return None if v is None or (isinstance(v, float) and (np.isnan(v) or np.isinf(v))) else round(float(v), d)


def _load() -> dict:
    try:
        return json.loads(SECTORS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def fetch_sectors() -> dict[str, dict]:
    from curl_cffi import requests as cr
    s = cr.Session(impersonate="chrome")
    s.get(PROFILE_PAGE, timeout=30)
    rows = s.get(PROFILE_API, params={"emitenType": "s", "start": 0, "length": 9999}, timeout=30).json().get("data", [])
    return {r["KodeEmiten"]: {"s": r["Sektor"], "ss": r.get("SubSektor") or ""}
            for r in rows if r.get("KodeEmiten") and r.get("Sektor")}


def sectors(fetch: bool = False) -> dict:
    """Peta kode → sektor/subsektor IDX-IC dari cache data/sectors.json; fetch=True mengambil ulang dari IDX bila cache
    lebih tua dari TH.NFH_SECTOR_TTL_D hari (gagal → tetap pakai cache)."""
    c = _load()
    if fetch:
        age = (dt.date.today() - dt.date.fromisoformat(c["_date"])).days if c.get("_date") else None
        if age is None or age > TH.NFH_SECTOR_TTL_D:
            with _lock:
                try:
                    m = fetch_sectors()
                    if m:
                        c = {"_date": dt.date.today().isoformat(), "map": m}
                        fc.CACHE.mkdir(parents=True, exist_ok=True)
                        SECTORS.write_text(json.dumps(c, ensure_ascii=False, sort_keys=True), encoding="utf-8")
                except Exception as e:  # noqa: BLE001
                    print(f"[nfheat] peta sektor IDX gagal: {e}", flush=True)
    return c


def bucket(pv: dict, cs: list[str], i: int, k: int, top: int | None = None) -> dict:
    """Agregat Net Foreign kelompok saham cs untuk k hari bursa berakhir di indeks i (Rp miliar)."""
    top = TH.NFH_TOP if top is None else top
    i0 = max(0, i - k + 1)
    nf = pv["nf"][cs].iloc[i0:i + 1].sum()
    val = pv["val"][cs].iloc[i0:i + 1].sum()
    tn, tv, days = float(nf.sum()), float(val.sum()), i + 1 - i0
    inten = tn / tv * 100 if tv and tv / days >= TH.NFH_MIN_VAL else None
    chg = None
    if i - k >= 0:
        now, base, li = pv["close"][cs].iloc[i], pv["close"][cs].iloc[i - k], pv["listed"][cs].iloc[i]
        ok = now.notna() & base.notna() & li.notna()
        m0 = float((base * li)[ok].sum())
        chg = (float((now * li)[ok].sum()) / m0 - 1) * 100 if m0 else None
    traded = val > 0
    pos, neg = nf[(nf > 0) & traded], nf[(nf < 0) & traded]
    # divergensi: asing menampung saat harga turun (acc) / melepas saat harga naik (dist); value tipis tidak dinilai
    div = None if inten is None or chg is None else "acc" if tn > 0 > chg else "dist" if tn < 0 < chg else None

    def item(c, v):
        p0, p1 = (float(pv["close"][c].iloc[i - k]), float(pv["close"][c].iloc[i])) if i - k >= 0 else (0.0, 0.0)
        return {"code": c, "nf": _r(v), "chg": _r((p1 / p0 - 1) * 100) if p0 > 0 and p1 > 0 else None}
    return {"nf": _r(tn), "val": _r(tv, 1), "int": _r(inten), "chg": _r(chg), "div": div,
            "buy": int(len(pos)), "sell": int(len(neg)),
            "top_b": [item(c, v) for c, v in pos.nlargest(top).items()],
            "top_s": [item(c, v) for c, v in neg.nsmallest(top).items()]}


def nf_heat(pv: dict, smap: dict, grp: dict[str, list[str]], date: str | None = None) -> dict:
    """smap = isi sectors() ({"_date", "map": {kode: {"s", "ss"}}}); grp = konglo.groups()."""
    ds = [d.strftime("%Y-%m-%d") for d in pv["close"].index]
    i = ds.index(date) if date in ds else len(ds) - 1
    cols = list(pv["close"].columns)
    have = set(cols)
    m = smap.get("map", {})
    sec: dict[str, list[str]] = {}
    for c in cols:
        if c in m:
            sec.setdefault(m[c]["s"], []).append(c)
    active = pv["val"].iloc[max(0, i - max(KS) + 1):i + 1].sum() > 0
    unmapped = sorted(c for c in cols if c not in m and active.get(c, False))

    def rows(b: dict[str, list[str]]) -> list[dict]:
        return [{"name": g, "n": len(cs), **{f"k{k}": bucket(pv, cs, i, k) for k in KS}} for g, cs in b.items() if cs]

    kgb = {g: [c for c in dict.fromkeys(tks) if c in have] for g, tks in grp.items()}
    return {"date": ds[i], "ks": list(KS), "sector": rows(sec), "konglo": rows(kgb),
            "mkt": {f"k{k}": bucket(pv, cols, i, k, TH.NFH_MKT_TOP) for k in KS},
            "sec_date": smap.get("_date"), "unmapped": unmapped,
            "th": {"full": TH.NFH_INT_FULL, "min_val": TH.NFH_MIN_VAL}}
