"""Chart interaktif (HTML, lightweight-charts) + Stock Explorer untuk ff_pro.py."""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CACHE = Path(os.environ.get("FF_PRO_DATA") or ROOT / "data")
OUT = Path.home() / "Documents" / "ff-pro"
BROKSUM = Path(os.environ.get("FF_PRO_BROKSUM") or ROOT.parent / "idx-bandarmologi" / "scripts")
HOST = os.environ.get("FF_PRO_HOST", "127.0.0.1")
AUTH = os.environ.get("FF_PRO_AUTH", "")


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
        _session_key.append(hashlib.sha256(f"{sec}|{AUTH}".encode()).digest())
    return _session_key[0]


def _sign(exp: int) -> str:
    import hashlib
    import hmac
    return f"{exp}.{hmac.new(_key(), str(exp).encode(), hashlib.sha256).hexdigest()}"


def _session_ok(h) -> bool:
    import hmac
    from http.cookies import CookieError, SimpleCookie
    try:
        c = SimpleCookie(h.headers.get("Cookie", "")).get("ffs")
    except CookieError:
        return False
    if not c:
        return False
    exp = c.value.partition(".")[0]
    return exp.isdigit() and int(exp) > time.time() and hmac.compare_digest(c.value, _sign(int(exp)))


def _cred_ok(user: str, pw: str) -> bool:
    import hmac
    u, _, p = AUTH.partition(":")
    return hmac.compare_digest(user.encode(), u.encode()) & hmac.compare_digest(pw.encode(), p.encode())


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
    cookie = f"ffs={_sign(exp)}; Path=/; Max-Age={SESSION_DAYS * 86400}; HttpOnly; SameSite=Lax{secure}"
    print(f"[auth] login OK dari {ip}", flush=True)
    _reply(h, 303, headers=(("Location", nxt), ("Set-Cookie", cookie)))


def gate(h) -> bool:
    """Login berbasis sesi bila FF_PRO_AUTH="user:pass" diset. True = request sudah dijawab di sini."""
    if not AUTH:
        return False
    from urllib.parse import parse_qs, quote
    path, _, qs = h.path.partition("?")
    path = "/" + path.strip("/")
    if path == "/login":
        if h.command == "POST":
            _login_post(h)
        elif _session_ok(h):
            _reply(h, 303, headers=(("Location", _safe_next(parse_qs(qs).get("next", ["/"])[0])),))
        else:
            _login_page(h, 200, _safe_next(parse_qs(qs).get("next", ["/"])[0]))
        return True
    if path == "/logout":
        _reply(h, 303, headers=(("Location", "/login"), ("Set-Cookie", "ffs=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax")))
        return True
    if _session_ok(h):
        return False
    if "text/html" in h.headers.get("Accept", ""):
        _reply(h, 303, headers=(("Location", "/login?next=" + quote(h.path, safe="/")),))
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


def _load(sym: str, d: str) -> dict | None:
    # file broker final tidak pernah berubah → baca disk sekali saja (polling status/queue tiap 3-4 dtk)
    if (sym, d) in _mem:
        return _mem[(sym, d)]
    f = CACHE / "broker" / sym / f"{d}.json"
    if not f.exists():
        return None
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
        f.write_text(json.dumps(out), encoding="utf-8")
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


