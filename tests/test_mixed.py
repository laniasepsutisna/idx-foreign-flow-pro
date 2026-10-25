import json
import re

import pytest

from test_vsa import FIX, fc, load, mmd  # noqa: F401

import mmd as M  # noqa: E402
import thresholds as TH  # noqa: E402

NFIX = json.loads((FIX.parent / "broker_nets_MAPA_INDF_20261023.json").read_text())
RETAIL = set(NFIX["retail"])


def period(sym: str, n: int) -> dict:
    nets = NFIX["nets"][sym]
    days = sorted(nets)[-n:]
    daily = [nets[d] for d in days]
    net: dict[str, float] = {}
    for x in daily:
        for k, v in x.items():
            net[k] = net.get(k, 0.0) + v
    r = M.classify(net, RETAIL, daily)
    r.update({"days": len(days), "from": days[0], "to": days[-1], "lv": M.LV})
    return r


def test_real_mapa_10h_is_mixed():
    r = period("MAPA", 10)
    assert r["bxs"] <= -TH.MMD_TH_MAIN[0] and r["ctl"] >= TH.MMD_TH_MAIN[0]
    assert r["lB"] < 0 < r["lP"] and r["lRes"] == 2 and r["mixed"]


@pytest.mark.parametrize("sym,n", [("MAPA", 58), ("INDF", 58), ("INDF", 10)])
def test_real_same_direction_not_mixed(sym, n):
    r = period(sym, n)
    assert r["lB"] * r["lP"] > 0 and not r["mixed"]


def test_real_indf_5h_below_threshold_not_mixed():
    r = period("INDF", 5)
    assert r["bxs"] < 0 < r["ctl"]
    assert abs(r["bxs"]) < TH.MMD_TH_MAIN[0] and r["lB"] == 0 and not r["mixed"]


@pytest.mark.parametrize("lb,lp,exp", [(1, -1, True), (-4, 2, True), (0, 3, False), (-2, 0, False), (2, 3, False), (-1, -4, False)])
def test_is_mixed_rule(lb, lp, exp):
    assert M.is_mixed(lb, lp) is exp


def test_mixed_blocks_siap_cicil(monkeypatch):
    monkeypatch.setattr(TH, "CICIL_BID_DIST_MAX", 100.0)
    monkeypatch.setattr(TH, "CICIL_RR_MIN", 0.0)
    g, r = load("MAPA"), period("MAPA", 10)
    base = fc.why_how(g, mmd_res={**r, "mixed": False})
    wh = fc.why_how(g, mmd_res=r)
    assert base["verdict"] == "NORMAL ACC — Buy on Weakness" and "BUY ON WEAKNESS" in base["action"]
    assert "Buy on Weakness" not in wh["verdict"] and wh["verdict"].endswith("MIXED/KONFLIK")
    assert wh["tone"] != "acc" and "BUY ON WEAKNESS" not in wh["action"]


def test_mixed_narrative_and_phase_read_same_object():
    g, r = load("MAPA"), period("MAPA", 10)
    line = next(x for x in fc.why_how(g, mmd_res=r)["how"] if x.startswith("<b>Bandarmologi Periode"))
    txt = re.sub("<[^>]+>", "", line)
    assert f"Buyer×Seller {r['bxs']:+.1f}%" in txt and f"Broker Pengendali {r['ctl']:+.1f}%" in txt
    assert "MIXED/KONFLIK" in txt
    assert "(Mixed)" in fc.phase_info(r, None, "neu", 0.0)["phase"]
    clean = {**r, "mixed": False}
    assert "MIXED" not in fc.why_how(g, mmd_res=clean)["how"][0]
    assert "(Mixed)" not in fc.phase_info(clean, None, "neu", 0.0)["phase"]
