import datetime as dt
import json
from pathlib import Path

import pandas as pd

from test_vsa import fc  # noqa: F401  (sys.path → scripts)

import backfill_idx as bf  # noqa: E402
import ihsg  # noqa: E402
import konglo as kg  # noqa: E402
import thresholds as TH  # noqa: E402

RAW = pd.read_csv(Path(__file__).parent / "fixtures" / "idx_salim_djarum_20261023.csv", parse_dates=["Date"])

D = dt.date(2026, 10, 23)  # Jumat, hari bursa terakhir fixture MAPA & INDF


def test_weekdays_skip_weekend_newest_first():
    days = bf.weekdays(D, 1)
    assert days[0] == D and all(d.weekday() < 5 for d in days)
    assert days == sorted(days, reverse=True)
    assert 255 <= len(days) <= 263


def test_weekdays_reach_hist_years():
    days = bf.weekdays(D, TH.HIST_YEARS)
    assert days[-1] <= dt.date(2021, 10, 25) + dt.timedelta(days=3)
    assert len(days) > 1250


class FakeIdx:
    """Meniru Idx.day: hari bursa → baris + file cache, libur → [] di cache, gagal → None tanpa file."""

    def __init__(self, cache, holiday, broken):
        self.cache, self.holiday, self.broken, self.calls = cache, holiday, broken, []

    def day(self, d):
        self.calls.append(d)
        if d in self.broken:
            return None
        rows = [] if d in self.holiday else [{"StockCode": "MAPA"}]
        (self.cache / f"idx_{d:%Y%m%d}.json").write_text("[]" if not rows else '[{"StockCode":"MAPA"}]')
        return rows or None


def test_run_resumable_counts(tmp_path, monkeypatch):
    monkeypatch.setattr(bf, "CACHE", tmp_path)
    days = bf.weekdays(dt.date.today() - dt.timedelta(days=1), 1)[:6]
    (tmp_path / f"idx_{days[0]:%Y%m%d}.json").write_text("[]")
    fake = FakeIdx(tmp_path, holiday={days[1]}, broken={days[2]})
    r = bf.run(1, 0, 5, idx=fake, sleep=lambda s: None, cache=tmp_path)
    assert days[0] not in fake.calls
    assert r == {"todo": 5, "data": 3, "libur": 1, "gagal": 1}
    fake.calls.clear()
    bf.run(1, 0, 1, idx=fake, sleep=lambda s: None, cache=tmp_path)
    assert fake.calls == [days[2]]


def test_day_ready():
    assert bf.day_ready(D, Path("/no/such")) is False


def test_latest_asof_and_sync_manual(tmp_path, monkeypatch):
    monkeypatch.delenv("IDX_HTTP_PROXY", raising=False)
    monkeypatch.delenv("HTTPS_PROXY", raising=False)
    old = dt.date(2026, 11, 4)
    new = dt.date(2026, 11, 6)
    (tmp_path / f"idx_{old:%Y%m%d}.json").write_text('[{"StockCode":"MAPA"}]')
    assert bf.latest_asof(tmp_path) == "2026-11-04"
    fake = FakeIdx(tmp_path, holiday=set(), broken=set())
    # Pastikan gap Nov 5–6 ikut di-fetch (hari kerja)
    r = bf.sync_manual(asof_memory="2026-11-04", idx=fake, cache=tmp_path, limit=5,
                       pause=0, sleep=lambda s: None, now=dt.datetime(2026, 11, 7, 9, 0))
    assert r["ok"] and r["restart"] and r["asof"] >= "2026-11-05"
    assert r["asof_before"] == "2026-11-04"
    # Sudah terbaru → tidak restart
    r2 = bf.sync_manual(asof_memory=r["asof"], idx=fake, cache=tmp_path, limit=2,
                        pause=0, sleep=lambda s: None, now=dt.datetime(2026, 11, 7, 9, 0))
    assert r2["ok"] and not r2["restart"]


def test_eod_once_wait_before_start(tmp_path):
    # Senin 16:00 — sebelum IDX_EOD_START
    now = dt.datetime(2026, 11, 2, 16, 0)  # Senin
    r = bf.eod_once(now=now, cache=tmp_path, fail_streak=0, sleep=lambda s: None)
    assert r["status"] == "wait"