def why_how(g: pd.DataFrame, broker: pd.DataFrame | None = None, nets: dict | None = None, fund: dict | None = None,
            mmd_res: dict | None = None, mmd_short: dict | None = None) -> dict:
    """Sintesis alasan WHY (fundamental, valuasi, konteks indeks) & HOW (mekanisme bandar, VSA, broker)."""
    g = g.sort_values("Date").reset_index(drop=True)
    c, nf, vol = g.Close.astype(float), g.nf.astype(float), g.Volume.astype(float)
    last_c = float(c.iloc[-1])
    chg5 = float((last_c / c.iloc[max(-6, -len(c))] - 1) * 100)
    chg20 = float((last_c / c.iloc[max(-21, -len(c))] - 1) * 100)
    nf1, nf5, nf20 = float(nf.iloc[-1]), float(nf.tail(5).sum()), float(nf.tail(20).sum())
    buy5 = int((nf.tail(5) > 0).sum())
    fp20 = float(g.fp.tail(20).mean())
    fbs5 = float(g.fbs.tail(5).mean())
    lo20, hi20 = float(c.tail(20).min()), float(c.tail(20).max())
    std = float(nf.iloc[:-1].std()) if len(nf) > 2 else 0.0
    z = float((nf1 - nf.iloc[:-1].mean()) / std) if std else 0.0
    corr_ff = float(nf.cumsum().corr(c) * 10) if len(c) > 10 else 0.0

    # --- Broker 5H summary ---
    fco5 = kor5 = xl5 = 0.0
    has_b = broker is not None and len(broker) >= 3
    if has_b:
        b5 = broker.tail(5).sum()
        fco5, kor5, xl5 = float(b5.FOREIGN_CO), float(b5.KORBAN), float(b5.BATALION_XL)

    top_b, top_s, ret_net5, bxs_pct = [], [], 0.0, 0.0
    if nets:
        cfg = broker_cfg()
        ret_set = set(cfg.get("MMD_RETAIL", []))
        last_ds = sorted(nets.keys())[-5:]
        agg: dict[str, float] = {}
        for d in last_ds:
            for k, v in (nets.get(d) or {}).items():
                agg[k] = agg.get(k, 0.0) + v
        denom = sum(max(0.0, v) for v in agg.values()) or 1.0
        buyers = sorted((k for k, v in agg.items() if v > 0), key=lambda k: -agg[k])
        sellers = sorted((k for k, v in agg.items() if v < 0), key=lambda k: agg[k])
        top_b = [(k, round(agg[k], 1)) for k in buyers[:3]]
        top_s = [(k, round(agg[k], 1)) for k in sellers[:3]]
        ret_net5 = sum(agg.get(k, 0.0) for k in ret_set)
        bxs_pct = sum((sum(agg[k] for k in buyers[:n]) + sum(agg[k] for k in sellers[:n])) / denom * 100 for n in (3, 5, 10)) / 3

    # --- Verdict & Tone ---
    acc_flow = nf5 > 0 and buy5 >= 3 and fbs5 >= 50
    acc_brok = (has_b and fco5 > 0 > (kor5 + xl5)) or (bxs_pct >= 10 and ret_net5 < 0)
    dist_flow = nf5 < 0 and buy5 <= 2 and fbs5 < 47
    dist_brok = (has_b and fco5 < 0 < (kor5 + xl5)) or (bxs_pct <= -10 and ret_net5 > 0)

    if acc_flow and acc_brok and (chg5 <= 1.5 or last_c <= lo20 * 1.05):
        verdict, tone = "AKUMULASI DIVERGENSI+ — SIAP CICIL T1", "acc"
    elif acc_flow and acc_brok:
        verdict, tone = "AKUMULASI KUAT (FLOW + BANDAR SEARAH)", "acc"
    elif acc_flow or acc_brok:
        verdict, tone = "AKUMULASI SELEKTIF — PANTAU ENTRY", "acc"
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
        sr = mmd_short["lRes"] if mmd_short and mmd_short["days"] < mmd_res["days"] else None
        slbl = (f"{mmd_res['lv'][abs(sr)].upper()} {'DIST' if sr < 0 else 'ACC'}" if sr else "UNDETECTED") + f" {mmd_short['days']}H" if sr is not None else ""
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
            verdict = (f"{lbl} — Koreksi 5H, pantau entry" if short_dist
                       else f"{lbl} — Siap cicil")
            tone = "acc"
        elif lr == -1 and tone == "acc":
            verdict, tone = f"{lbl} vs ACC 5H — Transisi, pantau", "neu"
        elif lr == 1 and tone == "dist":
            verdict, tone = f"{lbl} vs DIST 5H — Transisi, pantau", "neu"

    # --- WHY (Alasan Fundamental, Valuasi & Struktur Indeks) ---
    why = []
    if fund:
        sec = f" ({fund['sector']} · {fund['industry']})" if fund.get("sector") else ""
        pbv_n, pbv_a = fund.get("pbv_now"), fund.get("pbv_avg")
        per_n, per_a = fund.get("per_now"), fund.get("per_avg")
        p_pbv1, p_pbv2 = fund.get("px_pbv1"), fund.get("px_pbv2")
        p_per1, p_per2 = fund.get("px_per1"), fund.get("px_per2")
        v_parts = []
        if pbv_n and pbv_a:
            v_parts.append(f"PBV <b>{pbv_n:.2f}x</b> (avg 5Y {pbv_a:.2f}x)")
        if per_n and per_a:
            v_parts.append(f"PER <b>{per_n:.1f}x</b> (avg 5Y {per_a:.1f}x)")
        zone_lbl = ""
        if (p_pbv2 and last_c <= p_pbv2 * 1.03) or (p_per2 and last_c <= p_per2 * 1.03):
            zone_lbl = ("Zona <b>Deep Value (≤ -2 SD)</b> — diskon ekstrem yang memicu institusi/value fund menyerap supply bawah"
                        if tone == "acc" else
                        "Zona <b>Deep Value (≤ -2 SD)</b> — secara historis murah, namun tertekan outflow/distribusi institusi yang belum reda")
        elif (p_pbv1 and last_c <= p_pbv1 * 1.02) or (p_per1 and last_c <= p_per1 * 1.02):
            zone_lbl = "Zona <b>Undervalued (-1 s/d -2 SD)</b> — harga sudah terdiskon di bawah pita wajar historis"
        elif (pbv_n and pbv_a and pbv_n < pbv_a) or (per_n and per_a and per_n < per_a):
            zone_lbl = "Diperdagangkan <b>di bawah rata-rata 5 tahun</b>"
        else:
            zone_lbl = "Valuasi <b>di atas rata-rata 5 tahun (Premium)</b> — butuh pertumbuhan laba kuat"
        band_info = []
        if p_pbv1 and p_pbv2:
            band_info.append(f"PBV -1SD/-2SD: <b>Rp{p_pbv1:,} / Rp{p_pbv2:,}</b>")
        if p_per1 and p_per2:
            band_info.append(f"PER -1SD/-2SD: <b>Rp{p_per1:,} / Rp{p_per2:,}</b>")
        why.append(f"<b>Valuasi 5Y{sec}:</b> {zone_lbl}. {' · '.join(v_parts)}"
                   + (f" ({' | '.join(band_info)})." if band_info else "."))

        roe, der, dy, eps_h = fund.get("roe"), fund.get("der"), fund.get("dy"), fund.get("eps_hist") or []
        f_parts = []
        if roe is not None:
            f_parts.append(f"ROE <b>{roe:.1f}%</b> ({'tinggi/efisien' if roe >= 15 else 'solid' if roe >= 10 else 'rendah'})")
        if der is not None:
            f_parts.append(f"DER <b>{der:.2f}x</b> ({'neraca benteng/tahan bunga tinggi' if der <= 0.45 else 'moderat' if der <= 1.1 else 'leverage tinggi/sensitif bunga & kurs'})")
        if dy:
            f_parts.append(f"Div Yield <b>{dy:.1f}%</b>{' (penahan downside kuat)' if dy >= 5 else ''}")
        if len(eps_h) >= 2:
            e0, e1 = eps_h[0], eps_h[-1]
            tr = "tumbuh stabil" if e1 >= e0 and e1 >= eps_h[-2] else "fluktuatif/melambat" if e1 > 0 else "tertekan"
            f_parts.append(f"EPS Tahunan {eps_h} ({tr})")
        if f_parts:
            why.append(f"<b>Daya Tahan Fundamental:</b> {' · '.join(f_parts)}.")

    # Struktur Partisipasi Asing & MSCI/Index Flow
    p_tier = "High Foreign Power (HFP)" if fp20 >= 45 else "Medium Foreign Power (MFP)" if fp20 >= 25 else "Low Foreign Power (LFP)"
    if fp20 >= 45 and nf20 < 0 and nf5 < 0:
        why.append(f"<b>Faktor Struktural Indeks ({p_tier}, FP {fp20:.1f}%):</b> Kepemilikan & partisipasi asing sangat gemuk sehingga menjadi sasaran utama <b>de-risking / rebalancing pasif & aktif (MSCI)</b>; NF 20H keluar <b>Rp{nf20:,.1f} M</b> (5H: <b>Rp{nf5:,.1f} M</b>, z={z:.1f}).")
    elif fp20 >= 45 and nf5 > 0 and chg20 < -3:
        why.append(f"<b>Rotasi Selektif Institusi ({p_tier}, FP {fp20:.1f}%):</b> Di tengah koreksi pasar ({chg20:+.1f}% 20H), dana asing justru melakukan <b>selective accumulation</b> (NF 5H <b>+Rp{nf5:,.1f} M</b>, 20H <b>{nf20:+,.1f} M</b>, {buy5}/5 hari beli) karena saham sudah mendiskon risiko outflow indeks.")
    else:
        why.append(f"<b>Struktur Partisipasi ({p_tier}, FP {fp20:.1f}%):</b> Porsi beli asing 5H (FBS) <b>{fbs5:.1f}%</b> dengan Korelasi FF-Harga <b>{corr_ff:+.1f}/10</b> "
                   f"({'harga sangat dikendalikan asing' if corr_ff >= 5 else 'divergensi akumulasi saat harga turun' if corr_ff < 0 and nf20 > 0 else 'pergerakan lebih banyak digerakkan broker lokal/bandar'}).")

    # --- HOW (Mekanisme Eksekusi Bandar, Broker & VSA) ---
    how = []
    if mmd_res:
        nm = lambda lv: "Undetected" if not lv else f"{mmd_res['lv'][abs(lv)]} {'Acc' if lv > 0 else 'Dist'}"  # noqa: E731
        how.append(f"<b>Bandarmologi Periode ({mmd_res['from']} – {mmd_res['to']}, {mmd_res['days']} hari broker):</b> "
                   f"Buyer×Seller <b>{mmd_res['bxs']:+.1f}%</b> ({nm(mmd_res['lB'])}) · Broker Pengendali <b>{mmd_res['ctl']:+.1f}%</b> ({nm(mmd_res['lP'])}) · "
                   f"Ritel <b>{mmd_res['ret']:+.1f}%</b> ({nm(mmd_res['lR']).replace('Acc', 'Buy').replace('Dist', 'Sell')}) → Result <b>{nm(mmd_res['lRes'])}</b>.")
        if mmd_short and mmd_short["days"] < mmd_res["days"]:
            s = mmd_short
            how.append(f"<b>Bandarmologi {s['days']} Hari Terakhir ({s['from']} – {s['to']}):</b> "
                       f"Buyer×Seller <b>{s['bxs']:+.1f}%</b> ({nm(s['lB'])}) · Broker Pengendali <b>{s['ctl']:+.1f}%</b> ({nm(s['lP'])}) · "
                       f"Ritel <b>{s['ret']:+.1f}%</b> ({nm(s['lR']).replace('Acc', 'Buy').replace('Dist', 'Sell')}) → Result <b>{nm(s['lRes'])}</b>.")
    if nf5 > 0 and chg5 < -1:
        how.append(f"<b>Passive Absorption (Tampung di Bawah):</b> Harga ditekan turun <b>{chg5:+.1f}%</b> (5H), tetapi asing masuk bersih <b>+Rp{nf5:,.1f} M</b> ({buy5}/5 hari beli, FBS <b>{fbs5:.1f}%</b>). Institusi menebalkan <i>standing bid</i> untuk menyerap <i>panic selling / cut loss</i> tanpa perlu HAKA ke atas.")
    elif nf5 > 0 and chg5 >= -1:
        how.append(f"<b>Markup Accumulation:</b> Harga bergerak <b>{chg5:+.1f}%</b> (5H) searah inflow asing <b>+Rp{nf5:,.1f} M</b> ({buy5}/5 hari beli, FBS <b>{fbs5:.1f}%</b>) — institusi mulai mengangkat harga karena <i>supply</i> bawah menipis.")
    elif nf5 < 0 and chg5 < 0:
        how.append(f"<b>Aggressive Markdown / Outflow:</b> Harga turun <b>{chg5:+.1f}%</b> (5H) ditekan jualan bersih asing <b>Rp{nf5:,.1f} M</b> (FBS hanya <b>{fbs5:.1f}%</b>, z={z:.1f}) — tekanan suplai institusi belum selesai.")
    else:
        how.append(f"<b>Distribusi saat Rebound / Campuran:</b> Harga <b>{chg5:+.1f}%</b> (5H) namun NF 5H tercatat <b>Rp{nf5:+,.1f} M</b> ({buy5}/5 hari beli, FBS <b>{fbs5:.1f}%</b>).")

    if has_b or top_b:
        b_txt = []
        if has_b:
            b_txt.append(f"Foreign & Co 5H <b>Rp{fco5:+,.1f} M</b> vs Korban <b>Rp{kor5:+,.1f} M</b> & XL <b>Rp{xl5:+,.1f} M</b>")
        if top_b:
            tb_s = ", ".join(f"<b>{k}</b> ({v:+.1f}M)" for k, v in top_b)
            ts_s = ", ".join(f"<b>{k}</b> ({v:+.1f}M)" for k, v in top_s)
            b_txt.append(f"Top Buyer 5H: {tb_s} vs Top Seller: {ts_s} (Buyer×Seller <b>{bxs_pct:+.1f}%</b>, Ritel <b>Rp{ret_net5:+,.1f} M</b>)")
        mech = ("Barang berpindah dari ritel (net sell) ke tangan kuat (akumulasi bersih)." if (fco5 > 0 > kor5 or ret_net5 < 0 < bxs_pct)
                else "Waspada: ritel menampung buangan institusi ('tangkap pisau' / overhead supply)." if (fco5 < 0 < kor5 or ret_net5 > 0 > bxs_pct)
                else "Pertarungan antar-institusi, ritel belum satu arah.")
        how.append(f"<b>Peta Broker (5H):</b> {' | '.join(b_txt)}. {mech}")

    # VSA 5H
    v_ma20 = float(vol.tail(20).mean()) or 1.0
    v_ratio = float(vol.iloc[-1] / v_ma20)
    v5_max = float(vol.tail(5).max() / v_ma20)
    rng = float(g.High.iloc[-1] - g.Low.iloc[-1])
    cp = float((last_c - g.Low.iloc[-1]) / rng) if rng > 0 else 0.5
    vsa_msg = f"Volume hari terakhir <b>{v_ratio:.2f}× MA20</b> (puncak 5H: {v5_max:.2f}×), Close Position <b>{cp * 100:.0f}%</b> dari range harian"
    if v5_max >= 1.8 and tone == "acc":
        vsa_msg += " → terdeteksi <b>Stopping Volume / Climax Absorption</b> (lonjakan volume diserap pembeli besar)."
    elif v5_max >= 1.8 and tone == "dist":
        vsa_msg += " → <b>High-Volume Distribution / Capitulation</b> (volume ledakan didominasi jualan institusi; tunggu <i>Secondary Test</i> volume rendah)."
    elif v_ratio < 0.85 and last_c >= lo20:
        vsa_msg += " → <b>Low Volume Test / No Supply</b> (tekanan jual mengering di atas support)."
    elif v_ratio >= 1.5 and cp < 0.35 and nf1 < 0:
        vsa_msg += " → <b>Supply Dominance</b> (volume besar ditutup dekat low, jangan tangkap pisau)."
    else:
        vsa_msg += f" (Support 20H: <b>Rp{lo20:,.0f}</b> · Resistance 20H: <b>Rp{hi20:,.0f}</b>)."
    how.append(f"<b>Volume Spread Analysis (VSA):</b> {vsa_msg}")

    # Action
    sup_lv = f"Rp{lo20:,.0f}"
    if fund and fund.get("px_pbv2") and fund.get("px_pbv1"):
        sup_lv += f" (Band PBV -1SD/-2SD: Rp{fund['px_pbv1']:,} / Rp{fund['px_pbv2']:,})"
    if tone == "acc":
        action = f"<b>SIAP CICIL (Tranche 1):</b> Antre di area bid/support <b>{sup_lv}</b> selama Foreign & Co dan NF 5H bertahan positif; batasi risiko jika close di bawah Rp{round(lo20 * 0.96):,}."
    elif tone == "dist":
        action = f"<b>TUNGGU / HINDARI:</b> Jangan <i>average down</i> sebelum outflow asing menyusut ≥70%, FBS kembali ≥52% selama 3 hari, dan ritel berhenti menampung (BSCR < 0,8)."
    else:
        action = f"<b>PANTAU:</b> Tunggu konfirmasi <i>Secondary Test</i> volume rendah di area <b>{sup_lv}</b> dan pergeseran broker pengendali ke akumulasi."

    return {"verdict": verdict, "tone": tone, "why": why, "how": how, "action": action}


