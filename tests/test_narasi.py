import re

import pytest

from test_vsa import fc, load, mmd  # noqa: F401

import thresholds as TH  # noqa: E402

# Snapshot data/fund/INDF.json per 2026-10-23 (close 6750)
FUND_INDF = {"sector": "Consumer Defensive", "industry": "Packaged Foods", "pbv_now": 0.77, "pbv_avg": 0.91,
             "per_now": 6.19, "per_avg": 7.2, "px_pbv1": 7248, "px_pbv2": 6514, "px_per1": 6858, "px_per2": 5874,
             "roe": 12.1, "der": 1.02, "dy": 4.38, "eps_hist": [724, 928, 984, 1217]}


def txt(s: str) -> str:
    return re.sub("<[^>]+>", "", s)


@pytest.mark.parametrize("sym", ["MAPA", "INDF"])
def test_metrics_object_is_returned_and_used(sym):
    g = load(sym)
    wh = fc.why_how(g, mmd_res=mmd(0))
    m = wh["m"]
    assert m == fc.wh_metrics(g)
    struct = txt(wh["why"][-1])
    assert f"FP {m['fp20']:.1f}%" in struct
    vsa = txt(next(x for x in wh["how"] if "VSA" in x))
    assert f"{wh['vsa']['v_ratio']:.2f}× MA20" in vsa


@pytest.mark.parametrize("sym", ["MAPA", "INDF"])
def test_narrative_reads_object_not_dataframe(sym, monkeypatch):
    real = fc.wh_metrics
    monkeypatch.setattr(fc, "wh_metrics", lambda *a, **k: {**real(*a, **k), "fp20": 99.0, "fbs5": 12.3, "corr_ff": -7.7,
                                                           "nf5": -1.0, "nf20": 4.0, "chg20": 0.0})
    wh = fc.why_how(load(sym), mmd_res=mmd(0))
    s = txt(wh["why"][-1])
    assert "High Foreign Power (HFP), FP 99.0%" in s and "(FBS) 12.3%" in s and "-7.7/10" in s
    assert "divergensi akumulasi saat harga turun" in s


def test_real_indf_fundamental_labels():
    wh = fc.why_how(load("INDF"), fund=FUND_INDF, mmd_res=mmd(0))
    val, fnd = txt(wh["why"][0]), txt(wh["why"][1])
    assert "Undervalued (-1 s/d -2 SD)" in val and "PBV 0.77x (avg 5Y 0.91x)" in val
    assert "ROE 12.1% (solid)" in fnd and "DER 1.02x (moderat)" in fnd
    assert "Div Yield 4.4%" in fnd and "penahan downside" not in fnd
    assert "(tumbuh stabil)" in fnd


def test_fundamental_thresholds_from_config(monkeypatch):
    monkeypatch.setattr(TH, "ROE_HIGH", 12.0)
    monkeypatch.setattr(TH, "DY_HIGH", 4.0)
    monkeypatch.setattr(TH, "VAL_DEEP_TOL", 1.04)
    fnd = fc.why_how(load("INDF"), fund=FUND_INDF, mmd_res=mmd(0))["why"]
    assert "Deep Value" in txt(fnd[0])
    assert "ROE 12.1% (tinggi/efisien)" in txt(fnd[1]) and "penahan downside kuat" in txt(fnd[1])


FUND_MAPA = {"pbv_now": 1.64, "px_pbv1": 617, "px_pbv2": 166}  # MAPA 2026-10-23, close 585


def test_mapa_action_support_and_band():
    res = fc.wh_result(load("MAPA"), fund=FUND_MAPA, mmd_res=mmd(0))
    s = res["sup"]
    assert (s["px"], s["lo20"], s["dist"]) == (585.0, 496.0, -15.2)
    assert [(b["lb"], b["px"], b["above"]) for b in s["bands"]] == [("PBV −1SD", 617, True)]
    a = txt(fc.render_action(res))
    assert "Rp496 (-15.2% dari close Rp585)" in a
    assert "close di bawah PBV −1SD Rp617" in a and "166" not in a and "Band PBV" not in a


def test_band_min_pct_from_config(monkeypatch):
    monkeypatch.setattr(TH, "VAL_BAND_MIN_PCT", 25.0)
    res = fc.wh_result(load("MAPA"), fund=FUND_MAPA, mmd_res=mmd(0))
    assert "close di bawah PBV −1SD Rp617, close di atas PBV −2SD Rp166" in txt(fc.render_action(res))


@pytest.mark.parametrize("sym", ["MAPA", "INDF"])
def test_phase_fallback_uses_metrics_nf5(sym):
    m = fc.wh_metrics(load(sym))
    ph = fc.phase_info(None, None, "neu", m["nf5"])
    assert ph["phase_tone"] == ("acc" if m["nf5"] > 0 else "dist")
