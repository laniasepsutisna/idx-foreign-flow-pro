import pandas as pd
import pytest

from test_vsa import FIX, fc, load, mmd  # noqa: F401

BFIX = FIX.parent / "broker_MAPA_INDF_20261023.csv"


def broker(sym: str) -> pd.DataFrame:
    b = pd.read_csv(BFIX, index_col="date")
    return b[b.StockCode == sym].drop(columns="StockCode")


def manual(vals: pd.Series, k: int) -> float:
    net = vals.sum()
    side = vals[vals > 0] if net >= 0 else vals[vals < 0]
    return round(float(side.abs().nlargest(k).sum() * (1 if net >= 0 else -1) / net * 100), 1)


@pytest.mark.parametrize("sym", ["MAPA", "INDF"])
def test_real_concentration_and_gap(sym):
    g, b = load(sym), broker(sym)
    fm = fc.flow_metrics(g, b)
    nf = g.nf.astype(float)
    if fm["ff"]["top2"] is not None:
        assert fm["ff"]["top1"] == manual(nf, 1)
        assert fm["ff"]["top2"] == manual(nf, 2)
        assert fm["ff"]["concentrated"] == (fm["ff"]["top2"] >= fc.TH.CONC_TOP2_HIGH)
    gp = fm["gap"]
    assert gp["days"] == 58 and gp["to"] == "2026-10-23"
    assert gp["ff"] == pytest.approx(nf.sum(), abs=0.01)
    assert gp["fco"] == pytest.approx(b.FOREIGN_CO.sum(), abs=0.01)
    assert gp["gap"] == pytest.approx(gp["ff"] - gp["fco"], abs=0.01)
    assert gp["conflict"] == (gp["ff"] * gp["fco"] < 0)


@pytest.mark.parametrize("sym", ["MAPA", "INDF"])
def test_narrative_reads_same_object(sym):
    wh = fc.why_how(load(sym), broker(sym), mmd_res=mmd(0))
    fm = wh["flow"]
    line = next(x for x in wh["how"] if x.startswith("<b>Konsentrasi Flow"))
    assert line == f"<b>Konsentrasi Flow ({fm['from']} – {fm['to']}):</b> " + fc.render_flow_conc(fm)
    assert f"Rp{fm['gap']['gap']:+,.1f} M" in line
    if fm["ff"]["top1"] is not None:
        assert f"<b>{fm['ff']['top1']:.0f}%</b>" in line


def test_window_days():
    g, b = load("MAPA"), broker("MAPA")
    fm = fc.flow_metrics(g, b, 20)
    assert fm["ff"]["days"] == 20 and fm["gap"]["days"] == 20
    assert fm["from"] == g.Date.iloc[-20].strftime("%Y-%m-%d")


def test_concentrated_and_thin_cases():
    s = pd.Series([10.0, -1.0, 1.0, 1.0], index=list("abcd"))
    x = fc.flow_concentration(s)
    assert (x["top1"], x["top2"], x["top_days"], x["concentrated"]) == (90.9, 100.0, ["a", "c"], True)
    thin = fc.flow_concentration(pd.Series([5.0, -4.9, 3.0, -3.05], index=list("abcd")))
    assert thin["top1"] is None and thin["top2"] is None and not thin["concentrated"]
    neg = fc.flow_concentration(pd.Series([-8.0, -2.0, 1.0], index=list("abc")))
    assert (neg["top1"], neg["top2"]) == (88.9, 111.1)
