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
        return FakeResp(self.replies[min(self.calls - 1, len(self.replies) - 1)], 200 if self.replies[0] else 403)


def idx(cache, monkeypatch, *replies) -> tuple[ff_pro.Idx, FakeSession]:
    monkeypatch.setattr(ff_pro, "CACHE", cache)
    o, s = ff_pro.Idx(), FakeSession(*replies)
    o.s = s
    return o, s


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
