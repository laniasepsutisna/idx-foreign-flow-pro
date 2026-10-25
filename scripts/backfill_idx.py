"""Backfill ringkasan saham harian IDX (data/idx_YYYYMMDD.json) sampai HIST_YEARS ke belakang.

Bisa dihentikan & dilanjutkan: hari yang sudah ada di cache dilewati, hari libur tersimpan sebagai [].
Jalankan di prod (volume /data): fly ssh console -C "python scripts/backfill_idx.py"
"""
from __future__ import annotations

import argparse
import datetime as dt
import time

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


def missing(days: list[dt.date]) -> list[dt.date]:
    return [d for d in days if not (CACHE / f"idx_{d:%Y%m%d}.json").exists()]


def run(years: int, pause: float, limit: int | None, idx=None, sleep=time.sleep) -> dict:
    idx = idx or Idx()
    todo = missing(weekdays(dt.date.today() - dt.timedelta(days=1), years))
    if limit is not None:
        todo = todo[:limit]
    got = empty = fail = 0
    for i, d in enumerate(todo, 1):
        rows = idx.day(d)
        if rows:
            got += 1
        elif (CACHE / f"idx_{d:%Y%m%d}.json").exists():
            empty += 1
        else:
            fail += 1
        if i % 20 == 0 or i == len(todo):
            print(f"[backfill] {i}/{len(todo)} {d} data={got} libur={empty} gagal={fail}", flush=True)
        sleep(pause)
    return {"todo": len(todo), "data": got, "libur": empty, "gagal": fail}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--years", type=int, default=TH.HIST_YEARS)
    ap.add_argument("--pause", type=float, default=TH.HIST_PAUSE_S)
    ap.add_argument("--limit", type=int, default=None, help="maks hari diambil per jalan")
    a = ap.parse_args()
    print(f"[backfill] selesai: {run(a.years, a.pause, a.limit)}", flush=True)


if __name__ == "__main__":
    main()
