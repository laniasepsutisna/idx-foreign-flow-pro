"""Portofolio: buku transaksi per akun (SQLite) → posisi metode harga rata-rata, P&L, XIRR, kurva nilai vs IHSG.

Semua angka dihitung di sini dari buku transaksi; halaman /portfolio hanya membaca objek hasil.
"""
from __future__ import annotations

import datetime as dt
import math
import re
import sqlite3
import threading
from collections import defaultdict
from contextlib import closing
from pathlib import Path

import pandas as pd

import thresholds as TH

SIDE_RANK = {"BUY": 0, "SELL": 1}
_INV_BAD = re.compile(r"[\x00-\x1f<>\"`]")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def account_name(user: str) -> str:
    return TH.PF_ACCOUNT_NAMES.get(user, user)


def default_fee(side: str, gross: float) -> float:
    return round(gross * (TH.PF_FEE_BUY if side == "BUY" else TH.PF_FEE_SELL), 2)


def _order(t: dict):
    return t["date"], SIDE_RANK[t["side"]], t["id"]


def tx_display_order(rows: list[dict], wl: list[str] | None) -> list[dict]:
    """Urutan tampilan riwayat: watchlist live (pin + grade A/B) lalu terbaru per saham; tanpa wl = terbaru global."""
    if not rows:
        return []
    if not wl:
        return rows[::-1]
    rank = {c: i for i, c in enumerate(wl)}
    tail = len(wl)
    return sorted(rows, key=lambda t: (rank.get(t["ticker"], tail), -int(t["date"].replace("-", "")), -t["id"]))


def replay(txs: list[dict]) -> dict:
    """Putar ulang transaksi kronologis per (investor, ticker); transaksi di tanggal sama: BUY dulu, lalu urutan input.

    Harga rata-rata (metode average): jual tidak mengubah harga rata-rata sisa lot. Raise ValueError bila jual > kepemilikan.
    """
    pos: dict[tuple, dict] = {}
    rows = []
    for t in sorted(txs, key=_order):
        k = (t["investor"], t["ticker"])
        p = pos.get(k)
        if p is None:
            p = pos[k] = {"investor": k[0], "ticker": k[1], "shares": 0, "cost": 0.0, "cost_net": 0.0, "realized": 0.0,
                          "sold_cost": 0.0, "first": t["date"], "last_date": t["date"], "n": 0, "flows": []}
        q = int(t["lots"]) * TH.PF_LOT
        gross = q * float(t["price"])
        fee = float(t["fee"])
        real = None
        if t["side"] == "BUY":
            if p["shares"] == 0:
                p["first"] = t["date"]
            p["shares"] += q
            p["cost"] += gross
            p["cost_net"] += gross + fee
            p["flows"].append((t["date"], -(gross + fee)))
        else:
            if q > p["shares"]:
                raise ValueError(f"{t['ticker']} ({t['investor']}) {t['date']}: jual {t['lots']} lot melebihi "
                                 f"kepemilikan {p['shares'] // TH.PF_LOT} lot pada tanggal itu")
            frac = q / p["shares"]
            basis = p["cost_net"] * frac
            real = gross - fee - basis
            p["realized"] += real
            p["sold_cost"] += basis
            p["cost"] -= p["cost"] * frac
            p["cost_net"] -= basis
            p["shares"] -= q
            if p["shares"] == 0:
                p["cost"] = p["cost_net"] = 0.0
            p["flows"].append((t["date"], gross - fee))
        p["n"] += 1
        p["last_date"] = t["date"]
        rows.append({**t, "gross": gross, "realized": real, "lots_after": p["shares"] // TH.PF_LOT,
                     "avg_after": p["cost"] / p["shares"] if p["shares"] else None})
    return {"pos": pos, "rows": rows}


def xirr(flows: list[tuple[str, float]]) -> float | None:
    """Return tahunan (%) yang membuat NPV arus kas = 0. None bila rentang < PF_XIRR_MIN_DAYS atau tidak terdefinisi."""
    if not any(a < 0 for _, a in flows) or not any(a > 0 for _, a in flows):
        return None
    d0 = dt.date.fromisoformat(min(d for d, _ in flows))
    ts = [((dt.date.fromisoformat(d) - d0).days / 365.0, a) for d, a in flows]
    if max(t for t, _ in ts) * 365 < TH.PF_XIRR_MIN_DAYS:
        return None

    def npv(r: float) -> float:
        return sum(a / (1 + r) ** t for t, a in ts)

    lo, hi = -0.9999, 10.0
    flo, fhi = npv(lo), npv(hi)
    if flo * fhi > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        fm = npv(mid)
        if flo * fm <= 0:
            hi = mid
        else:
            lo, flo = mid, fm
    return (lo + hi) / 2 * 100


