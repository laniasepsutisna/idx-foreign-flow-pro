"""MM Detector Pro (versi lokal): Buyer x Seller, Retail Action, Broker Pengendali dari broker summary Stockbit.

Data per hari per broker (net Rp miliar) memakai cache yang sama dengan ff_charts.broker_daily
(data/broker/{SYM}/{tanggal}.json). Perhitungan periode dilakukan di browser
(templates/mmd.html) supaya rentang tanggal bisa dipilih interaktif.

Explorer Bandarmologi (templates/mmd_explorer.html) memakai 1 request rentang per saham
(cache data/broker_range/{from}_{to}/{SYM}.json) dan versi Python dari klasifikasi yang sama.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

import ff_charts as fc
import thresholds as TH

DAYS = 250
LV = ["Undetected", "Small", "Normal", "Big", "Massive"]
TH_MAIN, TH_RET = TH.MMD_TH_MAIN, TH.MMD_TH_RET
TIERS = {"low": (0, 5), "mid": (5, 100), "high": (100, float("inf"))}


def _final(d: str) -> bool:
    now = dt.datetime.now()
    return d < now.date().isoformat() or now.hour * 60 + now.minute >= 16 * 60 + 15


def broker_nets(sym: str, dates: list[str]) -> dict[str, dict[str, float]] | None:
    token = fc.sb_token()
    if not token:
        return None
    folder = fc.CACHE / "broker" / sym
    folder.mkdir(parents=True, exist_ok=True)

    def one(d):
        f = folder / f"{d}.json"
        if f.exists() and (cached := json.loads(f.read_text())):
            return d, cached
        net = fc.sb_net(token, sym, d, d) or None
        if net and _final(d):
            f.write_text(json.dumps(net))
        return d, net

    with ThreadPoolExecutor(3) as ex:
        res = dict(ex.map(one, dates))
    for d in [d for d in dates if res.get(d) is None]:
        time.sleep(0.4)
        res[d] = one(d)[1]
    out = {d: {k: round(v, 4) for k, v in net.items()} for d in dates if (net := res.get(d))}
    return out or None


def mmd_data(df: pd.DataFrame, sym: str, nets: dict | None) -> dict:
    g = df[df.StockCode == sym].sort_values("Date").reset_index(drop=True)
    if len(g) < 10:
        sys.exit(f"Data {sym} kurang ({len(g)} hari)")
    dates = [d.strftime("%Y-%m-%d") for d in g.Date]
    prev = g.Close.shift(1).fillna(g.Close)
    if "Previous" in g:
        prev = g.Previous.where(g.Previous > 0).fillna(prev)
    op = (g.OpenPrice.where(g.OpenPrice > 0).fillna(prev) if "OpenPrice" in g else prev).clip(lower=g.Low, upper=g.High)
    cfg = fc.broker_cfg()
    m = fc.wh_metrics(g)
    return {
        "sym": sym, "asof": dates[-1],
        "candles": [{"time": d, "open": float(o), "high": float(h), "low": float(l), "close": float(c)}
                    for d, o, h, l, c in zip(dates, op, g.High, g.Low, g.Close)],
        "vol": [{"time": d, "value": round(float(v) / 1e6, 2)} for d, v in zip(dates, g.Volume)],
        "value": {d: round(float(v) / 1e9, 3) for d, v in zip(dates, g.Value)},
        "nf": {d: round(float(v), 2) for d, v in zip(dates, g.nf)},
        "fp20": round(m["fp20"], 1),
        "fbs5": round(m["fbs5"], 1),
        "nets": nets or {},
        "th": {"main": TH_MAIN, "ret": TH_RET},
        "gate": fc.cicil_gate(g),
        "fund": fc.fund_data(sym, fetch=False),
        "groups": {"retail": sorted(cfg.get("MMD_RETAIL", [])), "semi": sorted(cfg.get("SEMI_RITEL", [])),
                   "foreign": sorted(cfg.get("FOREIGN", [])), "partner": sorted(cfg.get("PARTNER", []))},
    }


# ---------- klasifikasi periode (mirror compute() di mmd.html) ----------
def level(p: float, th: list[int]) -> int:
    lv = sum(abs(p) >= t for t in th)
    return lv * (1 if p > 0 else -1) if lv else 0


def classify(net: dict[str, float], retail: set[str], daily: list[dict[str, float]] | None = None) -> dict:
    """daily = net broker per hari dalam periode; tanpa itu Broker Pengendali diaproksimasi (top-5 |net| non-ritel)."""
    denom = sum(max(0.0, v) for v in net.values()) or 1.0
    pct = lambda v: v / denom * 100  # noqa: E731
    buyers = sorted((c for c in net if net[c] > 0), key=lambda c: -net[c])
    sellers = sorted((c for c in net if net[c] < 0), key=lambda c: net[c])
    bxs = sum(pct(sum(net[c] for c in buyers[:n]) + sum(net[c] for c in sellers[:n])) for n in (3, 5, 10)) / 3
    if daily:
        top: dict[str, int] = {}
        for n in daily:
            s = sorted(n, key=lambda c: -n[c])
            for c in s[:3] + s[-3:]:
                top[c] = top.get(c, 0) + 1
        need = max(1, math.ceil(len(daily) * .3))
        ctl = sorted((c for c in net if c not in retail and top.get(c, 0) >= need), key=lambda c: -abs(net[c]))[:6]
    else:
        ctl = sorted((c for c in net if c not in retail), key=lambda c: -abs(net[c]))[:5]
    ctl_pct, ret_pct = pct(sum(net[c] for c in ctl)), pct(sum(net.get(c, 0) for c in retail))
    lb, lp, lr = level(bxs, TH_MAIN), level(ctl_pct, TH_MAIN), level(ret_pct, TH_RET)
    m = (lb + lp - lr) / 3
    lres = 0 if abs(m) < .5 else (1 if m > 0 else -1) * min(4, math.ceil(abs(m) - 1e-9))
    return {"bxs": round(bxs, 1), "ctl": round(ctl_pct, 1), "ret": round(ret_pct, 1),
            "lB": lb, "lP": lp, "lR": lr, "lRes": lres, "mixed": is_mixed(lb, lp), "top": buyers[:3],
            "denom": round(denom, 3), "exact": bool(daily)}


def is_mixed(lb: int, lp: int) -> bool:
    """Buyer×Seller dan Broker Pengendali sama-sama terdeteksi tapi berlawanan arah."""
    return lb * lp < 0


def range_net(token: str, sym: str, a: str, b: str, days: list[str], tries: int = 1) -> dict[str, float] | None:
    f = fc.CACHE / "broker_range" / f"{a}_{b}" / f"{sym}.json"
    if f.exists():
        return json.loads(f.read_text()) or None
    daily = [fc._cached(sym, d) for d in days]
    if days and all(daily):
        net: dict[str, float] = {}
        for n in daily:
            for k, v in n.items():
                net[k] = net.get(k, 0) + v
        return net
    net = fc.sb_net(token, sym, a, b, tries)
    if net and _final(b):
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({k: round(v, 4) for k, v in net.items()}))
    return net


# ---------- Explorer Bandarmologi ----------
ADV = {  # id: (label, window, filter harga, syarat result)
    "side5": ("Sideways 5 Hari disertai Akumulasi", 5, "side", "acc"),
    "side10": ("Sideways 10 Hari disertai Akumulasi", 10, "side", "acc"),
    "down5": ("Harga Turun 5 Hari tapi Akumulasi", 5, "down", "acc"),
    "down10": ("Harga Turun 10 Hari tapi Akumulasi", 10, "down", "acc"),
    "up5": ("Harga Naik 5 Hari disertai Distribusi", 5, "up", "dist"),
    "up10": ("Harga Naik 10 Hari disertai Distribusi", 10, "up", "dist"),
    "brk": ("Breakout High 20 Hari disertai Akumulasi 5 Hari", 5, "brk", "acc"),
}


class Explorer:
    def __init__(self, df: pd.DataFrame):
        self.dates = sorted(df.Date.dt.strftime("%Y-%m-%d").unique())
        self.px = {s: g.assign(d=g.Date.dt.strftime("%Y-%m-%d")).set_index("d")[["OpenPrice", "High", "Low", "Close", "Value"]]
                   for s, g in df.sort_values("Date").groupby("StockCode")}
        cfg = fc.broker_cfg()
        self.retail, self.foreign = set(cfg.get("MMD_RETAIL", [])), sorted(cfg.get("FOREIGN", []))
        self.jobs: dict[str, dict] = {}
        self.lock = threading.Lock()

    def meta(self) -> dict:
        return {"asof": self.dates[-1], "dates": self.dates[-DAYS:], "foreign": self.foreign,
                "adv": {k: v[0] for k, v in ADV.items()}}

    def _universe(self, tier: str, b: str) -> list[str]:
        lo, hi = TIERS.get(tier, TIERS["mid"])
        out = []
        for s, g in self.px.items():
            w = g.loc[:b].tail(20)
            if len(w) >= 10 and lo <= w.Value.mean() / 1e9 < hi:
                out.append(s)
        return out

    def _row(self, s: str, a: str, b: str) -> dict:
        g = self.px[s]
        w, prev = g.loc[a:b], g.loc[:a].iloc[:-1] if a in g.index else g.loc[:a]
        base = prev.Close.iloc[-1] if len(prev) else w.Close.iloc[0]
        last = g.loc[:b].tail(10)
        op = last.OpenPrice.where(last.OpenPrice > 0).fillna(last.Close.shift(1)).fillna(last.Close)
        return {"code": s, "chg": round(float((w.Close.iloc[-1] / base - 1) * 100), 2) if base else 0,
                "value": round(float(w.Value.iloc[-1] / 1e9), 2), "pval": round(float(w.Value.sum() / 1e9), 2),
                "spark": [[float(o), float(h), float(lo), float(c)] for o, h, lo, c in zip(op, last.High, last.Low, last.Close)]}

    def _price_ok(self, s: str, kind: str, a: str, b: str) -> bool:
        g = self.px[s]
        w = g.loc[a:b]
        if len(w) < 3:
            return False
        r = self._row(s, a, b)["chg"]
        k = 1.25 if len(w) >= 10 else 1.0
        if kind == "side":
            return (w.High.max() / w.Low.min() - 1) * 100 <= 6 * k and abs(r) <= 3 * k
        if kind == "down":
            return r <= -3 * k
        if kind == "up":
            return r >= 3 * k
        if kind == "brk":
            before = g.loc[:b].iloc[:-1].tail(20)
            return len(before) >= 15 and w.Close.iloc[-1] > before.High.max()
        return True

    def start(self, p: dict[str, str]) -> dict:
        key = json.dumps(p, sort_keys=True)
        with self.lock:
            now = time.time()
            for k in [k for k, v in self.jobs.items() if v["state"] != "running" and now - v["ts"] > 3600]:
                del self.jobs[k]
            j = self.jobs.get(key)
            age = time.time() - j["ts"] if j else 0
            if j and (j["state"] == "running" or (j["state"] == "done" and age < (600 if j.get("failed") else 1800))):
                return j
            j = self.jobs[key] = {"state": "running", "done": 0, "total": 0, "rows": [], "ts": time.time()}
        threading.Thread(target=self._run, args=(p, j), daemon=True).start()
        return j

    def _run(self, p: dict[str, str], j: dict) -> None:
        try:
            token = fc.sb_token()
            if not token:
                raise RuntimeError("Token Stockbit tidak tersedia — jalankan stockbit_auth.py login")
            mode, tier = p.get("mode", "normal"), p.get("tier", "mid")
            b = max((d for d in self.dates if d <= p.get("to", self.dates[-1])), default=self.dates[-1])
            if mode == "advanced":
                label, win, kind, need = ADV[p.get("cond", "side5")]
                a = self.dates[max(0, self.dates.index(b) - win + 1)]
                uni = [s for s in self._universe(tier, b) if self._price_ok(s, kind, a, b)]
            else:
                a = min((d for d in self.dates if d >= p.get("from", b)), default=b)
                uni, need = self._universe(tier, b), None
            brokers = {x.strip().upper() for x in p.get("brokers", "").split(",") if x.strip()} or set(self.foreign)
            j.update(total=len(uni), a=a, b=b)

            days = [d for d in self.dates if a <= d <= b]
            nets: dict[str, dict | None] = {}
            empty = [0]

            def fetch(s):
                if empty[0] < 6:
                    nets[s] = range_net(token, s, a, b, days)
                    empty[0] = 0 if nets[s] else empty[0] + 1
                j["done"] += 1

            with ThreadPoolExecutor(2) as ex:
                list(ex.map(fetch, uni))
            empty[0] = 0
            for s in [s for s in uni if not nets.get(s)]:
                if empty[0] >= 3:
                    break
                time.sleep(1)
                nets[s] = range_net(token, s, a, b, days, tries=2)
                empty[0] = 0 if nets[s] else empty[0] + 1

            def one(s):
                net = nets.get(s)
                if not net:
                    return None
                daily = [fc._cached(s, d) for d in days]
                r = {**self._row(s, a, b), **classify(net, self.retail, daily if days and all(daily) else None)}
                if mode == "bigplayer":
                    r["bp"] = round(sum(net.get(c, 0) for c in brokers), 3)
                    r["bpPct"] = round(r["bp"] / r["pval"] * 100, 2) if r["pval"] else 0
                    r["bpTop"] = sorted(((c, round(net[c], 3)) for c in brokers if c in net), key=lambda x: -abs(x[1]))[:3]
                return r

            rows = [r for r in map(one, uni) if r]
            j["failed"] = sum(1 for s in uni if not nets.get(s))
            if need == "acc":
                rows = [r for r in rows if r["lRes"] > 0]
            elif need == "dist":
                rows = [r for r in rows if r["lRes"] < 0]
            j.update(state="done", rows=rows, ts=time.time())
        except Exception as e:  # noqa: BLE001
            j.update(state="error", error=str(e), ts=time.time())
