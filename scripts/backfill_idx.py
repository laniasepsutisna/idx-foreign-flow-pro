"""Backfill ringkasan saham harian IDX (data/idx_YYYYMMDD.json) sampai HIST_YEARS ke belakang.

Bisa dihentikan & dilanjutkan: hari yang sudah ada di cache dilewati, hari libur tersimpan sebagai [].
Jalankan di prod (volume /data): fly ssh console -C "python scripts/backfill_idx.py"
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import time
from pathlib import Path

import thresholds as TH
from ff_pro import CACHE, Idx


def weekdays(end: dt.date, years: int) -> list[dt.date]:
    """Hari kerja (Sen–Jum) dari end mundur sampai end − years, terbaru dulu."""
    start, out, d = end - dt.timedelta(days=round(365.25 * years)), [], end
    while d >= start:
        if d.weekday() < 5:
            out.append(d)
        d -= dt.timedelta(days=1)
    return out


def missing(days: list[dt.date], cache: Path | None = None) -> list[dt.date]:
    cache = cache or CACHE
    return [d for d in days if not (cache / f"idx_{d:%Y%m%d}.json").exists()]


def day_ready(d: dt.date, cache: Path | None = None) -> bool:
    """True bila arsip hari itu ada dan berisi baris (bukan libur kosong / rusak)."""
    f = (cache or CACHE) / f"idx_{d:%Y%m%d}.json"
    if not f.exists():
        return False
    try:
        return bool(json.loads(f.read_text()))
    except ValueError:
        return False


def run(years: int, pause: float, limit: int | None, idx=None, sleep=time.sleep,
        cache: Path | None = None, today: dt.date | None = None) -> dict:
    idx = idx or Idx()
    cache = cache or CACHE
    today = today or dt.date.today()
    todo = missing(weekdays(today - dt.timedelta(days=1), years), cache)
    if limit is not None:
        todo = todo[:limit]
    got = empty = fail = 0
    for i, d in enumerate(todo, 1):
        rows = idx.day(d)
        if rows:
            got += 1
        elif (cache / f"idx_{d:%Y%m%d}.json").exists():
            empty += 1
        else:
            fail += 1
        if i % 20 == 0 or i == len(todo):
            print(f"[backfill] {i}/{len(todo)} {d} data={got} libur={empty} gagal={fail}", flush=True)
        sleep(pause)
    return {"todo": len(todo), "data": got, "libur": empty, "gagal": fail}


def eod_once(now: dt.datetime | None = None, idx=None, cache: Path | None = None,
             fail_streak: int = 0, sleep=time.sleep) -> dict:
    """Satu putaran worker EOD: ambil hari ini (setelah jam start) + backfill hari hilang terbaru.

    status: wait (belum jamnya / weekend) | ok (hari ini siap) | retry | give_up (gagal beruntun).
    """
    now = now or dt.datetime.now()
    cache = cache or CACHE
    today = now.date()
    if today.weekday() >= 5 or (now.hour, now.minute) < (TH.IDX_EOD_START_H, TH.IDX_EOD_START_M):
        return {"status": "wait", "fail_streak": fail_streak, "today_ok": False}
    if day_ready(today, cache):
        return {"status": "ok", "fail_streak": 0, "today_ok": True, "bf": None}
    idx = idx or Idx()
    rows = idx.day(today)
    bf = run(1, TH.HIST_PAUSE_S, TH.IDX_EOD_LIMIT, idx=idx, sleep=sleep, cache=cache, today=today)
    if day_ready(today, cache) or rows:
        print(f"[idx-eod] hari ini siap ({today})", flush=True)
        return {"status": "ok", "fail_streak": 0, "today_ok": True, "bf": bf}
    streak = fail_streak + 1
    if streak >= TH.IDX_EOD_FAIL_MAX:
        print(f"[idx-eod] berhenti hari ini setelah {streak} gagal beruntun", flush=True)
        return {"status": "give_up", "fail_streak": streak, "today_ok": False, "bf": bf}
    print(f"[idx-eod] belum siap ({today}) gagal={streak}/{TH.IDX_EOD_FAIL_MAX} bf={bf}", flush=True)
    return {"status": "retry", "fail_streak": streak, "today_ok": False, "bf": bf}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--years", type=int, default=TH.HIST_YEARS)
    ap.add_argument("--pause", type=float, default=TH.HIST_PAUSE_S)
    ap.add_argument("--limit", type=int, default=None, help="maks hari diambil per jalan")
    a = ap.parse_args()
    print(f"[backfill] selesai: {run(a.years, a.pause, a.limit)}", flush=True)


if __name__ == "__main__":
    main()
