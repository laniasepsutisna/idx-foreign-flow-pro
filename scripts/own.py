"""BEI 1 Persen (lokal): struktur & perubahan kepemilikan saham dari data publik KSEI/IDX.

Sumber (bulanan kecuali disebut lain):
- IDX "Pemegang Saham di Atas 1%" (XLSX, nama investor + klasifikasi + L/F + scripless/scrip)
- KSEI "Kepemilikan Efek" Balancepos (ZIP txt, komposisi lokal/asing per tipe IS/CP/PF/IB/ID/MF/SC/FD/OT + harga)
- IDX "Pemegang Saham di Atas 5%" (XLSX harian, perubahan per rekening → transaksi big player)
"""
from __future__ import annotations

import datetime as dt
import io
import json
import math
import re
import threading
import time
import zipfile
from collections import defaultdict

import pandas as pd

import ff_charts as fc

CACHE = fc.CACHE / "own"
IDX_PAGE = "https://www.idx.co.id/id/perusahaan-tercatat/data-kepemilikan-saham"
KSEI_PAGE = "https://www.ksei.co.id/id/publikasi/data-dan-statistik/kepemilikan-efek"
BROKER_API = "https://www.idx.co.id/primary/ExchangeMember/GetBrokerSearch?option=0&license=&start=0&length=9999"
KONGLO = fc.ROOT / "konglo.json"
BLN = {"januari": 1, "februari": 2, "maret": 3, "april": 4, "mei": 5, "juni": 6, "juli": 7, "agustus": 8,
       "september": 9, "oktober": 10, "november": 11, "desember": 12}
BLN_ID = ["", "Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September", "Oktober",
          "November", "Desember"]
TYPES = ["IS", "CP", "PF", "IB", "ID", "MF", "SC", "FD", "OT"]
TYPE_OF = {"Individual": "ID", "Insurance": "IS", "Pension Funds": "PF", "Mutual Funds": "MF",
           "Exchange Traded Funds": "MF", "Securities Company": "SC", "Brokerage Firms": "SC", "Foundation": "FD",
           "Bank": "IB", "Private Bank": "IB", "Trustee Bank": "IB", "Financial Institutional": "IB",
           "Central Bank": "IB", "Corporate": "CP", "State Owned Enterprises": "CP", "State Owned Company": "CP",
           "Firm": "CP", "Partnership": "CP", "Sole proprietorship": "CP", "Permanent establishment": "CP",
           "Private Equity": "CP", "Venture Capital": "CP"}
STOP = {"PT", "TBK", "DRS", "DR", "IR", "H", "HJ", "PERSERO"}
D5_DAYS = 45


def norm(name) -> str:
    s = re.sub(r"[^A-Z0-9 ]", " ", str(name or "").upper())
    return " ".join(t for t in s.split() if t not in STOP)


def num(x) -> float:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return 0.0
    if isinstance(x, (int, float)):
        return float(x)
    try:
        return float(str(x).replace(",", "").strip())
    except ValueError:
        return 0.0


def tcode(cls: str) -> str:
    return TYPE_OF.get(str(cls).strip(), "OT")


def _date_of(desc: str) -> dt.date | None:
    m = re.search(r"per\s+(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})", desc)
    if not m or m.group(2).lower() not in BLN:
        return None
    return dt.date(int(m.group(3)), BLN[m.group(2).lower()], int(m.group(1)))


def mlabel(ym: str) -> str:
    return f"{BLN_ID[int(ym[4:6])]} {ym[:4]}"