def phase_info(mp: dict | None, ms: dict | None, tone: str, nf: pd.Series) -> dict:
    """Badge fase chart: Result MMD periode (+ 10H bila lebih pendek); tanpa broker → arah NF 5H."""
    if not mp:
        acc = nf.tail(5).sum() > 0
        return {"phase": "Akumulasi 5H" if acc else "Distribution 5H", "phase_tone": "acc" if acc else "dist",
                "phase_tip": "Net foreign flow 5 hari"}
    nm = lambda r: "Undetected" if not r["lRes"] else f"{r['lv'][abs(r['lRes'])]} {'Acc' if r['lRes'] > 0 else 'Dist'}"  # noqa: E731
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
    ff = nf.cumsum()
    lines = {"FF": _ser(dates, ff)}
    daily = {"FF": _ser(dates, nf)}
    totals = {"FF": float(nf.sum())}
    corr = {"FF": float(ff.corr(c) * 10)}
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
    std = nf.iloc[:-1].std()
    z = (nf.iloc[-1] - nf.iloc[:-1].mean()) / std if std else 0
    hl = []
    if streak >= 3:
        hl.append(f"Foreign {'Inflow' if sign > 0 else 'Outflow'} {streak} hari berturut-turut")
    if z >= 2.5:
        hl.append(f"Inflow ekstrem hari ini (z={z:.1f})")
    elif z <= -2.5:
        hl.append(f"Outflow ekstrem hari ini (z={z:.1f})")
    if nf.iloc[-1] > 0 and nf.tail(20).sum() < 0 and z > 1:
        hl.append("Inflow signifikan dalam fase distribusi")
    if nf.iloc[-1] < 0 and nf.tail(20).sum() > 0 and z < -1:
        hl.append("Outflow signifikan dalam fase akumulasi")
    if c.iloc[-1] <= c.tail(20).min() * 1.02 and nf.tail(20).sum() > 0:
        hl.append("Divergensi: harga di low 20H, asing akumulasi 20H")
    if broker is not None and len(broker) >= 5:
        b5 = broker.tail(5).sum()
        if b5.FOREIGN_CO > 0 > b5.KORBAN:
            hl.append("Foreign & Co akumulasi, Korban distribusi (5H)")
        elif b5.FOREIGN_CO < 0 < b5.KORBAN:
            hl.append("Foreign & Co distribusi ke Korban (5H)")
        if b5.BATALION_XL > 0 > b5.FOREIGN_CO:
            hl.append("Batalion XL menampung jualan Foreign & Co (5H)")
    if broker is not None and (miss := len(bd) - len(broker)) > 0:
        hl.append(f"⚠\ufe0e Data broker Stockbit kosong {miss} dari {len(bd)} hari — garis broker belum lengkap (refresh untuk coba lagi)")
    ffs = g.WeightForIndex.iloc[-1] or g.ListedShares.iloc[-1]
    last = g.iloc[-1]
    nets = {d: n for d in dates[-10:] if (n := _cached(sym, d))}
    fund = fund_data(sym, fetch=fetch_fund)
    mp = mmd_period(sym, dates)
    ms = mmd_period(sym, dates, 10, 5)
    wh = why_how(g, broker, nets or None, fund, mp, ms)
    return {
        "sym": sym, "asof": dates[-1], "start": dates[0],
        "price": float(last.Close), "chg": float((last.Close / prev.iloc[-1] - 1) * 100),
        "candles": candles, "lines": lines, "daily": daily,
        "fp": _ser(dates, g.fp, 1), "fbs": _ser(dates, g.fbs, 1),
        "vol": _ser(dates, g.Volume / 1e6, 2), "freq": _ser(dates, g.Frequency, 0), "totals": totals, "corr": corr, "stats": stats, "highlights": hl,
        "nf": [{"time": d, "value": round(float(v), 2), "color": "#f97316" if v >= 0 else "#dc2626"}
               for d, v in zip(dates, nf)],
        "value": _ser(dates, g.Value / 1e9, 1),
        "info": {"fp": float(g.fp.tail(20).mean()), "fbs": float(g.fbs.tail(5).mean()),
                 "own": float(g.nf_sh.sum() / ffs * 100) if ffs else 0, "corr_ff": corr["FF"],
                 "value": float(last.Value / 1e9), "nf_last": float(nf.iloc[-1]),
                 **phase_info(mp, ms, wh["tone"], nf)},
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
    return {"asof": df.Date.max().strftime("%Y-%m-%d"), "n": len(rows), "rows": rows}


def html_of(template: str, data: dict) -> str:
    html = (HERE / "templates" / template).read_text(encoding="utf-8")
    if "<!--__QUEUE__-->" in html:
        html = html.replace("<!--__QUEUE__-->", (HERE / "templates" / "_queue.html").read_text(encoding="utf-8"))
    html = html.replace("</head>", (HERE / "templates" / "_pwa.html").read_text(encoding="utf-8") + "</head>", 1)
    return html.replace("/*__DATA__*/null", json.dumps(data, default=float).replace("<", "\\u003c"))


PWA_FILES = {"manifest.webmanifest": "application/manifest+json", "sw.js": "text/javascript; charset=utf-8",
             "spa.js": "text/javascript; charset=utf-8",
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
    ih.context()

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

    lv = live_mod.Live(df, lambda: premarket_api({})["rows"])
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
                return self.send(200, html_of("explorer.html", explorer))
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
                print(f"[serve] chart {sym}", flush=True)
                return self.send(200, html_of("chart.html", data))
            if path == "queue":
                return self.send(200, json.dumps(queue_status()), "application/json")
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
                bds = dates[-broker_days:] if broker_days else []
                broker = broker_daily(sym, bds, fetch=False) if bds else None
                nets = {d: n for d in dates[-10:] if (n := _cached(sym, d))}
                fund = fund_cached(sym)
                qd = self.path.partition("days=")[2].split("&")[0]
                nd = int(qd) if qd.isdigit() else 0
                mp = mmd_period(sym, dates[-nd:] if nd else dates)
                ms = mmd_period(sym, dates, 10, 5)
                wh = why_how(g, broker, nets or None, fund, mp, ms)
                return self.send(200, json.dumps({"fund": fund, "why_how": wh, "days": nd,
                                                  "phase": phase_info(mp, ms, wh["tone"], g.nf),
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
            if path in ("", "ihsg"):
                return self.send(200, html_of("ihsg.html", {"universes": ih.UNIVERSES}))
            if path == "ihsgctx":
                return self.send(200, json.dumps(ih.context(), default=float), "application/json")
            if path == "ihsgnews":
                from urllib.parse import parse_qsl
                nid = dict(parse_qsl(self.path.partition("?")[2])).get("id", "")
                a = ih.article(nid) if len(nid) == 12 and all(c in "0123456789abcdef" for c in nid) else None
                if a is None:
                    return self.send(404, json.dumps({"error": "berita tidak ada di daftar terkurasi"}), "application/json")
                return self.send(200, json.dumps(a, default=float), "application/json")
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
            if path in ("pre-market-watchlist", "premarket"):
                return self.send(200, html_of("premarket.html", {"tickers": tickers, "dates": dates[-60:]}))
            if path == "premarketapi":
                from urllib.parse import parse_qsl
                p = dict(parse_qsl(self.path.partition("?")[2]))
                try:
                    return self.send(200, json.dumps(premarket_api(p), default=float), "application/json")
                except ValueError:
                    return self.send(400, json.dumps({"error": "parameter tidak valid"}), "application/json")
            if path == "live":
                return self.send(200, html_of("live.html", {"tickers": tickers, "eod": dates[-1]}))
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

        def do_POST(self):
            try:
                if not gate(self):
                    self.fail(404, "Halaman tidak ditemukan", "Alamat ini tidak menerima pengiriman data.")
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception:  # noqa: BLE001
                try:
                    self.fail(500, "Terjadi gangguan di server", "Permintaan Anda tidak dapat diproses. Silakan coba lagi.")
                except Exception:  # noqa: BLE001
                    pass

    url = f"http://{HOST}:{port}/"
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
