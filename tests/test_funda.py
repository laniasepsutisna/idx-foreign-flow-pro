import json

import pandas as pd

from test_narasi import FUND_INDF
from test_vsa import fc, load  # noqa: F401

import thresholds as TH  # noqa: E402

# Yahoo 23-10-2026: MAPA close 585, DY 0,77%; INDF close 6750, DY 4,38%
FUND_MAPA = {"name": "PT Map Aktif Adiperkasa Tbk", "sector": "Consumer Cyclical",
             "pbv_now": 1.64, "pbv_avg": 3.19, "per_now": 8.56, "per_avg": 13.35,
             "px_pbv1": 617, "px_pbv2": 166, "px_per1": 532, "px_per2": 207,
             "roe": 21.9, "der": 0.22, "dy": 0.77, "eps_hist": [41, 49, 48, 60]}


def test_fund_pick_reads_same_object_as_why():
    fq = fc.fund_read(FUND_INDF, 6750.0, "acc")
    p = fc.fund_pick(FUND_INDF, 6750.0)
    assert p["ok"] == fc.fund_good(fq)
    assert p["dy_high"] == fq["dy_high"] == (FUND_INDF["dy"] >= TH.DY_HIGH)
    assert p["zone"] == fq["zone"]
    assert p["zone_lb"] == fc.ZONE_LB[fq["zone"]]
    assert p["roe"] == FUND_INDF["roe"] and p["dy"] == FUND_INDF["dy"]


def test_real_mapa_good_low_dy():
    p = fc.fund_pick(FUND_MAPA, 585.0)
    assert p["ok"] is True and p["dy_high"] is False
    assert p["zone"] == "under" and p["eps"] == "up"


def test_real_indf_good_dy_below_high():
    p = fc.fund_pick(FUND_INDF, 6750.0)
    assert p["ok"] is True and p["dy_high"] is False
    assert p["zone"] == "under" and p["eps"] == "up"


def test_indf_dividen_berkualitas_when_dy_high():
    p = fc.fund_pick({**FUND_INDF, "dy": 5.5}, 6750.0)
    assert p["ok"] is True and p["dy_high"] is True
    assert p["zone"] in TH.FUNDA_CHEAP_ZONES


def test_dy_high_threshold_from_config(monkeypatch):
    monkeypatch.setattr(TH, "DY_HIGH", 4.0)
    p = fc.fund_pick(FUND_INDF, 6750.0)
    assert p["dy_high"] is True


def test_funda_data_mapa_indf(monkeypatch):
    monkeypatch.setattr(TH, "FUNDA_VALUE_MIN", 0.0)
    df = pd.concat([load("MAPA"), load("INDF")])
    ex = fc.explorer_data(df)
    funds = {"MAPA": FUND_MAPA, "INDF": FUND_INDF}
    r = fc.funda_data(ex["rows"], funds.get, {"MAPA", "INDF"})
    by = {x["code"]: x for x in r["rows"]}
    assert by["MAPA"]["ok"] is True and by["MAPA"]["dy_high"] is False and by["MAPA"]["sy"]
    assert by["INDF"]["ok"] is True and by["INDF"]["dy_high"] is False
    assert by["INDF"]["zone"] == fc.fund_read(FUND_INDF, by["INDF"]["close"], "acc")["zone"]
    assert r["th"]["dy"] == TH.DY_HIGH and r["th"]["val"] == 0.0
    assert r["pending"] == []


def test_json_dump_strips_nan_for_browser():
    d = json.loads(fc.json_dump({"per": float("nan"), "roe": 12.1, "hi": float("inf")}))
    assert d["per"] is None and d["hi"] is None and d["roe"] == 12.1


def test_funda_data_json_safe_when_yahoo_nan(monkeypatch):
    monkeypatch.setattr(TH, "FUNDA_VALUE_MIN", 0.0)
    df = pd.concat([load("MAPA")])
    ex = fc.explorer_data(df)
    r = fc.funda_data(ex["rows"], lambda s: {**FUND_MAPA, "per_now": float("nan")} if s == "MAPA" else None, set())
    body = json.loads(fc.json_dump(r))
    by = {x["code"]: x for x in body["rows"]}
    assert by["MAPA"]["per"] is None and by["MAPA"]["ok"] is True


def test_funda_skips_nonfinite_avg10(monkeypatch):
    monkeypatch.setattr(TH, "FUNDA_VALUE_MIN", 0.0)
    r = fc.funda_data([{"code": "MAPA", "close": 585, "avg10": float("nan"), "nf20": 0, "fp": 30, "power": "MFP"}],
                      lambda s: FUND_MAPA, set())
    assert r["rows"] == [] and r["pending"] == []


def test_funda_data_pending_without_cache(monkeypatch):
    monkeypatch.setattr(TH, "FUNDA_VALUE_MIN", 0.0)
    df = pd.concat([load("MAPA"), load("INDF")])
    ex = fc.explorer_data(df)
    r = fc.funda_data(ex["rows"], lambda s: None, set())
    assert r["rows"] == []
    assert set(r["pending"]) == {"MAPA", "INDF"}
