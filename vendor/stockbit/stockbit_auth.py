"""Stockbit bearer token manager (browser login -> auto capture, refresh via API).

Usage:
  python stockbit_auth.py login     # buka Chrome, login manual, access + refresh token ditangkap otomatis
  python stockbit_auth.py refresh   # paksa refresh (API /login/refresh, fallback browser headless)
  python stockbit_auth.py ensure    # refresh hanya jika sisa < ENSURE_MIN_LEFT (untuk Task Scheduler)
  python stockbit_auth.py status    # cek user & sisa masa berlaku (token tidak dicetak)
  python stockbit_auth.py set       # tempel token manual via stdin (fallback, tanpa auto refresh)
  python stockbit_auth.py logout    # hapus token + profil browser

Modul lain: `from stockbit_auth import get_token` -> token valid (auto refresh/login).
Access token juga disalin ke ~/.stockbit_token untuk script screener lama.
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "stockbit-agent"
TOKEN_FILE = BASE / "token.json"
LOG_FILE = BASE / "auth.log"
LEGACY_TOKEN_FILE = Path.home() / ".stockbit_token"
PROFILE_DIR = BASE / "chrome-profile"
LOGIN_URL = "https://stockbit.com/login"
WARM_URL = "https://stockbit.com/stream"
API_HOST = "exodus.stockbit.com"
REFRESH_URL = f"https://{API_HOST}/login/refresh"
SKEW = 300
ENSURE_MIN_LEFT = 6 * 3600
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


def _log(msg: str) -> None:
    BASE.mkdir(parents=True, exist_ok=True)
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")


def _jwt_payload(token: str) -> dict:
    try:
        part = token.split(".")[1]
        part += "=" * (-len(part) % 4)
        return json.loads(base64.urlsafe_b64decode(part))
    except Exception:
        return {}


def _exp_of(token: str, fallback=None) -> int:
    exp = _jwt_payload(token).get("exp")
    if exp:
        return int(exp)
    if isinstance(fallback, (int, float)):
        return int(fallback)
    if isinstance(fallback, str):
        try:
            from datetime import datetime
            return int(datetime.fromisoformat(fallback.replace("Z", "+00:00")).timestamp())
        except ValueError:
            pass
    return 0


def _restrict_acl(path: Path) -> None:
    if os.name == "nt":
        user = os.environ.get("USERNAME", "")
        subprocess.run(["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:F"],
                       capture_output=True, check=False)
    else:
        os.chmod(path, 0o600)


def _read() -> dict:
    try:
        return json.loads(TOKEN_FILE.read_text())
    except (OSError, ValueError):
        return {}


def save_token(token: str, refresh_token: str | None = None, refresh_exp=None) -> dict:
    token = token.strip().removeprefix("Bearer ").strip()
    p = _jwt_payload(token)
    if not p.get("exp"):
        raise ValueError("Token bukan JWT Stockbit yang valid")
    old = _read()
    d = {"token": token, "exp": p["exp"], "saved_at": int(time.time())}
    if refresh_token:
        d["refresh_token"] = refresh_token
        d["refresh_exp"] = _exp_of(refresh_token, refresh_exp)
    elif old.get("refresh_token") and old.get("refresh_exp", 0) > time.time():
        d["refresh_token"], d["refresh_exp"] = old["refresh_token"], old["refresh_exp"]
    BASE.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.write_text(json.dumps(d))
    _restrict_acl(TOKEN_FILE)
    LEGACY_TOKEN_FILE.write_text(token + "\n", encoding="utf-8")
    _restrict_acl(LEGACY_TOKEN_FILE)
    return p


def load_token() -> str | None:
    d = _read()
    return d["token"] if d.get("token") and d.get("exp", 0) - SKEW > time.time() else None


def _find_token_data(obj) -> tuple[str, str | None, object] | None:
    """Cari pasangan access/refresh di JSON respons login/refresh atau localStorage."""
    if isinstance(obj, dict):
        acc, ref = obj.get("access"), obj.get("refresh")
        if isinstance(acc, dict) and acc.get("token"):
            r = ref if isinstance(ref, dict) else {}
            return acc["token"], r.get("token"), r.get("expired_at")
        if isinstance(obj.get("access_token"), str) and str(obj["access_token"]).count(".") == 2:
            return obj["access_token"], obj.get("refresh_token"), obj.get("refresh_expired_at")
        for v in obj.values():
            hit = _find_token_data(v)
            if hit:
                return hit
    elif isinstance(obj, list):
        for v in obj:
            hit = _find_token_data(v)
            if hit:
                return hit
    elif isinstance(obj, str) and obj[:1] in "{[":
        try:
            return _find_token_data(json.loads(obj))
        except ValueError:
            return None
    return None


def refresh_api() -> dict | None:
    d = _read()
    rt = d.get("refresh_token")
    if not rt or d.get("refresh_exp", 0) <= time.time():
        return None
    req = urllib.request.Request(REFRESH_URL, data=b"", method="POST", headers={
        "Authorization": f"Bearer {rt}", "Accept": "application/json", "User-Agent": UA,
        "Origin": "https://stockbit.com", "Referer": "https://stockbit.com/"})
    try:
        body = json.load(urllib.request.urlopen(req, timeout=30))
    except urllib.error.HTTPError as e:
        _log(f"refresh_api HTTP {e.code}")
        if e.code in (400, 401, 403):
            d.pop("refresh_token", None)
            d.pop("refresh_exp", None)
            TOKEN_FILE.write_text(json.dumps(d))
        return None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        _log(f"refresh_api error {type(e).__name__}")
        return None
    hit = _find_token_data(body.get("data", body))
    if not hit:
        _log("refresh_api: respons tanpa token")
        return None
    p = save_token(*hit)
    _log("refresh_api OK")
    return p


def _capture(headless: bool, timeout_s: int) -> tuple[str, str | None, object] | None:
    from playwright.sync_api import sync_playwright

    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    found: dict = {}

    def on_response(resp):
        req = resp.request
        if API_HOST not in req.url or resp.status != 200:
            return
        if "/login" in req.url and not found.get("refresh"):
            try:
                hit = _find_token_data(resp.json())
            except Exception:
                hit = None
            if hit and hit[1]:
                found["token"], found["refresh"], found["refresh_exp"] = hit
                return
        auth = req.headers.get("authorization", "")
        if not found.get("token") and auth.startswith("Bearer "):
            tok = auth[7:]
            if _jwt_payload(tok).get("exp", 0) > time.time():
                found["token"] = tok

    def from_storage(page) -> None:
        try:
            vals = page.evaluate("() => Object.values(localStorage)")
        except Exception:
            return
        for v in vals:
            hit = _find_token_data(v)
            if hit and hit[1] and _exp_of(hit[0]) > time.time():
                found["token"], found["refresh"], found["refresh_exp"] = hit
                return

    with sync_playwright() as pw:
        try:
            ctx = pw.chromium.launch_persistent_context(
                str(PROFILE_DIR), channel="chrome", headless=headless,
                user_agent=UA if headless else None,
                viewport=None if not headless else {"width": 1280, "height": 900})
        except Exception as e:
            raise RuntimeError(f"Tidak bisa membuka Google Chrome (tutup jendela login lama bila ada): {e}") from e
        ctx.on("response", on_response)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(WARM_URL if headless else LOGIN_URL, wait_until="domcontentloaded")
        if not headless:
            print(f"Silakan login di jendela Chrome (maks {timeout_s // 60} menit)...", flush=True)
        deadline = time.time() + timeout_s
        left_login_at = None
        while time.time() < deadline and not found.get("refresh"):
            open_pages = [p for p in ctx.pages if not p.is_closed()]
            if not open_pages:
                break
            try:
                open_pages[-1].wait_for_timeout(1000)
            except Exception:
                continue
            pages = [p for p in ctx.pages if not p.is_closed() and "stockbit.com" in p.url]
            if not pages:
                continue
            page = pages[-1]
            try:
                if "login" in page.url:
                    continue
                from_storage(page)
                left_login_at = left_login_at or time.time()
                if found.get("token") and time.time() - left_login_at > 15:
                    break
                if time.time() - left_login_at > 10 and not found.get("token"):
                    page.goto(WARM_URL, wait_until="domcontentloaded")
                    left_login_at = time.time()
            except Exception:
                continue
        try:
            ctx.close()
        except Exception:
            pass
    if not found.get("token"):
        return None
    return found["token"], found.get("refresh"), found.get("refresh_exp")


def login(timeout_s: int = 300) -> dict:
    hit = _capture(headless=False, timeout_s=timeout_s)
    if not hit:
        raise RuntimeError("Token tidak tertangkap (login belum selesai atau browser ditutup)")
    if not hit[1]:
        print("PERINGATAN: refresh token tidak tertangkap; auto refresh hanya via browser headless.")
    _log(f"login OK refresh_token={'ya' if hit[1] else 'tidak'}")
    return save_token(*hit)


def refresh_browser() -> dict | None:
    try:
        hit = _capture(headless=True, timeout_s=45)
    except Exception as e:
        _log(f"refresh_browser error {type(e).__name__}: {e}")
        return None
    if not hit:
        _log("refresh_browser: sesi browser tidak punya token")
        return None
    _log("refresh_browser OK")
    return save_token(*hit)


def refresh() -> dict | None:
    return refresh_api() or refresh_browser()


def get_token(interactive: bool = True) -> str:
    tok = load_token()
    if tok:
        return tok
    if refresh():
        return load_token()
    if interactive:
        login()
        return load_token()
    raise RuntimeError("Token Stockbit kosong/kedaluwarsa & auto refresh gagal. Jalankan: stockbit_auth.py login")


def ensure() -> bool:
    d = _read()
    if d.get("exp", 0) - time.time() > ENSURE_MIN_LEFT:
        return True
    ok = bool(refresh())
    if not ok:
        _log("ensure GAGAL -> perlu login manual")
    return ok


def status() -> None:
    d = _read()
    if not d.get("token"):
        print("STATUS: belum login")
        return
    p = _jwt_payload(d["token"]).get("data", {})
    left = d["exp"] - time.time()
    state = "VALID" if left > SKEW else "EXPIRED"
    rleft = d.get("refresh_exp", 0) - time.time()
    rinfo = f"{rleft / 86400:.1f} hari" if rleft > 0 else "TIDAK ADA (jalankan login)"
    print(f"STATUS: {state} | user={p.get('use')} | sisa={max(left, 0) / 3600:.1f} jam | "
          f"exp={time.strftime('%Y-%m-%d %H:%M', time.localtime(d['exp']))} | refresh_token={rinfo}")


def logout() -> None:
    TOKEN_FILE.unlink(missing_ok=True)
    LEGACY_TOKEN_FILE.unlink(missing_ok=True)
    shutil.rmtree(PROFILE_DIR, ignore_errors=True)
    print("Token & profil browser dihapus. Logout juga dari perangkat lain di aplikasi Stockbit bila perlu.")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "login":
        login(); status()
    elif cmd == "refresh":
        print("OK" if refresh() else "Gagal refresh -> jalankan login"); status()
    elif cmd == "ensure":
        ok = ensure(); status(); sys.exit(0 if ok else 1)
    elif cmd == "set":
        save_token(sys.stdin.read()); status()
    elif cmd == "logout":
        logout()
    else:
        status()
