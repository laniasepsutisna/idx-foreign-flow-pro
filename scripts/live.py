"""Live Market — snapshot intraday: harga/IHSG/breadth (Yahoo 5m, delay ±10–15 menit) + flow broker hari ini (Stockbit)."""
from __future__ import annotations

import datetime as dt
import json
import logging
import threading
import time

import pandas as pd

import ff_charts as fc
import konglo as kg
import mmd

DIR = fc.CACHE / "live"
MAX_WL = 12
PRICE_EVERY, FLOW_EVERY = 180, 25
EMPTY_MAX, EMPTY_WAIT = 3, 300
FLIP_MIN = 1.0
SPIKE_X = 3.0
MODE_IHSG, MODE_BREADTH = -1.0, 1.5
_f = kg._f


def _sessions(d: dt.date) -> list[tuple[int, int]]:
    """Menit-sejak-tengah-malam sesi reguler IDX (Jumat: istirahat lebih panjang)."""
    if d.weekday() == 4:
        return [(9 * 60, 11 * 60 + 30), (14 * 60, 15 * 60 + 50)]
    return [(9 * 60, 12 * 60), (13 * 60 + 30, 15 * 60 + 50)]


def active(now: dt.datetime | None = None) -> bool:
    """Jam poller: 08:45 s/d 16:15 WIB hari kerja, kecuali istirahat siang."""
    now = now or dt.datetime.now()
    if now.weekday() >= 5:
        return False
    m = now.hour * 60 + now.minute
    (_, e1), (s2, _) = _sessions(now.date())
    return 8 * 60 + 45 <= m < 16 * 60 + 15 and not (e1 + 5 <= m < s2 - 5)


def elapsed(now: dt.datetime | None = None) -> float:
    """Fraksi jam perdagangan reguler yang sudah lewat (0–1)."""
    now = now or dt.datetime.now()
    m = now.hour * 60 + now.minute
    ss = _sessions(now.date())
    tot = sum(e - s for s, e in ss)
    return min(1.0, sum(max(0, min(m, e) - s) for s, e in ss) / tot)


def sb_today(token: str, sym: str, d: str) -> dict[str, float] | None:
    """Satu request broker hari berjalan. Kosong = belum ada data intraday (bukan throttle), jadi tidak memblokir kuota."""
    import urllib.error
    import urllib.request
    fc._sb_slot()
    req = urllib.request.Request(fc.SB_URL.format(s=sym, a=d, b=d), headers={
        "Authorization": f"Bearer {token}", "User-Agent": "Mozilla/5.0",
        "Origin": "https://stockbit.com", "Referer": "https://stockbit.com/"})
    try:
        with fc.SB_SLOTS:
            bs = json.load(urllib.request.urlopen(req, timeout=15))["data"]["broker_summary"]
    except urllib.error.HTTPError as e:
        if e.code == 429:
            fc._sb_throttle()
        return None
    except Exception:  # noqa: BLE001
        return None
    net: dict[str, float] = {}
    for r in bs.get("brokers_buy") or []:
        net[r["netbs_broker_code"]] = net.get(r["netbs_broker_code"], 0) + float(r["bval"]) / 1e9
    for r in bs.get("brokers_sell") or []:
        net[r["netbs_broker_code"]] = net.get(r["netbs_broker_code"], 0) + float(r["sval"]) / 1e9
    return net or None


def action(plan: dict, last: float | None, eod_mode: str | None = None) -> str:
    if not plan or not last:
        return "NA"
    if last < plan["stop"]:
        return "BATAL"
    if last >= plan["tgt"]:
        return "TARGET"
    if last > plan["gap"]:
        return "KEJAR"
    if eod_mode == "KOREKSI":
        return "WAIT"
    if plan["e_lo"] <= last <= plan["e_hi"]:
        return "ENTRY"
    return "ENTRY_B" if last < plan["e_lo"] else "ANTRE"