def summary(txs: list[dict], last: dict[str, tuple[str, float]], asof: str, wl_order: list[str] | None = None) -> dict:
    """Posisi terbuka/tertutup, KPI, dan riwayat. last = {ticker: (tanggal, close terakhir)}."""
    r = replay(txs)
    opens, closed, flows = [], [], []
    for p in r["pos"].values():
        flows += p["flows"]
        base = {"investor": p["investor"], "ticker": p["ticker"], "realized": p["realized"], "first": p["first"],
                "n": p["n"]}
        if not p["shares"]:
            closed.append({**base, "last_date": p["last_date"],
                           "realized_pct": p["realized"] / p["sold_cost"] * 100 if p["sold_cost"] else None})
            continue
        d, px = last.get(p["ticker"], (None, None))
        if px is None:
            px = p["cost"] / p["shares"]
        mv = p["shares"] * px
        un = mv - p["cost_net"]
        opens.append({**base, "lots": p["shares"] // TH.PF_LOT, "shares": p["shares"], "avg": p["cost"] / p["shares"],
                      "bep": p["cost_net"] / p["shares"], "cost": p["cost_net"], "last": px, "px_date": d, "mv": mv,
                      "unreal": un, "unreal_pct": un / p["cost_net"] * 100 if p["cost_net"] else None,
                      "xirr": xirr(p["flows"] + [(asof, mv)])})
    mv = sum(o["mv"] for o in opens)
    cost = sum(o["cost"] for o in opens)
    for o in opens:
        o["weight"] = o["mv"] / mv * 100 if mv else 0.0
    opens.sort(key=lambda o: -o["mv"])
    closed.sort(key=lambda c: c["last_date"], reverse=True)
    unreal = mv - cost
    realized = sum(p["realized"] for p in r["pos"].values())
    buys = -sum(a for _, a in flows if a < 0)
    sells = sum(a for _, a in flows if a > 0)
    kpi = {"mv": mv, "cost": cost, "unreal": unreal, "unreal_pct": unreal / cost * 100 if cost else None,
           "realized": realized, "pnl": unreal + realized, "buys": buys, "sells": sells,
           "pnl_pct": (unreal + realized) / buys * 100 if buys else None,
           "xirr": xirr(flows + ([(asof, mv)] if mv else [])), "n_open": len(opens), "n_closed": len(closed),
           "n_tx": len(r["rows"])}
    tx_out = tx_display_order(r["rows"], wl_order if TH.PF_TX_WL_SORT else None)
    return {"asof": asof, "kpi": kpi, "positions": opens, "closed": closed, "tx": tx_out,
            "wl_order": wl_order or []}


