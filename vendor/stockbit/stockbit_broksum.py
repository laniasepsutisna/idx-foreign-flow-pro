"""Broker summary harian Stockbit (pasar reguler) + metrik Modul 1 bandarmologi.

  python stockbit_broksum.py --symbols BMRI BBRI --days 5
  python stockbit_broksum.py --symbols BMRI --from 2026-10-09 --to 2026-10-15 --json out.json

Token diambil otomatis via stockbit_auth.get_token() (login browser bila perlu).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import urllib.error
import urllib.request
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from stockbit_auth import get_token, refresh, load_token  # noqa: E402

API = ("https://exodus.stockbit.com/marketdetectors/{sym}?from={d}&to={d}"
       "&transaction_type=TRANSACTION_TYPE_NET&market_board=MARKET_BOARD_REGULER"
       "&investor_type=INVESTOR_TYPE_ALL&limit=25")

GROUPS = {
    "ASING": {"AK", "BK", "ZP", "KZ", "RX", "YU", "DP", "GW", "CS", "ML", "CG", "MS", "DB", "BQ", "AG", "TP"},
    "BUMN": {"CC", "NI", "OD", "DX"},
    "LOKAL_INST": {"LG", "SQ", "KI", "AZ", "DH", "HP", "IF"},
    "RITEL": {"YP", "XL", "PD", "XC", "KK", "CP", "EP", "NF", "SS", "GR", "XA"},
}


def group_of(code: str) -> str:
    return next((g for g, s in GROUPS.items() if code in s), "LAIN")


class Client:
    def __init__(self, interactive: bool):
        self.token = get_token(interactive=interactive)

    def fetch(self, sym: str, day: str) -> dict:
        for attempt in range(2):
            req = urllib.request.Request(API.format(sym=sym, d=day), headers={
                "Authorization": f"Bearer {self.token}", "User-Agent": "Mozilla/5.0",
                "Origin": "https://stockbit.com", "Referer": "https://stockbit.com/"})
            try:
                return json.load(urllib.request.urlopen(req, timeout=30))["data"]
            except urllib.error.HTTPError as e:
                if e.code == 401 and attempt == 0 and refresh():
                    self.token = load_token()
                    continue
                raise


def trading_days(start: dt.date, end: dt.date) -> list[str]:
    out, d = [], start
    while d <= end:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += dt.timedelta(days=1)
    return out


def last_n_days(n: int) -> list[str]:
    now = dt.datetime.now()
    end = now.date() if now.hour * 60 + now.minute >= 16 * 60 + 15 else now.date() - dt.timedelta(days=1)
    days, d = [], end
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d.isoformat())
        d -= dt.timedelta(days=1)
    return days[::-1]


def parse(data: dict):
    bs, bd = data["broker_summary"], data["bandar_detector"]
    buy = [(r["netbs_broker_code"], float(r["bval"]), float(r["netbs_buy_avg_price"]), float(r["blot"]))
           for r in bs.get("brokers_buy") or []]
    sell = [(r["netbs_broker_code"], float(r["sval"]), float(r["netbs_sell_avg_price"]), float(r["slot"]))
            for r in bs.get("brokers_sell") or []]
    buy.sort(key=lambda z: -z[1])
    sell.sort(key=lambda z: z[1])
    return buy, sell, bd


def analyze(cli: Client, sym: str, days: list[str]) -> dict:
    agg = defaultdict(lambda: {"net": 0.0, "pl": 0.0, "lot": 0.0})
    daily, top5_hits = [], defaultdict(int)
    for d in days:
        buy, sell, bd = parse(cli.fetch(sym, d))
        if not buy and not sell:
            continue
        tv = bd.get("value") or 0
        for c, v, p, l in buy:
            agg[c]["net"] += v; agg[c]["pl"] += p * l; agg[c]["lot"] += l
        for c, v, _, _ in sell:
            agg[c]["net"] += v
        for c, *_ in buy[:5]:
            top5_hits[c] += 1
        t5 = sum(z[1] for z in buy[:5]) + sum(z[1] for z in sell[:5])
        ts = bd.get("total_seller") or 0
        daily.append({
            "date": d, "value_b": tv / 1e9, "avg": bd.get("average"),
            "t5nc": t5 / tv * 100 if tv else None,
            "bscr": (bd.get("total_buyer") or 0) / ts if ts else None,
            "accdist": bd.get("broker_accdist"),
            "top_buy": [(c, v / 1e9, p) for c, v, p, _ in buy[:3]],
            "top_sell": [(c, v / 1e9, p) for c, v, p, _ in sell[:3]],
        })
    rank = sorted(agg.items(), key=lambda z: -z[1]["net"])
    tot = sum(x["value_b"] for x in daily) * 1e9
    groups = defaultdict(float)
    for c, a in agg.items():
        groups[group_of(c)] += a["net"] / 1e9
    bavg = lambda a: a["pl"] / a["lot"] if a["lot"] else None
    n = len(daily)
    t5nc_cum = (sum(a["net"] for _, a in rank[:5]) + sum(a["net"] for _, a in rank[-5:])) / tot * 100 if tot else None
    checks = {
        "t5nc_cum_positif": bool(t5nc_cum and t5nc_cum > 0),
        "bscr_lt_0.7_3hari": sum(1 for x in daily[-5:] if x["bscr"] is not None and x["bscr"] < 0.7) >= 3,
        "ritel_jual_institusi_beli": groups["RITEL"] < 0 < groups["ASING"] + groups["BUMN"] + groups["LOKAL_INST"],
        "top_buyer_konsisten": any(v >= max(3, round(0.6 * n)) for v in top5_hits.values()),
    }
    return {
        "symbol": sym, "days": [x["date"] for x in daily], "daily": daily,
        "t5nc_cum": t5nc_cum, "groups_b": dict(groups),
        "top_buyers": [(c, a["net"] / 1e9, bavg(a), top5_hits[c]) for c, a in rank[:6]],
        "top_sellers": [(c, a["net"] / 1e9) for c, a in rank[-6:][::-1]],
        "bumn": {c: (agg[c]["net"] / 1e9, bavg(agg[c])) for c in sorted(GROUPS["BUMN"])},
        "checks": checks, "score": f"{sum(checks.values())}/4 terukur (lot/trade & absorption perlu chart)",
    }


def fmt(r: dict) -> str:
    L = [f"\n### {r['symbol']} ({r['days'][0] if r['days'] else '-'} s/d {r['days'][-1] if r['days'] else '-'})",
         "| Tanggal | Avg | T5NC | BSCR | Acc/Dist | Top3 buy (Rp M @avg) | Top3 sell |", "|---|---|---|---|---|---|---|"]
    for x in r["daily"]:
        tb = ", ".join(f"{c} {v:+.0f}@{p:.0f}" for c, v, p in x["top_buy"])
        ts = ", ".join(f"{c} {v:+.0f}@{p:.0f}" for c, v, p in x["top_sell"])
        t5 = f"{x['t5nc']:+.1f}%" if x["t5nc"] is not None else "-"
        bs = f"{x['bscr']:.2f}" if x["bscr"] is not None else "-"
        L.append(f"| {x['date']} | {x['avg']:.0f} | {t5} | {bs} | {x['accdist']} | {tb} | {ts} |")
    g = ", ".join(f"{k} {v:+.0f}" for k, v in sorted(r["groups_b"].items()))
    L.append(f"\nNet per kelompok (Rp M): {g}")
    L.append("Top buyer: " + ", ".join(f"{c} {v:+.0f}" + (f"@{p:.0f}" if p else "") + f" ({h}x top5)"
                                       for c, v, p, h in r["top_buyers"]))
    L.append("Top seller: " + ", ".join(f"{c} {v:+.0f}" for c, v in r["top_sellers"]))
    L.append("BUMN: " + ", ".join(f"{c} {v:+.0f}" + (f"@{p:.0f}" if p else "") for c, (v, p) in r["bumn"].items()))
    t5 = f"{r['t5nc_cum']:+.1f}%" if r["t5nc_cum"] is not None else "-"
    L.append(f"T5NC kumulatif {t5} | Cek: " + ", ".join(f"{k}={'YA' if v else 'tidak'}" for k, v in r["checks"].items())
             + f" | Skor {r['score']}")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", nargs="+", default=["BMRI", "BBRI", "CTRA", "SMGR"])
    ap.add_argument("--days", type=int, default=5)
    ap.add_argument("--from", dest="start")
    ap.add_argument("--to", dest="end")
    ap.add_argument("--json")
    ap.add_argument("--no-login", action="store_true", help="jangan buka browser bila token kosong")
    a = ap.parse_args()
    days = (trading_days(dt.date.fromisoformat(a.start), dt.date.fromisoformat(a.end or a.start))
            if a.start else last_n_days(a.days))
    cli = Client(interactive=not a.no_login)
    res = [analyze(cli, s.upper(), days) for s in a.symbols]
    print("## Broker Summary Stockbit (reguler, net)\n"
          "Catatan: T5NC memakai bandar_detector.value Stockbit sebagai denominator -> baca arah, bukan presisi.")
    for r in res:
        print(fmt(r))
    if a.json:
        Path(a.json).write_text(json.dumps(res, indent=1, default=str))


if __name__ == "__main__":
    main()