# ---------- download & parse (cache data\own\) ----------
class Src:
    def __init__(self):
        self.s = None
        self.lock = threading.Lock()

    def sess(self):
        if self.s is None:
            from curl_cffi import requests as cr
            self.s = cr.Session(impersonate="chrome")
            self.s.get("https://www.idx.co.id/", timeout=30)
        return self.s

    def get(self, url: str, tries: int = 3) -> bytes | None:
        for i in range(tries):
            try:
                with self.lock:
                    r = self.sess().get(url, timeout=90)
                if r.status_code == 200 and r.content:
                    return r.content
            except Exception:  # noqa: BLE001
                self.s = None
            time.sleep(2 * (i + 1))
        return None

    def index(self, max_age: float = 6 * 3600) -> dict:
        f = CACHE / "index.json"
        if f.exists() and time.time() - f.stat().st_mtime < max_age:
            return json.loads(f.read_text())
        idx: dict = {"one": {}, "five": {}, "bp": {}}
        b = self.get(IDX_PAGE)
        if b:
            for d, u in re.findall(r'Description:"([^"]+)",Prospectus:"([^"]+)"', b.decode("utf-8", "ignore")):
                day = _date_of(d.replace("\\n", " "))
                u = u.encode().decode("unicode_escape")
                if not day or not u.lower().endswith(".xlsx"):
                    continue
                if "Atas 1%" in d:
                    idx["one"][day.strftime("%Y%m%d")] = u
                elif "Atas 5%" in d:
                    idx["five"][day.strftime("%Y%m%d")] = u
        b = self.get(KSEI_PAGE)
        if b:
            for u, day in re.findall(r'(https://[^"]+/BalanceposEfek(\d{8})\.zip)', b.decode("utf-8", "ignore")):
                idx["bp"][day] = u
        if not (idx["one"] and idx["bp"]):
            if f.exists():
                return json.loads(f.read_text())
            raise RuntimeError("Gagal membaca daftar file kepemilikan IDX/KSEI (cek koneksi).")
        CACHE.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(idx))
        return idx

    def _cached(self, name: str, url: str, parse):
        f = CACHE / name
        if f.exists():
            return json.loads(f.read_text())
        b = self.get(url)
        if not b:
            return None
        data = parse(b)
        CACHE.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(data))
        return data

    def one(self, day: str, url: str):
        return self._cached(f"one_{day}.json", url, parse_one)

    def bp(self, day: str, url: str):
        return self._cached(f"bp_{day}.json", url, parse_bp)

    def five(self, day: str, url: str):
        return self._cached(f"five_{day}.json", url, parse_five)

    def brokers(self) -> dict[str, str]:
        f = CACHE / "brokers_idx.json"
        if f.exists() and time.time() - f.stat().st_mtime < 30 * 86400:
            return json.loads(f.read_text())
        b = self.get(BROKER_API)
        try:
            m = {r["Code"]: r["Name"] for r in json.loads(b)["data"]} if b else {}
        except (ValueError, KeyError):
            m = {}
        if m:
            CACHE.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(m))
        return m


def _xlsx(b: bytes, first: str) -> pd.DataFrame:
    raw = pd.read_excel(io.BytesIO(b), header=None, dtype=object)
    for i in range(min(len(raw), 30)):
        if str(raw.iat[i, 0]).strip().upper() == first:
            df = raw.iloc[i + 1:].copy()
            df.columns = [str(c).strip().upper() for c in raw.iloc[i]]
            return df
    raise ValueError("header tidak ditemukan")


def parse_one(b: bytes) -> list[dict]:
    df = _xlsx(b, "DATE")
    out = []
    for _, r in df.iterrows():
        code = str(r.get("SHARE_CODE") or "").strip()
        if not code or code == "nan":
            continue
        out.append({"code": code, "iss": str(r.get("ISSUER_NAME") or "").strip(),
                    "inv": str(r.get("INVESTOR_NAME") or "").strip(),
                    "cls": str(r.get("INVESTOR_CLASSIFICATION") or "").strip(),
                    "lf": str(r.get("LOCAL_FOREIGN") or "").strip()[:1],
                    "nat": str(r.get("NATIONALITY") or "").replace("nan", "").strip(),
                    "sl": num(r.get("HOLDINGS_SCRIPLESS")), "sc": num(r.get("HOLDINGS_SCRIP")),
                    "tot": num(r.get("TOTAL_HOLDING_SHARES")), "pct": num(r.get("PERCENTAGE"))})
    return out


def parse_bp(b: bytes) -> dict:
    z = zipfile.ZipFile(io.BytesIO(b))
    lines = z.read(z.namelist()[0]).decode("latin-1").splitlines()
    out = {}
    for ln in lines[1:]:
        p = ln.split("|")
        if len(p) < 25 or p[2].strip().upper() != "EQUITY":
            continue
        v = [num(x) for x in p[3:25]]
        out[p[1].strip()] = {"sh": v[0], "px": v[1], "l": v[2:11], "lt": v[11], "f": v[12:21], "ft": v[21]}
    return out


