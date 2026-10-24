import re

import pytest

from test_flow_conc import broker
from test_vsa import fc, load, mmd  # noqa: F401

import thresholds as TH  # noqa: E402


def txt(s: str) -> str:
    return re.sub("<[^>]+>", "", s)


def mech_line(wh: dict) -> str:
    return txt(next(x for x in wh["how"] if "Markup Accumulation" in x or "Campuran" in x
                    or "Passive Absorption" in x or "Markdown" in x))


def test_real_mapa_markup_confirmed_by_foreign_co():
    g, b = load("MAPA"), broker("MAPA")
    res = fc.wh_result(g, b, mmd_res=mmd(0))
    assert res["m"]["nf5"] > 0 and res["m"]["chg5"] >= TH.MECH_CHG5_DROP
    assert res["m"]["fco5"] == pytest.approx(44.1, abs=0.05)
    assert res["mech"] == "markup"
    assert mech_line(fc.why_how(g, b, mmd_res=mmd(0))).startswith("Markup Accumulation:")


def test_real_indf_nf5_positive_but_foreign_co_negative_not_markup():
    g, b = load("INDF"), broker("INDF")
    res = fc.wh_result(g, b, mmd_res=mmd(0))
    assert res["m"]["nf5"] > 0 and res["m"]["chg5"] >= TH.MECH_CHG5_DROP
    assert res["m"]["fco5"] == pytest.approx(-23.46, abs=0.05)
    assert res["mech"] == "mixed"
    s = mech_line(fc.why_how(g, b, mmd_res=mmd(0)))
    assert s.startswith("Distribusi saat Rebound / Campuran:")
    assert f"Foreign & Co 5H Rp{res['m']['fco5']:+,.1f} M belum ikut beli" in s and "bukan Markup Accumulation" in s


@pytest.mark.parametrize("sym", ["MAPA", "INDF"])
def test_no_broker_data_never_markup(sym):
    wh = fc.why_how(load(sym), mmd_res=mmd(0))
    assert fc.wh_result(load(sym), mmd_res=mmd(0))["mech"] != "markup"
    assert "Data broker Foreign & Co belum tersedia" in mech_line(wh)


def test_fco5_threshold_from_config(monkeypatch):
    g, b = load("MAPA"), broker("MAPA")
    monkeypatch.setattr(TH, "MECH_MARKUP_FCO5_MIN", 50.0)
    assert fc.wh_result(g, b, mmd_res=mmd(0))["mech"] == "mixed"
