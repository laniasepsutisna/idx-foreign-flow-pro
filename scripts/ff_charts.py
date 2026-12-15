"""Chart interaktif (HTML, lightweight-charts) + Stock Explorer untuk ff_pro.py."""
from __future__ import annotations

import datetime as dt
import json
import math
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import pandas as pd

import thresholds as TH

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CACHE = Path(os.environ.get("FF_PRO_DATA") or ROOT / "data")
OUT = Path.home() / "Documents" / "ff-pro"
BROKSUM = Path(os.environ.get("FF_PRO_BROKSUM") or ROOT.parent / "idx-bandarmologi" / "scripts")
HOST = os.environ.get("FF_PRO_HOST", "127.0.0.1")
AUTH = os.environ.get("FF_PRO_AUTH", "")
USERS = os.environ.get("FF_PRO_USERS", "")


def json_dump(obj) -> str:
    """JSON untuk browser: NaN/Inf → null (json.dumps bawaan menulis NaN yang ditolak JSON.parse)."""
    def clean(o):
        if isinstance(o, float):
            return o if math.isfinite(o) else None
        if isinstance(o, dict):
            return {k: clean(v) for k, v in o.items()}
        if isinstance(o, (list, tuple)):
            return [clean(v) for v in o]
        if isinstance(o, np.generic):
            return clean(o.item())
        return o
    return json.dumps(clean(obj), default=float, allow_nan=False)


SESSION_DAYS = 7
LOGIN_MAX_FAIL, LOGIN_WINDOW = 5, 900
_fails: dict[str, list[float]] = {}
_fails_lock = threading.Lock()
_session_key: list[bytes] = []


def _key() -> bytes:
    """Kunci HMAC sesi: FF_PRO_SECRET atau acak tersimpan di cache; ganti password = semua sesi batal."""
    if not _session_key:
        import hashlib
        import secrets
        sec = os.environ.get("FF_PRO_SECRET", "")
        if not sec:
            f = CACHE / ".session_key"
            if not f.exists():
                CACHE.mkdir(parents=True, exist_ok=True)
                f.write_text(secrets.token_hex(32))
            sec = f.read_text().strip()
        _session_key.append(hashlib.sha256(f"{sec}|{AUTH}|{USERS}".encode()).digest())
    return _session_key[0]


def accounts() -> dict[str, str]:
    """FF_PRO_AUTH="user:pass" (akun utama) + FF_PRO_USERS="user2:pass2,user3:pass3" (akun tambahan, password tanpa koma)."""
    out: dict[str, str] = {}
    for item in [AUTH, *USERS.split(",")]:
        u, _, p = item.strip().partition(":")
        if u and p:
            out.setdefault(u, p)
    return out


def _b64(s: str) -> str:
    import base64
    return base64.urlsafe_b64encode(s.encode()).decode().rstrip("=")


def _unb64(s: str) -> str:
    import base64
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4)).decode()


def _sign(user: str, exp: int) -> str:
    import hashlib
    import hmac
    return f"{_b64(user)}.{exp}.{hmac.new(_key(), f'{user}|{exp}'.encode(), hashlib.sha256).hexdigest()}"


def _session_user(h) -> str | None:
    import hmac
    from http.cookies import CookieError, SimpleCookie
    try:
        c = SimpleCookie(h.headers.get("Cookie", "")).get("ffs")
    except CookieError:
        return None
    if not c or c.value.count(".") != 2:
        return None
    u, exp, _ = c.value.split(".")
    try:
        user = _unb64(u)
    except ValueError:
        return None
    if not exp.isdigit() or int(exp) <= time.time() or user not in accounts():
        return None
    return user if hmac.compare_digest(c.value, _sign(user, int(exp))) else None


def _session_ok(h) -> bool:
    return _session_user(h) is not None


def current_user(h) -> str | None:
    """Username sesi; tanpa login (server lokal tanpa FF_PRO_AUTH/FF_PRO_USERS) semua data milik "local"."""
    return _session_user(h) if accounts() else "local"


def _cred_ok(user: str, pw: str) -> bool:
    import hmac
    ok = False
    for u, p in accounts().items():
        ok |= hmac.compare_digest(user.encode(), u.encode()) & hmac.compare_digest(pw.encode(), p.encode())
    return ok


def _client_ip(h) -> str:
    return h.headers.get("Fly-Client-IP") or h.headers.get("X-Forwarded-For", "").split(",")[0].strip() \
        or h.client_address[0]


def _safe_next(n: str) -> str:
    import re
    return n if re.fullmatch(r"/(?!/)[A-Za-z0-9/_\-.?=&%]*", n or "") else "/"


def _reply(h, code: int, body: str = "", ctype: str = "text/html; charset=utf-8", headers=()) -> None:
    b = body.encode("utf-8")
    h.send_response(code)
    h.send_header("Content-Type", ctype)
    h.send_header("Content-Length", str(len(b)))
    h.send_header("Cache-Control", "no-store")
    h.send_header("X-Frame-Options", "DENY")
    h.send_header("X-Content-Type-Options", "nosniff")
    h.send_header("Referrer-Policy", "same-origin")
    for k, v in headers:
        h.send_header(k, v)
    h.end_headers()
    if b:
        h.wfile.write(b)


def _login_page(h, code: int, nxt: str, err: str = "") -> None:
    _reply(h, code, html_of("login.html", {"next": nxt, "err": err}))


def _guest_page(h, nxt: str) -> None:
    _reply(h, 200, html_of("guest.html", {"next": nxt}))


def _login_post(h) -> None:
    from urllib.parse import parse_qs
    n = int(h.headers.get("Content-Length") or 0)
    if n > 4096:
        return _reply(h, 413, "terlalu besar", "text/plain; charset=utf-8")
    f = {k: v[0] for k, v in parse_qs(h.rfile.read(n).decode("utf-8", "replace")).items()}
    nxt, ip, now = _safe_next(f.get("next", "/")), _client_ip(h), time.time()
    with _fails_lock:
        recent = [t for t in _fails.get(ip, []) if now - t < LOGIN_WINDOW]
        _fails[ip] = recent
    if len(recent) >= LOGIN_MAX_FAIL:
        wait = int((LOGIN_WINDOW - (now - recent[0])) / 60) + 1
        return _login_page(h, 429, nxt, f"Terlalu banyak percobaan gagal. Coba lagi {wait} menit lagi.")
    if not _cred_ok(f.get("username", ""), f.get("password", "")):
        with _fails_lock:
            _fails.setdefault(ip, []).append(now)
        time.sleep(0.7)
        left = LOGIN_MAX_FAIL - len(recent) - 1
        return _login_page(h, 401, nxt, "Username atau password salah." + (f" Sisa {left} percobaan." if left <= 2 else ""))
    with _fails_lock:
        _fails.pop(ip, None)
    exp = int(now + SESSION_DAYS * 86400)
    secure = "; Secure" if h.headers.get("X-Forwarded-Proto") == "https" else ""
    cookie = f"ffs={_sign(f['username'], exp)}; Path=/; Max-Age={SESSION_DAYS * 86400}; HttpOnly; SameSite=Lax{secure}"
    print(f"[auth] login OK {f['username'][:32]!r} dari {ip}", flush=True)
    _reply(h, 303, headers=(("Location", nxt), ("Set-Cookie", cookie)))


def gate(h) -> bool:
    """Login berbasis sesi bila FF_PRO_AUTH / FF_PRO_USERS diset. True = request sudah dijawab di sini."""
    if not accounts():
        return False
    from urllib.parse import parse_qs, quote
    path, _, qs = h.path.partition("?")
    path = "/" + path.strip("/")
    nxt = _safe_next(parse_qs(qs).get("next", ["/"])[0])
    if path == "/guest":
        if _session_ok(h):
            _reply(h, 303, headers=(("Location", nxt),))
        else:
            _guest_page(h, nxt)
        return True
    if path == "/login":
        if h.command == "POST":
            _login_post(h)
        elif _session_ok(h):
            _reply(h, 303, headers=(("Location", nxt),))
        else:
            _login_page(h, 200, nxt)
        return True
    if path == "/logout":
        _reply(h, 303, headers=(("Location", "/guest"), ("Set-Cookie", "ffs=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax")))
        return True
    if _session_ok(h):
        return False
    if "text/html" in h.headers.get("Accept", ""):
        _reply(h, 303, headers=(("Location", "/guest?next=" + quote(h.path, safe="/")),))
    else:
        _reply(h, 401, json.dumps({"error": "login diperlukan"}), "application/json")
    return True
SB_URL = ("https://exodus.stockbit.com/marketdetectors/{s}?from={a}&to={b}&transaction_type=TRANSACTION_TYPE_NET"
          "&market_board=MARKET_BOARD_REGULER&investor_type=INVESTOR_TYPE_ALL&limit=25")
GROUPS = ["FOREIGN_CO", "KORBAN", "BATALION_XL", "SEMI_RITEL"]
LABEL = {"FF": "Foreign Flow", "FOREIGN_CO": "Foreign & Co", "KORBAN": "Korban Flow",
         "BATALION_XL": "XL", "SEMI_RITEL": "Semi Ritel"}
SB_SLOTS = threading.BoundedSemaphore(3)


def broker_cfg() -> dict[str, set]:
    cfg = {k: set(v) for k, v in json.loads((ROOT / "brokers.json").read_text()).items() if not k.startswith("_")}
    cfg["FOREIGN_CO"] = cfg["FOREIGN"] | cfg["PARTNER"]
    return cfg


SB_MODE = os.environ.get("FF_PRO_STOCKBIT", "on")


