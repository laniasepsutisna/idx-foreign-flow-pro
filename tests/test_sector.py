import json
import re
from pathlib import Path

import pytest

from test_vsa import fc, load, mmd  # noqa: F401
from test_narasi import FUND_INDF

import thresholds as TH  # noqa: E402

# Snapshot data/fund/*.json sektor Consumer Defensive & Consumer Cyclical per 2026-10-23
PEERS = json.loads((Path(__file__).parent / "fixtures" / "fund_peers_20261023.json").read_text(encoding="utf-8"))
INDF = {**FUND_INDF, "sym": "INDF"}
MAPA = {"sym": "MAPA", "sector": "Consumer Cyclical", "industry": "Specialty Retail", "per_now": 8.56, "pbv_now": 1.64}


def txt(s: str) -> str:
    return re.sub("<[^>]+>", "", s)


def test_indf_discount_vs_sector_median():
    sc = fc.sector_compare(INDF, PEERS)
    # 13 peer valid: INDF sendiri, UNSP (PER kosong, PBV negatif) dibuang
    assert sc["per"]["n"] == 13 and sc["per"]["med"] == pytest.approx(8.27)
    assert sc["pbv"]["n"] == 13 and sc["pbv"]["med"] == pytest.approx(1.28)
    assert sc["per"]["pct"] == pytest.approx(-25.15, abs=0.01) and sc["per"]["lv"] == "disc"
    assert sc["pbv"]["pct"] == pytest.approx(-39.84, abs=0.01) and sc["pbv"]["lv"] == "disc"


def test_mapa_mixed_per_premium_pbv_discount():
    sc = fc.sector_compare(MAPA, PEERS)
    # PER: hanya AUTO/DRMA/HRTA/PACK/SMSM (rugi dibuang) = 5 peer; PBV: MPPA negatif dibuang
    assert sc["per"]["n"] == 5 and sc["per"]["med"] == pytest.approx(6.49) and sc["per"]["lv"] == "prem"
    assert sc["pbv"]["n"] == 8 and sc["pbv"]["med"] == pytest.approx(2.215) and sc["pbv"]["lv"] == "disc"


def test_min_peers_and_thresholds_from_config(monkeypatch):
    monkeypatch.setattr(TH, "SECTOR_MIN_PEERS", 6)
    sc = fc.sector_compare(MAPA, PEERS)
    assert sc["per"]["med"] is None and sc["per"]["lv"] is None and sc["pbv"]["lv"] == "disc"
    monkeypatch.setattr(TH, "SECTOR_DISC_PCT", 30.0)
    assert fc.sector_compare(MAPA, PEERS)["pbv"]["lv"] == "par"
    monkeypatch.setattr(TH, "SECTOR_MIN_PEERS", 20)
    assert fc.sector_compare(MAPA, PEERS) is None


def test_narrative_and_ui_read_same_object():
    wh = fc.why_how(load("INDF"), fund=INDF, mmd_res=mmd(0), peers=PEERS)
    sc, val = wh["sec"], txt(wh["why"][0])
    assert sc == fc.sector_compare(INDF, PEERS)
    assert "Vs sektor Consumer Defensive:" in val
    assert f"PBV median {sc['pbv']['med']:.2f}x ({sc['pbv']['pct']:+.0f}%, diskon, n=13)" in val
    assert f"PER median {sc['per']['med']:.1f}x ({sc['per']['pct']:+.0f}%, diskon, n=13)" in val


def test_no_fund_no_sector():
    assert fc.why_how(load("MAPA"), mmd_res=mmd(0))["sec"] is None