def curve(txs: list[dict], closes: dict[str, dict[str, float]], dates: list[str], jkse: dict[str, float]) -> dict:
    """Nilai pasar harian + indeks TWR (basis 100) vs IHSG. CF = beli (+fee) − jual (−fee) pada hari itu:
    r_hari = (V_hari − CF) ÷ V_kemarin; bila V_kemarin = 0 (masuk pertama / masuk lagi) r_hari = V_hari ÷ CF − 1.
    Transaksi sebelum awal data harga digabung ke hari pertama."""
    stx = sorted(txs, key=_order)
    if not stx or not dates:
        return {"pts": [], "twr": None, "ihsg": None, "start": None}
    start = max(stx[0]["date"], dates[0])
    ds = [d for d in dates if d >= start]
    if not ds:
        return {"pts": [], "twr": None, "ihsg": None, "start": None}
    shares: dict[str, int] = defaultdict(int)
    px: dict[str, float] = {}
    i, prev, idx, pts = 0, 0.0, 1.0, []
    j0 = next((jkse[d] for d in ds if d in jkse), None)
    for d in ds:
        cf = 0.0
        while i < len(stx) and stx[i]["date"] <= d:
            t = stx[i]
            q = int(t["lots"]) * TH.PF_LOT
            g = q * float(t["price"])
            if t["side"] == "BUY":
                shares[t["ticker"]] += q
                cf += g + float(t["fee"])
            else:
                shares[t["ticker"]] -= q
                cf -= g - float(t["fee"])
            px.setdefault(t["ticker"], float(t["price"]))
            i += 1
        for tk in shares:
            c = closes.get(tk, {}).get(d)
            if c is not None and not math.isnan(c):
                px[tk] = c
        v = sum(n * px.get(tk, 0.0) for tk, n in shares.items())
        if prev > 0:
            idx *= max(v - cf, 0.0) / prev
        elif cf > 0:
            idx *= v / cf
        prev = v
        pts.append({"time": d, "v": v, "idx": idx * 100,
                    "ihsg": jkse[d] / j0 * 100 if j0 and d in jkse else None})
    last_j = next((p["ihsg"] for p in reversed(pts) if p["ihsg"] is not None), None)
    return {"pts": pts, "twr": (idx - 1) * 100, "ihsg": last_j - 100 if last_j is not None else None, "start": ds[0]}


def ticker_hist(txs: list[dict], ohlc: list[dict], pad: int = 20) -> dict:
    """Candle sejak (transaksi pertama − pad hari bursa), penanda BUY/SELL, dan garis harga rata-rata (bertangga)."""
    rows = replay(txs)["rows"]
    if not rows:
        return {"candles": [], "marks": [], "avg": [], "rows": []}
    i0 = next((k for k, c in enumerate(ohlc) if c["time"] >= rows[0]["date"]), len(ohlc))
    candles = ohlc[max(0, i0 - pad):]
    avg, k, cur, on = [], 0, None, False
    for c in candles:
        while k < len(rows) and rows[k]["date"] <= c["time"]:
            cur, on = rows[k]["avg_after"], True
            k += 1
        if on:
            avg.append({"time": c["time"], "value": cur} if cur is not None else {"time": c["time"]})
    times = [c["time"] for c in candles]

    def bar(d: str) -> str:
        return next((t for t in times if t >= d), d)

    marks = [{"time": bar(x["date"]), "date": x["date"], "side": x["side"], "lots": x["lots"], "price": x["price"]}
             for x in rows]
    return {"candles": candles, "marks": marks, "avg": avg, "rows": rows[::-1]}


def clean(body: dict, tickers: set[str], today: str) -> dict:
    """Validasi input form → transaksi bersih. ValueError berisi pesan untuk pengguna."""
    inv = " ".join(str(body.get("investor", "")).split())
    if not 1 <= len(inv) <= 60 or _INV_BAD.search(inv):
        raise ValueError("Nama investor wajib diisi (1–60 karakter, tanpa < > \" `).")
    tk = str(body.get("ticker", "")).strip().upper()
    if tk not in tickers:
        raise ValueError(f"Kode saham {tk[:12] or '(kosong)'} tidak ada di data IDX.")
    side = str(body.get("side", "")).upper()
    if side not in SIDE_RANK:
        raise ValueError("Jenis transaksi harus BUY atau SELL.")
    d = str(body.get("date", ""))
    if not _DATE.fullmatch(d):
        raise ValueError("Tanggal tidak valid (format YYYY-MM-DD).")
    try:
        dt.date.fromisoformat(d)
    except ValueError:
        raise ValueError("Tanggal tidak valid.") from None
    if not TH.PF_MIN_DATE <= d <= today:
        raise ValueError(f"Tanggal harus antara {TH.PF_MIN_DATE} dan hari ini ({today}).")
    try:
        price = float(body.get("price"))
        lots = int(body.get("lots"))
    except (TypeError, ValueError):
        raise ValueError("Harga dan jumlah lot wajib berupa angka.") from None
    if not (0 < price <= TH.PF_PRICE_MAX) or math.isnan(price):
        raise ValueError(f"Harga harus > 0 dan ≤ {TH.PF_PRICE_MAX:,}.")
    if not 1 <= lots <= TH.PF_LOTS_MAX or str(body.get("lots")).strip() not in (str(lots), f"{lots}.0"):
        raise ValueError(f"Jumlah lot harus bilangan bulat 1–{TH.PF_LOTS_MAX:,}.")
    gross = lots * TH.PF_LOT * price
    raw_fee = body.get("fee")
    if raw_fee in (None, ""):
        fee = default_fee(side, gross)
    else:
        try:
            fee = float(raw_fee)
        except (TypeError, ValueError):
            raise ValueError("Fee harus berupa angka (Rupiah) atau dikosongkan.") from None
        if not 0 <= fee <= gross * 0.1 or math.isnan(fee):
            raise ValueError("Fee harus antara 0 dan 10% nilai transaksi.")
    note = " ".join(str(body.get("note", "")).split())[:120]
    return {"investor": inv, "ticker": tk, "side": side, "date": d, "price": price, "lots": lots,
            "fee": round(fee, 2), "note": note}