@contextmanager
def _token_lock():
    """Kunci antar-proses (server + backfill_broker.py) agar refresh token yang berotasi tidak dipakai dua kali."""
    try:
        import fcntl
    except ImportError:
        yield
        return
    CACHE.mkdir(parents=True, exist_ok=True)
    with open(CACHE / ".sb_token.lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def sb_token() -> str | None:
    """FF_PRO_STOCKBIT: on = ambil + auto refresh token; readonly = pakai token yang masih valid saja
    (refresh token Stockbit berotasi, jadi hanya satu mesin yang boleh refresh); off = tanpa Stockbit."""
    if SB_MODE == "off":
        return None
    sys.path.insert(0, str(BROKSUM))
    try:
        if SB_MODE == "readonly":
            from stockbit_auth import load_token
            if tok := load_token():
                return tok
            raise RuntimeError("token kedaluwarsa (mode readonly tidak me-refresh)")
        from stockbit_auth import get_token
        with _token_lock():
            return get_token(interactive=False)
    except BaseException as e:  # noqa: BLE001
        print(f"[broker] Stockbit tidak tersedia: {e}")
        return None


# Stockbit membatasi kuota per menit kalender; saat habis respons 200 tapi broker_summary kosong.
_sb_lock = threading.Lock()
_sb_state = {"block": 0.0, "win": -1, "n": 0}


def _sb_slot() -> bool:
    """Tunggu jendela kuota terbuka; True bila ini request pertama di menit ini."""
    while (w := _sb_state["block"] - time.time()) > 0:
        time.sleep(min(w, 5))
    with _sb_lock:
        m = int(time.time() // 60)
        if m != _sb_state["win"]:
            _sb_state.update(win=m, n=0)
        _sb_state["n"] += 1
        return _sb_state["n"] == 1


def _sb_throttle() -> None:
    with _sb_lock:
        _sb_state["block"] = max(_sb_state["block"], (time.time() // 60 + 1) * 60 + 1)


def sb_net(token: str, sym: str, a: str, b: str, tries: int = 3) -> dict[str, float] | None:
    """{} = Stockbit menjawab kosong di request pertama menit itu (tidak ada transaksi); None = gagal/throttle."""
    req = urllib.request.Request(SB_URL.format(s=sym, a=a, b=b), headers={
        "Authorization": f"Bearer {token}", "User-Agent": "Mozilla/5.0",
        "Origin": "https://stockbit.com", "Referer": "https://stockbit.com/"})
    for attempt in range(tries):
        first = _sb_slot()
        try:
            with SB_SLOTS:
                bs = json.load(urllib.request.urlopen(req, timeout=15))["data"]["broker_summary"]
            if bs.get("brokers_buy") or bs.get("brokers_sell"):
                break
            if first:
                return {}
            _sb_throttle()
            continue
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                return None
            if e.code == 429:
                _sb_throttle()
                continue
        except Exception:  # noqa: BLE001, S110
            pass
        if attempt < tries - 1:
            time.sleep(2 * (attempt + 1))
    else:
        return None
    net: dict[str, float] = {}
    for r in bs.get("brokers_buy") or []:
        net[r["netbs_broker_code"]] = net.get(r["netbs_broker_code"], 0) + float(r["bval"]) / 1e9
    for r in bs.get("brokers_sell") or []:
        net[r["netbs_broker_code"]] = net.get(r["netbs_broker_code"], 0) + float(r["sval"]) / 1e9
    return net


_mem: dict[tuple[str, str], dict | None] = {}
_arch: dict[tuple[str, str], tuple[float, dict]] = {}


def archive_path(sym: str, year: str) -> Path:
    return CACHE / "broker" / sym / f"{year}.json"


def _archive_get(sym: str, d: str) -> dict | None:
    """Arsip backfill {tanggal: net}; dibaca ulang hanya bila tanggal belum ada & file berubah (backfill paralel)."""
    k = (sym, d[:4])
    hit = _arch.get(k)
    if hit and d in hit[1]:
        return hit[1][d]
    f = archive_path(sym, d[:4])
    try:
        m = f.stat().st_mtime
    except OSError:
        return None
    if not hit or hit[0] != m:
        hit = _arch[k] = (m, json.loads(f.read_text()))
    return hit[1].get(d)


def archive_put(sym: str, nets: dict[str, dict]) -> None:
    """Gabungkan {tanggal: net} ke arsip tahunan; ditulis atomik agar server tidak membaca file setengah jadi."""
    by_year: dict[str, dict] = {}
    for d, n in nets.items():
        by_year.setdefault(d[:4], {})[d] = {b: round(v, 6) for b, v in n.items()}
    for y, add in by_year.items():
        f = archive_path(sym, y)
        f.parent.mkdir(parents=True, exist_ok=True)
        cur = json.loads(f.read_text()) if f.exists() else {}
        cur.update(add)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(dict(sorted(cur.items())), separators=(",", ":")))
        os.replace(tmp, f)
        _arch.pop((sym, y), None)


def _load(sym: str, d: str) -> dict | None:
    # file broker final tidak pernah berubah → baca disk sekali saja (polling status/queue tiap 3-4 dtk)
    if (sym, d) in _mem:
        return _mem[(sym, d)]
    f = CACHE / "broker" / sym / f"{d}.json"
    if not f.exists():
        return _archive_get(sym, d)
    _mem[(sym, d)] = v = json.loads(f.read_text())
    return v


def _cached(sym: str, d: str) -> dict | None:
    return _load(sym, d) or None


def broker_missing(sym: str, dates: list[str]) -> list[str]:
    """File {} = hari tanpa transaksi (kosong 2x di menit berbeda) → tidak diambil ulang."""
    return [d for d in dates if _load(sym, d) is None]


def broker_fetch(sym: str, dates: list[str], workers: int = 2, progress=None, stop=None) -> list[str]:
    """Ambil hari yang belum ada di cache; kembalikan hari yang masih gagal. stop() True = berhenti di sela hari."""
    token = sb_token()
    todo = broker_missing(sym, dates)[::-1]
    if not token or not todo:
        return todo
    folder = CACHE / "broker" / sym
    folder.mkdir(parents=True, exist_ok=True)
    now = dt.datetime.now()
    today = now.date().isoformat()
    final = lambda d: d < today or now.hour * 60 + now.minute >= 16 * 60 + 15  # noqa: E731

    def one(d, confirm=False):
        if stop and stop():
            return d, None
        net = sb_net(token, sym, d, d)
        if (net and final(d)) or (confirm and net == {} and d < today):
            (folder / f"{d}.json").write_text(json.dumps(net))
        if progress:
            progress()
        return d, net

    with ThreadPoolExecutor(workers) as ex:
        res = dict(ex.map(one, todo))
    for d in [d for d in todo if not res.get(d)]:
        if stop and stop():
            break
        time.sleep(1.0)
        res[d] = one(d, res.get(d) == {})[1]
    return [d for d in todo if not res.get(d) and _load(sym, d) is None]


def broker_daily(sym: str, dates: list[str], fetch: bool = True) -> pd.DataFrame | None:
    if fetch:
        miss = broker_fetch(sym, dates)
        if miss:
            print(f"[broker] {len(miss)} hari gagal diambil (dilewati): {', '.join(miss[:5])}{'...' if len(miss) > 5 else ''}")
    res = {d: _cached(sym, d) for d in dates}
    cfg = broker_cfg()
    rows = [{"date": d, **{g: sum(net.get(c, 0) for c in cfg[g]) for g in GROUPS}}
            for d in dates if (net := res.get(d))]
    return pd.DataFrame(rows).set_index("date") if rows else None


def _ser(dates, vals, nd=2):
    return [{"time": d, "value": round(float(v), nd)} for d, v in zip(dates, vals) if pd.notna(v)]


def fund_data(sym: str, fetch: bool = True) -> dict | None:
    """Ambil & cache 24 jam valuasi 5Y (PER/PBV band -1SD/-2SD, ROE, DER, DivYield, EPS trend) dari Yahoo Finance."""
    f = CACHE / "fund" / f"{sym}.json"
    if f.exists() and (time.time() - f.stat().st_mtime < 86400 or not fetch):
        try:
            return json.loads(f.read_text(encoding="utf-8")) or None
        except Exception:  # noqa: BLE001
            pass
    if not fetch:
        return None
    try:
        import yfinance as yf
        tk = yf.Ticker(f"{sym}.JK")
        h = tk.history(period="5y")["Close"]
        if h.empty:
            return None
        h.index = h.index.tz_localize(None).astype("datetime64[ns]")
        info = tk.info or {}
        bs, inc = tk.balance_sheet, tk.income_stmt
        bvn, epsn = info.get("bookValue"), info.get("trailingEps")
        sh = info.get("sharesOutstanding")
        eq = next((bs.loc[k] for k in ("Stockholders Equity", "Common Stock Equity",
                                       "Total Equity Gross Minority Interest") if bs is not None and k in bs.index), None)
        ni = next((inc.loc[k] for k in ("Net Income Common Stockholders", "Net Income")
                   if inc is not None and k in inc.index), None)
        debt = bs.loc["Total Debt"] if bs is not None and "Total Debt" in bs.index else None
        per_avg = per_sd = pbv_avg = pbv_sd = px_pbv1 = px_pbv2 = px_per1 = px_per2 = None
        eps_hist, fy = [], ""
        if eq is not None and ni is not None:
            eq_s = eq.dropna()
            if bvn and bvn > 0 and len(eq_s) and ( not sh or abs((eq_s.iloc[0] / sh) / bvn - 1) > 0.35):
                sh = float(eq_s.iloc[0] / bvn)
            if sh and sh > 0:
                df_b = pd.DataFrame({"bv": eq / sh, "eps": ni / sh}).dropna().sort_index()
                if len(df_b):
                    fy = f"FY{df_b.index[0].year}-FY{df_b.index[-1].year}"
                    eps_hist = [round(float(x)) for x in df_b.eps]
                    df_b.index = (pd.to_datetime(df_b.index) + pd.Timedelta(days=90)).astype("datetime64[ns]")
                    m = pd.merge_asof(h.to_frame("p").sort_index(), df_b, left_index=True, right_index=True, direction="backward")
                    m["bv"] = m["bv"].fillna(df_b["bv"].iloc[0])
                    m["eps"] = m["eps"].fillna(df_b["eps"].iloc[0])
                    pbv = (m.p / m.bv).replace([np.inf, -np.inf], np.nan).dropna()
                    per = (m.p / m.eps).where(m.eps > 0).replace([np.inf, -np.inf], np.nan).dropna()
                    if len(pbv) > 20 and bvn and bvn > 0:
                        pbv_avg, pbv_sd = float(pbv.mean()), float(pbv.std())
                        px_pbv1 = round((pbv_avg - pbv_sd) * bvn)
                        px_pbv2 = round((pbv_avg - 2 * pbv_sd) * bvn)
                    if len(per) > 20 and epsn and epsn > 0:
                        per_avg, per_sd = float(per.mean()), float(per.std())
                        px_per1 = round((per_avg - per_sd) * epsn)
                        px_per2 = round((per_avg - 2 * per_sd) * epsn)
        last_p = float(h.iloc[-1])
        per_now = round(last_p / epsn, 2) if epsn and epsn > 0 else (round(float(info["trailingPE"]), 2) if info.get("trailingPE") else None)
        pbv_now = round(last_p / bvn, 2) if bvn and bvn > 0 else (round(float(info["priceToBook"]), 2) if info.get("priceToBook") else None)
        roe = round(float(info.get("returnOnEquity") or 0) * 100, 1) or None
        der = round(float(debt.dropna().iloc[0] / eq.dropna().iloc[0]), 2) if debt is not None and eq is not None and len(debt.dropna()) and len(eq.dropna()) and eq.dropna().iloc[0] else (
            round(float(info["debtToEquity"]) / 100, 2) if info.get("debtToEquity") else None)
        dy = round(float(info.get("trailingAnnualDividendYield") or 0) * 100, 2) or (
            round(float(info.get("dividendYield") or 0), 2) if (info.get("dividendYield") or 0) < 35 else None)
        out = {
            "sym": sym, "name": info.get("longName") or info.get("shortName") or sym,
            "sector": info.get("sector") or "", "industry": info.get("industry") or "",
            "fy": fy, "per_now": per_now, "per_avg": round(per_avg, 2) if per_avg else None,
            "pbv_now": pbv_now, "pbv_avg": round(pbv_avg, 2) if pbv_avg else None,
            "px_pbv1": px_pbv1, "px_pbv2": px_pbv2, "px_per1": px_per1, "px_per2": px_per2,
            "roe": roe, "der": der, "dy": dy, "eps_hist": eps_hist,
            "lo52": round(float(h.tail(252).min())), "hi52": round(float(h.tail(252).max())),
            "ma50": round(float(h.tail(50).mean())), "ma200": round(float(h.tail(200).mean())),
        }
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json_dump(out), encoding="utf-8")
        return out
    except Exception as e:  # noqa: BLE001
        print(f"[fund] {sym} gagal: {e}")
        return None


def mmd_period(sym: str, dates: list[str], n: int | None = None, min_days: int = 10) -> dict | None:
    """Result Bandarmologi (MMD) dari net broker harian ter-cache: n hari broker terakhir (default seluruh cache MMD)."""
    import mmd
    net: dict[str, float] = {}
    got, daily = [], []
    for d in dates[-mmd.DAYS:]:
        if x := _cached(sym, d):
            got.append(d)
            daily.append(x)
    if n:
        got, daily = got[-n:], daily[-n:]
    if len(got) < min_days:
        return None
    for x in daily:
        for k, v in x.items():
            net[k] = net.get(k, 0.0) + v
    r = mmd.classify(net, set(broker_cfg().get("MMD_RETAIL", [])), daily)
    r.update({"days": len(got), "from": got[0], "to": got[-1], "lv": mmd.LV})
    return r


def flow_concentration(s: pd.Series) -> dict:
    """Porsi net kumulatif yang berasal dari 1 & 2 hari terbesar searah kumulatif (index = tanggal)."""
    s = s.dropna().astype(float)
    net, gross = float(s.sum()), float(s.abs().sum())
    side = s[s > 0] if net >= 0 else s[s < 0]
    top = side.reindex(side.abs().sort_values(ascending=False).index).iloc[:2]
    ok = gross > 0 and abs(net) / gross >= TH.CONC_MIN_NET_RATIO
    pct = lambda k: round(float(top.iloc[:k].sum() / net * 100), 1) if ok and len(top) >= k else None  # noqa: E731
    top2 = pct(2)
    return {"net": round(net, 2), "gross": round(gross, 2), "days": int(len(s)),
            "top1": pct(1), "top2": top2, "top_days": [str(d) for d in top.index],
            "concentrated": top2 is not None and top2 >= TH.CONC_TOP2_HIGH}


def flow_metrics(g: pd.DataFrame, broker: pd.DataFrame | None, win_days: int | None = None) -> dict:
    """Konsentrasi Foreign Flow IDX & Foreign & Co + gap keduanya pada jendela yang sama."""
    nf = pd.Series(g.nf.astype(float).values, index=[d.strftime("%Y-%m-%d") for d in g.Date])
    if win_days:
        nf = nf.tail(win_days)
    out = {"from": nf.index[0], "to": nf.index[-1], "ff": flow_concentration(nf), "fco": None, "gap": None}
    if broker is not None and "FOREIGN_CO" in broker and len(broker):
        fco = broker.FOREIGN_CO.astype(float).dropna()
        bd = [d for d in nf.index if d in fco.index]
        if bd:
            out["fco"] = flow_concentration(fco[bd])
            ff_b = float(nf[bd].sum())
            out["gap"] = {"from": bd[0], "to": bd[-1], "days": len(bd), "ff": round(ff_b, 2),
                          "fco": out["fco"]["net"], "gap": round(ff_b - out["fco"]["net"], 2),
                          "conflict": ff_b * out["fco"]["net"] < 0}
    return out


def render_flow_conc(fm: dict) -> str:
    """Narasi konsentrasi & gap; hanya membaca hasil flow_metrics()."""
    def one(lbl: str, x: dict) -> str:
        head = f"{lbl} kumulatif <b>Rp{x['net']:+,.1f} M</b> ({x['days']} hari)"
        if x["top2"] is None:
            return head + " — arah kumulatif tipis (net kecil dibanding total harian), porsi top hari tidak bermakna"
        tag = (" → <b>terkonsentrasi</b> di 1–2 hari (cek crossing/nego), bukan akumulasi merata" if x["concentrated"]
               else " → tersebar relatif merata")
        return head + f"; top-1 hari <b>{x['top1']:.0f}%</b>, top-2 hari <b>{x['top2']:.0f}%</b> ({', '.join(x['top_days'])}){tag}"
    parts = [one("Foreign Flow IDX", fm["ff"])]
    if fm["fco"]:
        parts.append(one("Foreign &amp; Co", fm["fco"]))
    if gp := fm["gap"]:
        parts.append(f"Gap FF IDX − Foreign &amp; Co ({gp['from']} – {gp['to']}): <b>Rp{gp['ff']:+,.1f} M</b> − <b>Rp{gp['fco']:+,.1f} M</b> = <b>Rp{gp['gap']:+,.1f} M</b>"
                     + (" → <b>berlawanan arah</b>: flow asing IDX tidak dikonfirmasi broker asing (bisa lewat broker lokal / crossing)" if gp["conflict"] else " (searah)"))
    return " · ".join(parts) + "."


def cicil_gate(g: pd.DataFrame) -> dict:
    """Gate "Buy on Weakness": jarak close ke bid, R:R ke Resistance 20H, dan likuiditas (value rata-rata 20H)."""
    c = g.sort_values("Date").Close.astype(float).tail(TH.CICIL_WIN)
    px, bid, tgt = float(c.iloc[-1]), float(c.min()), float(c.max())
    stop = bid * TH.CICIL_STOP_MULT
    dist = (px / bid - 1) * 100
    rr = (tgt - px) / (px - stop)
    val20 = float(g.sort_values("Date").Value.astype(float).tail(TH.CICIL_WIN).mean() / 1e9)
    fails = []
    if dist > TH.CICIL_BID_DIST_MAX:
        fails.append(f"harga {dist:.1f}% di atas bid (maks {TH.CICIL_BID_DIST_MAX:g}%)")
    if rr < TH.CICIL_RR_MIN:
        fails.append(f"R:R {rr:.2f} (min {TH.CICIL_RR_MIN:g})")
    if val20 < TH.CICIL_VALUE_MIN:
        fails.append(f"value 20H Rp{val20:,.1f} M (min Rp{TH.CICIL_VALUE_MIN:g} M)")
    return {"px": px, "bid": bid, "stop": round(stop, 2), "target": tgt, "dist": round(dist, 2), "rr": round(rr, 2),
            "val20": round(val20, 2), "ok": not fails, "fails": fails}


def support_read(m: dict, fund: dict | None) -> dict:
    """Support 20H + jarak ke close, dan band PBV relatif terhadap close (band < VAL_BAND_MIN_PCT% close dibuang)."""
    px, lo = m["last_c"], m["lo20"]
    bands = [{"lb": lb, "px": fund[k], "above": fund[k] > px}
             for k, lb in (("px_pbv1", "PBV −1SD"), ("px_pbv2", "PBV −2SD"))
             if fund and fund.get(k) and fund[k] >= px * TH.VAL_BAND_MIN_PCT / 100]
    return {"px": px, "lo20": lo, "dist": round((lo / px - 1) * 100, 1), "bands": bands}


def render_gate(gt: dict) -> str:
    """Rincian gate; hanya membaca hasil cicil_gate()."""
    return (f"Bid (Support 20H) <b>Rp{gt['bid']:,.0f}</b> · jarak <b>{gt['dist']:.1f}%</b> · Stop <b>Rp{gt['stop']:,.0f}</b> · "
            f"Target (Resistance 20H) <b>Rp{gt['target']:,.0f}</b> · R:R <b>{gt['rr']:.2f}</b> · Value 20H <b>Rp{gt['val20']:,.1f} M</b>")


def wh_metrics(g: pd.DataFrame, broker: pd.DataFrame | None = None, nets: dict | None = None) -> dict:
    """Angka dasar Why & How (harga, NF, partisipasi, broker 5H); narasi & panel info chart hanya membaca hasil ini."""
    g = g.sort_values("Date").reset_index(drop=True)
    c, nf = g.Close.astype(float), g.nf.astype(float)
    last_c = float(c.iloc[-1])
    std = float(nf.iloc[:-1].std()) if len(nf) > 2 else 0.0
    m = {"last_c": last_c,
         "chg5": float((last_c / c.iloc[max(-6, -len(c))] - 1) * 100),
         "chg20": float((last_c / c.iloc[max(-21, -len(c))] - 1) * 100),
         "nf1": float(nf.iloc[-1]), "nf5": float(nf.tail(5).sum()), "nf20": float(nf.tail(20).sum()),
         "buy5": int((nf.tail(5) > 0).sum()),
         "fp20": float(g.fp.tail(20).mean()), "fbs5": float(g.fbs.tail(5).mean()),
         "lo20": float(c.tail(20).min()), "hi20": float(c.tail(20).max()),
         "z": float((nf.iloc[-1] - nf.iloc[:-1].mean()) / std) if std else 0.0,
         "corr_ff": float(nf.cumsum().corr(c) * 10) if len(c) > 10 else 0.0,
         "has_b": broker is not None and len(broker) >= 3, "fco5": 0.0, "kor5": 0.0, "xl5": 0.0,
         "top_b": [], "top_s": [], "ret_net5": 0.0, "bxs_pct": 0.0}
    if m["has_b"]:
        b5 = broker.tail(5).sum()
        m.update(fco5=float(b5.FOREIGN_CO), kor5=float(b5.KORBAN), xl5=float(b5.BATALION_XL))
    if nets:
        ret_set = set(broker_cfg().get("MMD_RETAIL", []))
        agg: dict[str, float] = {}
        for d in sorted(nets.keys())[-5:]:
            for k, v in (nets.get(d) or {}).items():
                agg[k] = agg.get(k, 0.0) + v
        denom = sum(max(0.0, v) for v in agg.values()) or 1.0
        buyers = sorted((k for k, v in agg.items() if v > 0), key=lambda k: -agg[k])
        sellers = sorted((k for k, v in agg.items() if v < 0), key=lambda k: agg[k])
        m.update(top_b=[(k, round(agg[k], 1)) for k in buyers[:3]], top_s=[(k, round(agg[k], 1)) for k in sellers[:3]],
                 ret_net5=float(sum(agg.get(k, 0.0) for k in ret_set)),
                 bxs_pct=float(sum((sum(agg[k] for k in buyers[:n]) + sum(agg[k] for k in sellers[:n])) / denom * 100
                                   for n in (3, 5, 10)) / 3))
    return m


def vsa_read(g: pd.DataFrame, m: dict, tone: str) -> dict:
    """VSA hari terakhir: rasio volume ÷ MA20, close position, sinyal (None = tidak ada sinyal khusus)."""
    g = g.sort_values("Date")
    vol = g.Volume.astype(float)
    v_ma = float(vol.tail(TH.VSA_VOL_MA).mean()) or 1.0
    v_ratio = float(vol.iloc[-1] / v_ma)
    rng = float(g.High.iloc[-1] - g.Low.iloc[-1])
    cp = float((m["last_c"] - g.Low.iloc[-1]) / rng) if rng > 0 else 0.5
    climax = v_ratio >= TH.VSA_CLIMAX_VOL_MIN
    sig = ("climax_acc" if climax and tone == "acc" else "climax_dist" if climax and tone == "dist"
           else "no_supply" if v_ratio < TH.VSA_NO_SUPPLY_VOL_MAX and m["last_c"] >= m["lo20"]
           else "supply" if v_ratio >= TH.VSA_SUPPLY_VOL_MIN and cp < TH.VSA_SUPPLY_CP_MAX and m["nf1"] < 0 else None)
    return {"v_ratio": v_ratio, "v5_max": float(vol.tail(5).max() / v_ma), "cp": cp, "sig": sig}


def fund_read(fund: dict | None, last_c: float, tone: str) -> dict | None:
    """Zona valuasi 5Y & level fundamental dari fund_data()."""
    if not fund:
        return None
    f = fund.get
    pbv_n, pbv_a, per_n, per_a = f("pbv_now"), f("pbv_avg"), f("per_now"), f("per_avg")
    if (f("px_pbv2") and last_c <= f("px_pbv2") * TH.VAL_DEEP_TOL) or (f("px_per2") and last_c <= f("px_per2") * TH.VAL_DEEP_TOL):
        zone = "deep_acc" if tone == "acc" else "deep"
    elif (f("px_pbv1") and last_c <= f("px_pbv1") * TH.VAL_UNDER_TOL) or (f("px_per1") and last_c <= f("px_per1") * TH.VAL_UNDER_TOL):
        zone = "under"
    elif (pbv_n and pbv_a and pbv_n < pbv_a) or (per_n and per_a and per_n < per_a):
        zone = "below_avg"
    else:
        zone = "premium"
    roe, der, dy, eps_h = f("roe"), f("der"), f("dy"), f("eps_hist") or []
    eps_tr = None
    if len(eps_h) >= 2:
        eps_tr = "up" if eps_h[-1] >= eps_h[0] and eps_h[-1] >= eps_h[-2] else "slow" if eps_h[-1] > 0 else "down"
    return {"zone": zone,
            "roe_lv": None if roe is None else "high" if roe >= TH.ROE_HIGH else "solid" if roe >= TH.ROE_SOLID else "low",
            "der_lv": None if der is None else "low" if der <= TH.DER_LOW else "mod" if der <= TH.DER_MOD else "high",
            "dy_high": bool(dy and dy >= TH.DY_HIGH), "eps_tr": eps_tr}


def fund_good(fq: dict | None) -> bool | None:
    """Perusahaan bagus = level ROE & DER dari fund_read() masuk TH.GOOD_* dan tren EPS tidak turun; None = data belum ada."""
    if not fq or fq["roe_lv"] is None or fq["der_lv"] is None:
        return None
    return fq["roe_lv"] in TH.GOOD_ROE_LV and fq["der_lv"] in TH.GOOD_DER_LV and fq["eps_tr"] != "down"


def fund_quality(sym: str, last_c: float, tone: str) -> dict:
    """Status fundamental untuk Explorer (cache fund_data, tanpa fetch)."""
    fund = fund_data(sym, fetch=False)
    fq = fund_read(fund, last_c, tone)
    return {"ok": fund_good(fq), "roe": fund and fund.get("roe"), "der": fund and fund.get("der"),
            "eps": fq and fq["eps_tr"]}


ZONE_LB = {"deep_acc": "Deep Value", "deep": "Deep Value", "under": "Undervalued",
           "below_avg": "Di bawah avg 5Y", "premium": "Premium"}


def fund_pick(fund: dict | None, last_c: float, tone: str = "acc") -> dict | None:
    """Baris screener fundamental: level dari fund_read/fund_good (objek yang sama dengan Why & How)."""
    fq = fund_read(fund, last_c, tone)
    if not fq:
        return None
    f = fund.get
    return {"ok": fund_good(fq), "dy_high": fq["dy_high"], "zone": fq["zone"], "zone_lb": ZONE_LB[fq["zone"]],
            "roe": f("roe"), "der": f("der"), "dy": f("dy") or 0, "eps": fq["eps_tr"],
            "per": f("per_now"), "pbv": f("pbv_now"), "name": f("name") or "", "sector": f("sector") or "",
            "roe_lv": fq["roe_lv"], "der_lv": fq["der_lv"]}


def funda_data(ex_rows: list[dict], get_fund, syariah: set | None = None) -> dict:
    """Screener jangka panjang dari baris Explorer + cache fund_data (tanpa fetch)."""
    sy = set(syariah or [])
    rows, pending = [], []
    for r in ex_rows:
        avg = r.get("avg10")
        if not isinstance(avg, (int, float)) or isinstance(avg, bool) or not math.isfinite(avg) or avg < TH.FUNDA_VALUE_MIN:
            continue
        fund = get_fund(r["code"])
        if not fund:
            pending.append(r["code"])
            continue
        if not (p := fund_pick(fund, r["close"])):
            pending.append(r["code"])
            continue
        rows.append({"code": r["code"], "close": r["close"], "avg10": r["avg10"], "nf20": r["nf20"],
                     "fp": r["fp"], "power": r["power"], "sy": r["code"] in sy, **p})
    return {"rows": rows, "pending": pending,
            "th": {"roe": TH.ROE_SOLID, "der": TH.DER_MOD, "dy": TH.DY_HIGH, "val": TH.FUNDA_VALUE_MIN,
                   "cheap": list(TH.FUNDA_CHEAP_ZONES)}}


def sector_peers(sector: str) -> list[dict]:
    """Snapshot valuasi emiten satu sektor dari cache fund_data (tanpa fetch)."""
    out = []
    for p in (CACHE / "fund").glob("*.json"):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if d and d.get("sector") == sector:
            out.append(d)
    return out


def sector_compare(fund: dict | None, peers: list[dict] | None = None) -> dict | None:
    """PER/PBV saat ini vs median peer sektor (emiten sendiri dikecualikan)."""
    if not fund or not fund.get("sector"):
        return None
    if peers is None:
        peers = sector_peers(fund["sector"])
    peers = [p for p in peers if p.get("sector") == fund["sector"] and p.get("sym") != fund.get("sym")]
    out = {"sector": fund["sector"]}
    for k, mx in (("per", TH.SECTOR_PER_MAX), ("pbv", TH.SECTOR_PBV_MAX)):
        vals = [float(v) for p in peers if (v := p.get(f"{k}_now")) is not None and 0 < v <= mx]
        now = fund.get(f"{k}_now")
        med = float(np.median(vals)) if len(vals) >= TH.SECTOR_MIN_PEERS else None
        pct = (now / med - 1) * 100 if med and now and now > 0 else None
        out[k] = {"n": len(vals), "med": med, "pct": pct,
                  "lv": None if pct is None else "disc" if pct <= -TH.SECTOR_DISC_PCT
                  else "prem" if pct >= TH.SECTOR_DISC_PCT else "par"}
    return out if out["per"]["lv"] or out["pbv"]["lv"] else None


def wh_verdict(m: dict, mmd_res: dict | None, ms: dict | None, gate: dict) -> tuple[str, str]:
    """Vonis & tone: sinyal flow/broker 5H, lalu Result Bandarmologi periode (MMD) sebagai penentu, lalu gate BoW."""
    nf5, buy5, fbs5, chg5 = m["nf5"], m["buy5"], m["fbs5"], m["chg5"]
    has_b, fco5, kor5, xl5, bxs_pct, ret_net5 = m["has_b"], m["fco5"], m["kor5"], m["xl5"], m["bxs_pct"], m["ret_net5"]
    acc_flow = nf5 > 0 and buy5 >= 3 and fbs5 >= 50
    acc_brok = (has_b and fco5 > 0 > (kor5 + xl5)) or (bxs_pct >= 10 and ret_net5 < 0)
    dist_flow = nf5 < 0 and buy5 <= 2 and fbs5 < 47
    dist_brok = (has_b and fco5 < 0 < (kor5 + xl5)) or (bxs_pct <= -10 and ret_net5 > 0)

    if acc_flow and acc_brok and (chg5 <= 1.5 or m["last_c"] <= m["lo20"] * 1.05):
        verdict, tone = "AKUMULASI DIVERGENSI+ — BUY ON WEAKNESS T1", "acc"
    elif acc_flow and acc_brok:
        verdict, tone = "AKUMULASI KUAT (FLOW + BANDAR SEARAH)", "acc"
    elif acc_flow or acc_brok:
        verdict, tone = "AKUMULASI SELEKTIF — WAIT & SEE", "acc"
    elif dist_flow and dist_brok:
        verdict, tone = "DISTRIBUSI KE RITEL — HINDARI / TUNGGU", "dist"
    elif dist_flow or dist_brok:
        verdict, tone = "TEKANAN DISTRIBUSI — TUNGGU REDA", "dist"
    else:
        verdict, tone = "FASE TRANSISI / NETRAL — PANTAU", "neu"

    # Result Bandarmologi periode (MMD) jadi penentu utama; sinyal 5H hanya konfirmasi/pantulan
    if mmd_res:
        lr = mmd_res["lRes"]
        lbl = f"{mmd_res['lv'][min(4, abs(lr))].upper()} {'DIST' if lr < 0 else 'ACC'}" if lr else "UNDETECTED"
        short_acc, short_dist = acc_flow or acc_brok, dist_flow or dist_brok
        sr = ms["lRes"] if ms else None
        slbl = (f"{mmd_res['lv'][abs(sr)].upper()} {'DIST' if sr < 0 else 'ACC'}" if sr else "UNDETECTED") + f" {ms['days']}H" if sr is not None else ""
        lbl_l = f"{lbl} {mmd_res['days']}H"
        if sr is not None and sr <= -2 < lr:
            verdict, tone = f"{lbl_l} → {slbl} — {'Akumulasi terputus' if lr > 0 else 'Distribusi baru'}, tunggu", "dist"
        elif sr is not None and sr >= 2 > lr:
            verdict, tone = f"{lbl_l} → {slbl} — Akumulasi awal, pantau", "neu"
        elif sr is not None and lr >= 2 and sr == -1:
            verdict, tone = f"{lbl_l} → {slbl} — Melemah, pantau", "neu"
        elif sr is not None and lr <= -2 and sr == 1:
            verdict, tone = f"{lbl_l} → {slbl} — Transisi, pantau", "neu"
        elif lr <= -2:
            verdict = (f"{lbl} — Inflow 5H cuma pantulan, tunggu" if short_acc
                       else f"{lbl} — Hindari, tunggu distribusi reda")
            tone = "dist"
        elif lr >= 2:
            verdict = (f"{lbl} — Koreksi 5H, wait & see" if short_dist
                       else f"{lbl} — Buy on Weakness")
            tone = "acc"
        elif lr == -1 and tone == "acc":
            verdict, tone = f"{lbl} vs ACC 5H — Transisi, pantau", "neu"
        elif lr == 1 and tone == "dist":
            verdict, tone = f"{lbl} vs DIST 5H — Transisi, pantau", "neu"
        if mmd_res.get("mixed"):
            verdict = verdict.replace(" — Buy on Weakness", " — pantau") + " · MIXED/KONFLIK"
            tone = "neu" if tone == "acc" else tone

    if not gate["ok"] and ("Buy on Weakness" in verdict or "BUY ON WEAKNESS" in verdict):
        verdict = verdict.replace(" — Buy on Weakness", " — wait & see").replace(" — BUY ON WEAKNESS T1", " — WAIT & SEE") + " · GATE BoW BELUM LOLOS"
    return verdict, tone


def cicil_status(tone: str, gate: dict) -> str | None:
    """Status AKSI: "siap" = BUY ON WEAKNESS (tone acc + gate lolos), "pantau" = WAIT & SEE (acc, gate gagal), selain itu None."""
    return ("siap" if gate["ok"] else "pantau") if tone == "acc" else None


def wh_core(g: pd.DataFrame, broker: pd.DataFrame | None = None, nets: dict | None = None,
            mmd_res: dict | None = None, mmd_short: dict | None = None) -> tuple:
    """Inti vonis Why & How (dipakai wh_result & Explorer): metrik, MMD pendek efektif, gate, vonis, tone."""
    g = g.sort_values("Date").reset_index(drop=True)
    m = wh_metrics(g, broker, nets)
    ms = mmd_short if mmd_res and mmd_short and mmd_short["days"] < mmd_res["days"] else None
    gate = cicil_gate(g)
    return (m, ms, gate, *wh_verdict(m, mmd_res, ms, gate))


def wh_result(g: pd.DataFrame, broker: pd.DataFrame | None = None, nets: dict | None = None, fund: dict | None = None,
              mmd_res: dict | None = None, mmd_short: dict | None = None, win_days: int | None = None,
              peers: list[dict] | None = None) -> dict:
    """Objek hasil tunggal Why & How; render_why/how/action dan panel UI hanya membaca objek ini."""
    g = g.sort_values("Date").reset_index(drop=True)
    m, ms, gate, verdict, tone = wh_core(g, broker, nets, mmd_res, mmd_short)
    fp20, nf5, nf20, chg5 = m["fp20"], m["nf5"], m["nf20"], m["chg5"]
    fco5, kor5, ret, bxs = m["fco5"], m["kor5"], m["ret_net5"], m["bxs_pct"]
    return {
        "verdict": verdict, "tone": tone, "cicil": cicil_status(tone, gate), "m": m, "gate": gate, "flow": flow_metrics(g, broker, win_days),
        "vsa": vsa_read(g, m, tone), "fund": fund, "fq": fund_read(fund, m["last_c"], tone),
        "sec": sector_compare(fund, peers), "sup": support_read(m, fund), "mmd": mmd_res, "mmd_short": ms,
        "tier": "HFP" if fp20 >= TH.FP_HFP else "MFP" if fp20 >= TH.FP_MFP else "LFP",
        "struct": ("derisk" if fp20 >= TH.FP_HFP and nf20 < 0 and nf5 < 0
                   else "selective" if fp20 >= TH.FP_HFP and nf5 > 0 and m["chg20"] < TH.STRUCT_CHG20_DROP else "part"),
        "corr_lv": ("foreign" if m["corr_ff"] >= TH.CORR_FF_STRONG else "diverge" if m["corr_ff"] < 0 and nf20 > 0 else "local"),
        "mech": ("absorb" if nf5 > 0 and chg5 < TH.MECH_CHG5_DROP
                 else "markup" if nf5 > 0 and m["has_b"] and fco5 > TH.MECH_MARKUP_FCO5_MIN
                 else "markdown" if nf5 < 0 and chg5 < 0 else "mixed"),
        "bmech": ("to_strong" if (fco5 > 0 > kor5 or ret < 0 < bxs) else "to_retail" if (fco5 < 0 < kor5 or ret > 0 > bxs)
                  else "fight"),
    }


ZONE_TXT = {
    "deep_acc": "Zona <b>Deep Value (≤ -2 SD)</b> — diskon ekstrem yang memicu institusi/value fund menyerap supply bawah",
    "deep": "Zona <b>Deep Value (≤ -2 SD)</b> — secara historis murah, namun tertekan outflow/distribusi institusi yang belum reda",
    "under": "Zona <b>Undervalued (-1 s/d -2 SD)</b> — harga sudah terdiskon di bawah pita wajar historis",
    "below_avg": "Diperdagangkan <b>di bawah rata-rata 5 tahun</b>",
    "premium": "Valuasi <b>di atas rata-rata 5 tahun (Premium)</b> — butuh pertumbuhan laba kuat",
}
SEC_TXT = {"disc": "diskon", "par": "setara", "prem": "premium"}
ROE_TXT = {"high": "tinggi/efisien", "solid": "solid", "low": "rendah"}
DER_TXT = {"low": "neraca benteng/tahan bunga tinggi", "mod": "moderat", "high": "leverage tinggi/sensitif bunga & kurs"}
EPS_TXT = {"up": "tumbuh stabil", "slow": "fluktuatif/melambat", "down": "tertekan"}
TIER_TXT = {"HFP": "High Foreign Power (HFP)", "MFP": "Medium Foreign Power (MFP)", "LFP": "Low Foreign Power (LFP)"}
CORR_TXT = {"foreign": "harga sangat dikendalikan asing", "diverge": "divergensi akumulasi saat harga turun",
            "local": "pergerakan lebih banyak digerakkan broker lokal/bandar"}
BMECH_TXT = {"to_strong": "Barang berpindah dari ritel (net sell) ke tangan kuat (akumulasi bersih).",
             "to_retail": "Waspada: ritel menampung buangan institusi ('tangkap pisau' / overhead supply).",
             "fight": "Pertarungan antar-institusi, ritel belum satu arah."}
VSA_TXT = {
    "climax_acc": " → terdeteksi <b>Stopping Volume / Climax Absorption</b> (lonjakan volume diserap pembeli besar).",
    "climax_dist": " → <b>High-Volume Distribution / Capitulation</b> (volume ledakan didominasi jualan institusi; tunggu <i>Secondary Test</i> volume rendah).",
    "no_supply": " → <b>Low Volume Test / No Supply</b> (tekanan jual mengering di atas support).",
    "supply": " → <b>Supply Dominance</b> (volume besar ditutup dekat low, jangan tangkap pisau).",
}


def render_why(res: dict) -> list[str]:
    """WHY (fundamental, valuasi, struktur indeks); hanya membaca wh_result()."""
    m, fund, fq, why = res["m"], res["fund"], res["fq"], []
    if fq:
        f = fund.get
        sec = f" ({fund['sector']} · {fund['industry']})" if f("sector") else ""
        v_parts = []
        if f("pbv_now") and f("pbv_avg"):
            v_parts.append(f"PBV <b>{f('pbv_now'):.2f}x</b> (avg 5Y {f('pbv_avg'):.2f}x)")
        if f("per_now") and f("per_avg"):
            v_parts.append(f"PER <b>{f('per_now'):.1f}x</b> (avg 5Y {f('per_avg'):.1f}x)")
        band_info = []
        if f("px_pbv1") and f("px_pbv2"):
            band_info.append(f"PBV -1SD/-2SD: <b>Rp{f('px_pbv1'):,} / Rp{f('px_pbv2'):,}</b>")
        if f("px_per1") and f("px_per2"):
            band_info.append(f"PER -1SD/-2SD: <b>Rp{f('px_per1'):,} / Rp{f('px_per2'):,}</b>")
        s_parts = []
        if sc := res["sec"]:
            for k, nm, d in (("pbv", "PBV", 2), ("per", "PER", 1)):
                if (x := sc[k])["lv"]:
                    s_parts.append(f"{nm} median <b>{x['med']:.{d}f}x</b> ({x['pct']:+.0f}%, {SEC_TXT[x['lv']]}, n={x['n']})")
        why.append(f"<b>Valuasi 5Y{sec}:</b> {ZONE_TXT[fq['zone']]}. {' · '.join(v_parts)}"
                   + (f" ({' | '.join(band_info)})." if band_info else ".")
                   + (f" <b>Vs sektor {sc['sector']}:</b> {' · '.join(s_parts)}." if s_parts else ""))
        f_parts = []
        if fq["roe_lv"]:
            f_parts.append(f"ROE <b>{f('roe'):.1f}%</b> ({ROE_TXT[fq['roe_lv']]})")
        if fq["der_lv"]:
            f_parts.append(f"DER <b>{f('der'):.2f}x</b> ({DER_TXT[fq['der_lv']]})")
        if f("dy"):
            f_parts.append(f"Div Yield <b>{f('dy'):.1f}%</b>{' (penahan downside kuat)' if fq['dy_high'] else ''}")
        if fq["eps_tr"]:
            f_parts.append(f"EPS Tahunan {f('eps_hist')} ({EPS_TXT[fq['eps_tr']]})")
        if f_parts:
            why.append(f"<b>Daya Tahan Fundamental:</b> {' · '.join(f_parts)}.")

    p_tier, fp20, nf5, nf20 = TIER_TXT[res["tier"]], m["fp20"], m["nf5"], m["nf20"]
    if res["struct"] == "derisk":
        why.append(f"<b>Faktor Struktural Indeks ({p_tier}, FP {fp20:.1f}%):</b> Kepemilikan & partisipasi asing sangat gemuk sehingga menjadi sasaran utama <b>de-risking / rebalancing pasif & aktif (MSCI)</b>; NF 20H keluar <b>Rp{nf20:,.1f} M</b> (5H: <b>Rp{nf5:,.1f} M</b>, z={m['z']:.1f}).")
    elif res["struct"] == "selective":
        why.append(f"<b>Rotasi Selektif Institusi ({p_tier}, FP {fp20:.1f}%):</b> Di tengah koreksi pasar ({m['chg20']:+.1f}% 20H), dana asing justru melakukan <b>selective accumulation</b> (NF 5H <b>+Rp{nf5:,.1f} M</b>, 20H <b>{nf20:+,.1f} M</b>, {m['buy5']}/5 hari beli) karena saham sudah mendiskon risiko outflow indeks.")
    else:
        why.append(f"<b>Struktur Partisipasi ({p_tier}, FP {fp20:.1f}%):</b> Porsi beli asing 5H (FBS) <b>{m['fbs5']:.1f}%</b> dengan Korelasi FF-Harga <b>{m['corr_ff']:+.1f}/10</b> "
                   f"({CORR_TXT[res['corr_lv']]}).")
    return why


def render_how(res: dict) -> list[str]:
    """HOW (bandarmologi, mekanisme flow, broker, konsentrasi, VSA); hanya membaca wh_result()."""
    m, mmd_res, mmd_short, how = res["m"], res["mmd"], res["mmd_short"], []
    nf5, chg5, buy5, fbs5 = m["nf5"], m["chg5"], m["buy5"], m["fbs5"]
    if mmd_res:
        nm = lambda lv: "Undetected" if not lv else f"{mmd_res['lv'][abs(lv)]} {'Acc' if lv > 0 else 'Dist'}"  # noqa: E731
        mx = lambda r: (" · <b>MIXED/KONFLIK</b>: Buyer×Seller dan Broker Pengendali berlawanan arah, Result hasil saling meniadakan"  # noqa: E731
                        " — jangan dibaca sebagai sinyal searah" if r.get("mixed") else "")
        how.append(f"<b>Bandarmologi Periode ({mmd_res['from']} – {mmd_res['to']}, {mmd_res['days']} hari broker):</b> "
                   f"Buyer×Seller <b>{mmd_res['bxs']:+.1f}%</b> ({nm(mmd_res['lB'])}) · Broker Pengendali <b>{mmd_res['ctl']:+.1f}%</b> ({nm(mmd_res['lP'])}) · "
                   f"Ritel <b>{mmd_res['ret']:+.1f}%</b> ({nm(mmd_res['lR']).replace('Acc', 'Buy').replace('Dist', 'Sell')}) → Result <b>{nm(mmd_res['lRes'])}</b>{mx(mmd_res)}.")
        if mmd_short:
            s = mmd_short
            how.append(f"<b>Bandarmologi {s['days']} Hari Terakhir ({s['from']} – {s['to']}):</b> "
                       f"Buyer×Seller <b>{s['bxs']:+.1f}%</b> ({nm(s['lB'])}) · Broker Pengendali <b>{s['ctl']:+.1f}%</b> ({nm(s['lP'])}) · "
                       f"Ritel <b>{s['ret']:+.1f}%</b> ({nm(s['lR']).replace('Acc', 'Buy').replace('Dist', 'Sell')}) → Result <b>{nm(s['lRes'])}</b>{mx(s)}.")
    if res["mech"] == "absorb":
        how.append(f"<b>Passive Absorption (Tampung di Bawah):</b> Harga ditekan turun <b>{chg5:+.1f}%</b> (5H), tetapi asing masuk bersih <b>+Rp{nf5:,.1f} M</b> ({buy5}/5 hari beli, FBS <b>{fbs5:.1f}%</b>). Institusi menebalkan <i>standing bid</i> untuk menyerap <i>panic selling / cut loss</i> tanpa perlu HAKA ke atas.")
    elif res["mech"] == "markup":
        how.append(f"<b>Markup Accumulation:</b> Harga bergerak <b>{chg5:+.1f}%</b> (5H) searah inflow asing <b>+Rp{nf5:,.1f} M</b> ({buy5}/5 hari beli, FBS <b>{fbs5:.1f}%</b>) — institusi mulai mengangkat harga karena <i>supply</i> bawah menipis.")
    elif res["mech"] == "markdown":
        how.append(f"<b>Aggressive Markdown / Outflow:</b> Harga turun <b>{chg5:+.1f}%</b> (5H) ditekan jualan bersih asing <b>Rp{nf5:,.1f} M</b> (FBS hanya <b>{fbs5:.1f}%</b>, z={m['z']:.1f}) — tekanan suplai institusi belum selesai.")
    else:
        unconf = ""
        if nf5 > 0:
            unconf = (f" Foreign & Co 5H <b>Rp{m['fco5']:+,.1f} M</b> belum ikut beli" if m["has_b"]
                      else " Data broker Foreign & Co belum tersedia") + " — inflow IDX belum terkonfirmasi broker asing, bukan Markup Accumulation."
        how.append(f"<b>Distribusi saat Rebound / Campuran:</b> Harga <b>{chg5:+.1f}%</b> (5H) namun NF 5H tercatat <b>Rp{nf5:+,.1f} M</b> ({buy5}/5 hari beli, FBS <b>{fbs5:.1f}%</b>).{unconf}")

    if m["has_b"] or m["top_b"]:
        b_txt = []
        if m["has_b"]:
            b_txt.append(f"Foreign & Co 5H <b>Rp{m['fco5']:+,.1f} M</b> vs Korban <b>Rp{m['kor5']:+,.1f} M</b> & XL <b>Rp{m['xl5']:+,.1f} M</b>")
        if m["top_b"]:
            tb_s = ", ".join(f"<b>{k}</b> ({v:+.1f}M)" for k, v in m["top_b"])
            ts_s = ", ".join(f"<b>{k}</b> ({v:+.1f}M)" for k, v in m["top_s"])
            b_txt.append(f"Top Buyer 5H: {tb_s} vs Top Seller: {ts_s} (Buyer×Seller <b>{m['bxs_pct']:+.1f}%</b>, Ritel <b>Rp{m['ret_net5']:+,.1f} M</b>)")
        how.append(f"<b>Peta Broker (5H):</b> {' | '.join(b_txt)}. {BMECH_TXT[res['bmech']]}")

    fm = res["flow"]
    how.append(f"<b>Konsentrasi Flow ({fm['from']} – {fm['to']}):</b> " + render_flow_conc(fm))

    v = res["vsa"]
    vsa_msg = (f"Volume hari terakhir <b>{v['v_ratio']:.2f}× MA20</b> (puncak 5H: {v['v5_max']:.2f}×), Close Position <b>{v['cp'] * 100:.0f}%</b> dari range harian"
               + (VSA_TXT[v["sig"]] if v["sig"] else f" (Support 20H: <b>Rp{m['lo20']:,.0f}</b> · Resistance 20H: <b>Rp{m['hi20']:,.0f}</b>)."))
    how.append(f"<b>Volume Spread Analysis (VSA):</b> {vsa_msg}")
    return how


def render_action(res: dict) -> str:
    """AKSI; hanya membaca wh_result() (gate dari cicil_gate, support & band dari support_read)."""
    gate, tone, s = res["gate"], res["tone"], res["sup"]
    sup_lv = f"<b>Rp{s['lo20']:,.0f}</b> ({s['dist']:+.1f}% dari close Rp{s['px']:,.0f})"
    val = (" Valuasi: " + ", ".join(f"close {'di bawah' if b['above'] else 'di atas'} {b['lb']} <b>Rp{b['px']:,}</b>"
                                    for b in s["bands"]) + ".") if s["bands"] else ""
    if res["cicil"] == "siap":
        action = (f"<b>BUY ON WEAKNESS (Tranche 1):</b> Antre di area bid/support {sup_lv} selama Foreign & Co dan NF 5H bertahan positif; "
                  f"batasi risiko jika close di bawah Rp{gate['stop']:,.0f}. Gate: {render_gate(gate)}.{val}")
    elif res["cicil"] == "pantau":
        action = (f"<b>WAIT & SEE (gate BoW belum lolos):</b> {'; '.join(gate['fails'])}. Tunggu harga mendekati bid {sup_lv}. "
                  f"Gate: {render_gate(gate)}.{val}")
    elif tone == "dist":
        action = f"<b>TUNGGU / HINDARI:</b> Jangan <i>average down</i> sebelum outflow asing menyusut ≥70%, FBS kembali ≥52% selama 3 hari, dan ritel berhenti menampung (BSCR < 0,8)."
    else:
        action = (f"<b>PANTAU:</b> Tunggu konfirmasi <i>Secondary Test</i> volume rendah di Support 20H {sup_lv} "
                  f"dan pergeseran broker pengendali ke akumulasi.{val}")
    return action


def why_how(g: pd.DataFrame, broker: pd.DataFrame | None = None, nets: dict | None = None, fund: dict | None = None,
            mmd_res: dict | None = None, mmd_short: dict | None = None, win_days: int | None = None,
            peers: list[dict] | None = None) -> dict:
    """Sintesis WHY & HOW: hitung sekali (wh_result), narasi hanya me-render objek yang sama."""
    res = wh_result(g, broker, nets, fund, mmd_res, mmd_short, win_days, peers)
    return {"verdict": res["verdict"], "tone": res["tone"], "cicil": res["cicil"], "why": render_why(res), "how": render_how(res),
            "action": render_action(res), "flow": res["flow"], "gate": res["gate"], "m": res["m"], "vsa": res["vsa"],
            "sec": res["sec"]}


def why_inputs(sym: str, dates: list[str], broker_days: int, nd: int = 0) -> tuple:
    """Input Why & How dari cache broker (tanpa fetch): broker grup, net 10H, MMD periode (nd hari, 0 = semua), MMD 10H."""
    if not (CACHE / "broker" / sym).is_dir():
        return None, None, None, None
    bds = dates[-broker_days:] if broker_days else []
    broker = broker_daily(sym, bds, fetch=False) if bds else None
    nets = {d: n for d in dates[-10:] if (n := _cached(sym, d))}
    return broker, nets or None, mmd_period(sym, dates[-nd:] if nd else dates), mmd_period(sym, dates, 10, 5)


def explorer_cicil(df: pd.DataFrame, dates: list[str], broker_days: int, fund_codes: set | None = None) -> dict:
    """Status cicil per saham = cicil_status() atas wh_core() dengan input default /why (periode MMD semua cache);
    saham di fund_codes ikut diberi status fundamental (fund_quality)."""
    out = {}
    for s, g in df.groupby("StockCode"):
        if len(g) < 21:
            continue
        _, _, gate, verdict, tone = wh_core(g, *why_inputs(s, dates, broker_days))
        if st := cicil_status(tone, gate):
            out[s] = {"st": st, "v": verdict, "fails": gate["fails"]}
            if fund_codes and s in fund_codes:
                out[s]["q"] = fund_quality(s, float(g.Close.iloc[-1]), tone)
    return out


def phase_info(mp: dict | None, ms: dict | None, tone: str, nf5: float) -> dict:
    """Badge fase chart: Result MMD periode (+ 10H bila lebih pendek); tanpa broker → arah NF 5H (wh_metrics)."""
    if not mp:
        acc = nf5 > 0
        return {"phase": "Akumulasi 5H" if acc else "Distribution 5H", "phase_tone": "acc" if acc else "dist",
                "phase_tip": "Net foreign flow 5 hari"}
    nm = lambda r: ("Undetected" if not r["lRes"] else f"{r['lv'][abs(r['lRes'])]} {'Acc' if r['lRes'] > 0 else 'Dist'}") + (" (Mixed)" if r.get("mixed") else "")  # noqa: E731
    short = ms and ms["days"] < mp["days"]
    return {"phase": f"{nm(mp)} {mp['days']}H" + (f" · {nm(ms)} {ms['days']}H" if short else ""), "phase_tone": tone,
            "phase_tip": f"Bandarmologi {mp['from']} – {mp['to']} ({mp['days']} hari broker)"
                         + (f" · {ms['from']} – {ms['to']} ({ms['days']} hari)" if short else "")
                         + " · daftar ritel default (pengecualian ritel-bandar di MMD tidak ikut)"}


def chart_data(df: pd.DataFrame, sym: str, broker: pd.DataFrame | None, fetch_fund: bool = False) -> dict:
    g = df[df.StockCode == sym].sort_values("Date").reset_index(drop=True)
    if len(g) < 10:
        sys.exit(f"Data {sym} kurang ({len(g)} hari)")
    dates = [d.strftime("%Y-%m-%d") for d in g.Date]
    prev = g.Close.shift(1).fillna(g.Close)
    if "Previous" in g:
        prev = g.Previous.where(g.Previous > 0).fillna(prev)
    op = g.OpenPrice.where(g.OpenPrice > 0).fillna(prev) if "OpenPrice" in g else prev
    op = op.clip(lower=g.Low, upper=g.High)
    candles = [{"time": d, "open": float(o), "high": float(h), "low": float(l), "close": float(c)}
               for d, o, h, l, c in zip(dates, op, g.High, g.Low, g.Close)]
    nf, c = g.nf, g.Close
    nets = {d: n for d in dates[-10:] if (n := _cached(sym, d))}
    fund = fund_data(sym, fetch=fetch_fund)
    mp = mmd_period(sym, dates)
    ms = mmd_period(sym, dates, 10, 5)
    wh = why_how(g, broker, nets or None, fund, mp, ms)
    m = wh["m"]
    ff = nf.cumsum()
    lines = {"FF": _ser(dates, ff)}
    daily = {"FF": _ser(dates, nf)}
    totals = {"FF": float(nf.sum())}
    corr = {"FF": m["corr_ff"]}
    if broker is not None:
        bd = [d for d in dates if d >= broker.index.min()]
        raw = broker.reindex(bd)
        b = raw.fillna(0)
        cb = pd.Series(c.values[-len(bd):], index=bd)
        for k in GROUPS:
            cum = b[k].cumsum()
            lines[k] = _ser(bd, cum.where(raw[k].notna()))
            daily[k] = _ser(bd, raw[k])
            totals[k] = float(b[k].sum())
            corr[k] = float(np.nan_to_num(cum.corr(cb)) * 10)
    up = c.diff() > 0
    stats = {}
    for n in (50, 100, 200):
        w = slice(-min(n, len(g)), None)
        inflow = (nf.iloc[w] > 0)
        k = int(inflow.sum())
        stats[n] = {"inflow": k, "pct": round(float((inflow & up.iloc[w]).sum() / k * 100), 0) if k else 0,
                    "n": int(min(n, len(g)))}
    streak, sign = 0, np.sign(nf.iloc[-1])
    for v in nf[::-1]:
        if np.sign(v) != sign or v == 0:
            break
        streak += 1
    z, nf1, nf20 = m["z"], m["nf1"], m["nf20"]
    hl = []
    if streak >= 3:
        hl.append(f"Foreign {'Inflow' if sign > 0 else 'Outflow'} {streak} hari berturut-turut")
    if z >= 2.5:
        hl.append(f"Inflow ekstrem hari ini (z={z:.1f})")
    elif z <= -2.5:
        hl.append(f"Outflow ekstrem hari ini (z={z:.1f})")
    if nf1 > 0 and nf20 < 0 and z > 1:
        hl.append("Inflow signifikan dalam fase distribusi")
    if nf1 < 0 and nf20 > 0 and z < -1:
        hl.append("Outflow signifikan dalam fase akumulasi")
    if m["last_c"] <= m["lo20"] * 1.02 and nf20 > 0:
        hl.append("Divergensi: harga di low 20H, asing akumulasi 20H")
    if m["has_b"] and len(broker) >= 5:
        if m["fco5"] > 0 > m["kor5"]:
            hl.append("Foreign & Co akumulasi, Korban distribusi (5H)")
        elif m["fco5"] < 0 < m["kor5"]:
            hl.append("Foreign & Co distribusi ke Korban (5H)")
        if m["xl5"] > 0 > m["fco5"]:
            hl.append("Batalion XL menampung jualan Foreign & Co (5H)")
    if broker is not None and (miss := len(bd) - len(broker)) > 0:
        hl.append(f"⚠\ufe0e Data broker Stockbit kosong {miss} dari {len(bd)} hari — garis broker belum lengkap (refresh untuk coba lagi)")
    ffs = g.WeightForIndex.iloc[-1] or g.ListedShares.iloc[-1]
    last = g.iloc[-1]
    return {
        "sym": sym, "asof": dates[-1], "start": dates[0],
        "price": float(last.Close), "chg": float((last.Close / prev.iloc[-1] - 1) * 100),
        "candles": candles, "lines": lines, "daily": daily,
        "fp": _ser(dates, g.fp, 1), "fbs": _ser(dates, g.fbs, 1),
        "vol": _ser(dates, g.Volume / 1e6, 2), "freq": _ser(dates, g.Frequency, 0), "totals": totals, "corr": corr, "stats": stats, "highlights": hl,
        "nf": [{"time": d, "value": round(float(v), 2), "color": "#f97316" if v >= 0 else "#dc2626"}
               for d, v in zip(dates, nf)],
        "value": _ser(dates, g.Value / 1e9, 1),
        "info": {"fp": m["fp20"], "fbs": m["fbs5"],
                 "own": float(g.nf_sh.sum() / ffs * 100) if ffs else 0, "corr_ff": m["corr_ff"],
                 "value": float(last.Value / 1e9), "nf_last": nf1,
                 **phase_info(mp, ms, wh["tone"], m["nf5"])},
        "own": _ser(dates, g.nf_sh / ffs * 100, 5) if ffs else [],
        "mmd": {"from": mp["from"], "to": mp["to"]} if mp else None,
        "broker": broker is not None, "broker_start": bd[0] if broker is not None else None,
        "fund": fund, "why_how": wh,
    }


def explorer_data(df: pd.DataFrame) -> dict:
    rows = []
    for s, g in df.groupby("StockCode"):
        g = g.sort_values("Date")
        if len(g) < 21:
            continue
        nf, c, v = g.nf.values, g.Close.values, g.Value.values / 1e9
        ch = lambda k: float((c[-1] / c[-k - 1] - 1) * 100) if c[-k - 1] else 0  # noqa: E731
        sm = lambda k: float(nf[-k:].sum())  # noqa: E731
        fp = float(g.fp.tail(20).mean())
        rows.append({
            "code": s, "close": float(c[-1]), "fp": round(fp, 1),
            "power": "HFP" if fp >= 45 else "MFP" if fp >= 25 else "LFP",
            "avg10": round(float(v[-10:].mean()), 1),
            **{f"nf{k}": round(sm(k), 2) for k in (1, 2, 5, 20)},
            **{f"chg{k}": round(ch(k), 2) for k in (1, 2, 5, 20)},
            **{f"ratio{k}": round(sm(k) / v[-k:].sum() * 100, 2) if v[-k:].sum() else 0 for k in (1, 2, 5, 20)},
            "in5": int((nf[-5:] > 0).sum()), "spark": [round(float(x), 2) for x in nf[-20:]],
        })
    return {"asof": df.Date.max().strftime("%Y-%m-%d"), "n": len(rows), "rows": rows,
            "cicil_th": {"dist": TH.CICIL_BID_DIST_MAX, "rr": TH.CICIL_RR_MIN, "val": TH.CICIL_VALUE_MIN},
            "good_th": {"roe": TH.ROE_SOLID, "der": TH.DER_MOD, "dy": TH.DY_HIGH, "val": TH.FUNDA_VALUE_MIN,
                        "cheap": list(TH.FUNDA_CHEAP_ZONES)}}


def html_of(template: str, data: dict) -> str:
    html = (HERE / "templates" / template).read_text(encoding="utf-8")
    if "<!--__QUEUE__-->" in html:
        html = html.replace("<!--__QUEUE__-->", (HERE / "templates" / "_queue.html").read_text(encoding="utf-8"))
    html = html.replace("</head>", (HERE / "templates" / "_pwa.html").read_text(encoding="utf-8") + "</head>", 1)
    return html.replace("/*__DATA__*/null", json_dump(data).replace("<", "\\u003c"))


PWA_FILES = {"manifest.webmanifest": "application/manifest+json", "sw.js": "text/javascript; charset=utf-8",
             "spa.js": "text/javascript; charset=utf-8", "palette.js": "text/javascript; charset=utf-8",
             "icon-192.png": "image/png", "icon-512.png": "image/png", "icon-maskable-512.png": "image/png",
             "apple-touch-icon.png": "image/png"}


def serve_pwa(h, path: str) -> bool:
    """File PWA publik (tanpa login): manifest, service worker, ikon."""
    if path not in PWA_FILES:
        return False
    b = (HERE / "static" / path).read_bytes()
    h.send_response(200)
    h.send_header("Content-Type", PWA_FILES[path])
    h.send_header("Content-Length", str(len(b)))
    h.send_header("Cache-Control", "no-cache" if not path.endswith(".png") else "public, max-age=86400")
    h.send_header("X-Content-Type-Options", "nosniff")
    h.end_headers()
    h.wfile.write(b)
    return True


def serve(df: pd.DataFrame, broker_days: int, port: int, open_it: bool) -> None:
    import threading
    import webbrowser
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    tickers = sorted(df.StockCode.unique())
    dates = sorted(df.Date.dt.strftime("%Y-%m-%d").unique())
    explorer = explorer_data(df)
    lock = threading.Lock()
    import queue
    jobs: dict[str, dict] = {}
    q: queue.PriorityQueue = queue.PriorityQueue()

    def worker():
        while True:
            *_, sym, ds = q.get()
            j = jobs[sym]
            if j["state"] != "queued":
                continue
            if j.get("bg") and live_mod.active():
                time.sleep(10)
                q.put((1, j["total"], time.time(), sym, ds))
                continue
            j.update(state="running", started=time.time())

            def tick():
                j["done"] += 1

            def stop():
                return j.get("bg") and any(x["state"] == "queued" and not x.get("bg") for x in list(jobs.values()))
            with lock:
                left = broker_fetch(sym, ds, workers=1, progress=tick, stop=stop)
            if left and stop():
                j.update(state="queued", started=None, queued=time.time())
                q.put((1, len(left), time.time(), sym, ds))
                print(f"[broker] {sym} (latar) dijeda, saham yang dibuka didahulukan", flush=True)
                continue
            j.update(state="done", failed=len(left), ts=time.time(), ended=time.time())
            print(f"[broker] {sym} selesai, gagal {len(left)} hari", flush=True)

    threading.Thread(target=worker, daemon=True).start()
    _mmdx: list = []
    fund_tried: dict[str, float] = {}

    def fund_cached(sym):
        f = CACHE / "fund" / f"{sym}.json"
        if not f.exists():
            return fund_data(sym, fetch=True)
        if time.time() - f.stat().st_mtime >= 86400 and time.time() - fund_tried.get(sym, 0) > 600:
            fund_tried[sym] = time.time()
            threading.Thread(target=fund_data, args=(sym, True), daemon=True).start()
        return fund_data(sym, fetch=False)

    def keep_warm():
        while True:
            time.sleep(180)
            try:
                df.select_dtypes("number").to_numpy().sum()
                if _mmdx:
                    for g in _mmdx[0].px.values():
                        g.to_numpy().sum()
            except Exception:  # noqa: BLE001, S110
                pass

    threading.Thread(target=keep_warm, daemon=True).start()
    cicil_scan: dict = {}

    def cicil_loop():
        while True:
            try:
                import syariah as sy
                t0, syc = time.time(), set(sy.codes(refresh=True))
                rows = explorer_cicil(df, dates, broker_days, syc)
                cicil_scan.update(rows=rows, ts=time.time(), asof=dates[-1], ttl=TH.CICIL_SCAN_REFRESH)
                print(f"[cicil] {sum(r['st'] == 'siap' for r in rows.values())} buy on weakness ({time.time() - t0:.0f} dtk)", flush=True)
                # fundamental saham syariah berstatus akumulasi yang belum/kedaluwarsa di cache → ambil dari Yahoo, lalu nilai ulang
                for s in [s for s, r in rows.items() if "q" in r and time.time() - fund_tried.get(s, 0) > 3600
                          and (not (f := CACHE / "fund" / f"{s}.json").exists() or time.time() - f.stat().st_mtime >= 86400)]:
                    fund_tried[s] = time.time()
                    fund_data(s, fetch=True)
                    rows[s]["q"] = fund_quality(s, float(df[df.StockCode == s].Close.iloc[-1]), "acc")
            except Exception as e:  # noqa: BLE001
                print(f"[cicil] gagal: {e}", flush=True)
            time.sleep(TH.CICIL_SCAN_REFRESH)

    threading.Thread(target=cicil_loop, daemon=True).start()

    def restarter(at: list[str]):
        t0, last_try = time.time(), 0.0
        while True:
            time.sleep(30)
            now = dt.datetime.now()
            if time.time() - t0 > 300 and now.strftime("%H:%M") in at:
                print("[serve] restart terjadwal (muat data IDX terbaru)", flush=True)
                os._exit(3)
            # IDX kadang belum publish saat restart sore: cek ulang tiap 15 menit sampai data hari ini ada
            if (now.weekday() < 5 and now.hour >= 17 and dates[-1] < f"{now:%Y-%m-%d}"
                    and time.time() - last_try > 900):
                last_try = time.time()
                try:
                    import ff_pro
                    if ff_pro.Idx().day(now.date()):
                        print("[serve] data IDX hari ini tersedia — restart untuk memuat", flush=True)
                        os._exit(3)
                except Exception as e:  # noqa: BLE001
                    print(f"[serve] cek data IDX hari ini gagal: {e}", flush=True)

    if at := os.environ.get("FF_PRO_RESTART_AT"):
        threading.Thread(target=restarter, args=(at.split(","),), daemon=True).start()

    def idx_eod_loop():
        """Isi IDX EOD (hari ini + gap terbaru) tanpa menunggu laptop; restart bila data hari ini masuk."""
        import backfill_idx as bf
        fail_streak, done_day = 0, None
        while True:
            now = dt.datetime.now()
            today = now.date()
            if done_day == today:
                time.sleep(300)
                continue
            try:
                r = bf.eod_once(now=now, fail_streak=fail_streak)
            except Exception as e:  # noqa: BLE001
                print(f"[idx-eod] gagal: {e}", flush=True)
                fail_streak += 1
                time.sleep(TH.IDX_EOD_RETRY_S)
                continue
            fail_streak = r["fail_streak"]
            if r["status"] == "wait":
                time.sleep(60)
            elif r["status"] == "ok":
                done_day = today
                if dates[-1] < f"{today:%Y-%m-%d}":
                    print("[idx-eod] data IDX hari ini tersedia — restart untuk memuat", flush=True)
                    os._exit(3)
                time.sleep(300)
            elif r["status"] == "give_up":
                done_day = today
                time.sleep(300)
            else:
                time.sleep(TH.IDX_EOD_RETRY_S)

    threading.Thread(target=idx_eod_loop, daemon=True).start()

    mmdx_lock = threading.Lock()

    def mmdx():
        with mmdx_lock:
            if not _mmdx:
                import mmd
                _mmdx.append(mmd.Explorer(df))
        return _mmdx[0]

    threading.Thread(target=mmdx, daemon=True).start()

    import own as own_mod
    own = own_mod.Own(df)
    threading.Thread(target=own.auto, daemon=True).start()

    import konglo as kg
    kpv: list = []
    fq: queue.Queue = queue.Queue()
    fq_set: set[str] = set()

    def fund_worker():
        while True:
            sym = fq.get()
            try:
                fund_data(sym, fetch=True)
            finally:
                fq_set.discard(sym)

    threading.Thread(target=fund_worker, daemon=True).start()

    def funda_api():
        import syariah as sy
        r = funda_data(explorer["rows"], lambda s: fund_data(s, fetch=False), set(sy.codes()))
        for s in r["pending"]:
            if s not in fq_set and time.time() - fund_tried.get(s, 0) > 600:
                fund_tried[s] = time.time()
                fq_set.add(s)
                fq.put(s)
        r["fund_queue"] = len(fq_set)
        return r

    def konglo_api(p):
        if not kpv:
            kpv.append(kg.pivots(df))
        r = kg.konglo_data(None, None, p.get("date"), p.get("period", "1H"), own,
                           lambda s: fund_data(s, fetch=False), kpv[0], int(p.get("top", 5)))
        for s in r["fund_pending"]:
            if s not in fq_set and time.time() - fund_tried.get(s, 0) > 600:
                fund_tried[s] = time.time()
                fq_set.add(s)
                fq.put(s)
        r["fund_queue"] = len(fq_set)
        return r

    import live as live_mod
    import premarket as pm
    pm_cache: dict = {}

    def premarket_api(p):
        if not kpv:
            kpv.append(kg.pivots(df))
        key = (p.get("date") or dates[-1], float(p.get("min_value", 20)), float(p.get("min_fp", 20)),
               min(int(p.get("top", 30)), 100))
        ts, r = pm_cache.get(key, (0, None))
        if r is None or r["fund_pending"] or time.time() - ts > 300:
            r = pm.premarket_data(df, key[0], key[1], key[2], key[3], lambda s: fund_data(s, fetch=False), kpv[0])
            pm_cache[key] = (time.time(), r)
        for s in r["fund_pending"]:
            if s not in fq_set and time.time() - fund_tried.get(s, 0) > 600:
                fund_tried[s] = time.time()
                fq_set.add(s)
                fq.put(s)
        if broker_days and not live_mod.active():
            for x in r["rows"]:
                enqueue(x["code"], dates[-broker_days:], bg=True)
        return {**r, "fund_queue": len(fq_set)}

    def premarket_prefetch():
        time.sleep(20)
        while True:
            try:
                premarket_api({})
            except Exception as e:  # noqa: BLE001
                print(f"[broker] prefetch watchlist gagal: {e}", flush=True)
            time.sleep(1800)

    def enqueue(sym, ds, bg=False):
        if SB_MODE == "off":
            return 0
        miss = broker_missing(sym, ds)
        j = jobs.get(sym)
        if not miss:
            return 0
        if j and j["state"] == "done":
            hold = 21600 if bg and j["failed"] >= j["total"] else 600
            if time.time() - j["ts"] < hold:
                return 0
        if not (j and j["state"] in ("queued", "running")):
            jobs[sym] = {"state": "queued", "total": len(miss), "done": 0, "failed": 0, "ts": time.time(),
                         "queued": time.time(), "ds": ds, "bg": bg}
            q.put((int(bg), len(miss), time.time(), sym, ds))
        elif not bg and j.get("bg"):
            j.update(bg=False)
            if j["state"] == "queued":
                j.update(ds=ds, total=len(miss))
                q.put((0, len(miss), time.time(), sym, ds))
        return len(miss)

    threading.Thread(target=premarket_prefetch, daemon=True).start()

    import ihsg as ih
    ih_cache: dict = {}
    ih.TICKERS = set(tickers)
    ih.context()

    pf_lock, pfx = threading.Lock(), {}

    def pf_ctx() -> dict:
        with pf_lock:
            if not pfx:
                import portfolio as pf
                pfx.update(pf=pf, store=pf.Store(CACHE / "portfolio.db"),
                           mkt=pf.Market(df, lambda: ih.jkse(dates[-1])))
        return pfx

    def pf_signal(sym: str) -> dict | None:
        """Sinyal Why & How untuk Evaluasi Portofolio: input sama dengan Explorer (why_inputs + wh_core)."""
        g = df[df.StockCode == sym]
        if len(g) < 21:
            return None
        m, _, gate, verdict, tone = wh_core(g, *why_inputs(sym, dates, broker_days))
        return {"verdict": verdict, "tone": tone, "gate": gate, "st": cicil_status(tone, gate),
                **{k: m[k] for k in ("nf5", "nf20", "fp20", "chg5", "chg20", "lo20", "hi20")}}

    def ihsg_api(p):
        u = p.get("u", "ihsg")
        if u not in ih.UNIVERSES:
            raise ValueError(u)
        if not kpv:
            kpv.append(kg.pivots(df))
        ts, r = ih_cache.get(u, (0, None))
        if r is None or time.time() - ts > 120:
            r = ih.ihsg_data(kpv[0], u)
            ih_cache[u] = (time.time(), r)
        if broker_days and not live_mod.active():
            for c in r["prefetch"]:
                enqueue(c, dates[-min(broker_days, ih.PREFETCH_DAYS):], bg=True)
        return r

    import nfheat as nh
    threading.Thread(target=nh.sectors, kwargs={"fetch": True}, daemon=True).start()
    threading.Thread(target=ih.hist_build, daemon=True).start()
    import syariah as sy
    threading.Thread(target=sy.codes, kwargs={"refresh": True}, daemon=True).start()
    nh_cache: dict = {}

    def nfheat_api(p):
        if not kpv:
            kpv.append(kg.pivots(df))
        key = p.get("date") or ""
        ts, r = nh_cache.get(key, (0, None))
        if r is None or time.time() - ts > 600:
            r = nh.nf_heat(kpv[0], nh.sectors(), kg.groups(), p.get("date"))
            nh_cache[key] = (time.time(), r)
        return r

    lv = live_mod.Live(df, lambda: premarket_api({}))
    lv.run()

    def queue_status():
        now, ahead, rows = time.time(), 0.0, []
        rank = {"running": 0, "queued": 1, "done": 2}
        for sym, j in sorted(list(jobs.items()), key=lambda x: (rank.get(x[1]["state"], 3), bool(x[1].get("bg")),
                                                             x[1]["total"] if x[1]["state"] == "queued" else 0,
                                                             x[1].get("queued", 0))):
            if j["state"] == "done" and now - j["ts"] > 1800:
                continue
            miss = len(broker_missing(sym, j.get("ds", [])))
            st, en = j.get("started"), j.get("ended")
            if j["state"] != "done":
                ahead += miss / 3
            rows.append({"sym": sym, "state": j["state"], "bg": bool(j.get("bg")), "total": j["total"], "ok": max(0, j["total"] - miss),
                         "left": miss, "tried": j["done"], "failed": j["failed"] if j["state"] == "done" else 0,
                         "wait": round((st or now) - j.get("queued", j["ts"])),
                         "run": round((en or now) - st) if st else 0,
                         "eta": round(ahead, 1) if j["state"] != "done" else 0})
        return {"rows": rows, "rate": 3}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, code, body, ctype="text/html; charset=utf-8"):
            b = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(b)

        def fail(self, code, title, msg=""):
            if "text/html" not in self.headers.get("Accept", ""):
                return self.send(code, json.dumps({"error": title}), "application/json")
            ref = f"{time.strftime('%H%M%S')}-{os.urandom(2).hex()}" if code >= 500 else ""
            if ref:
                import traceback
                print(f"[serve] error {ref} {self.command} {self.path}\n{traceback.format_exc()}", flush=True)
            return self.send(code, html_of("error.html", {"code": code, "title": title, "msg": msg, "ref": ref,
                                                          "path": self.path.split("?")[0][:200]}))

        def do_GET(self):
            try:
                self._get()
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception:  # noqa: BLE001
                try:
                    self.fail(500, "Terjadi gangguan di server",
                              "Permintaan Anda tidak dapat diproses saat ini. Data Anda aman — silakan coba lagi "
                              "beberapa saat lagi atau kembali ke beranda.")
                except Exception:  # noqa: BLE001
                    pass

        def _get(self):
            path = self.path.split("?")[0].strip("/")
            if path == "healthz":
                return self.send(200, "ok", "text/plain")
            if serve_pwa(self, path) or gate(self):
                return None
            if path in ("stock-explorer", "explorer"):
                return self.send(200, html_of("explorer.html", {**explorer, "syariah": sy.codes()}))
            if path.startswith("chart/"):
                sym = path[6:].upper()
                if sym not in tickers:
                    return self.fail(404, "Kode saham tidak ditemukan",
                                     f"Ticker {sym[:12]} tidak ada di data IDX. Periksa kembali kodenya (contoh: BBRI, TLKM).")
                bds = dates[-broker_days:] if broker_days else []
                pending = enqueue(sym, bds) if bds else 0
                broker = broker_daily(sym, bds, fetch=False) if bds else None
                try:
                    data = chart_data(df, sym, broker)
                except SystemExit as e:
                    return self.fail(422, "Data saham belum cukup", str(e))
                data["tickers"] = tickers
                data["broker_pending"] = pending
                data["syariah"] = sym in set(sy.codes())
                print(f"[serve] chart {sym}", flush=True)
                return self.send(200, html_of("chart.html", data))
            if path == "tickers":
                return self.send(200, json.dumps(tickers), "application/json")
            if path == "queue":
                return self.send(200, json.dumps(queue_status()), "application/json")
            if path == "cicil":
                return self.send(200, json.dumps(cicil_scan or {"state": "loading"}), "application/json")
            if path == "fundaapi":
                return self.send(200, json_dump(funda_api()), "application/json")
            if path.startswith("status/"):
                sym = path[7:].upper()
                j = dict(jobs.get(sym) or {"state": "none"})
                j.pop("ds", None)
                rows = [r for r in queue_status()["rows"] if r["state"] != "done"]
                if (i := next((k for k, r in enumerate(rows) if r["sym"] == sym), None)) is not None:
                    j.update(eta=rows[i]["eta"], ahead=[r["sym"] for r in rows[:i]])
                qd = self.path.partition("days=")[2].split("&")[0]
                nd = int(qd) if qd.isdigit() else broker_days
                j["missing"] = len(broker_missing(sym, dates[-nd:])) if nd else 0
                return self.send(200, json.dumps(j), "application/json")
            if path.startswith("why/"):
                sym = path[4:].upper()
                if sym not in tickers:
                    return self.send(404, json.dumps({"error": "not found"}), "application/json")
                g = df[df.StockCode == sym].sort_values("Date").reset_index(drop=True)
                fund = fund_cached(sym)
                qd = self.path.partition("days=")[2].split("&")[0]
                nd = int(qd) if qd.isdigit() else 0
                broker, nets, mp, ms = why_inputs(sym, dates, broker_days, nd)
                wh = why_how(g, broker, nets, fund, mp, ms, nd or None)
                return self.send(200, json.dumps({"fund": fund, "why_how": wh, "days": nd,
                                                  "phase": phase_info(mp, ms, wh["tone"], wh["m"]["nf5"]),
                                                  "mmd": {"from": mp["from"], "to": mp["to"]} if mp else None},
                                                 default=float), "application/json")
            if path.startswith("mmd/"):
                import mmd
                sym = path[4:].upper()
                if sym not in tickers:
                    return self.fail(404, "Kode saham tidak ditemukan",
                                     f"Ticker {sym[:12]} tidak ada di data IDX. Periksa kembali kodenya (contoh: BBRI, TLKM).")
                ds = dates[-mmd.DAYS:]
                pending = enqueue(sym, ds)
                nets = {d: n for d in ds if (n := _cached(sym, d))}
                try:
                    data = mmd.mmd_data(df, sym, nets or None)
                except SystemExit as e:
                    return self.fail(422, "Data saham belum cukup", str(e))
                lq = lv.overlay(sym)["quote"] if lv.is_live() else None
                if lq and lq["live"] and lq["date"] > data["asof"]:
                    d0, f = lq["date"], lv.flow_today(sym)
                    data["candles"].append({"time": d0, "open": lq["open"], "high": lq["high"], "low": lq["low"],
                                            "close": lq["last"]})
                    data["vol"].append({"time": d0, "value": round(lq["vol"] / 1e6, 2)})
                    data["value"][d0] = lq["value"] or 0.0
                    data["nf"][d0] = 0.0
                    if f:
                        data["nets"][d0] = f["net"]
                    data["live"] = {"date": d0, "time": lq["time"], "flow_t": f["t"] if f else None}
                data["tickers"] = tickers
                data["broker_pending"] = pending
                data["fetch_days"] = len(ds)
                print(f"[serve] mmd {sym}", flush=True)
                return self.send(200, html_of("mmd.html", data))
            if path == "own":
                return self.send(200, html_of("own.html", {"tickers": tickers}))
            if path.startswith("ownapi/"):
                from urllib.parse import parse_qsl
                p = dict(parse_qsl(self.path.partition("?")[2]))
                return self.send(200, json.dumps(own.api(path[7:], p), default=float), "application/json")
            if path == "konglo":
                return self.send(200, html_of("konglo.html", {"tickers": tickers, "dates": dates[-60:]}))
            if path == "kongloapi":
                from urllib.parse import parse_qsl
                p = dict(parse_qsl(self.path.partition("?")[2]))
                return self.send(200, json.dumps(konglo_api(p), default=float), "application/json")
            if path == "guest":
                from urllib.parse import parse_qs
                nxt = _safe_next(parse_qs(self.path.partition("?")[2]).get("next", ["/"])[0])
                return self.send(200, html_of("guest.html", {"next": nxt}))
            if path in ("", "ihsg"):
                return self.send(200, html_of("ihsg.html", {"universes": ih.UNIVERSES}))
            if path == "ihsgctx":
                return self.send(200, json.dumps(ih.context(), default=float), "application/json")
            if path == "ihsghist":
                return self.send(200, json.dumps(ih.hist_data(), default=float), "application/json")
            if path == "ihsgnews":
                from urllib.parse import parse_qsl
                nid = dict(parse_qsl(self.path.partition("?")[2])).get("id", "")
                a = ih.article(nid) if len(nid) == 12 and all(c in "0123456789abcdef" for c in nid) else None
                if a is None:
                    return self.send(404, json.dumps({"error": "berita tidak ada di daftar terkurasi"}), "application/json")
                return self.send(200, json.dumps(a, default=float), "application/json")
            if path == "nfheatapi":
                from urllib.parse import parse_qsl
                p = dict(parse_qsl(self.path.partition("?")[2]))
                if p.get("date") and p["date"] not in dates:
                    return self.send(400, json.dumps({"error": "tanggal tidak valid"}), "application/json")
                return self.send(200, json.dumps(nfheat_api(p), default=float), "application/json")
            if path == "ihsgapi":
                from urllib.parse import parse_qsl
                try:
                    r = ihsg_api(dict(parse_qsl(self.path.partition("?")[2])))
                except ValueError:
                    return self.send(400, json.dumps({"error": "parameter tidak valid"}), "application/json")
                try:
                    lvo = ih.live(lv, kpv[0], r["u"], r)
                except Exception as e:  # noqa: BLE001
                    lvo = {"on": False, "active": live_mod.active(), "err": str(e)[:160]}
                try:
                    mkt = lv.market() if lv.quotes else None
                except Exception:  # noqa: BLE001
                    mkt = None
                return self.send(200, json.dumps({**{k: v for k, v in r.items() if k != "prefetch"}, "live": lvo, "mkt": mkt,
                                                  "queue": bool(broker_days) and SB_MODE != "off"}, default=float),
                                 "application/json")
            if path in ("pre-market-watchlist", "premarket", "live"):
                self.send_response(302)
                self.send_header("Location", "/watchlist?from=" + ("live" if path == "live" else "pm"))
                self.end_headers()
                return
            if path == "watchlist":
                return self.send(200, html_of("watchlist.html", {"tickers": tickers, "dates": dates[-60:], "syariah": sy.codes()}))
            if path == "premarketapi":
                from urllib.parse import parse_qsl
                p = dict(parse_qsl(self.path.partition("?")[2]))
                try:
                    return self.send(200, json.dumps(premarket_api(p), default=float), "application/json")
                except ValueError:
                    return self.send(400, json.dumps({"error": "parameter tidak valid"}), "application/json")
            if path == "liveapi":
                from urllib.parse import parse_qsl
                p = dict(parse_qsl(self.path.partition("?")[2]))
                op, sym = p.get("op", "pulse"), p.get("sym", "").upper()
                if sym and sym not in tickers or op in ("pin", "quote") and not sym:
                    return self.send(404, json.dumps({"error": "ticker tidak dikenal"}), "application/json")
                fn = {"pulse": lv.pulse, "monitor": lv.monitor, "flow": lv.flows,
                      "pin": lambda: {"pins": lv.pin(sym)}, "quote": lambda: lv.overlay(sym)}.get(op)
                if not fn:
                    return self.send(400, json.dumps({"error": "op tidak valid"}), "application/json")
                return self.send(200, json.dumps(fn(), default=float), "application/json")
            if path == "portfolio":
                return self.send(200, html_of("portfolio.html", {"tickers": tickers, "user": current_user(self),
                                                                 "accounts": list(accounts()) or ["local"],
                                                                 "names": {a: TH.PF_ACCOUNT_NAMES.get(a, a) for a in list(accounts()) or ["local"]},
                                                                 "asof": dates[-1], "lot": TH.PF_LOT,
                                                                 "fee": {"BUY": TH.PF_FEE_BUY, "SELL": TH.PF_FEE_SELL},
                                                                 "xirr_min": TH.PF_XIRR_MIN_DAYS,
                                                                 "ev": {"cut": TH.PF_EV_CUT_PCT, "stop_mult": TH.CICIL_STOP_MULT,
                                                                        "xirr_days": TH.PF_EV_XIRR_RELIABLE_DAYS}}))
            if path == "pfapi":
                from urllib.parse import parse_qsl
                p = dict(parse_qsl(self.path.partition("?")[2]))
                user = current_user(self)
                if not user:
                    return self.send(401, json.dumps({"error": "login diperlukan"}), "application/json")
                if p.get("op") == "ticker" and p.get("sym", "").upper() not in tickers:
                    return self.send(404, json.dumps({"error": "ticker tidak dikenal"}), "application/json")
                c = pf_ctx()
                try:
                    wl = [r["code"] for r in lv.watch()] if TH.PF_TX_WL_SORT else None
                    res = c["pf"].api_get(c["store"], user, p, c["mkt"], list(accounts()) or ["local"], pf_signal,
                                          wl_order=wl)
                except ValueError as e:
                    return self.send(400, json.dumps({"error": str(e)}), "application/json")
                return self.send(200, json.dumps(res, default=float), "application/json")
            if path == "docs":
                return self.send(200, html_of("docs.html", {"asof": dates[-1], "n": len(tickers)}))
            if path == "mmd-explorer":
                return self.send(200, html_of("mmd_explorer.html", {**mmdx().meta(), "tickers": tickers}))
            if path == "mmdx":
                from urllib.parse import parse_qsl
                p = dict(parse_qsl(self.path.partition("?")[2]))
                j = mmdx().start(p)
                body = {k: j.get(k) for k in ("state", "done", "total", "failed", "error", "a", "b")}
                if j["state"] == "done":
                    body["rows"] = j["rows"]
                return self.send(200, json.dumps(body, default=float), "application/json")
            self.fail(404, "Halaman tidak ditemukan",
                      "Alamat yang Anda buka tidak tersedia atau sudah dipindah. Pilih halaman dari menu di kiri "
                      "atau daftar di bawah.")

        def _pf_post(self):
            from urllib.parse import urlparse
            js = "application/json"
            user = current_user(self)
            org = self.headers.get("Origin")
            if not user:
                return self.send(401, json.dumps({"error": "login diperlukan"}), js)
            if org and urlparse(org).netloc != self.headers.get("Host"):
                return self.send(403, json.dumps({"error": "origin tidak diizinkan"}), js)
            n = int(self.headers.get("Content-Length") or 0)
            if not self.headers.get("Content-Type", "").startswith(js) or not 0 < n <= 8192:
                return self.send(400, json.dumps({"error": "permintaan tidak valid"}), js)
            try:
                body = json.loads(self.rfile.read(n))
                if not isinstance(body, dict):
                    raise ValueError
            except ValueError:
                return self.send(400, json.dumps({"error": "JSON tidak valid"}), js)
            c = pf_ctx()
            today = dt.datetime.now(dt.timezone(dt.timedelta(hours=7))).date().isoformat()
            try:
                res = c["pf"].api_post(c["store"], user, body, c["mkt"], today)
            except LookupError as e:
                return self.send(404, json.dumps({"error": str(e)}), js)
            except ValueError as e:
                return self.send(400, json.dumps({"error": str(e)}), js)
            print(f"[serve] portfolio {body.get('op')} oleh {user[:32]!r}", flush=True)
            return self.send(200, json.dumps(res), js)

        def _idx_sync(self):
            """POST /idxsync — tombol Sync IDX: isi gap EOD lalu restart bila asof lebih baru."""
            import backfill_idx as bf
            js = "application/json"
            r = bf.sync_manual(asof_memory=dates[-1] if dates else None)
            print(f"[idx-sync] {r.get('msg') or r.get('error')} restart={r.get('restart')}", flush=True)
            self.send(200 if r.get("ok") or r.get("busy") else 502, json.dumps(r), js)
            if r.get("restart"):
                def _bye():
                    time.sleep(1.5)
                    print("[idx-sync] restart untuk memuat EOD baru", flush=True)
                    os._exit(3)
                threading.Thread(target=_bye, daemon=True).start()

        def do_POST(self):
            try:
                if gate(self):
                    return
                path = self.path.split("?")[0].strip("/")
                if path == "pfapi":
                    return self._pf_post()
                if path == "idxsync":
                    return self._idx_sync()
                self.fail(404, "Halaman tidak ditemukan", "Alamat ini tidak menerima pengiriman data.")
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception:  # noqa: BLE001
                try:
                    self.fail(500, "Terjadi gangguan di server", "Permintaan Anda tidak dapat diproses. Silakan coba lagi.")
                except Exception:  # noqa: BLE001
                    pass

    url = f"http://{HOST}:{port}/"
    print(f"[serve] data IDX {dates[0]} s/d {dates[-1]} ({len(dates)} hari bursa, {len(tickers)} saham)", flush=True)
    print(f"Foreign Flow Pro server: {url}  (chart: {url}chart/BMRI) — Ctrl+C untuk berhenti", flush=True)
    if open_it:
        webbrowser.open(url)
    ThreadingHTTPServer.request_queue_size = 64
    ThreadingHTTPServer((HOST, port), H).serve_forever()


def render(template: str, data: dict, name: str, open_it: bool) -> Path:
    OUT.mkdir(parents=True, exist_ok=True)
    out = OUT / name
    out.write_text(html_of(template, data), encoding="utf-8")
    if open_it:
        os.startfile(out)  # noqa: S606
    return out
