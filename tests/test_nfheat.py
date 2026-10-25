import json
from pathlib import Path

import pandas as pd
import pytest

from test_vsa import fc  # noqa: F401  (sys.path → scripts)

import konglo as kg  # noqa: E402
import nfheat as nh  # noqa: E402
import thresholds as TH  # noqa: E402

FIX = Path(__file__).parent / "fixtures"
# EOD IDX 2026-09-25 … 2026-10-23 (21 hari bursa), anggota Salim & Djarum (META/SUPR tidak bertransaksi)
RAW = pd.read_csv(FIX / "idx_salim_djarum_20261023.csv", parse_dates=["Date"])
SMAP = json.loads((FIX / "sectors_salim_djarum.json").read_text(encoding="utf-8"))
GRP = {"Salim Group": ["INDF", "ICBP", "LSIP", "SIMP", "IMJS", "DNET", "META", "AMMN", "BINA", "ROTI"],
       "Djarum Group": ["BBCA", "TOWR", "SUPR", "BELI"]}


@pytest.fixture(scope="module")
def pv():
    df = RAW.assign(nf=(RAW.ForeignBuy - RAW.ForeignSell) * RAW.Close / 1e9)
    return kg.pivots(df)


def raw_nf(codes, days):
    ds = sorted(RAW.Date.unique())[-days:]
    g = RAW[RAW.StockCode.isin(codes) & RAW.Date.isin(ds)]
    return float(((g.ForeignBuy - g.ForeignSell) * g.Close).sum() / 1e9), float(g.Value.sum() / 1e9)


def row(r, kind, name):
    return next(x for x in r[kind] if x["name"] == name)


def test_djarum_salim_real_case(pv):
    r = nh.nf_heat(pv, SMAP, GRP)
    dj, sa = row(r, "konglo", "Djarum Group"), row(r, "konglo", "Salim Group")
    assert r["date"] == "2026-10-23"
    assert dj["n"] == 3 and sa["n"] == 9
    assert dj["k20"]["nf"] == pytest.approx(-5439.99, abs=0.01) and dj["k20"]["int"] == pytest.approx(-16.89, abs=0.01)
    assert sa["k20"]["nf"] == pytest.approx(116.12, abs=0.01) and sa["k20"]["int"] == pytest.approx(1.55, abs=0.01)
    assert dj["k20"]["top_s"][0]["code"] == "BBCA"


@pytest.mark.parametrize("k", [1, 5, 20])
def test_bucket_equals_raw_sum(pv, k):
    cs = ["INDF", "ICBP", "LSIP", "SIMP", "ROTI"]
    b = nh.bucket(pv, cs, len(pv["close"]) - 1, k)
    n, v = raw_nf(cs, k)
    assert b["nf"] == pytest.approx(n, abs=0.01) and b["val"] == pytest.approx(v, abs=0.1)
    assert b["int"] == pytest.approx(n / v * 100, abs=0.01)
    assert b["buy"] + b["sell"] <= len(cs)


def test_sector_from_idx_ic_map(pv):
    r = nh.nf_heat(pv, SMAP, GRP)
    pri = row(r, "sector", "Barang Konsumen Primer")
    assert pri["n"] == 5 and r["unmapped"] == [] and r["sec_date"] == SMAP["_date"]
    assert pri["k5"]["nf"] == pytest.approx(raw_nf(["INDF", "ICBP", "LSIP", "SIMP", "ROTI"], 5)[0], abs=0.01)
    # BBCA (Keuangan) muncul di sektor & grup sekaligus
    assert "BBCA" in [t["code"] for t in row(r, "sector", "Keuangan")["k20"]["top_s"]]


def test_divergence_reads_same_object(pv):
    for x in nh.nf_heat(pv, SMAP, GRP)["konglo"]:
        for k in (1, 5, 20):
            b = x[f"k{k}"]
            want = None if b["int"] is None or b["chg"] is None else \
                "acc" if b["nf"] > 0 > b["chg"] else "dist" if b["nf"] < 0 < b["chg"] else None
            assert b["div"] == want


def test_thin_value_and_threshold_from_config(pv, monkeypatch):
    i = len(pv["close"]) - 1
    assert nh.bucket(pv, ["BBCA"], i, 5)["int"] is not None
    monkeypatch.setattr(TH, "NFH_MIN_VAL", 1e9)
    b = nh.bucket(pv, ["BBCA"], i, 5)
    assert b["int"] is None and b["div"] is None and b["nf"] is not None
    monkeypatch.setattr(TH, "NFH_TOP", 1)
    assert len(nh.bucket(pv, ["INDF", "ICBP", "BBCA"], i, 20)["top_s"]) <= 1


def test_market_top_stocks_1h(pv):
    m = nh.nf_heat(pv, SMAP, GRP)["mkt"]["k1"]
    d = sorted(RAW.Date.unique())[-2:]
    g = RAW[RAW.Date == d[1]].set_index("StockCode")
    nf = ((g.ForeignBuy - g.ForeignSell) * g.Close / 1e9)[g.Value > 0]
    prev = RAW[RAW.Date == d[0]].set_index("StockCode").Close
    assert len(m["top_b"]) <= TH.NFH_MKT_TOP and len(m["top_s"]) <= TH.NFH_MKT_TOP
    for t in m["top_b"] + m["top_s"]:
        assert t["nf"] == pytest.approx(nf[t["code"]], abs=0.01)
        assert t["chg"] == pytest.approx((g.Close[t["code"]] / prev[t["code"]] - 1) * 100, abs=0.01)
    assert [t["code"] for t in m["top_s"]] == list(nf[nf < 0].nsmallest(TH.NFH_MKT_TOP).index)
    assert [t["code"] for t in m["top_b"]] == list(nf[nf > 0].nlargest(TH.NFH_MKT_TOP).index)


def test_no_sector_map_no_sector_rows(pv):
    r = nh.nf_heat(pv, {}, GRP)
    assert r["sector"] == [] and len(r["unmapped"]) == 12 and len(r["konglo"]) == 2