class Store:
    """Buku transaksi SQLite; setiap query difilter owner (username login) dari sesi, bukan dari klien."""

    COLS = ("id", "investor", "ticker", "side", "date", "price", "lots", "fee", "note")

    def __init__(self, path: Path):
        self.path = Path(path)
        self.lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._db()) as c, c:
            c.execute("""CREATE TABLE IF NOT EXISTS tx (
                id INTEGER PRIMARY KEY AUTOINCREMENT, owner TEXT NOT NULL, investor TEXT NOT NULL, ticker TEXT NOT NULL,
                side TEXT NOT NULL CHECK (side IN ('BUY','SELL')), date TEXT NOT NULL, price REAL NOT NULL,
                lots INTEGER NOT NULL, fee REAL NOT NULL, note TEXT NOT NULL DEFAULT '', created TEXT NOT NULL)""")
            c.execute("CREATE INDEX IF NOT EXISTS tx_owner ON tx(owner)")

    def _db(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=10)

    def list(self, owner: str) -> list[dict]:
        with closing(self._db()) as c:
            cur = c.execute(f"SELECT {','.join(self.COLS)} FROM tx WHERE owner=? ORDER BY id", (owner,))
            return [dict(zip(self.COLS, r)) for r in cur]

    def list_all(self, owners: list[str]) -> list[dict]:
        """Gabungan beberapa akun (hanya baca); nama investor diberi label akun agar posisi antar akun tidak tercampur."""
        out = []
        for o in owners:
            name = account_name(o)
            out += [{**t, "investor": t["investor"] if t["investor"] == name else f"{t['investor']} · {name}"}
                    for t in self.list(o)]
        return out

    def add(self, owner: str, tx: dict) -> int:
        with self.lock:
            cur = self.list(owner)
            if len(cur) >= TH.PF_MAX_TX:
                raise ValueError(f"Batas {TH.PF_MAX_TX} transaksi per akun tercapai.")
            replay(cur + [{**tx, "id": math.inf}])
            with closing(self._db()) as c, c:
                k = c.execute("INSERT INTO tx (owner,investor,ticker,side,date,price,lots,fee,note,created) "
                              "VALUES (?,?,?,?,?,?,?,?,?,?)",
                              (owner, tx["investor"], tx["ticker"], tx["side"], tx["date"], tx["price"], tx["lots"],
                               tx["fee"], tx["note"], dt.datetime.now().isoformat(timespec="seconds")))
                return int(k.lastrowid)

    def delete(self, owner: str, tid: int) -> None:
        with self.lock:
            cur = self.list(owner)
            if not any(t["id"] == tid for t in cur):
                raise LookupError("Transaksi tidak ditemukan.")
            replay([t for t in cur if t["id"] != tid])
            with closing(self._db()) as c, c:
                c.execute("DELETE FROM tx WHERE id=? AND owner=?", (tid, owner))