def parse_five(b: bytes) -> list[dict]:
    raw = pd.read_excel(io.BytesIO(b), header=None, dtype=object)
    out, grp, gpct = [], None, 0.0
    for i in range(len(raw)):
        r = raw.iloc[i].tolist() + [None] * 18
        code = str(r[1] or "").strip()
        if not code or code in ("nan", "Kode Efek") or len(code) > 6:
            continue
        no = r[0]
        if no is not None and not (isinstance(no, float) and math.isnan(no)):
            grp, gpct = no, num(r[16])
        prev, cur = num(r[11]), num(r[14])
        out.append({"code": code, "iss": str(r[2] or "").replace("nan", "").strip(),
                    "bk": str(r[3] or "").strip(), "inv": str(r[4] or "").strip(),
                    "lf": str(r[10] or "").strip()[:1], "prev": prev, "cur": cur, "pct": gpct, "g": str(grp)})
    return out


# ---------- model ----------
class Own:
    def __init__(self, df: pd.DataFrame | None):
        self.src = Src()
        self.state, self.msg = "idle", ""
        self.feed_state, self.feed_msg = "idle", ""
        self.months: list[str] = []
        self.mdate: dict[str, str] = {}
        self.stats: dict[str, dict] = {}
        self.inv: dict[str, dict] = {}
        self.hold: dict[str, dict] = {}
        self.names: dict[str, str] = {}
        self.bpd: dict[str, dict] = {}
        self.feed: list[dict] = []
        self.cache: dict = {}
        self._syncing = False
        self._prices(df)

    # --- harga (IDX Ringkasan Saham dari server) ---
    def _prices(self, df):
        self.close, self.listed, self.cl = {}, {}, None
        self.asof = None
        if df is None or df.empty:
            return
        g = df.sort_values("Date")
        last = g.groupby("StockCode").last()
        self.close, self.listed = last.Close.to_dict(), last.ListedShares.to_dict()
        self.asof = g.Date.max()
        self.cl = g.pivot_table(index="Date", columns="StockCode", values="Close", aggfunc="last").ffill()
        self.ls = g.pivot_table(index="Date", columns="StockCode", values="ListedShares", aggfunc="last").ffill()
        self.dates = list(self.cl.index)

    def base(self, period: str) -> pd.Timestamp | None:
        if self.cl is None:
            return None
        if period == "MTD":
            ms = self.asof.replace(day=1)
            prev = [d for d in self.dates if d < ms]
            return prev[-1] if prev else self.dates[0]
        n = {"5H": 5, "20H": 20, "60H": 60}.get(period, 20)
        return self.dates[max(0, len(self.dates) - 1 - n)]

    def ret(self, code: str, b) -> float | None:
        if b is None or code not in self.cl.columns:
            return None
        p0, p1 = self.cl.at[b, code], self.close.get(code)
        return (p1 / p0 - 1) * 100 if p0 and p1 and not math.isnan(p0) else None

    def px(self, code: str, m: str | None = None) -> float:
        p = self.close.get(code)
        if p:
            return float(p)
        m = m or (self.months[-1] if self.months else None)
        return float((self.bpd.get(m, {}).get(code) or {}).get("px") or 0)

    def mcap(self, code: str) -> float:
        if code in self.close and code in self.listed:
            return float(self.close[code] * self.listed[code])
        b = self.bpd.get(self.months[-1], {}).get(code) if self.months else None
        return float(b["sh"] * b["px"]) if b else 0.0

    # --- load ---
    def load(self, force: bool = False):
        ready = self.state == "ready"
        try:
            if not ready:
                self.state = "loading"
            self.msg = "Membaca daftar file IDX/KSEI…"
            idx = self.src.index(0 if force else 6 * 3600)
            one = {d[:6]: (d, u) for d, u in sorted(idx["one"].items())}
            bp = {d[:6]: (d, u) for d, u in sorted(idx["bp"].items())}
            months = sorted(set(one) & set(bp))
            t = Own.__new__(Own)
            t.months, t.mdate, t.stats, t.hold, t.bpd, t.inv, t.names = [], {}, {}, {}, {}, {}, {}
            raw = {}
            for i, m in enumerate(months):
                self.msg = f"Mengunduh {mlabel(m)} ({i + 1}/{len(months)})…"
                o, b = self.src.one(*one[m]), self.src.bp(*bp[m])
                if o is not None and b is not None:
                    raw[m] = (o, b)
            cls = {}
            for m in sorted(raw):
                for r in raw[m][0]:
                    r["lf"] = {"A": "F", "n": ""}.get(r["lf"], r["lf"])
                    r["cls"] = "" if r["cls"] == "nan" else r["cls"]
                    if r["cls"]:
                        cls[norm(r["inv"])] = r["cls"]
            for m in sorted(raw):
                for r in raw[m][0]:
                    r["cls"] = r["cls"] or cls.get(norm(r["inv"]), "")
                t._add_month(m, one[m][0], *raw[m])
            if not t.months:
                raise RuntimeError("Data kepemilikan kosong (unduhan gagal).")
            for k in ("months", "mdate", "stats", "hold", "bpd", "inv", "names"):
                setattr(self, k, getattr(t, k))
            self.cache.clear()
            self.state, self.msg = "ready", ""
        except Exception as e:  # noqa: BLE001
            self.msg = str(e)
            if not ready:
                self.state = "error"
            return
        self.load_feed(idx)

    def auto(self, every: int = 1800):
        """Job latar: muat saat start, lalu tiap `every` detik cek bulan KSEI baru + perbarui feed ≥5% harian."""
        self.load()
        while True:
            time.sleep(every)
            if self.state == "loading" or self.feed_state == "loading":
                continue
            try:
                idx = self.src.index(0)
                months = sorted({d[:6] for d in idx["one"]} & {d[:6] for d in idx["bp"]})
            except Exception as e:  # noqa: BLE001
                print(f"[own] cek data KSEI/IDX gagal: {e}", flush=True)
                continue
            if self.state != "ready" or months[-1:] != self.months[-1:]:
                print("[own] data KSEI bulan baru — memuat ulang", flush=True)
                self.load(True)
            else:
                self.load_feed(idx)

    def _add_month(self, m: str, day: str, rows: list[dict], bp: dict):
        by = defaultdict(list)
        hold: dict[str, dict] = {}
        for r in rows:
            by[r["code"]].append(r)
            self.names[r["code"]] = r["iss"] or self.names.get(r["code"], r["code"])
            k = norm(r["inv"])
            if not k:
                continue
            e = self.inv.setdefault(k, {"name": r["inv"], "cls": r["cls"], "lf": r["lf"], "nat": r["nat"]})
            e.update(name=r["inv"], cls=r["cls"], lf=r["lf"], nat=r["nat"] or e["nat"])
            h = hold.setdefault(k, {})
            o = h.get(r["code"])
            h[r["code"]] = {"tot": r["tot"] + (o["tot"] if o else 0), "pct": r["pct"] + (o["pct"] if o else 0),
                            "sl": r["sl"] + (o["sl"] if o else 0)}
        st = {}
        for code, b in bp.items():
            scr = b["lt"] + b["ft"]
            if scr <= 0:
                continue
            hs = by.get(code, [])
            fn = sum(h["sl"] for h in hs if h["lf"] == "F")
            li = sum(h["sl"] for h in hs if h["lf"] == "L" and h["cls"] == "Individual")
            f = b["ft"] / scr * 100
            hid = min(f, max(0.0, (b["ft"] - fn) / scr * 100))
            ret = max(0.0, (b["l"][4] - li) / scr * 100)
            st[code] = {"sh": b["sh"], "scr": scr, "px": b["px"], "f": f, "hid": hid, "fn": f - hid, "ret": ret,
                        "lnr": max(0.0, 100 - f - ret), "big": min(100.0, sum(h["pct"] for h in hs)),
                        "ff": max(0.0, 100 - sum(h["pct"] for h in hs if h["pct"] >= 5)), "n": len(hs),
                        "keys": sorted({norm(h["inv"]) for h in hs})}
        self.months.append(m)
        self.mdate[m] = day
        self.stats[m], self.hold[m], self.bpd[m] = st, hold, bp

    def load_feed(self, idx: dict | None = None):
        try:
            self.feed_state = "loading"
            idx = idx or self.src.index()
            bk = self.src.brokers()
            days = sorted(idx["five"])[-D5_DAYS:]
            feed = []
            for i, d in enumerate(days):
                self.feed_msg = f"Transaksi ≥5% {i + 1}/{len(days)}"
                rows = self.src.five(d, idx["five"][d])
                if rows:
                    feed += self._trx(d, rows, bk)
            feed.sort(key=lambda r: (r["d"], abs(r["val"])), reverse=True)
            self.feed, self.feed_state, self.feed_msg = feed, "ready", ""
            self.cache.clear()
        except Exception as e:  # noqa: BLE001
            self.feed_state, self.feed_msg = "error", str(e)

    def _trx(self, d: str, rows: list[dict], bk: dict[str, str]) -> list[dict]:
        day = pd.Timestamp(dt.datetime.strptime(d, "%Y%m%d"))
        agg: dict[tuple, dict] = {}
        gname: dict[tuple, str] = {}
        for r in rows:
            inv = r["inv"] if r["inv"] not in ("", "nan") else gname.get((r["code"], r["g"]), "")
            gname[(r["code"], r["g"])] = inv
            k = (r["code"], norm(inv))
            a = agg.setdefault(k, {"d": day.strftime("%Y-%m-%d"), "code": r["code"], "inv": inv, "key": k[1],
                                   "lf": r["lf"], "chg": 0.0, "after": 0.0, "pct": r["pct"], "legs": []})
            chg = r["cur"] - r["prev"]
            a["chg"] += chg
            a["after"] += r["cur"]
            if chg:
                a["legs"].append((chg, r["bk"]))
        out = []
        for a in agg.values():
            legs = a.pop("legs")
            if not a["chg"] or not a["key"]:
                continue
            bkn = max((x for x in legs if x[0] * a["chg"] > 0), key=lambda x: abs(x[0]), default=(0, ""))[1]
            a.update(bk=broker_code(bkn, bk), bkn=bkn)
            p = self._close_on(a["code"], day)
            a["val"] = round(a["chg"] * p / 1e9, 3)
            a["px"] = p
            out.append(a)
        return out

    def _close_on(self, code: str, day) -> float:
        if self.cl is not None and code in self.cl.columns:
            s = self.cl[code]
            s = s[s.index <= day].dropna()
            if len(s):
                return float(s.iloc[-1])
        return self.px(code)

    # --- API ---
    def reload(self) -> dict:
        """Tombol Sync IDX di /own: paksa cek index KSEI/IDX + muat ulang (bulan baru & feed ≥5%)."""
        if self._syncing or self.state == "loading":
            return {"ok": True, "busy": True, "state": self.state,
                    "msg": self.msg or "Sedang menyinkronkan data kepemilikan…",
                    "feed": self.feed_state, "feed_msg": self.feed_msg}
        self._syncing = True
        self.state = "loading"
        self.msg = "Menyinkronkan data kepemilikan KSEI/IDX…"

        def _run():
            try:
                print("[own] sync manual — memuat ulang KSEI/IDX", flush=True)
                self.load(True)
                print(f"[own] sync selesai state={self.state} "
                      f"bulan={self.months[-1] if self.months else '—'} feed={self.feed_state}", flush=True)
            finally:
                self._syncing = False

        threading.Thread(target=_run, daemon=True).start()
        return {"ok": True, "busy": True, "state": "loading", "msg": self.msg,
                "feed": self.feed_state, "feed_msg": self.feed_msg}

    def api(self, kind: str, p: dict) -> dict:
        if kind == "status":
            return {"state": self.state, "msg": self.msg, "feed": self.feed_state, "feed_msg": self.feed_msg,
                    "months": [mlabel(m) for m in self.months], "asof": self.asof.strftime("%Y-%m-%d") if self.asof else None}
        if kind == "reload":
            return self.reload()
        if self.state != "ready":
            return {"state": self.state, "msg": self.msg}
        key = (kind, tuple(sorted(p.items())), self.feed_state)
        if key not in self.cache:
            fn = {"summary": self.summary, "konglo": self.konglo, "group": self.group, "stock": self.stock,
                  "investor": self.investor, "search": self.search, "rich": self.rich, "stocks": self.stocks,
                  "feed": self.feed_api}.get(kind)
            if not fn:
                return {"error": "unknown"}
            self.cache[key] = fn(p)
        return self.cache[key]

    def _m(self):
        m1 = self.months[-1]
        m0 = self.months[-2] if len(self.months) > 1 else m1
        return m0, m1

    def summary(self, p=None) -> dict:
        out = []
        for m in self.months:
            st, bp = self.stats[m], self.bpd[m]
            t = {"tot": 0.0, "fn": 0.0, "hid": 0.0, "lnr": 0.0, "ret": 0.0, "all": 0.0, "n": 0, "f50": 0}
            for c, s in st.items():
                v = s["scr"] * s["px"]
                t["tot"] += v
                t["fn"] += v * s["fn"] / 100
                t["hid"] += v * s["hid"] / 100
                t["ret"] += v * s["ret"] / 100
                t["lnr"] += v * s["lnr"] / 100
                t["all"] += bp[c]["sh"] * s["px"]
                t["n"] += 1
                t["f50"] += s["f"] >= 50
            out.append({"m": m, "label": mlabel(m), **{k: (round(v / 1e12, 2) if isinstance(v, float) else v)
                                                       for k, v in t.items()}})
        m0, m1 = self._m()
        st0, st1 = self.stats[m0], self.stats[m1]
        mov = []
        for c, s in st1.items():
            o = st0.get(c)
            if not o:
                continue
            v = s["scr"] * s["px"] / 1e9
            mov.append({"code": c, "name": self.names.get(c, c), "df": round(s["f"] - o["f"], 2),
                        "dret": round(s["ret"] - o["ret"], 2), "dhid": round(s["hid"] - o["hid"], 2),
                        "val": round(v, 1)})
        liq = [r for r in mov if r["val"] >= 500]
        top = lambda k, rev: sorted(liq, key=lambda r: r[k], reverse=rev)[:10]  # noqa: E731
        return {"months": out, "m0": mlabel(m0), "m1": mlabel(m1),
                "fbuy": top("df", True), "fsell": top("df", False), "rup": top("dret", True), "rdn": top("dret", False)}

    def _row(self, c: str, b) -> dict:
        m0, m1 = self._m()
        s, o = self.stats[m1].get(c), self.stats[m0].get(c)
        r = {"code": c, "name": self.names.get(c, c), "mcap": round(self.mcap(c) / 1e9, 1), "px": self.px(c),
             "chg": None if (x := self.ret(c, b)) is None else round(x, 2)}
        if s:
            r.update({k: round(s[k], 2) for k in ("f", "hid", "fn", "ret", "lnr", "big", "ff")}, n=s["n"])
            if o:
                r.update(df=round(s["f"] - o["f"], 2), dhid=round(s["hid"] - o["hid"], 2),
                         dret=round(s["ret"] - o["ret"], 2), dbig=round(s["big"] - o["big"], 2),
                         new=len(set(s["keys"]) - set(o["keys"])), out=len(set(o["keys"]) - set(s["keys"])))
        return r

    def groups(self) -> dict[str, list[str]]:
        try:
            return {k: v for k, v in json.loads(KONGLO.read_text(encoding="utf-8")).items() if not k.startswith("_")}
        except (OSError, ValueError):
            return {}

    def konglo(self, p) -> dict:
        per = p.get("period", "MTD")
        b = self.base(per)
        rows = []
        for g, tks in self.groups().items():
            tks = [t for t in tks if t in self.close or t in self.stats[self.months[-1]]]
            if not tks:
                continue
            rs = [self._row(t, b) for t in tks]
            mc = sum(r["mcap"] for r in rs)
            mc0 = sum(float(self.cl.at[b, t] * self.ls.at[b, t]) / 1e9 for t in tks
                      if b is not None and t in self.cl.columns and not math.isnan(self.cl.at[b, t]))
            ch = [r for r in rs if r["chg"] is not None]
            best = sorted(ch, key=lambda r: r["chg"], reverse=True)[:2]
            w = lambda k: round(sum(r.get(k, 0) * r["mcap"] for r in rs) / mc, 2) if mc else 0  # noqa: E731
            rows.append({"g": g, "n": len(tks), "mcap": round(mc, 1),
                         "mcchg": round((mc / mc0 - 1) * 100, 2) if mc0 else None,
                         "avg": round(sum(r["chg"] for r in ch) / len(ch), 2) if ch else None,
                         "best": [{"code": r["code"], "chg": r["chg"]} for r in best],
                         "big": w("big"), "hid": w("hid"), "ret": w("ret"), "f": w("f"),
                         "dbig": w("dbig"), "dhid": w("dhid"), "dret": w("dret"), "df": w("df")})
        rows.sort(key=lambda r: -1e9 if r["avg"] is None else r["avg"], reverse=True)
        return {"period": per, "base": b.strftime("%Y-%m-%d") if b is not None else None, "rows": rows,
                "m0": mlabel(self._m()[0]), "m1": mlabel(self._m()[1])}

    def group(self, p) -> dict:
        g = p.get("name", "")
        tks = self.groups().get(g)
        if not tks:
            return {"error": f"Grup {g} tidak ada di konglo.json"}
        b = self.base(p.get("period", "MTD"))
        rows = sorted((self._row(t, b) for t in tks if t in self.close or t in self.stats[self.months[-1]]),
                      key=lambda r: r["mcap"], reverse=True)
        m1 = self.months[-1]
        hold = defaultdict(lambda: {"val": 0.0, "codes": []})
        for k, h in self.hold[m1].items():
            for c, x in h.items():
                if c in tks:
                    hold[k]["val"] += x["tot"] * self.px(c) / 1e9
                    hold[k]["codes"].append({"code": c, "pct": x["pct"]})
        top = sorted(hold.items(), key=lambda kv: kv[1]["val"], reverse=True)[:15]
        return {"g": g, "rows": rows, "mcap": round(sum(r["mcap"] for r in rows), 1), "m1": mlabel(m1),
                "holders": [{"key": k, "name": self.inv[k]["name"], "type": self.inv[k]["lf"] + tcode(self.inv[k]["cls"]),
                             "val": round(v["val"], 1), "codes": v["codes"]} for k, v in top]}

    def stock(self, p) -> dict:
        c = p.get("code", "").upper()
        m0, m1 = self._m()
        s = self.stats[m1].get(c)
        if not s:
            return {"error": f"{c} tidak ada di data kepemilikan KSEI"}
        trend = [{"m": mlabel(m), **{k: round(self.stats[m][c][k], 2) for k in ("f", "hid", "ret", "big", "fn")}}
                 for m in self.months if c in self.stats[m]]
        h0 = {k: v[c] for k, v in self.hold[m0].items() if c in v}
        h1 = {k: v[c] for k, v in self.hold[m1].items() if c in v}
        px = self.px(c)
        hs = []
        for k in set(h0) | set(h1):
            a, b = h0.get(k), h1.get(k)
            e = self.inv.get(k, {})
            hs.append({"key": k, "name": e.get("name", k), "type": e.get("lf", "") + tcode(e.get("cls", "")),
                       "cls": e.get("cls", ""), "lf": e.get("lf", ""),
                       "lot0": a["tot"] / 100 if a else None, "p0": a["pct"] if a else None,
                       "lot1": b["tot"] / 100 if b else None, "p1": b["pct"] if b else None,
                       "val": round((b["tot"] if b else 0) * px / 1e9, 1),
                       "chg": ((b["tot"] if b else 0) - (a["tot"] if a else 0)) / 100})
        hs.sort(key=lambda r: (r["p1"] or 0, r["p0"] or 0), reverse=True)
        bp = self.bpd[m1][c]
        grp = next((g for g, t in self.groups().items() if c in t), None)
        trx = [r for r in self.feed if r["code"] == c][:60]
        return {"code": c, "name": self.names.get(c, c), "m0": mlabel(m0), "m1": mlabel(m1), "px": px,
                "mcap": round(self.mcap(c) / 1e9, 1), "scr_lot": s["scr"] / 100, "scr_pct": round(s["scr"] / s["sh"] * 100, 2) if s["sh"] else None,
                "ff": round(s["ff"], 2), "n": s["n"], "group": grp,
                "cur": {k: round(s[k], 2) for k in ("f", "hid", "fn", "ret", "lnr", "big")},
                "trend": trend, "holders": hs,
                "types": {"L": [round(x / s["scr"] * 100, 2) for x in bp["l"]],
                          "F": [round(x / s["scr"] * 100, 2) for x in bp["f"]], "names": TYPES},
                "trx": trx, "feed": self.feed_state}

    def investor(self, p) -> dict:
        k = norm(p.get("key", ""))
        if k not in self.inv:
            return {"error": "Investor tidak ditemukan di data ≥1%"}
        e = self.inv[k]
        m0, m1 = self._m()
        h0, h1 = self.hold[m0].get(k, {}), self.hold[m1].get(k, {})
        rows, buy, sell, nb, ns = [], 0.0, 0.0, 0, 0
        for c in set(h0) | set(h1):
            a, b = h0.get(c), h1.get(c)
            px = self.px(c)
            d = (b["tot"] if b else 0) - (a["tot"] if a else 0)
            mpx = self.stats[m1].get(c, {}).get("px") or px
            if d > 0:
                buy += d * mpx / 1e9
                nb += 1
            elif d < 0:
                sell += -d * mpx / 1e9
                ns += 1
            rows.append({"code": c, "name": self.names.get(c, c), "lot0": a["tot"] / 100 if a else None,
                         "p0": a["pct"] if a else None, "lot1": b["tot"] / 100 if b else None,
                         "p1": b["pct"] if b else None, "val": round((b["tot"] if b else 0) * px / 1e9, 1),
                         "chg": d / 100, "status": "baru" if not a else "keluar" if not b else ""})
        rows.sort(key=lambda r: r["val"], reverse=True)
        hist = []
        for m in self.months:
            h = self.hold[m].get(k, {})
            hist.append({"m": mlabel(m), "val": round(sum(x["tot"] * self.stats[m].get(c, {}).get("px", 0)
                                                          for c, x in h.items()) / 1e12, 3), "n": len(h)})
        trx = [r for r in self.feed if r["key"] == k][:100]
        return {"key": k, "name": e["name"], "cls": e["cls"], "lf": e["lf"], "nat": e["nat"],
                "type": e["lf"] + tcode(e["cls"]), "m0": mlabel(m0), "m1": mlabel(m1),
                "val": round(sum(r["val"] for r in rows if r["lot1"]), 1), "n": sum(1 for r in rows if r["lot1"]),
                "buy": round(buy, 1), "sell": round(sell, 1), "nb": nb, "ns": ns, "rows": rows, "hist": hist,
                "trx": trx, "feed": self.feed_state}

    def search(self, p) -> dict:
        q = p.get("q", "").strip().upper()
        if len(q) < 2:
            return {"stocks": [], "inv": []}
        m1 = self.months[-1]
        st = [{"code": c, "name": self.names.get(c, c)} for c in self.stats[m1]
              if c.startswith(q) or q in self.names.get(c, "").upper()]
        st.sort(key=lambda r: (not r["code"].startswith(q), r["code"]))
        nq = norm(q)
        iv = []
        for k, h in self.hold[m1].items():
            if nq and nq in k:
                iv.append({"key": k, "name": self.inv[k]["name"], "type": self.inv[k]["lf"] + tcode(self.inv[k]["cls"]),
                           "n": len(h), "val": round(sum(x["tot"] * self.px(c) for c, x in h.items()) / 1e9, 1)})
        iv.sort(key=lambda r: r["val"], reverse=True)
        return {"stocks": st[:12], "inv": iv[:15]}

    def rich(self, p) -> dict:
        cls, lf = p.get("cls", "Individual"), p.get("lf", "")
        m0, m1 = self._m()
        out = []
        for k, h in self.hold[m1].items():
            e = self.inv[k]
            if (cls and cls != "all" and e["cls"] != cls) or (lf and e["lf"] != lf):
                continue
            v = sum(x["tot"] * self.px(c) for c, x in h.items()) / 1e9
            h0 = self.hold[m0].get(k, {})
            net = sum(((x["tot"] - (h0.get(c) or {}).get("tot", 0)) * (self.stats[m1].get(c, {}).get("px") or self.px(c)))
                      for c, x in h.items()) - sum(x["tot"] * (self.stats[m1].get(c, {}).get("px") or self.px(c))
                                                   for c, x in h0.items() if c not in h)
            top = sorted(h.items(), key=lambda kv: kv[1]["tot"] * self.px(kv[0]), reverse=True)[:4]
            out.append({"key": k, "name": e["name"], "type": e["lf"] + tcode(e["cls"]), "nat": e["nat"], "n": len(h),
                        "val": round(v, 1), "net": round(net / 1e9, 1), "top": [c for c, _ in top]})
        out.sort(key=lambda r: r["val"], reverse=True)
        return {"rows": out[:300], "m0": mlabel(m0), "m1": mlabel(m1), "total": len(out)}

    def stocks(self, p) -> dict:
        b = self.base(p.get("period", "MTD"))
        grp = {t: g for g, ts in self.groups().items() for t in ts}
        rows = [{**self._row(c, b), "grp": grp.get(c)} for c in self.stats[self.months[-1]]]
        return {"rows": rows, "m0": mlabel(self._m()[0]), "m1": mlabel(self._m()[1])}

    def feed_api(self, p) -> dict:
        q, code = norm(p.get("q", "")), p.get("code", "").upper()
        mv = float(p.get("min", 0) or 0)
        rows = [r for r in self.feed if (not code or r["code"] == code) and (not q or q in r["key"])
                and abs(r["val"]) >= mv][:1500]
        return {"rows": rows, "state": self.feed_state, "msg": self.feed_msg,
                "days": len({r["d"] for r in self.feed})}


_BK_STOP = {"PT", "TBK", "SEKURITAS", "SECURITIES", "INDONESIA", "INDO", "PERSERO", "SEKURITASINDONESIA"}


def _bk_norm(s: str) -> str:
    s = re.sub(r"[^A-Z0-9 ]", " ", s.upper())
    return " ".join(t for t in s.split() if t not in _BK_STOP)


_bk_cache: dict[str, str] = {}


def broker_code(name: str, bk: dict[str, str]) -> str:
    if name in _bk_cache:
        return _bk_cache[name]
    n = _bk_norm(name)
    code = ""
    if n:
        for c, bn in bk.items():
            b = _bk_norm(bn)
            if b and (b == n or n.startswith(b + " ") or b.startswith(n + " ")):
                code = c
                break
    _bk_cache[name] = code
    return code
