import pandas as pd
import pytest

from test_mixed import period
from test_vsa import FIX, fc, load, mmd  # noqa: F401

import thresholds as TH  # noqa: E402


def relax(monkeypatch):
    monkeypatch.setattr(TH, "CICIL_BID_DIST_MAX", 100.0)
    monkeypatch.setattr(TH, "CICIL_RR_MIN", 0.0)


@pytest.mark.parametrize("tone,ok,exp", [("acc", True, "siap"), ("acc", False, "pantau"), ("neu", True, None), ("dist", True, None)])
def test_cicil_status_rule(tone, ok, exp):
    assert fc.cicil_status(tone, {"ok": ok}) == exp


def test_real_mapa_acc_gate_fail_is_pantau():
    wh = fc.why_how(load("MAPA"), mmd_res=mmd(2))
    assert wh["tone"] == "acc" and not wh["gate"]["ok"]
    assert wh["cicil"] == "pantau" and "WAIT & SEE" in wh["action"]


def test_real_mapa_gate_pass_is_siap(monkeypatch):
    relax(monkeypatch)
    wh = fc.why_how(load("MAPA"), mmd_res=mmd(2))
    assert wh["cicil"] == "siap" and "BUY ON WEAKNESS (Tranche 1)" in wh["action"]


def test_real_mapa_mixed_blocks_status(monkeypatch):
    relax(monkeypatch)
    assert fc.why_how(load("MAPA"), mmd_res=period("MAPA", 10))["cicil"] is None


# Yahoo 23-10-2026: MAPA ROE 21,9% DER 0,22x EPS 41→60; INDF ROE 12,1% DER 1,02x EPS 724→1217
FUND = {"MAPA": {"roe": 21.9, "der": 0.22, "eps_hist": [41, 49, 48, 60]},
        "INDF": {"roe": 12.1, "der": 1.02, "eps_hist": [724, 928, 984, 1217]}}


@pytest.mark.parametrize("sym,patch,exp", [
    ("MAPA", {}, True), ("INDF", {}, True),
    ("INDF", {"der": 1.5}, False), ("MAPA", {"roe": 8.0}, False),
    ("MAPA", {"eps_hist": [60, 48, 41]}, True), ("MAPA", {"eps_hist": [60, 48, -5]}, False),
    ("MAPA", {"der": None}, None)])
def test_fund_good_real_cases(sym, patch, exp):
    assert fc.fund_good(fc.fund_read({**FUND[sym], **patch}, 500.0, "acc")) is exp
    assert fc.fund_good(None) is None


def test_explorer_quality_only_for_fund_codes(monkeypatch):
    relax(monkeypatch)
    df = pd.concat([load("MAPA"), load("INDF")])
    monkeypatch.setattr(fc, "why_inputs", lambda s, *_: (None, None, mmd(2), None))
    monkeypatch.setattr(fc, "fund_data", lambda s, fetch=True: FUND.get(s))
    rows = fc.explorer_cicil(df, [], 0, {"MAPA"})
    assert rows["MAPA"]["q"] == {"ok": True, "roe": 21.9, "der": 0.22, "eps": "up"}
    assert "INDF" not in rows or "q" not in rows["INDF"]


@pytest.mark.parametrize("lres", [2, -2, 0])
def test_explorer_reads_same_result_as_why(monkeypatch, lres):
    relax(monkeypatch)
    df = pd.concat([load("MAPA"), load("INDF")])
    monkeypatch.setattr(fc, "why_inputs", lambda s, *_: (None, None, mmd(lres), None))
    rows = fc.explorer_cicil(df, [], 0)
    for s in ("MAPA", "INDF"):
        wh = fc.why_how(load(s), mmd_res=mmd(lres))
        assert (rows[s]["st"], rows[s]["v"]) == (wh["cicil"], wh["verdict"]) if wh["cicil"] else s not in rows
