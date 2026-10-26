import pandas as pd
import pytest

from test_vsa import FIX  # noqa: F401  (menambahkan scripts/ ke sys.path)

import premarket as pm  # noqa: E402
import wl_backtest as bt  # noqa: E402

INDF = pd.read_csv(FIX, parse_dates=["Date"]).query("StockCode == 'INDF'").sort_values("Date").reset_index(drop=True)


def _plan(d: str) -> tuple[dict, list[dict]]:
    """Rencana persis rumus premarket_data (zona/stop/target/gap) di close tanggal d + bar INDF sesudahnya."""
    i = INDF.index[INDF.Date == pd.Timestamp(d)][0]
    g = INDF.iloc[:i + 1]
    close, low10, hi20 = float(g.Close.iloc[-1]), float(g.Low.tail(10).min()), float(g.High.tail(20).max())
    e_lo, e_hi = pm.rnd(max(low10, close * 0.97)), pm.rnd(close)
    stop = pm.rnd((low10 if (close / low10 - 1) * 100 <= 8 else e_lo) * 0.97)
    plan = {"e_lo": e_lo, "e_hi": e_hi, "stop": stop, "tgt": pm.rnd(max(hi20, close * 1.05), up=True),
            "gap": pm.rnd(close * (1 + pm.GAP_MAX / 100), up=True)}
    bars = [{"open": r.OpenPrice, "high": r.High, "low": r.Low, "close": r.Close} for r in INDF.iloc[i + 1:].itertuples()]
    return plan, bars


def test_crash_16okt_kena_stop_hari_fill():
    plan, bars = _plan("2026-10-15")
    assert (plan["e_hi"], plan["stop"]) == (6950, 6475)
    r = bt.simulate(plan, bars)
    assert r == {"res": "STOP", "entry": 6875.0, "exit": 6475, "days": 1, "ret": -5.82, "r": -1.0}


def test_posisi_belum_selesai_ditandai_open():
    plan, bars = _plan("2026-10-19")
    r = bt.simulate(plan, bars)
    assert r["res"] == "OPEN" and r["entry"] == 6475.0 and r["exit"] == 6750.0 and r["ret"] == pytest.approx(4.25)


def test_tidak_turun_ke_zona_nofill():
    plan, bars = _plan("2026-10-12")
    assert bars[0]["low"] > plan["e_hi"]
    assert bt.simulate(plan, bars) == {"res": "NOFILL"}


def test_open_di_bawah_stop_batal():
    plan, bars = _plan("2026-10-15")
    assert bt.simulate({**plan, "stop": 6900}, bars) == {"res": "BATAL"}


def test_target_dan_waktu_dengan_hold_pendek():
    plan, bars = _plan("2026-09-29")
    assert bt.simulate({**plan, "tgt": 6900}, bars)["res"] == "TARGET"
    r = bt.simulate({**plan, "tgt": 99999}, bars, hold=3)
    assert r["res"] == "WAKTU" and r["days"] == 3 and r["exit"] == bars[2]["close"]


def test_stats_hanya_menghitung_trade_terisi():
    tr = [{"res": "STOP", "ret": -5.0, "r": -1.0}, {"res": "TARGET", "ret": 6.0, "r": 1.5},
          {"res": "NOFILL"}, {"res": "OPEN", "ret": 3.0, "r": 0.5}]
    s = bt.stats(tr)
    assert s == {"sig": 4, "n": 2, "fill": 50.0, "win": 50.0, "ret": 0.5, "r": 0.25, "stop": 50.0, "tgt": 50.0}
