import datetime as dt
import json
import os
from pathlib import Path

import pandas as pd
import pytest

from test_vsa import fc  # noqa: F401  (sys.path → scripts)

import backfill_broker as bb  # noqa: E402
import thresholds as TH  # noqa: E402

RAW = pd.read_csv(Path(__file__).parent / "fixtures" / "idx_salim_djarum_20261023.csv", parse_dates=["Date"])
AFTER = dt.datetime(2026, 10, 26, 20, 0)  # Senin malam, di luar jam Live
INDF = {"AK": 1.25, "YP": -0.5}


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(fc, "CACHE", tmp_path)
    monkeypatch.setattr(fc, "_mem", {})
    monkeypatch.setattr(fc, "_arch", {})
    for day, g in RAW.groupby("Date"):
        rows = g.drop(columns="Date").to_dict("records")
        (tmp_path / f"idx_{day:%Y%m%d}.json").write_text(json.dumps(rows))
    (tmp_path / "idx_20261026.json").write_text(json.dumps(rows))  # hari ini: belum final, tidak ikut
    (tmp_path / "idx_20260924.json").write_text("[]")  # libur (di luar rentang fixture)
    return tmp_path


def test_trading_map_ranks_by_avg_value(cache):
    days, val = bb.trading_map(TH.HIST_YEARS, AFTER.date())
    traded = RAW[RAW.Volume > 0]
    ref = traded.groupby("StockCode").Value.sum() / RAW.Date.nunique()  # hari tanpa transaksi = 0
    assert bb.top_liquid(val, 3) == list(ref.sort_values(ascending=False).index[:3])
    assert abs(val["INDF"] - ref["INDF"]) < 1
    assert days["INDF"][0] == "2026-10-23" and "2026-10-26" not in days["INDF"]
    assert days["INDF"] == sorted(days["INDF"], reverse=True)
    assert len(days["INDF"]) == (traded.StockCode == "INDF").sum()


def test_archive_roundtrip_and_daily_precedence(cache):
    fc.archive_put("INDF", {"2026-10-23": INDF, "2025-01-02": {"CC": 2.0}})
    assert fc._load("INDF", "2026-10-23") == INDF and fc._load("INDF", "2025-01-02") == {"CC": 2.0}
    assert fc._load("INDF", "2026-10-22") is None
    assert sorted(p.name for p in (cache / "broker" / "INDF").iterdir()) == ["2025.json", "2026.json"]
    f = cache / "broker" / "INDF" / "2026-10-23.json"
    f.write_text(json.dumps({"AK": 9.0}))
    assert fc._load("INDF", "2026-10-23") == {"AK": 9.0}
    assert fc.broker_missing("INDF", ["2026-10-22", "2026-10-23", "2025-01-02"]) == ["2026-10-22"]


def test_archive_reread_after_parallel_write(cache):
    fc.archive_put("INDF", {"2026-10-23": INDF})
    assert fc._load("INDF", "2026-10-22") is None  # arsip termuat di memori
    f = fc.archive_path("INDF", "2026")
    f.write_text(json.dumps({"2026-10-22": {"BK": 3.0}, "2026-10-23": INDF}))  # proses backfill lain
    os.utime(f, (f.stat().st_atime, f.stat().st_mtime + 5))
    assert fc._load("INDF", "2026-10-22") == {"BK": 3.0}


def test_run_resumable_skips_cached_and_keeps_failures(cache):
    days, val = bb.trading_map(TH.HIST_YEARS, AFTER.date())
    top = bb.top_liquid(val, 1)[0]
    (cache / "broker" / top).mkdir(parents=True)
    (cache / "broker" / top / f"{days[top][0]}.json").write_text(json.dumps(INDF))
    fail_day, ok_day = days[top][1], days[top][2]
    calls = []

    def fetch(s, d):
        calls.append((s, d))
        return None if d == fail_day else {"AK": 1.0}

    r = bb.run(1, TH.HIST_YEARS, 0, fetch=fetch, sleep=lambda s: None, now=lambda: AFTER)
    assert r["request"] == len(days[top]) - 1 and r["gagal"] == 1 and r["data"] == r["request"] - 1
    assert fc._load(top, ok_day) == {"AK": 1.0} and fc._load(top, fail_day) is None
    calls.clear()
    assert bb.run(1, TH.HIST_YEARS, 0, fetch=fetch, sleep=lambda s: None, now=lambda: AFTER)["request"] == 1
    assert calls == [(top, fail_day)]


def test_run_date_major_newest_first(cache):
    days, val = bb.trading_map(TH.HIST_YEARS, AFTER.date())
    syms = bb.top_liquid(val, 3)
    calls = []
    bb.run(3, TH.HIST_YEARS, 0, fetch=lambda s, d: calls.append((s, d)) or {"AK": 1.0},
           sleep=lambda s: None, now=lambda: AFTER)
    ds = [d for _, d in calls]
    assert ds == sorted(ds, reverse=True)
    newest = max(d for s in syms for d in days[s])
    assert {s for s, d in calls[:3]} == {s for s in syms if newest in days[s]}
    assert all(fc._load(s, d) == {"AK": 1.0} for s, d in calls)


def test_run_waits_during_live_and_respects_limit(cache):
    clock = iter([AFTER, dt.datetime(2026, 10, 27, 10, 0), AFTER] + [AFTER] * 10)
    waits = []
    r = bb.run(1, TH.HIST_YEARS, 0, limit=2, fetch=lambda s, d: {"AK": 1.0},
               sleep=waits.append, now=lambda: next(clock))
    assert r["request"] == 2 and waits[0] == TH.BROKER_BF_WAIT_S
