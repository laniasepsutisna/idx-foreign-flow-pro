import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import ff_charts as fc  # noqa: E402
import thresholds as TH  # noqa: E402

FIX = Path(__file__).parent / "fixtures" / "idx_MAPA_INDF_20261023.csv"
LABEL = "Stopping Volume"
CAPIT = "Capitulation"


def load(sym: str) -> pd.DataFrame:
    df = pd.read_csv(FIX, parse_dates=["Date"])
    g = df[df.StockCode == sym].sort_values("Date").reset_index(drop=True)
    tot = g.ForeignBuy + g.ForeignSell
    g["nf"] = (g.ForeignBuy - g.ForeignSell) * g.Close / 1e9
    g["fp"] = tot / (2 * g.Volume) * 100
    g["fbs"] = g.ForeignBuy / tot.replace(0, np.nan) * 100
    return g


def mmd(lres: int) -> dict:
    return {"lRes": lres, "lv": ["Undetected", "Small", "Normal", "Big", "Massive"], "days": 120,
            "from": "2026-04-28", "to": "2026-10-23", "bxs": 0.0, "ctl": 0.0, "ret": 0.0, "lB": 0, "lP": 0, "lR": 0}


def vsa(g: pd.DataFrame, lres: int) -> str:
    return next(x for x in fc.why_how(g, mmd_res=mmd(lres))["how"] if "VSA" in x)


def ratio(g: pd.DataFrame) -> float:
    v = g.Volume.astype(float)
    return float(v.iloc[-1] / v.tail(TH.VSA_VOL_MA).mean())


def set_last_ratio(g: pd.DataFrame, r: float) -> pd.DataFrame:
    """Volume hari terakhir diatur agar Volume ÷ MA20 (termasuk hari itu) = r."""
    g = g.copy()
    n = TH.VSA_VOL_MA
    s = float(g.Volume.astype(float).iloc[-n:-1].sum())
    g.loc[g.index[-1], "Volume"] = r * s / (n - r)
    return g


@pytest.mark.parametrize("sym", ["MAPA", "INDF"])
@pytest.mark.parametrize("lres,label", [(2, LABEL), (-2, CAPIT)])
def test_real_data_label_follows_last_day_volume(sym, lres, label):
    g = load(sym)
    assert g.Date.max() == pd.Timestamp("2026-10-23")
    assert (label in vsa(g, lres)) == (ratio(g) >= TH.VSA_CLIMAX_VOL_MIN)


@pytest.mark.parametrize("sym", ["MAPA", "INDF"])
@pytest.mark.parametrize("lres,label", [(2, LABEL), (-2, CAPIT)])
def test_peak_5h_alone_does_not_trigger(sym, lres, label):
    g = set_last_ratio(load(sym), 1.0)
    g.loc[g.index[-3], "Volume"] = float(g.Volume.iloc[-3]) * 5
    g = set_last_ratio(g, 1.49)
    msg = vsa(g, lres)
    assert ratio(g) == pytest.approx(1.49)
    assert "puncak 5H" in msg and label not in msg


@pytest.mark.parametrize("sym", ["MAPA", "INDF"])
@pytest.mark.parametrize("lres,label", [(2, LABEL), (-2, CAPIT)])
def test_last_day_at_threshold_triggers(sym, lres, label):
    g = set_last_ratio(load(sym), TH.VSA_CLIMAX_VOL_MIN)
    assert label in vsa(g, lres)
