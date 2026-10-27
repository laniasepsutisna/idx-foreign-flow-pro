"""Kirim arsip EOD Ringkasan Saham IDX ke server lain (prod) dari mesin yang masih bisa mengakses idx.co.id.

IP pusat data (Fly/Railway) sering kena tantangan Cloudflare idx.co.id sehingga server tidak pernah
mendapat data hari ini, sedangkan laptop dengan IP rumah/ISP Indonesia masih dilayani. Skrip ini
memakai arsip lokal (mengunduhnya dulu bila belum ada) lalu mengirimnya ke endpoint POST /idxpush.

  python scripts/push_idx.py --url https://app.contoh.com --token RAHASIA [--days 5]

Server tujuan harus menjalankan versi ini dengan env FF_PRO_PUSH_TOKEN yang sama. Bila env
FF_PRO_PUSH_URL + FF_PRO_PUSH_TOKEN diisi di mesin pengirim, server lokal menjalankan auto() sendiri.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import time
import urllib.request

from ff_pro import CACHE, Idx

AUTO_DAYS, AUTO_EVERY = 5, 900


def server_date(url: str) -> str | None:
    """Tanggal data IDX terakhir yang dipakai server tujuan; None bila /healthz tidak terbaca."""
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/healthz", timeout=15) as r:
            return json.load(r)["idx"]["to"]
    except Exception:  # noqa: BLE001
        return None


def pending(last: str | None, days: int) -> list[dt.date]:
    """Hari bursa (Sen–Jum) yang perlu dikirim: maks `days` hari terakhir yang lebih baru dari data server."""
    out, d = [], dt.date.today()
    while len(out) < days:
        if d.weekday() < 5:
            if last and d.isoformat() <= last:
                break
            out.append(d)
        d -= dt.timedelta(days=1)
    return sorted(out)


def rows_of(d: dt.date, idx: Idx) -> list[dict] | None:
    """Arsip lokal hari itu; bila belum ada diambil dari IDX seperti pemuatan data biasa."""
    f = CACHE / f"idx_{d:%Y%m%d}.json"
    if f.exists():
        try:
            return json.loads(f.read_text()) or None
        except ValueError:
            pass
    return idx.day(d)


def send(url: str, token: str, d: dt.date, rows: list[dict]) -> dict:
    req = urllib.request.Request(f"{url.rstrip('/')}/idxpush?date={d:%Y%m%d}", data=json.dumps(rows).encode(),
                                 headers={"Content-Type": "application/json", "X-FF-Push-Token": token})
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.load(r)


def run(url: str, token: str, days: int = AUTO_DAYS) -> dict:
    """Kirim hari bursa yang belum ada di server, urut dari yang terlama."""
    idx, sent, kosong, gagal = Idx(), [], 0, 0
    for d in pending(server_date(url), days):
        rows = rows_of(d, idx)
        if not rows:
            kosong += 1
            continue
        try:
            send(url, token, d, rows)
            sent.append(d.isoformat())
        except Exception as e:  # noqa: BLE001
            gagal += 1
            print(f"[push] {d} gagal: {e}", flush=True)
    return {"sent": sent, "kosong": kosong, "gagal": gagal}


def auto(days: int = AUTO_DAYS, every: int = AUTO_EVERY) -> None:
    """Dijalankan server lokal di latar bila FF_PRO_PUSH_URL + FF_PRO_PUSH_TOKEN diisi."""
    url, token = os.environ.get("FF_PRO_PUSH_URL", ""), os.environ.get("FF_PRO_PUSH_TOKEN", "")
    if not url or not token:
        return
    while True:
        try:
            r = run(url, token, days)
            if r["sent"]:
                print(f"[push] {', '.join(r['sent'])} dikirim ke {url}", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"[push] gagal: {e}", flush=True)
        time.sleep(every)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--url", default=os.environ.get("FF_PRO_PUSH_URL", ""), help="URL server tujuan")
    ap.add_argument("--token", default=os.environ.get("FF_PRO_PUSH_TOKEN", ""), help="nilai FF_PRO_PUSH_TOKEN server")
    ap.add_argument("--days", type=int, default=AUTO_DAYS, help="maks hari bursa terakhir yang dicek")
    a = ap.parse_args()
    if not a.url or not a.token:
        ap.error("--url dan --token wajib (atau isi FF_PRO_PUSH_URL / FF_PRO_PUSH_TOKEN)")
    print(f"[push] selesai: {run(a.url, a.token, a.days)}", flush=True)


if __name__ == "__main__":
    main()
