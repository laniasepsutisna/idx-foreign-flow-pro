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


@pytest.mark.parametrize("lres", [2, -2, 0])
def test_explorer_reads_same_result_as_why(monkeypatch, lres):
    relax(monkeypatch)
    df = pd.concat([load("MAPA"), load("INDF")])
    monkeypatch.setattr(fc, "why_inputs", lambda s, *_: (None, None, mmd(lres), None))
    rows = fc.explorer_cicil(df, [], 0)
    for s in ("MAPA", "INDF"):
        wh = fc.why_how(load(s), mmd_res=mmd(lres))
        assert (rows[s]["st"], rows[s]["v"]) == (wh["cicil"], wh["verdict"]) if wh["cicil"] else s not in rows
