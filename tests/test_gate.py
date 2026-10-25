import re

import pytest

from test_vsa import fc, load, mmd  # noqa: F401

import thresholds as TH  # noqa: E402


def txt(s: str) -> str:
    return re.sub("<[^>]+>", "", s)


def test_real_mapa_fails_distance_and_rr():
    gt = fc.cicil_gate(load("MAPA"))
    assert (gt["px"], gt["bid"], gt["target"]) == (585.0, 496.0, 650.0)
    assert gt["dist"] == pytest.approx(17.94, abs=0.01) and gt["dist"] > TH.CICIL_BID_DIST_MAX
    assert gt["rr"] == pytest.approx(0.60, abs=0.01) and gt["rr"] < TH.CICIL_RR_MIN
    assert gt["val20"] >= TH.CICIL_VALUE_MIN
    assert not gt["ok"] and len(gt["fails"]) == 2


def test_real_indf_fails_only_rr():
    gt = fc.cicil_gate(load("INDF"))
    assert (gt["px"], gt["bid"], gt["target"]) == (6750.0, 6475.0, 7000.0)
    assert gt["dist"] <= TH.CICIL_BID_DIST_MAX and gt["val20"] >= TH.CICIL_VALUE_MIN
    assert gt["rr"] == pytest.approx(0.47, abs=0.01)
    assert not gt["ok"] and gt["fails"] == [f"R:R {gt['rr']:.2f} (min {TH.CICIL_RR_MIN:g})"]


def test_stop_and_rr_formula():
    gt = fc.cicil_gate(load("INDF"))
    assert gt["stop"] == pytest.approx(6475 * TH.CICIL_STOP_MULT)
    assert gt["rr"] == pytest.approx((7000 - 6750) / (6750 - 6475 * TH.CICIL_STOP_MULT), abs=0.01)


def test_value_threshold_from_config(monkeypatch):
    monkeypatch.setattr(TH, "CICIL_VALUE_MIN", 20.0)
    gt = fc.cicil_gate(load("MAPA"))
    assert any(f.startswith("value 20H") for f in gt["fails"]) and len(gt["fails"]) == 3


def test_gate_blocks_siap_cicil_real_mapa():
    wh = fc.why_how(load("MAPA"), mmd_res=mmd(2))
    assert "Buy on Weakness" not in wh["verdict"] and wh["verdict"].endswith("GATE BoW BELUM LOLOS")
    assert "BUY ON WEAKNESS" not in wh["action"] and "WAIT & SEE" in wh["action"]
    assert not wh["gate"]["ok"]


def test_gate_pass_restores_siap_cicil(monkeypatch):
    monkeypatch.setattr(TH, "CICIL_BID_DIST_MAX", 100.0)
    monkeypatch.setattr(TH, "CICIL_RR_MIN", 0.0)
    wh = fc.why_how(load("MAPA"), mmd_res=mmd(2))
    assert wh["gate"]["ok"] and wh["verdict"].endswith("Buy on Weakness")
    assert "BUY ON WEAKNESS (Tranche 1)" in wh["action"]


@pytest.mark.parametrize("sym", ["MAPA", "INDF"])
def test_action_reads_gate_object(sym):
    wh = fc.why_how(load(sym), mmd_res=mmd(2))
    gt, a = wh["gate"], txt(wh["action"])
    assert gt == fc.cicil_gate(load(sym))
    assert f"R:R {gt['rr']:.2f}" in a and f"jarak {gt['dist']:.1f}%" in a and f"Stop Rp{gt['stop']:,.0f}" in a
    assert all(f in a for f in gt["fails"])
