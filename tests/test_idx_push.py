"""push_idx: kirim arsip EOD IDX dari mesin yang masih bisa mengakses idx.co.id ke server lain."""
import datetime as dt
import json

from test_vsa import fc  # noqa: F401  (sys.path → scripts)

import ff_pro  # noqa: E402
import push_idx  # noqa: E402

ROW = {"StockCode": "MAPA", "Volume": 1000, "Close": 1000}
TRIMMED = {k: ROW.get(k) for k in ff_pro.COLS}


def test_trim_rows_drops_untraded_and_extra_columns():
    raw = [ROW, {"StockCode": "XXXX", "Volume": 0}, {"StockCode": "YYYY", "Volume": None}, "bukan baris"]
    assert ff_pro.trim_rows(raw) == [TRIMMED]


def test_pending_without_server_date_takes_last_weekdays():
    days = push_idx.pending(None, 3)
    assert len(days) == 3
    assert all(d.weekday() < 5 for d in days)
    assert days == sorted(days)


def test_pending_stops_at_server_date(monkeypatch):
    class FakeDate(dt.date):
        @classmethod
        def today(cls):
            return cls(2026, 10, 27)  # Selasa

    monkeypatch.setattr(push_idx.dt, "date", FakeDate)
    assert [d.isoformat() for d in push_idx.pending("2026-10-23", 5)] == ["2026-10-26", "2026-10-27"]
    assert push_idx.pending("2026-10-27", 5) == []


def test_rows_of_prefers_local_archive(tmp_path, monkeypatch):
    d = dt.date(2026, 10, 26)
    monkeypatch.setattr(push_idx, "CACHE", tmp_path)
    (tmp_path / "idx_20261026.json").write_text(json.dumps([TRIMMED]))

    class Boom:
        def day(self, _):
            raise AssertionError("tidak boleh menyentuh IDX bila arsip lokal ada")

    assert push_idx.rows_of(d, Boom()) == [TRIMMED]


def test_rows_of_fetches_when_archive_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(push_idx, "CACHE", tmp_path)

    class Idx:
        def day(self, _):
            return [TRIMMED]

    assert push_idx.rows_of(dt.date(2026, 10, 26), Idx()) == [TRIMMED]


def test_run_sends_missing_days_oldest_first(monkeypatch):
    sent = []
    monkeypatch.setattr(push_idx, "server_date", lambda url: "2026-10-23")
    monkeypatch.setattr(push_idx, "Idx", lambda: None)
    monkeypatch.setattr(push_idx, "rows_of", lambda d, idx: [TRIMMED] if d.day != 26 else None)
    monkeypatch.setattr(push_idx, "send", lambda url, tok, d, rows: sent.append(d.isoformat()) or {"ok": True})

    class FakeDate(dt.date):
        @classmethod
        def today(cls):
            return cls(2026, 10, 27)

    monkeypatch.setattr(push_idx.dt, "date", FakeDate)
    assert push_idx.run("https://x", "tok", 5) == {"sent": ["2026-10-27"], "kosong": 1, "gagal": 0}
    assert sent == ["2026-10-27"]


def test_run_counts_failure(monkeypatch, capsys):
    def boom(*_):
        raise OSError("koneksi putus")

    monkeypatch.setattr(push_idx, "server_date", lambda url: None)
    monkeypatch.setattr(push_idx, "Idx", lambda: None)
    monkeypatch.setattr(push_idx, "rows_of", lambda d, idx: [TRIMMED])
    monkeypatch.setattr(push_idx, "send", boom)
    r = push_idx.run("https://x", "tok", 2)
    assert r == {"sent": [], "kosong": 0, "gagal": 2}
    assert "koneksi putus" in capsys.readouterr().out
