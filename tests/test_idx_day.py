"""Idx.day: arsip harian IDX tidak boleh menandai hari bursa sebagai libur saat IDX belum publish."""
import datetime as dt
import json

from test_vsa import fc  # noqa: F401  (sys.path → scripts)

import ff_pro  # noqa: E402
import thresholds as TH  # noqa: E402

ROW = {"StockCode": "MAPA", "Volume": 1000, "Close": 1000}


class FakeResp:
    def __init__(self, rows, status=200):
        self.rows, self.status_code = rows, status

    def json(self):
        if self.rows is None:
            raise ValueError("bukan JSON")
        return {"data": self.rows}


class FakeSession:
    """Balasan IDX per panggilan; None = HTML (tantangan Cloudflare)."""

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), 0

    def get(self, url, **kw):
        if url != ff_pro.IDX_API:
            return FakeResp([])
        self.calls += 1
        rows = self.replies[min(self.calls - 1, len(self.replies) - 1)]
        return FakeResp(rows, 403 if rows is None else 200)


def idx(cache, monkeypatch, *replies) -> tuple[ff_pro.Idx, FakeSession]:
    """Idx dengan CACHE sementara dan sesi palsu (tidak pernah menyentuh jaringan, juga setelah sesi direset)."""
    monkeypatch.setattr(ff_pro, "CACHE", cache)
    s = FakeSession(*replies)
    monkeypatch.setattr(ff_pro.Idx, "_session", lambda self: s)
    return ff_pro.Idx(), s


def test_today_empty_not_cached_as_holiday(tmp_path, monkeypatch):
    """IDX belum publish (data kosong) → tidak ditulis, hari berikutnya diambil lagi."""
    today = dt.date.today()
    o, s = idx(tmp_path, monkeypatch, [], [ROW])
    assert o.day(today) is None
    assert not (tmp_path / f"idx_{today:%Y%m%d}.json").exists()
    assert o.day(today) == [{k: ROW.get(k) for k in ff_pro.COLS}]
    assert s.calls == 2


def test_today_blocked_logs_cloudflare(tmp_path, monkeypatch, capsys):
    today = dt.date.today()
    o, _ = idx(tmp_path, monkeypatch, None)
    assert o.day(today) is None
    assert "diblokir Cloudflare" in capsys.readouterr().out


def test_recent_empty_archive_refetched(tmp_path, monkeypatch):
    """Arsip kosong yang masih baru (mis. ditulis sebelum IDX publish) diambil ulang dan ditimpa."""
    d = dt.date.today() - dt.timedelta(days=1)
    f = tmp_path / f"idx_{d:%Y%m%d}.json"
    f.write_text("[]")
    o, s = idx(tmp_path, monkeypatch, [ROW])
    assert o.day(d) == [{k: ROW.get(k) for k in ff_pro.COLS}]
    assert s.calls == 1
    assert json.loads(f.read_text())[0]["StockCode"] == "MAPA"


def test_recheck_capped_and_single_attempt(tmp_path, monkeypatch):
    """Arsip kosong diambil ulang maks IDX_EMPTY_RECHECK_MAX hari, sekali percobaan — startup tidak tertahan IDX."""
    days = [dt.date.today() - dt.timedelta(days=i) for i in range(1, TH.IDX_EMPTY_RECHECK_MAX + 3)]
    for d in days:
        (tmp_path / f"idx_{d:%Y%m%d}.json").write_text("[]")
    o, s = idx(tmp_path, monkeypatch, None)  # IDX balas HTML (diblokir)
    assert all(o.day(d) is None for d in days)
    assert s.calls == TH.IDX_EMPTY_RECHECK_MAX


def test_corrupt_archive_refetched(tmp_path, monkeypatch):
    """Arsip rusak (mis. restart saat menulis) diambil ulang, bukan membuat server gagal start."""
    d = dt.date.today() - dt.timedelta(days=1)
    f = tmp_path / f"idx_{d:%Y%m%d}.json"
    f.write_text('[{"StockCode": "MAP')  # terpotong
    o, s = idx(tmp_path, monkeypatch, [ROW])
    assert o.day(d) == [{k: ROW.get(k) for k in ff_pro.COLS}]
    assert s.calls == 1
    assert json.loads(f.read_text())[0]["StockCode"] == "MAPA"


def test_write_json_atomic(tmp_path):
    f = tmp_path / "idx_20261026.json"
    ff_pro.write_json(f, [ROW])
    assert json.loads(f.read_text()) == [ROW]
    assert not list(tmp_path.glob("*.tmp"))


def test_old_empty_archive_stays_holiday(tmp_path, monkeypatch):
    d = dt.date.today() - dt.timedelta(days=TH.IDX_EMPTY_RECHECK_D + 1)
    (tmp_path / f"idx_{d:%Y%m%d}.json").write_text("[]")
    o, s = idx(tmp_path, monkeypatch, [ROW])
    assert o.day(d) is None
    assert s.calls == 0


def test_past_day_cached(tmp_path, monkeypatch):
    d = dt.date.today() - dt.timedelta(days=1)
    o, s = idx(tmp_path, monkeypatch, [ROW])
    assert o.day(d)
    assert o.day(d)
    assert s.calls == 1
    assert json.loads((tmp_path / f"idx_{d:%Y%m%d}.json").read_text())


def test_idx_proxy_url_env(monkeypatch):
    monkeypatch.delenv("IDX_HTTP_PROXY", raising=False)
    monkeypatch.delenv("HTTPS_PROXY", raising=False)
    assert ff_pro.idx_proxy_url() is None
    monkeypatch.setenv("HTTPS_PROXY", "http://fallback:1")
    assert ff_pro.idx_proxy_url() == "http://fallback:1"
    monkeypatch.setenv("IDX_HTTP_PROXY", "http://user:pass@proxy:8080")
    assert ff_pro.idx_proxy_url() == "http://user:pass@proxy:8080"


def test_session_passes_proxies(monkeypatch, capsys):
    """_session meneruskan IDX_HTTP_PROXY ke curl_cffi.Session (tanpa hit jaringan)."""
    import sys
    import types

    monkeypatch.setenv("IDX_HTTP_PROXY", "http://u:p@proxy:8080")
    monkeypatch.setattr(ff_pro, "_IDX_PROXY_LOGGED", False)
    captured = {}

    class FakeSession:
        def __init__(self, **kw):
            captured.update(kw)

        def get(self, *a, **k):
            return None

    fake_cffi = types.ModuleType("curl_cffi")
    fake_req = types.ModuleType("curl_cffi.requests")
    fake_req.Session = FakeSession
    fake_cffi.requests = fake_req
    monkeypatch.setitem(sys.modules, "curl_cffi", fake_cffi)
    monkeypatch.setitem(sys.modules, "curl_cffi.requests", fake_req)

    o = ff_pro.Idx()
    assert o._session() is not None
    assert captured == {
        "impersonate": "chrome",
        "proxies": {"http": "http://u:p@proxy:8080", "https": "http://u:p@proxy:8080"},
    }
    assert "proxy=on" in capsys.readouterr().out
