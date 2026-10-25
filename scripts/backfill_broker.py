"""Backfill broker summary Stockbit (net per broker) untuk BROKER_BF_TOP saham paling likuid sampai HIST_YEARS ke belakang.

Disimpan sebagai arsip tahunan data/broker/<KODE>/<YYYY>.json; hari yang sudah ada (file harian/arsip) dilewati,
jadi bisa dihentikan & dilanjutkan. Urutan per tanggal (terbaru dulu, semua saham per tanggal) agar cakupan
IHSG Flow terisi mundur dari hari terakhir, bukan menunggu satu saham penuh 5 tahun. Hanya hari saat saham bertransaksi (Volume > 0 di arsip IDX idx_YYYYMMDD.json).
Berhenti selama jam Live (kuota Stockbit per menit dipakai server).
Jalankan di prod: fly ssh console -C "python scripts/backfill_broker.py"
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import time
from collections import defaultdict

import ff_charts as fc
import live
import thresholds as TH


def trading_map(years: int, today: dt.date | None = None) -> tuple[dict[str, list[str]], dict[str, float]]:
    """Dari arsip IDX: {kode: tanggal bertransaksi, terbaru dulu} dan rata-rata Value harian BROKER_BF_LIQ_DAYS hari terakhir."""
    today = today or dt.date.today()
    start = f"{today - dt.timedelta(days=round(365.25 * years)):%Y%m%d}"
    files = sorted((f for f in fc.CACHE.glob("idx_*.json") if start <= f.stem[4:] < f"{today:%Y%m%d}"), reverse=True)
    days: dict[str, list[str]] = defaultdict(list)
    val: dict[str, float] = defaultdict(float)
    n = 0
    for f in files:
        try:
            rows = json.loads(f.read_text())
        except ValueError:
            continue
        if not rows:
            continue
        d, n = f"{f.stem[4:8]}-{f.stem[8:10]}-{f.stem[10:12]}", n + 1
        for r in rows:
            if (r.get("Volume") or 0) > 0:
                days[r["StockCode"]].append(d)
                if n <= TH.BROKER_BF_LIQ_DAYS:
                    val[r["StockCode"]] += r.get("Value") or 0
    k = min(n, TH.BROKER_BF_LIQ_DAYS) or 1
    return dict(days), {s: v / k for s, v in val.items()}


def top_liquid(val: dict[str, float], n: int) -> list[str]:
    return sorted(val, key=lambda s: (-val[s], s))[:n]


def run(top: int, years: int, pause: float, limit: int | None = None, fetch=None,
        sleep=time.sleep, now=dt.datetime.now) -> dict:
    """fetch(kode, tanggal) → net | {} | None; default Stockbit via fc.sb_net. limit = maks request per jalan."""
    days, val = trading_map(years, now().date())
    syms = top_liquid(val, top)
    by_date: dict[str, list[str]] = defaultdict(list)
    for s in syms:
        for d in days.get(s, []):
            if fc._load(s, d) is None:
                by_date[d].append(s)
    total = sum(map(len, by_date.values()))
    print(f"[broker-bf] {len(syms)} saham, {total} hari belum ada", flush=True)
    req = got = fail = 0
    buf: dict[str, dict[str, dict]] = defaultdict(dict)

    def flush():
        for s, nets in buf.items():
            fc.archive_put(s, nets)
        buf.clear()

    for d in sorted(by_date, reverse=True):
        for s in by_date[d]:
            if limit is not None and req >= limit:
                break
            while live.active(now()):
                flush()
                sleep(TH.BROKER_BF_WAIT_S)
            if fetch:
                net = fetch(s, d)
            else:
                while not (token := fc.sb_token()):
                    sleep(TH.BROKER_BF_WAIT_S)
                net = fc.sb_net(token, s, d, d)
            req += 1
            if net:
                buf[s][d], got = net, got + 1
            else:
                fail += 1
            if req % 100 == 0:
                print(f"[broker-bf] {req}/{total} {d} {s} data={got} gagal={fail}", flush=True)
            sleep(pause)
        if sum(map(len, buf.values())) >= TH.BROKER_BF_FLUSH:
            flush()
        if limit is not None and req >= limit:
            break
    flush()
    return {"saham": len(syms), "todo": total, "request": req, "data": got, "gagal": fail}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--top", type=int, default=TH.BROKER_BF_TOP)
    ap.add_argument("--years", type=int, default=TH.HIST_YEARS)
    ap.add_argument("--pause", type=float, default=TH.BROKER_BF_PAUSE_S)
    ap.add_argument("--limit", type=int, default=None, help="maks request Stockbit per jalan")
    a = ap.parse_args()
    print(f"[broker-bf] selesai: {run(a.top, a.years, a.pause, a.limit)}", flush=True)


if __name__ == "__main__":
    main()