class Live:
    def __init__(self, df: pd.DataFrame, wl_rows):
        self.wl_rows = wl_rows
        self.dates = sorted(df.Date.dt.strftime("%Y-%m-%d").unique())
        self.tickers = set(df.StockCode.unique())
        pv = kg.pivots(df)
        self.close = pv["close"]
        val20 = pv["val"].tail(20).mean()
        self.val20 = val20.to_dict()
        self.groups = kg.groups()
        uni = set(val20[val20 >= 20].index) | {c for v in self.groups.values() for c in v}
        self.universe = sorted(uni & self.tickers)
        self.cfg = fc.broker_cfg()
        self.retail = set(self.cfg.get("MMD_RETAIL", []))
        self.lock = threading.Lock()
        self.quotes: dict[str, dict] = {}
        self.index: dict = {}
        self.qdate: str | None = None
        self.qtime: str | None = None
        self.flow: dict[str, dict] = {}
        self.extra: dict[str, float] = {}
        self.single: dict[str, tuple[float, dict | None]] = {}
        self._wl: tuple[float, list] = (0.0, [])
        self._wl_lock = threading.Lock()
        self.eod_market: dict = {}
        self._tok: tuple[float, str | None] = (0.0, None)
        self.empty = 0
        self.poll_ok: float | None = None
        self.poll_err: str | None = None
        self._fday: tuple[str | None, dict] = (None, {})
        DIR.mkdir(parents=True, exist_ok=True)
        pf = DIR / "pins.json"
        self.pins: list[str] = json.loads(pf.read_text()) if pf.exists() else []
        today = dt.date.today().isoformat()
        ff = DIR / today / "flow.json"
        if ff.exists():
            try:
                self.flow = json.loads(ff.read_text())
            except ValueError:
                pass
        logging.getLogger("yfinance").setLevel(logging.CRITICAL)

    # ---------- util ----------
    def prev_close(self, sym: str, d: str) -> float | None:
        ds = [x for x in self.dates if x < d]
        if not ds or sym not in self.close:
            return None
        v = self.close[sym].get(pd.Timestamp(ds[-1]))
        return float(v) if v == v and v else None

    def is_live(self) -> bool:
        return bool(self.qdate and self.qdate > self.dates[-1])

    def token(self) -> str | None:
        ts, t = self._tok
        if time.time() - ts > 600:
            t = fc.sb_token()
            self._tok = (time.time(), t)
        return t

    def watch(self) -> list[dict]:
        """Pin user lebih dulu, lalu Pre-Market grade A/B urut skor; maks MAX_WL."""
        ts, rows = self._wl
        if not rows:
            self._wl_refresh(True)
        elif time.time() - ts > 300 and not self._wl_lock.locked():
            # data lama tetap dipakai; hitung ulang di latar belakang (cegah request menunggu)
            threading.Thread(target=self._wl_refresh, daemon=True).start()
        rows = self._wl[1]
        by = {r["code"]: r for r in rows}
        out = [{**by.get(c, {"code": c}), "pin": True} for c in self.pins]
        out += [r for r in rows if r["code"] not in self.pins]
        return out[:MAX_WL]

    def _wl_refresh(self, wait: bool = False) -> None:
        if not self._wl_lock.acquire(blocking=wait):
            return
        try:
            ts, rows = self._wl
            if time.time() - ts > 300 or not rows:
                pm = self.wl_rows()
                rows = [r for r in pm["rows"] if r["grade"] in ("A", "B")]
                self._wl = (time.time(), rows)
                self.eod_market = pm["market"]
        except Exception as e:  # noqa: BLE001
            print(f"[live] watchlist gagal: {e}", flush=True)
        finally:
            self._wl_lock.release()

    # ---------- Yahoo ----------
    @staticmethod
    def _bars(d: pd.DataFrame, day: dt.date | None = None) -> pd.DataFrame:
        d = d.dropna(subset=["Close"])
        return d[d.index.date == (day or d.index.date.max())] if len(d) else d

    def _quote(self, sym: str, b: pd.DataFrame, qd: str) -> dict | None:
        if b.empty:
            return None
        prev = self.prev_close(sym, qd)
        last = float(b.Close.iloc[-1])
        vol = b.Volume.fillna(0)
        hm = b.index.hour * 60 + b.index.minute
        reg = vol[(hm >= 9 * 60) & (hm < 15 * 60 + 50)]
        base = reg.iloc[:-1]
        vx = float(reg.iloc[-1] / base.mean()) if len(base) >= 6 and base.mean() > 0 else None
        value = float((b.Close * vol).sum()) / 1e9
        v20 = self.val20.get(sym)
        el = elapsed() if qd == dt.date.today().isoformat() else 1.0
        return {"last": last, "open": float(b.Open.iloc[0]), "high": float(b.High.max()), "low": float(b.Low.min()),
                "prev": prev, "chg": _f((last / prev - 1) * 100) if prev else None, "vol": float(vol.sum()),
                "value": _f(value, 2), "vol_x": _f(vx, 1),
                "pace": _f(value / (v20 * el), 2) if v20 and el > 0.02 else None}

    def poll_prices(self) -> None:
        import yfinance as yf
        syms = sorted(set(self.universe) | {r["code"] for r in self.watch()} | set(self.extra))
        # period="1d" kosong di awal sesi (Yahoo belum punya bar hari ini) → ambil 5d, pakai tanggal terbaru
        raw = yf.download([s + ".JK" for s in syms], period="5d", interval="5m", group_by="ticker",
                          progress=False, auto_adjust=False, threads=True)
        ix = yf.download("^JKSE", period="5d", interval="5m", progress=False, auto_adjust=False)
        if isinstance(ix.columns, pd.MultiIndex):
            ix.columns = ix.columns.get_level_values(0)
        ix = ix.dropna(subset=["Close"])
        if raw is None or raw.empty:
            print("[live] harga Yahoo kosong", flush=True)
            return
        day = raw.dropna(how="all").index.max().date()
        qd = day.isoformat()
        quotes = {}
        for s in syms:
            try:
                q = self._quote(s, self._bars(raw[s + ".JK"], day), qd)
            except KeyError:
                continue
            if q:
                quotes[s] = q
        index = {}
        if not ix.empty:
            days = sorted(set(ix.index.date))
            cur = ix[ix.index.date == days[-1]]
            prev = float(ix[ix.index.date == days[-2]].Close.iloc[-1]) if len(days) > 1 else None
            last = float(cur.Close.iloc[-1])
            index = {"last": _f(last), "prev": _f(prev), "chg": _f((last / prev - 1) * 100) if prev else None,
                     "series": [{"time": int(t.timestamp()) + 7 * 3600, "value": round(float(v), 2)}
                                for t, v in cur.Close.items()]}
        with self.lock:
            self.quotes, self.index, self.qdate = quotes, index, qd
            self.qtime = raw.dropna(how="all").index.max().strftime("%H:%M")
        print(f"[live] harga {len(quotes)} saham · {qd} {self.qtime}", flush=True)

    def quote(self, sym: str) -> dict | None:
        q = self.quotes.get(sym)
        if q is None:
            ts, q = self.single.get(sym, (0.0, None))
            if time.time() - ts > 120:
                import yfinance as yf
                try:
                    d = yf.download(sym + ".JK", period="5d", interval="5m", progress=False, auto_adjust=False)
                    if isinstance(d.columns, pd.MultiIndex):
                        d.columns = d.columns.get_level_values(0)
                    b = self._bars(d)
                    q = self._quote(sym, b, b.index.max().date().isoformat()) if len(b) else None
                    if q:
                        q["date"] = b.index.max().date().isoformat()
                except Exception:  # noqa: BLE001
                    q = None
                self.single[sym] = (time.time(), q)
        if q is None:
            return None
        d = q.get("date") or self.qdate
        return {**q, "date": d, "time": self.qtime, "live": bool(d and d > self.dates[-1])}

    # ---------- Stockbit ----------
    def touch(self, sym: str) -> None:
        if sym in self.tickers:
            self.extra[sym] = time.time()

    def _queue(self) -> list[str]:
        now = time.time()
        self.extra = {s: t for s, t in self.extra.items() if now - t < 600}
        ex = sorted(self.extra, key=lambda s: -self.extra[s])[:4]
        return list(dict.fromkeys(ex + [r["code"] for r in self.watch()]))

    def _groups(self, net: dict[str, float]) -> dict[str, float]:
        return {g: round(sum(net.get(c, 0) for c in self.cfg[g]), 3) for g in fc.GROUPS}

    def poll_flow_one(self) -> str | None:
        tok = self.token()
        q = self._queue()
        if not tok:
            self.poll_err = "token Stockbit tidak tersedia / kedaluwarsa"
            return None
        if not q:
            return None
        today = dt.date.today().isoformat()
        sym = min(q, key=lambda s: (self.flow.get(s, {}).get("ts", 0) if self.flow.get(s, {}).get("date") == today else 0))
        net = sb_today(tok, sym, today)
        if not net:
            self.empty += 1
            if self.empty >= EMPTY_MAX:
                self.poll_err = f"Stockbit belum memberi data broker ({self.empty}× kosong berturut-turut)"
            return None
        self.empty = 0
        self.poll_ok, self.poll_err = time.time(), None
        now = dt.datetime.now()
        g = self._groups(net)
        fco, ret = g["FOREIGN_CO"], g["KORBAN"] + g["BATALION_XL"]
        old = self.flow.get(sym) if self.flow.get(sym, {}).get("date") == today else None
        hist = (old or {}).get("hist", []) + [{"t": now.strftime("%H:%M"), "fco": fco, "ret": round(ret, 3)}]
        flip = (old or {}).get("flip")
        if old and (old["fco"] > 0) != (fco > 0) and abs(fco - old["fco"]) >= FLIP_MIN:
            flip = {"t": now.strftime("%H:%M"), "dir": "masuk" if fco > 0 else "keluar", "from": old["fco"], "to": fco}
        m = now.hour * 60 + now.minute
        s2 = _sessions(now.date())[1][0]
        s1 = {"fco": fco, "ret": round(ret, 3)} if m < s2 else (old or {}).get("s1")
        rec = {"date": today, "ts": time.time(), "t": now.strftime("%H:%M"), "net": {k: round(v, 4) for k, v in net.items()},
               "g": g, "fco": fco, "ret": round(ret, 3), "v": pm_verdict(fco, ret),
               "mmd": mmd.classify(net, self.retail), "hist": hist[-40:], "flip": flip, "s1": s1}
        with self.lock:
            self.flow[sym] = rec
        d = DIR / today
        d.mkdir(parents=True, exist_ok=True)
        (d / "flow.json").write_text(json.dumps(self.flow))
        return sym

    def _flow_rec(self, sym: str, d: str) -> dict | None:
        """Rekaman intraday tanggal d: memori, lalu DIR/d/flow.json (tahan restart/deploy setelah tengah malam)."""
        f = self.flow.get(sym)
        if f and f.get("date") == d:
            return f
        if self._fday[0] != d:
            ff = DIR / d / "flow.json"
            try:
                data = json.loads(ff.read_text()) if ff.exists() else {}
            except ValueError:
                data = {}
            self._fday = (d, data)
        f = self._fday[1].get(sym)
        return f if f and f.get("date") == d else None

    def flow_today(self, sym: str) -> dict | None:
        """Total/vonis/MMD dari cache broker EOD bila sudah ada (setelah 16:15), S1/tren/flip dari rekaman intraday."""
        d = self.qdate or dt.date.today().isoformat()
        f = self._flow_rec(sym, d)
        net = fc._cached(sym, d)
        if not net:
            return {**f, "src": "live"} if f else None
        g = self._groups(net)
        fco, ret = g["FOREIGN_CO"], round(g["KORBAN"] + g["BATALION_XL"], 3)
        rec = {"date": d, "t": "EOD", "src": "eod", "net": net, "g": g, "fco": fco, "ret": ret,
               "v": pm_verdict(fco, ret), "mmd": mmd.classify(net, self.retail), "hist": [], "flip": None, "s1": None}
        if f:
            rec.update({"src": "eod+live", "t_live": f["t"], "flip": f.get("flip"), "s1": f.get("s1"),
                        "hist": f.get("hist", []) + [{"t": "EOD", "fco": fco, "ret": ret}]})
        return rec

    # ---------- loops ----------
    def run(self) -> None:
        def prices():
            first = True
            while True:
                if first or active():
                    try:
                        self.poll_prices()
                    except Exception as e:  # noqa: BLE001
                        print(f"[live] harga gagal: {e}", flush=True)
                    first = False
                time.sleep(PRICE_EVERY if active() else 60)

        def flows():
            time.sleep(30)
            while True:
                if active():
                    try:
                        self.poll_flow_one()
                    except Exception as e:  # noqa: BLE001
                        self.poll_err = f"poll gagal: {e}"
                        print(f"[live] flow gagal: {e}", flush=True)
                    if self.empty >= EMPTY_MAX:
                        print(f"[live] Stockbit belum memberi broker hari ini ({self.empty}× kosong) — jeda {EMPTY_WAIT // 60} menit",
                              flush=True)
                        self.empty = 0
                        time.sleep(EMPTY_WAIT)
                    time.sleep(FLOW_EVERY)
                else:
                    time.sleep(60)

        threading.Thread(target=prices, daemon=True).start()
        threading.Thread(target=flows, daemon=True).start()

    # ---------- API ----------
    def pin(self, sym: str) -> list[str]:
        if sym in self.pins:
            self.pins.remove(sym)
        elif sym in self.tickers and len(self.pins) < MAX_WL:
            self.pins.insert(0, sym)
        (DIR / "pins.json").write_text(json.dumps(self.pins))
        self._wl = (0.0, self._wl[1])
        return self.pins

    def meta(self) -> dict:
        return {"date": self.qdate, "time": self.qtime, "live": self.is_live(), "active": active(),
                "eod": self.dates[-1],
                "elapsed": _f((elapsed() if self.qdate == dt.date.today().isoformat() else 1.0) * 100, 0)}

    def pulse(self) -> dict:
        wl = self.watch()
        fl = [f for r in wl if (f := self.flow_today(r["code"]))]
        return {**self.market(),
                "wl_flow": {"n": len(fl), "of": len(wl), "eod": sum(f["src"] != "live" for f in fl),
                            "fco": _f(sum(f["fco"] for f in fl), 2), "ret": _f(sum(f["ret"] for f in fl), 2)}}

    def market(self) -> dict:
        """Kondisi pasar intraday (tanpa watchlist): IHSG 5m, breadth, mode, heatmap grup, movers."""
        qs = self.quotes
        ch = {s: q["chg"] for s, q in qs.items() if q["chg"] is not None}
        up, dn = sum(v > 0 for v in ch.values()), sum(v < 0 for v in ch.values())
        ic = self.index.get("chg")
        c1, c2 = ic is not None and ic <= MODE_IHSG, dn >= MODE_BREADTH * max(up, 1)
        mode, size = ("RISK-OFF", 50) if c1 and c2 else ("HATI-HATI", 75) if c1 or c2 else ("RISK-ON", 100)
        grs = []
        for g, mem in self.groups.items():
            v = [ch[c] for c in mem if c in ch]
            if not v:
                continue
            val = sum(qs[c]["value"] or 0 for c in mem if c in qs)
            v20 = sum(self.val20.get(c, 0) for c in mem if c in qs)
            el = elapsed() if self.qdate == dt.date.today().isoformat() else 1.0
            grs.append({"g": g, "chg": _f(sum(v) / len(v)), "n": len(v), "up": sum(x > 0 for x in v),
                        "dn": sum(x < 0 for x in v), "value": _f(val, 1),
                        "pace": _f(val / (v20 * el), 2) if v20 and el > 0.02 else None,
                        "lead": max((c for c in mem if c in ch), key=lambda c: ch[c])})
        grs.sort(key=lambda x: -x["chg"])
        liq = [s for s in ch if (qs[s]["value"] or 0) >= 1]
        mv = lambda s: {"code": s, "chg": ch[s], "last": qs[s]["last"], "value": qs[s]["value"],  # noqa: E731
                        "vol_x": qs[s]["vol_x"], "pace": qs[s]["pace"]}
        return {**self.meta(), "index": self.index,
                "breadth": {"up": up, "dn": dn, "flat": len(ch) - up - dn, "n": len(ch)},
                "mode": {"mode": mode, "size": size, "ihsg": c1, "breadth": c2},
                "groups": grs,
                "gain": [mv(s) for s in sorted(liq, key=lambda s: -ch[s])[:10]],
                "lose": [mv(s) for s in sorted(liq, key=lambda s: ch[s])[:10]],
                "spike": [mv(s) for s in sorted((s for s in liq if (qs[s]["vol_x"] or 0) >= SPIKE_X),
                                               key=lambda s: -qs[s]["vol_x"])[:10]]}

    def monitor(self) -> dict:
        rows = []
        wl = self.watch()
        em = self.eod_market
        for r in wl:
            c = r["code"]
            q = self.quote(c) if r.get("pin") else self.quotes.get(c)
            last = q["last"] if q else None
            f = self.flow_today(c)
            rows.append({"code": c, "grade": r.get("grade"), "score": r.get("score"), "pin": bool(r.get("pin")),
                         "plan": r.get("plan"), "close": r.get("close") or (q or {}).get("prev"),
                         "last": last, "chg": (q or {}).get("chg"), "high": (q or {}).get("high"), "low": (q or {}).get("low"),
                         "vol_x": (q or {}).get("vol_x"), "pace": (q or {}).get("pace"),
                         "act": action(r.get("plan"), last, em.get("mode")),
                         "flow": {k: f[k] for k in ("fco", "ret", "v", "t", "flip", "src")} if f else None})
        return {**self.meta(), "pins": self.pins, "max": MAX_WL, "rows": rows,
                "eod_market": {k: em.get(k) for k in ("mode", "mkt20", "corr")}}

    def flows(self) -> dict:
        out = []
        for r in self.watch():
            c = r["code"]
            f = self.flow_today(c)
            s2 = None
            if f and f.get("s1") and (f["src"] != "live" or f["t"] >= "13:30"):
                s2 = {"fco": round(f["fco"] - f["s1"]["fco"], 3), "ret": round(f["ret"] - f["s1"]["ret"], 3)}
            out.append({"code": c, "grade": r.get("grade"), "pin": bool(r.get("pin")),
                        "flow": {k: v for k, v in f.items() if k != "net"} if f else None, "s2": s2,
                        "top_buy": sorted(f["net"], key=lambda k: -f["net"][k])[:3] if f else [],
                        "top_sell": sorted(f["net"], key=lambda k: f["net"][k])[:3] if f else []})
        poll = {"ok": dt.datetime.fromtimestamp(self.poll_ok).strftime("%Y-%m-%d %H:%M") if self.poll_ok else None,
                "err": self.poll_err}
        return {**self.meta(), "rows": out, "every": FLOW_EVERY, "poll": poll}

    def overlay(self, sym: str) -> dict:
        self.touch(sym)
        q = self.quote(sym)
        f = self.flow_today(sym)
        return {**self.meta(), "quote": q, "flow": {"g": f["g"], "t": f["t"], "v": f["v"], "fco": f["fco"],
                                                    "ret": f["ret"]} if f else None}


def pm_verdict(fco: float, ret: float) -> str:
    return "AKUMULASI" if fco > 0 > ret else "DISTRIBUSI" if fco < 0 < ret else "RAMAI" if fco > 0 else "PANIK"