def test_eod_once_ok_when_today_ready(tmp_path):
    today = dt.date(2026, 11, 3)  # Selasa
    (tmp_path / f"idx_{today:%Y%m%d}.json").write_text('[{"StockCode":"MAPA"}]')
    now = dt.datetime(2026, 11, 3, 17, 10)
    r = bf.eod_once(now=now, cache=tmp_path, fail_streak=2, sleep=lambda s: None)
    assert r == {"status": "ok", "fail_streak": 0, "today_ok": True, "bf": None}


def test_eod_once_give_up_after_fail_max(tmp_path, monkeypatch):
    monkeypatch.setattr(TH, "IDX_EOD_FAIL_MAX", 2)
    monkeypatch.setattr(TH, "IDX_EOD_LIMIT", 0)  # skip past backfill calls noise
    today = dt.date(2026, 11, 3)
    now = dt.datetime(2026, 11, 3, 17, 10)
    fake = FakeIdx(tmp_path, holiday=set(), broken={today})
    # FakeIdx.day for today returns None and does not write — broken set
    r1 = bf.eod_once(now=now, idx=fake, cache=tmp_path, fail_streak=0, sleep=lambda s: None)
    assert r1["status"] == "retry" and r1["fail_streak"] == 1
    r2 = bf.eod_once(now=now, idx=fake, cache=tmp_path, fail_streak=1, sleep=lambda s: None)
    assert r2["status"] == "give_up" and r2["fail_streak"] == 2


def test_day_totals_match_ihsg_flow_formula():
    """Total arsip harus sama dengan Foreign Flow panel IHSG (pivots nf, Rp M) agar sambungan riwayat mulus."""
    pv = kg.pivots(RAW.assign(nf=(RAW.ForeignBuy - RAW.ForeignSell) * RAW.Close / 1e9))
    for day, g in RAW.groupby("Date"):
        nf, val = ihsg.day_totals(g.to_dict("records"))
        assert abs(nf - pv["nf"].loc[day].sum()) < 0.01
        assert abs(val - pv["val"].loc[day].sum()) < 0.1
    assert ihsg.day_totals([]) is None


def test_hist_build_incremental_and_cutoff(tmp_path, monkeypatch):
    monkeypatch.setattr(ihsg.fc, "CACHE", tmp_path)
    monkeypatch.setattr(ihsg, "HIST", tmp_path / "ihsg_hist.json")
    monkeypatch.setattr(ihsg, "jkse", lambda last: {"2026-10-23": {"open": 1, "high": 2, "low": 1, "close": 2}})
    g = RAW[RAW.Date == "2026-10-23"].drop(columns="Date").to_dict("records")
    recent = dt.date.today() - dt.timedelta(days=1)
    for name, rows in [("idx_20211022.json", g), ("idx_20261023.json", g), ("idx_20240101.json", []),
                       (f"idx_{recent:%Y%m%d}.json", [])]:
        (tmp_path / name).write_text(json.dumps(rows))
    out = ihsg.hist_build()
    assert out["2024-01-01"] is None and f"{recent}" not in out  # libur lama dicatat, kosong baru dibaca ulang
    assert out["2026-10-23"] == ihsg.day_totals(g)
    (tmp_path / "idx_20261023.json").write_text("[]")
    assert ihsg.hist_build()["2026-10-23"] == ihsg.day_totals(g)  # yang sudah tercatat tidak dibaca ulang
    h = ihsg.hist_data(D)
    assert h["dates"] == ["2026-10-23"]  # 2021-10-22 di luar HIST_YEARS, libur tidak ikut
    assert h["candles"][0]["time"] == "2026-10-23" and not h["busy"]


def test_jkse_period_full_then_short():
    assert ihsg.jkse_period({}, D) == f"{TH.HIST_YEARS}y"
    assert ihsg.jkse_period({"2025-10-24": {}, "2026-10-23": {}}, D) == f"{TH.HIST_YEARS}y"
    assert ihsg.jkse_period({"2021-10-25": {}, "2026-10-23": {}}, D) == TH.JKSE_PERIOD_TOP
