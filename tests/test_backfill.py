import datetime as dt

from test_vsa import fc  # noqa: F401  (sys.path → scripts)

import backfill_idx as bf  # noqa: E402
import ihsg  # noqa: E402
import thresholds as TH  # noqa: E402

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
    r = bf.run(1, 0, 5, idx=fake, sleep=lambda s: None)
    assert days[0] not in fake.calls
    assert r == {"todo": 5, "data": 3, "libur": 1, "gagal": 1}
    fake.calls.clear()
    bf.run(1, 0, 1, idx=fake, sleep=lambda s: None)
    assert fake.calls == [days[2]]


def test_jkse_period_full_then_short():
    assert ihsg.jkse_period({}, D) == f"{TH.HIST_YEARS}y"
    assert ihsg.jkse_period({"2025-10-24": {}, "2026-10-23": {}}, D) == f"{TH.HIST_YEARS}y"
    assert ihsg.jkse_period({"2021-10-25": {}, "2026-10-23": {}}, D) == TH.JKSE_PERIOD_TOP