def _num(v, alt: float) -> float:
    """Harga IDX bisa NaN/0 (tidak ada transaksi) → pakai nilai pengganti agar JSON tetap valid."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return alt
    return alt if not f or math.isnan(f) else f


class Market:
    """Harga EOD IDX dari DataFrame server (Close per tanggal) + IHSG."""

    def __init__(self, df: pd.DataFrame, jkse=None):
        d = df.assign(D=df.Date.dt.strftime("%Y-%m-%d"))
        self.dates = sorted(d.D.unique())
        self.tickers = set(d.StockCode.unique())
        self.px = d.pivot_table(index="D", columns="StockCode", values="Close", aggfunc="last").sort_index()
        self._ohlc = d[["StockCode", "D", "OpenPrice", "High", "Low", "Close"]] if "OpenPrice" in d else None
        self._jkse = jkse

    def last(self, syms) -> dict[str, tuple[str, float]]:
        out = {}
        for s in syms:
            if s in self.px:
                c = self.px[s].dropna()
                if len(c):
                    out[s] = (c.index[-1], float(c.iloc[-1]))
        return out

    def closes(self, syms) -> dict[str, dict[str, float]]:
        return {s: self.px[s].dropna().to_dict() for s in syms if s in self.px}

    def ohlc(self, sym: str) -> list[dict]:
        if self._ohlc is None:
            return [{"time": k, "open": v, "high": v, "low": v, "close": v} for k, v in self.closes([sym]).get(sym, {}).items()]
        g = self._ohlc[self._ohlc.StockCode == sym].sort_values("D")
        out = []
        for r in g.itertuples():
            c = float(r.Close)
            if not c or math.isnan(c):
                continue
            o = _num(r.OpenPrice, c)
            out.append({"time": r.D, "open": o, "high": _num(r.High, max(o, c)), "low": _num(r.Low, min(o, c)), "close": c})
        return out

    def jkse(self) -> dict[str, float]:
        try:
            return {d: float(v["close"]) for d, v in (self._jkse() if self._jkse else {}).items()}
        except Exception:  # noqa: BLE001
            return {}


def api_get(store: Store, owner: str, p: dict, mkt: Market, accounts: list[str] | None = None, signal=None,
            wl_order: list[str] | None = None) -> dict:
    """acc = akun yang dilihat (default akun sendiri, "*" = semua akun). Akun lain hanya baca; tulis tetap lewat api_post.
    signal(ticker) → sinyal Why & How (dipakai op=eval)."""
    accounts = accounts or [owner]
    acc = p.get("acc") or owner
    if acc == "*":
        txs = store.list_all(accounts)
    elif acc in accounts:
        txs = store.list(acc)
    else:
        raise ValueError("Akun tidak dikenal.")
    investors = sorted({t["investor"] for t in txs}, key=str.lower)
    inv = p.get("inv", "")
    sel = [t for t in txs if t["investor"] == inv] if inv else txs
    if p.get("op") == "ticker":
        sym = p.get("sym", "").upper()
        mine = [t for t in sel if t["ticker"] == sym]
        s = summary(mine, mkt.last([sym]), mkt.dates[-1], wl_order=wl_order)
        return {"sym": sym, "inv": inv, "acc": acc, "readonly": acc != owner, "investors": investors,
                **ticker_hist(mine, mkt.ohlc(sym)),
                "positions": s["positions"], "closed": s["closed"], "kpi": s["kpi"], "asof": s["asof"]}
    syms = {t["ticker"] for t in sel}
    s = summary(sel, mkt.last(syms), mkt.dates[-1], wl_order=wl_order)
    if p.get("op") == "eval":
        import pf_eval
        cv = curve(sel, mkt.closes(syms), mkt.dates, mkt.jkse())
        sigs = {o["ticker"]: signal(o["ticker"]) for o in s["positions"]} if signal else {}
        return {"acc": acc, "readonly": acc != owner, "inv": inv, "investors": investors, "asof": s["asof"], "kpi": s["kpi"],
                "twr": cv["twr"], "ihsg": cv["ihsg"], **pf_eval.evaluate(s, replay(sel)["rows"], cv, sigs)}
    return {"owner": owner, "acc": acc, "readonly": acc != owner, "inv": inv, "investors": investors, **s,
            "curve": curve(sel, mkt.closes(syms), mkt.dates, mkt.jkse())}


def api_post(store: Store, owner: str, body: dict, mkt: Market, today: str) -> dict:
    op = body.get("op")
    if op == "add":
        return {"ok": True, "id": store.add(owner, clean(body, mkt.tickers, today))}
    if op == "delete":
        try:
            tid = int(body.get("id"))
        except (TypeError, ValueError):
            raise ValueError("ID transaksi tidak valid.") from None
        store.delete(owner, tid)
        return {"ok": True}
    raise ValueError("Operasi tidak dikenal.")
