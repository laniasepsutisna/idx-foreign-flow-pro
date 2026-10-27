"""Foreign Flow Pro (versi lokal): foreign flow IDX + kelompok broker Stockbit + screener.

  python ff_pro.py analyze --symbols BBRI BMRI --days 60
  python ff_pro.py analyze --symbols BBRI --days 60 --broker-days 20
  python ff_pro.py screen --days 20 --top 15 --min-value 20 --min-fp 20

Data IDX (Ringkasan Saham, semua saham per hari) di-cache di data/.
Kelompok broker dari ../brokers.json; broker summary via skill idx-bandarmologi.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import time
from pathlib import Path

import warnings

import numpy as np
import pandas as pd

import thresholds as TH

warnings.filterwarnings("ignore", category=RuntimeWarning)

ROOT = Path(__file__).resolve().parent.parent
CACHE = Path(os.environ.get("FF_PRO_DATA") or ROOT / "data")
BROKSUM = Path(os.environ.get("FF_PRO_BROKSUM") or ROOT.parent / "idx-bandarmologi" / "scripts")
IDX_PAGE = "https://www.idx.co.id/id/data-pasar/ringkasan-perdagangan/ringkasan-saham"
IDX_API = "https://www.idx.co.id/primary/TradingSummary/GetStockSummary"
COLS = ["StockCode", "OpenPrice", "Previous", "Close", "High", "Low", "Volume", "Value", "Frequency",
        "ForeignBuy", "ForeignSell", "ListedShares", "WeightForIndex"]


# ---------- data IDX ----------
def _status(d: dt.date, ok: bool, err: str | None) -> None:
    """Hasil percobaan terakhir ke IDX, dibaca /healthz. Disimpan di ff_charts karena file ini juga
    dijalankan sebagai skrip (__main__), sehingga variabel modulnya tidak dilihat oleh server."""
    import ff_charts as fc
    fc.IDX_STATUS.update(ts=time.time(), date=d.isoformat(), ok=ok, err=err)


def proxies() -> dict | None:
    """FF_PRO_IDX_PROXY: ambil data IDX lewat IP lain. IP pusat data (Fly/Railway) sering kena
    tantangan Cloudflare idx.co.id, sedangkan IP rumah/ISP Indonesia lolos."""
    p = os.environ.get("FF_PRO_IDX_PROXY", "")
    return {"http": p, "https": p} if p else None


def trim_rows(raw: list) -> list[dict]:
    """Balasan Ringkasan Saham IDX → hanya kolom yang dipakai, hanya saham yang bertransaksi."""
    return [{k: r.get(k) for k in COLS} for r in raw if isinstance(r, dict) and (r.get("Volume") or 0) > 0]


def write_json(f: Path, data) -> None:
    """Tulis atomik: restart terjadwal di tengah penulisan tidak meninggalkan arsip rusak.
    Nama sementara memuat PID agar server dan skrip backfill tidak saling menimpa."""
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f"{f.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data))
    os.replace(tmp, f)


class Idx:
    def __init__(self):
        self.s = None
        self.rechecks = 0

    def _session(self):
        if self.s is None:
            from curl_cffi import requests as cr
            self.s = cr.Session(impersonate="chrome", proxies=proxies())
            self.s.get(IDX_PAGE, timeout=30)
        return self.s

    def _cached(self, f: Path, d: dt.date) -> tuple[bool, list[dict] | None]:
        """(pakai cache, baris). Arsip kosong = libur, kecuali masih baru — bisa ditulis sebelum IDX publish.
        Arsip rusak (mis. restart saat menulis) dianggap belum ada. Pengambilan ulang dibatasi agar startup tetap cepat."""
        try:
            rows = json.loads(f.read_text()) or None
        except ValueError:
            print(f"[idx] {d} arsip rusak", flush=True)
            rows = None
        else:
            if rows or d < dt.date.today() - dt.timedelta(days=TH.IDX_EMPTY_RECHECK_D):
                return True, rows
        if self.rechecks >= TH.IDX_EMPTY_RECHECK_MAX:
            return True, None  # jatah habis; hari ini dilewati dulu, dicoba lagi pada pemuatan berikutnya
        self.rechecks += 1
        return False, None

    def day(self, d: dt.date) -> list[dict] | None:
        f = CACHE / f"idx_{d:%Y%m%d}.json"
        today = d >= dt.date.today()
        quick = today  # sekali coba, timeout pendek: jangan menahan startup server
        if f.exists():
            use, rows = self._cached(f, d)
            if use:
                return rows
            quick = True  # arsip kosong/rusak → ambil ulang, tetapi tetap sekali coba
        resp = None
        for attempt in range(1 if quick else 4):
            try:
                resp = self._session().get(IDX_API, params={"length": 9999, "start": 0, "date": f"{d:%Y%m%d}"},
                                           timeout=15 if quick else 30)
                rows = resp.json().get("data", [])
                break
            except ValueError:
                # IDX balas HTML, bukan JSON: hampir selalu tantangan/blokir Cloudflare di IP server
                code = getattr(resp, "status_code", "?")
                print(f"[idx] {d} bukan JSON (HTTP {code}) — kemungkinan diblokir Cloudflare", flush=True)
                _status(d, False, f"HTTP {code} bukan JSON — kemungkinan diblokir Cloudflare")
                self.s = None
                if quick:
                    return None
                time.sleep(3 * (attempt + 1))
            except Exception as e:  # noqa: BLE001
                # IDX down/lambat: jangan gagalkan startup, pakai cache yang ada
                print(f"[idx] {d} gagal: {e}", flush=True)
                _status(d, False, f"{type(e).__name__}: {e}"[:160])
                self.s = None
                if quick:
                    return None
                time.sleep(3 * (attempt + 1))
        else:
            return None
        rows = trim_rows(rows)
        _status(d, bool(rows), None if rows else "IDX membalas tanpa data (belum publish / hari libur)")
        # Hari ini hanya disimpan bila sudah ada isi; menyimpan hasil kosong membuat hari bursa itu dianggap libur.
        if not today or (rows and dt.datetime.now().hour >= 17):
            write_json(f, rows)
        if rows and today:
            print(f"[idx] {d} terambil ({len(rows)} saham)", flush=True)
        return rows or None


def load_idx(days: int) -> pd.DataFrame:
    idx, frames, d, tries = Idx(), [], dt.date.today(), 0
    while len(frames) < days and tries < days * 2 + 15:
        tries += 1
        if d.weekday() < 5:
            rows = idx.day(d)
            if rows:
                frames.append(pd.DataFrame(rows).assign(Date=pd.Timestamp(d)))
        d -= dt.timedelta(days=1)
    if not frames:
        sys.exit("Data IDX kosong (cek koneksi / pip install curl_cffi)")
    df = pd.concat(frames).sort_values(["StockCode", "Date"])
    df["nf_sh"] = df.ForeignBuy - df.ForeignSell
    df["nf"] = df.nf_sh * df.Close / 1e9
    tot = df.ForeignBuy + df.ForeignSell
    df["fp"] = tot / (2 * df.Volume) * 100
    df["fbs"] = (df.ForeignBuy / tot.replace(0, np.nan)) * 100
    df["nfr"] = df.nf_sh / df.Volume * 100
    return df.reset_index(drop=True)


# ---------- indikator foreign flow ----------
def ff_indicators(g: pd.DataFrame) -> dict:
    g = g.sort_values("Date").reset_index(drop=True)
    c, nf = g.Close, g.nf
    cum = nf.cumsum()
    ret = c.pct_change()
    n = len(g)
    w = min(20, n)
    streak, sign = 0, np.sign(nf.iloc[-1])
    for v in nf[::-1]:
        if np.sign(v) != sign or v == 0:
            break
        streak += 1
    ff = (g.WeightForIndex.iloc[-1] or g.ListedShares.iloc[-1])
    div_bull = c.iloc[-1] <= c.iloc[-w:].min() * 1.02 and nf.tail(w).sum() > 0
    div_bear = c.iloc[-1] >= c.iloc[-w:].max() * 0.98 and nf.tail(5).sum() < 0
    std = nf.iloc[:-1].std()
    return {
        "date": str(g.Date.iloc[-1].date()), "close": c.iloc[-1], "chg5": (c.iloc[-1] / c.iloc[max(-6, -n)] - 1) * 100,
        "nf1": nf.iloc[-1], "nf5": nf.tail(5).sum(), "nf20": nf.tail(20).sum(), "nfN": nf.sum(),
        "buy5": int((nf.tail(5) > 0).sum()), "streak": int(streak * sign),
        "fp5": g.fp.tail(5).mean(), "fpN": g.fp.mean(), "fbs3": g.fbs.tail(3).mean(), "nfr3": g.nfr.tail(3).mean(),
        "own_chg": g.nf_sh.sum() / ff * 100 if ff else np.nan,
        "corr_ret": nf.corr(ret) if n > 10 else np.nan,
        "corr_cum": cum.corr(c) if n > 10 else np.nan,
        "z1": (nf.iloc[-1] - nf.iloc[:-1].mean()) / std if std else np.nan,
        "div_bull": bool(div_bull), "div_bear": bool(div_bear),
        "val20": (g.Value.tail(20).mean() / 1e9),
    }


def ff_phase(r: dict) -> str:
    if r["nf5"] > 0 and r["buy5"] >= 3 and r["fbs3"] >= 52:
        return "AKUMULASI"
    if r["div_bull"]:
        return "DIVERGENSI+"
    if r["nf5"] < 0 and r["buy5"] <= 2 and r["fbs3"] < 45:
        return "DISTRIBUSI"
    if r["nf20"] < 0 < r["nf5"]:
        return "EXHAUSTION?"
    return "NETRAL"


# ---------- kelompok broker (Stockbit) ----------
_CLI: list = []


def broker_groups(sym: str, ndays: int) -> pd.DataFrame | None:
    cfg = {k: set(v) for k, v in json.loads((ROOT / "brokers.json").read_text()).items() if not k.startswith("_")}
    cfg["FOREIGN_CO"] = cfg["FOREIGN"] | cfg["PARTNER"]
    sys.path.insert(0, str(BROKSUM))
    from stockbit_broksum import Client, last_n_days, parse
    if not _CLI:
        try:
            _CLI.append(Client(interactive=False))
        except BaseException as e:  # noqa: BLE001
            print(f"[broker] Stockbit tidak tersedia: {e}")
            _CLI.append(None)
    cli = _CLI[0]
    if cli is None:
        return None
    rows = []
    for d in last_n_days(ndays):
        try:
            buy, sell, _ = parse(cli.fetch(sym, d))
        except Exception as e:  # noqa: BLE001
            print(f"[broker] {sym} {d}: {e}")
            continue
        if not buy and not sell:
            continue
        net: dict[str, float] = {}
        for code, v, *_ in buy + sell:
            net[code] = net.get(code, 0) + v / 1e9
        rows.append({"date": d, **{gname: sum(net.get(c, 0) for c in codes) for gname, codes in cfg.items()}})
    return pd.DataFrame(rows) if rows else None


def broker_read(b: pd.DataFrame) -> str:
    s5, sN = b.tail(5).sum(numeric_only=True), b.sum(numeric_only=True)
    smart, retail = sN["FOREIGN_CO"], sN["KORBAN"] + sN["BATALION_XL"]
    if smart > 0 > retail:
        verdict = "AKUMULASI (Foreign&Co beli, ritel/korban jual)"
    elif smart < 0 < retail:
        verdict = "DISTRIBUSI (Foreign&Co jual, barang ke ritel/korban)"
    else:
        verdict = "CAMPURAN"
    if s5["BATALION_XL"] > 0 and s5["FOREIGN"] < 0:
        verdict += " | Batalion XL menampung jualan asing 5H"
    return verdict


# ---------- output ----------
def f(x, p=1):
    return "-" if x is None or (isinstance(x, float) and np.isnan(x)) else f"{x:,.{p}f}"


def cmd_analyze(a):
    df = load_idx(a.days)
    print(f"## Foreign Flow Pro — {df.Date.min().date()} s/d {df.Date.max().date()} ({df.Date.nunique()} hari bursa)\n")
    print("| Kode | Close | Δ5H% | NF hari ini | NF 5H | NF 20H | NF periode | Hari buy 5H | Streak | FP 5H% | FP rata% "
          "| FBS 3H% | NFR 3H% | ΔKepemilikan asing (proxy % FF) | Korel NF-return | Korel FF-harga | z NF | Fase |")
    print("|" + "---|" * 18)
    out = {}
    for s in a.symbols:
        g = df[df.StockCode == s.upper()]
        if len(g) < 6:
            print(f"| {s} | data kurang |")
            continue
        r = ff_indicators(g)
        out[s] = r
        print(f"| {s} | {f(r['close'],0)} | {f(r['chg5'])} | {f(r['nf1'])} | {f(r['nf5'])} | {f(r['nf20'])} | {f(r['nfN'])} "
              f"| {r['buy5']}/5 | {r['streak']:+d} | {f(r['fp5'])} | {f(r['fpN'])} | {f(r['fbs3'])} | {f(r['nfr3'])} "
              f"| {f(r['own_chg'],2)} | {f(r['corr_ret'],2)} | {f(r['corr_cum'],2)} | {f(r['z1'])} | {ff_phase(r)} |")
    print("\nNF dalam Rp miliar ((FBuy−FSell)×Close). FP = partisipasi asing, FBS = porsi beli asing, "
          "NFR = net asing / volume. Korel FF-harga tinggi (>0,6) = harga dikendalikan asing → foreign flow valid dipakai.")
    if a.broker_days:
        for s in a.symbols:
            b = broker_groups(s.upper(), a.broker_days)
            if b is None:
                print(f"\n### {s} — kelompok broker: belum terverifikasi")
                continue
            cols = ["FOREIGN", "FOREIGN_CO", "KORBAN", "BATALION_XL", "SEMI_RITEL"]
            cum = b[cols].cumsum()
            print(f"\n### {s} — kelompok broker (Rp miliar, net, {len(b)} hari)\n")
            print("| Tanggal | " + " | ".join(cols) + " | kumulatif Foreign&Co | kumulatif Korban |")
            print("|" + "---|" * (len(cols) + 3))
            for i, row in b.iterrows():
                print(f"| {row['date']} | " + " | ".join(f(row[c]) for c in cols)
                      + f" | {f(cum.FOREIGN_CO[i])} | {f(cum.KORBAN[i])} |")
            print(f"\nBaca: {broker_read(b)}")
    import re
    import ff_charts as fc
    strip_html = lambda s: re.sub(r"<[^>]+>", "", s)  # noqa: E731
    for s in a.symbols:
        sym = s.upper()
        g = df[df.StockCode == sym]
        if len(g) < 6:
            continue
        ds = [d.strftime("%Y-%m-%d") for d in g.Date.sort_values()]
        nets = {d: n for d in ds[-10:] if (n := fc._cached(sym, d))}
        b_df = fc.broker_daily(sym, ds[-10:], fetch=False) if nets else None
        fund = fc.fund_data(sym, fetch=True)
        wh = fc.why_how(g, b_df, nets or None, fund, fc.mmd_period(sym, ds), fc.mmd_period(sym, ds, 10, 5))
        print(f"\n### {sym} — Why & How ({wh['verdict']})")
        print("**WHY (Fundamental, Valuasi 5Y & Struktur Indeks):**")
        for item in wh["why"]:
            print(f"- {strip_html(item)}")
        print("**HOW (Mekanisme Bandar, Broker & VSA):**")
        for item in wh["how"]:
            print(f"- {strip_html(item)}")
        print(f"**AKSI:** {strip_html(wh['action'])}")
    if a.json:
        Path(a.json).write_text(json.dumps(out, indent=1, default=str))


def cmd_screen(a):
    df = load_idx(a.days)
    rows = []
    for s, g in df.groupby("StockCode"):
        if len(g) < max(6, a.days // 2):
            continue
        r = ff_indicators(g)
        if r["val20"] < a.min_value or r["fpN"] < a.min_fp:
            continue
        r["code"], r["phase"] = s, ff_phase(r)
        r["nf5_pct"] = r["nf5"] / (r["val20"] * 5) * 100 if r["val20"] else 0
        r["score"] = (float(np.clip(r["nf5_pct"] / 2, -3, 3)) + (r["buy5"] >= 3) - (r["buy5"] <= 1)
                      + (r["fbs3"] >= 52) - (r["fbs3"] < 45) + np.sign(r["nf20"]) + r["div_bull"] - r["div_bear"])
        rows.append(r)
    if not rows:
        sys.exit("Tidak ada saham lolos filter")
    t = pd.DataFrame(rows)
    print(f"## Foreign Flow Screener — {df.Date.max().date()} | {len(t)} saham lolos (nilai ≥ Rp{a.min_value} M/hari, FP ≥ {a.min_fp}%)\n")
    for title, sub in [("Akumulasi asing teratas", t.sort_values(["score", "nf5_pct"], ascending=False)),
                       ("Distribusi asing terberat", t.sort_values(["score", "nf5_pct"]))]:
        print(f"### {title}\n\n| Kode | Close | Δ5H% | NF 5H | NF 5H % nilai | NF {a.days}H | Hari buy 5H | FBS 3H% | FP% "
              "| Korel FF-harga | Skor | Fase |")
        print("|" + "---|" * 12)
        for _, r in sub.head(a.top).iterrows():
            print(f"| {r.code} | {f(r.close,0)} | {f(r.chg5)} | {f(r.nf5)} | {f(r.nf5_pct)} | {f(r.nfN)} | {r.buy5}/5 | {f(r.fbs3)} "
                  f"| {f(r.fpN)} | {f(r.corr_cum,2)} | {f(r.score)} | {r.phase} |")
        print()


GROUP_COLS = ["FOREIGN", "FOREIGN_CO", "KORBAN", "BATALION_XL", "SEMI_RITEL"]


def cmd_broker_screen(a):
    from concurrent.futures import ThreadPoolExecutor
    sys.path.insert(0, str(BROKSUM))
    from stockbit_broksum import Client, last_n_days
    df = load_idx(20)
    last = df[df.Date == df.Date.max()].set_index("StockCode")
    val20 = df.groupby("StockCode").Value.mean() / 1e9
    chg = df.groupby("StockCode").Close.agg(lambda c: (c.iloc[-1] / c.iloc[max(-a.days - 1, -len(c))] - 1) * 100)
    uni = val20[val20 >= a.min_value].index.intersection(last.index)
    days = last_n_days(a.days)
    cfg = {k: set(v) for k, v in json.loads((ROOT / "brokers.json").read_text()).items() if not k.startswith("_")}
    cfg["FOREIGN_CO"] = cfg["FOREIGN"] | cfg["PARTNER"]
    cli = Client(interactive=False)
    url = ("https://exodus.stockbit.com/marketdetectors/{s}?from=%s&to=%s&transaction_type=TRANSACTION_TYPE_NET"
           "&market_board=MARKET_BOARD_REGULER&investor_type=INVESTOR_TYPE_ALL&limit=25") % (days[0], days[-1])

    def one(sym):
        import urllib.request
        req = urllib.request.Request(url.format(s=sym), headers={
            "Authorization": f"Bearer {cli.token}", "User-Agent": "Mozilla/5.0",
            "Origin": "https://stockbit.com", "Referer": "https://stockbit.com/"})
        try:
            bs = json.load(urllib.request.urlopen(req, timeout=30))["data"]["broker_summary"]
        except Exception:  # noqa: BLE001
            return None
        net: dict[str, float] = {}
        for r in bs.get("brokers_buy") or []:
            net[r["netbs_broker_code"]] = net.get(r["netbs_broker_code"], 0) + float(r["bval"]) / 1e9
        for r in bs.get("brokers_sell") or []:
            net[r["netbs_broker_code"]] = net.get(r["netbs_broker_code"], 0) + float(r["sval"]) / 1e9
        return {"code": sym, **{g: sum(net.get(c, 0) for c in cfg[g]) for g in GROUP_COLS}}

    with ThreadPoolExecutor(6) as ex:
        rows = [r for r in ex.map(one, uni) if r]
    if not rows:
        sys.exit("Broker summary kosong (cek token: stockbit_auth.py status)")
    t = pd.DataFrame(rows).set_index("code")
    t["val"] = val20.reindex(t.index) * len(days)
    t["pct"] = t[a.group] / t["val"] * 100
    t["chg"] = chg.reindex(t.index)
    t["close"] = last.Close.reindex(t.index)
    print(f"## Broker Screener — {a.group} | {days[0]} s/d {days[-1]} | {len(t)} saham (nilai rata ≥ Rp{a.min_value} M/hari)\n"
          f"Nilai Rp miliar net. % = net {a.group} / estimasi nilai transaksi periode.\n")
    for title, sub in [(f"{a.group} net BELI terbesar", t.sort_values(a.group, ascending=False)),
                       (f"{a.group} net JUAL terbesar", t.sort_values(a.group))]:
        print(f"### {title}\n\n| Kode | Close | Δ% | {a.group} | % nilai | " + " | ".join(c for c in GROUP_COLS if c != a.group) + " |")
        print("|" + "---|" * (4 + len(GROUP_COLS)))
        for code, r in sub.head(a.top).iterrows():
            print(f"| {code} | {f(r.close,0)} | {f(r.chg)} | {f(r[a.group])} | {f(r.pct)} | "
                  + " | ".join(f(r[c]) for c in GROUP_COLS if c != a.group) + " |")
        print()


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    an = sp.add_parser("analyze")
    an.add_argument("--symbols", nargs="+", required=True)
    an.add_argument("--days", type=int, default=60)
    an.add_argument("--broker-days", type=int, default=0, help="hari broker summary Stockbit (0 = lewati)")
    an.add_argument("--json")
    sc = sp.add_parser("screen")
    sc.add_argument("--days", type=int, default=20)
    sc.add_argument("--top", type=int, default=15)
    sc.add_argument("--min-value", type=float, default=20, help="rata nilai transaksi 20H (Rp miliar)")
    sc.add_argument("--min-fp", type=float, default=20, help="rata partisipasi asing, persen")
    bs = sp.add_parser("broker-screen")
    bs.add_argument("--group", default="KORBAN", choices=GROUP_COLS)
    bs.add_argument("--days", type=int, default=5)
    bs.add_argument("--top", type=int, default=15)
    bs.add_argument("--min-value", type=float, default=30, help="rata nilai transaksi 20H (Rp miliar)")
    ch = sp.add_parser("chart")
    ch.add_argument("--symbol", required=True)
    ch.add_argument("--days", type=int, default=120)
    ch.add_argument("--broker-days", type=int, help="default = --days (sama dengan Foreign Flow); 0 = tanpa garis broker")
    ch.add_argument("--no-open", action="store_true")
    ex = sp.add_parser("explorer")
    ex.add_argument("--days", type=int, default=25)
    ex.add_argument("--no-open", action="store_true")
    ow = sp.add_parser("own", help="BEI 1 Persen: kepemilikan saham KSEI (≥1%%, komposisi, ≥5%% harian)")
    ow.add_argument("--symbol")
    ow.add_argument("--investor", help="nama investor (cari)")
    ow.add_argument("--group", help="nama grup konglo.json, atau 'all' untuk ranking")
    ow.add_argument("--rich", action="store_true", help="orang terkaya (investor individu)")
    ow.add_argument("--days", type=int, default=60)
    kg = sp.add_parser("konglo", help="Konglo Screener: rekap harian per grup konglomerasi (EOD IDX)")
    kg.add_argument("--date", help="YYYY-MM-DD (default: hari bursa terakhir)")
    kg.add_argument("--period", default="1H", choices=["1H", "5H", "20H"])
    kg.add_argument("--top", type=int, default=5)
    kg.add_argument("--days", type=int, default=60)
    kg.add_argument("--fund", action="store_true", help="sertakan Funda Report (cache; ambil Yahoo bila belum ada, lambat)")
    pm = sp.add_parser("premarket", help="Pre-Market Watchlist: kandidat akumulasi untuk sesi berikutnya")
    pm.add_argument("--date", help="YYYY-MM-DD (default: hari bursa terakhir)")
    pm.add_argument("--top", type=int, default=15)
    pm.add_argument("--min-value", type=float, default=20, help="rata nilai transaksi 20H (Rp miliar)")
    pm.add_argument("--min-fp", type=float, default=20, help="rata partisipasi asing 20H, persen")
    pm.add_argument("--days", type=int, default=80)
    sv = sp.add_parser("serve")
    sv.add_argument("--days", type=int, default=120)
    sv.add_argument("--broker-days", type=int, help="default = --days (sama dengan Foreign Flow)")
    sv.add_argument("--port", type=int, default=8765)
    sv.add_argument("--no-open", action="store_true")
    a = ap.parse_args()
    if a.cmd in ("chart", "serve") and a.broker_days is None:
        a.broker_days = a.days
    {"analyze": cmd_analyze, "screen": cmd_screen, "broker-screen": cmd_broker_screen,
     "chart": cmd_chart, "explorer": cmd_explorer, "serve": cmd_serve, "own": cmd_own, "konglo": cmd_konglo,
     "premarket": cmd_premarket}[a.cmd](a)


def cmd_premarket(a):
    import ff_charts as fc
    import premarket
    r = premarket.premarket_data(load_idx(a.days), a.date, a.min_value, a.min_fp, a.top,
                                 lambda s: fc.fund_data(s, fetch=False))
    m = r["market"]
    print(f"## Pre-Market Watchlist — data {r['date']} | pasar {m['mode']} (size {m['size']}%) | "
          f"NF pasar 1H {f(m['nf1'])} M, 5H {f(m['nf5'])} M | IHSG proxy 5H {f(m['mkt5'],2)}% | "
          f"naik/turun {m['up']}/{m['dn']}\n")
    if r["hot"]:
        print("Grup panas (value ≥1,5× 20H): " + ", ".join(f"{g['g']} {g['x']:.1f}×" for g in r["hot"]) + "\n")
    print("| # | Kode | Grade | Skor | Flow/Broker/Val/Timing | Fase | NF 5H | Broker | Band | Δ5H% | Close | Entry | Stop | Target | R/R | Gap maks |")
    print("|" + "---|" * 16)
    for i, x in enumerate(r["rows"], 1):
        p, b = x["plan"], x["broker"]
        print(f"| {i} | {x['code']} | {x['grade']} | {x['score']} | {x['pts']['flow']}/{x['pts']['broker']}/{x['pts']['val']}/{x['pts']['timing']} "
              f"| {x['phase']} | {f(x['nf5'])} | {b['v'] if b else 'belum terverifikasi'} | {x['band'] or '-'} | {f(x['chg5'])} "
              f"| {f(x['close'],0)} | {p['e_lo']:,}–{p['e_hi']:,} | {p['stop']:,} | {p['tgt']:,} | {f(p['rr'],2)} | {p['gap']:,} |")
    print(f"\n{r['n_pass']} saham lolos · tersaring: " + ", ".join(f"{k} {v}" for k, v in r["gated"].items()))
    print("Pagi (08:45–09:00): IEP > Gap maks → tunggu pullback; IEP < Stop → batal; IEP di zona Entry → antre beli. Bukan rekomendasi.")


def cmd_konglo(a):
    import ff_charts as fc
    import konglo
    fund = (lambda s: fc.fund_data(s, fetch=True)) if a.fund else None
    r = konglo.konglo_data(load_idx(a.days), None, a.date, a.period, None, fund, top=a.top)
    keep = ("g", "n", "mc", f"dmc{r['k']}", "w1", "w5", "w20", "rs1", "rs5", "rs20", "up", "dn", "streak",
            "vshare", "vshare_x", "nf1", "nf5", "best")
    out = {"date": r["date"], "period": r["period"], "ihsg_proxy": r["mkt"], "cards": r["cards"],
           "groups": [{k: g.get(k) for k in keep} for g in sorted(r["groups"], key=lambda g: -(g[f"dmc{r['k']}"] or 0))],
           "tops": r["tops"], "sympathy": r["sympathy"][:15], "risk": r["risk"][:20]}
    if a.fund:
        out["funda"] = [{k: f[k] for k in ("g", "n", "per", "pbv", "roe", "der", "dy", "bands")} for f in r["funda"]]
    print(json.dumps(out, default=float, indent=1, ensure_ascii=False))


def cmd_own(a):
    import own
    o = own.Own(load_idx(a.days))
    o.load()
    if o.state != "ready":
        sys.exit(f"Data kepemilikan gagal dimuat: {o.msg}")
    out: dict = {"months": [own.mlabel(m) for m in o.months]}
    if a.symbol:
        s = o.api("stock", {"code": a.symbol.upper()})
        s.pop("types", None)
        s["trx"] = s.get("trx", [])[:15]
        out["stock"] = s
    if a.investor:
        r = o.api("search", {"q": a.investor})
        out["investor"] = o.api("investor", {"key": r["inv"][0]["key"]}) if r["inv"] else {"error": "tidak ditemukan"}
        if r["inv"]:
            out["investor"]["trx"] = out["investor"]["trx"][:15]
    if a.group:
        out["group"] = o.api("konglo", {"period": "MTD"}) if a.group == "all" else o.api("group", {"name": a.group})
    if a.rich:
        out["rich"] = o.api("rich", {"cls": "Individual"})["rows"][:25]
    if len(out) == 1:
        out["summary"] = o.api("summary", {})
    print(json.dumps(out, default=float, indent=1, ensure_ascii=False))


def cmd_serve(a):
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    import ff_charts as fc

    class Loading(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            if self.path.strip("/") == "healthz":
                self.send_response(200)
                self.end_headers()
                return
            if fc.serve_pwa(self, self.path.split("?")[0].strip("/")) or fc.gate(self):
                return
            b = ("<meta http-equiv='refresh' content='5'><body style='background:#0f1115;color:#ddd;"
                 "font:16px sans-serif;padding:40px'>Foreign Flow Pro sedang memuat data IDX… "
                 "halaman refresh otomatis.</body>").encode("utf-8")
            self.send_response(503)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(b)

        def do_POST(self):
            if not fc.gate(self):
                self.send_response(503)
                self.end_headers()

    tmp = ThreadingHTTPServer((fc.HOST, a.port), Loading)
    threading.Thread(target=tmp.serve_forever, daemon=True).start()
    df = load_idx(a.days)
    tmp.shutdown()
    tmp.server_close()
    fc.serve(df, a.broker_days, a.port, not a.no_open)


def cmd_chart(a):
    import ff_charts as fc
    sym = a.symbol.upper()
    df = load_idx(a.days)
    dates = sorted(df.Date.dt.strftime("%Y-%m-%d").unique())
    broker = fc.broker_daily(sym, dates[-a.broker_days:]) if a.broker_days else None
    data = fc.chart_data(df, sym, broker, fetch_fund=True)
    out = fc.render("chart.html", data, f"{sym}_{data['asof']}.html", not a.no_open)
    print(f"Chart: {out}")
    print(json.dumps({k: data[k] for k in ("totals", "corr", "stats", "highlights", "info", "why_how")}, default=float, indent=1))


def cmd_explorer(a):
    import ff_charts as fc
    data = fc.explorer_data(load_idx(a.days))
    out = fc.render("explorer.html", data, f"explorer_{data['asof']}.html", not a.no_open)
    print(f"Explorer: {out} ({data['n']} saham)")


if __name__ == "__main__":
    main()
