"""Daftar saham syariah (DES OJK / DSN-MUI) = konstituen ISSI, diambil dari IDX Stock Screener; cache data/syariah.json."""
from __future__ import annotations

import datetime as dt
import json
import threading

import ff_charts as fc
import thresholds as TH

CACHE = fc.CACHE / "syariah.json"
SCREENER_PAGE = "https://www.idx.co.id/id/data-pasar/data-saham/stock-screener/"
SCREENER_API = "https://www.idx.co.id/support/stock-screener/api/v1/stock-screener/get"
_lock = threading.Lock()


def _load() -> dict:
    try:
        return json.loads(CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def parse(rows: list[dict]) -> list[str]:
    """Kode saham yang indexCode-nya memuat ISSI."""
    return sorted({r["stockCode"] for r in rows if r.get("stockCode")
                   and TH.SYARIAH_INDEX in (r.get("indexCode") or "").replace(" ", "").split(",")})


def fetch() -> list[str]:
    from curl_cffi import requests as cr
    s = cr.Session(impersonate="chrome")
    s.get(SCREENER_PAGE, timeout=30)
    return parse(s.get(SCREENER_API, timeout=30).json().get("results", []))


def codes(refresh: bool = False) -> list[str]:
    """Kode saham syariah dari cache; refresh=True mengambil ulang dari IDX bila cache lebih tua dari
    TH.SYARIAH_TTL_D hari (gagal → tetap pakai cache)."""
    c = _load()
    if refresh:
        age = (dt.date.today() - dt.date.fromisoformat(c["_date"])).days if c.get("_date") else None
        if age is None or age > TH.SYARIAH_TTL_D:
            with _lock:
                try:
                    m = fetch()
                    if len(m) >= TH.SYARIAH_MIN_N:
                        c = {"_date": dt.date.today().isoformat(), "codes": m}
                        fc.CACHE.mkdir(parents=True, exist_ok=True)
                        CACHE.write_text(json.dumps(c), encoding="utf-8")
                except Exception as e:  # noqa: BLE001
                    print(f"[syariah] daftar ISSI IDX gagal: {e}", flush=True)
    return c.get("codes", [])
