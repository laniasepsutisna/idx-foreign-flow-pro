import pytest

from test_vsa import FIX  # noqa: F401  (menambahkan scripts/ ke sys.path)

import pf_eval as ev  # noqa: E402
import portfolio as pf  # noqa: E402
import thresholds as TH  # noqa: E402

# Riwayat nyata Tuntun (akun lani) 31-07 s/d 20-10-2026: (ticker, side, date, price, lots, jumlah net)
TUNTUN = [("SIDO", "BUY", "2026-07-31", 360, 3, 108162), ("SIDO", "BUY", "2026-08-11", 356, 1, 35653.4),
          ("NCKL", "BUY", "2026-08-11", 920, 2, 184276), ("SIDO", "BUY", "2026-09-03", 356, 3, 106960.2),
          ("CTRA", "BUY", "2026-09-11", 615, 2, 123184.5), ("NCKL", "BUY", "2026-09-11", 935, 1, 93640.3),
          ("BMRI", "BUY", "2026-09-11", 4320, 1, 432648), ("NCKL", "BUY", "2026-09-15", 920, 1, 92138),
          ("CTRA", "SELL", "2026-10-09", 540, 1, 53865), ("CTRA", "SELL", "2026-10-09", 540, 1, 53865),
          ("BMRI", "SELL", "2026-10-09", 4010, 1, 399997.5), ("NCKL", "SELL", "2026-10-09", 855, 4, 341145),
          ("SIDO", "SELL", "2026-10-09", 352, 5, 175560), ("SIDO", "SELL", "2026-10-09", 352, 2, 70224),
          ("BBRI", "BUY", "2026-10-15", 3080, 1, 308462), ("BMRI", "BUY", "2026-10-15", 3960, 1, 396594),
          ("BMRI", "SELL", "2026-10-16", 3660, 1, 365085), ("BBRI", "SELL", "2026-10-16", 2800, 1, 279300),
          ("INDF", "BUY", "2026-10-20", 6550, 1, 655982.5)]
TX = [{"id": i + 1, "investor": "Lani", "ticker": t, "side": s, "date": d, "price": float(p), "lots": n,
       "fee": round(abs(net - p * n * TH.PF_LOT), 2), "note": ""} for i, (t, s, d, p, n, net) in enumerate(TUNTUN)]
LAST = {"INDF": ("2026-10-23", 6750.0)}


def _eval(sigs=None, curve=None):
    s = pf.summary(TX, LAST, "2026-10-23")
    return ev.evaluate(s, pf.replay(TX)["rows"], curve, sigs or {})


def test_episodes_match_tuntun_realized():
    eps = ev.episodes(pf.replay(TX)["rows"])
    got = sorted((e["ticker"], e["close"], round(e["realized"]), round(e["pct"], 2)) for e in eps)
    assert got == sorted([("BMRI", "2026-10-16", -31509, -7.94), ("BBRI", "2026-10-16", -29162, -9.45),
                          ("SIDO", "2026-10-09", -4992, -1.99), ("CTRA", "2026-10-09", -15454, -12.55),
                          ("BMRI", "2026-10-09", -32650, -7.55), ("NCKL", "2026-10-09", -28909, -7.81)])
    assert sum(e["realized"] for e in eps) == pytest.approx(-142676.9, abs=0.1)
    sido = next(e for e in eps if e["ticker"] == "SIDO")
    assert sido["hold"] == 70 and sido["open"] == "2026-07-31"


def test_report_rules_on_real_history():
    r = _eval(curve={"twr": -14.32, "ihsg": -12.78})
    st = r["stats"]
    assert st["n"] == 6 and st["wins"] == 0 and st["win_rate"] == 0 and st["small"]
    assert st["worst"]["ticker"] == "CTRA" and st["pf"] == 0
    rules = {x["key"]: x for x in r["rules"]}
    assert rules["expect"]["ok"] is False
    assert rules["cut"]["ok"] is False and "CTRA -12.5%" in rules["cut"]["detail"] and "BBRI" in rules["cut"]["detail"]
    assert rules["whip"]["ok"] is False and r["whip"] == [{"ticker": "BMRI", "sell": "2026-10-09", "buy": "2026-10-15",
                                                          "days": 6, "pct": pytest.approx(-7.94, abs=0.01)}]
    assert rules["cluster"]["ok"] is False and r["cluster"][0] == {"date": "2026-10-09",
                                                                   "tickers": ["BMRI", "CTRA", "NCKL", "SIDO"]}
    assert rules["alpha"]["ok"] is False  # -1,54 poin < toleransi 1
    assert rules["weight"]["ok"] is False and "INDF 100%" in rules["weight"]["detail"]
    assert r["xirr_note"] and r["span"] == 84


def test_alpha_within_tolerance_passes():
    r = _eval(curve={"twr": -13.5, "ihsg": -12.78})
    assert next(x for x in r["rules"] if x["key"] == "alpha")["ok"] is True


GATE_OK = {"ok": True, "fails": [], "stop": 6240.0, "target": 7100.0, "rr": 1.6}
GATE_NO = {"ok": False, "fails": ["R:R 0.80 (min 1.5)"], "stop": 6240.0, "target": 6900.0, "rr": 0.8}


@pytest.mark.parametrize("tone,gate,un,act", [
    ("acc", GATE_OK, 3.0, "BOLEH TAMBAH (BoW)"), ("acc", GATE_NO, 3.0, "HOLD"), ("neu", GATE_NO, 3.0, "HOLD · PANTAU"),
    ("dist", GATE_NO, 3.0, "KURANGI · JANGAN TAMBAH"), ("dist", GATE_NO, -9.0, "CUT LOSS"), ("acc", GATE_OK, -9.0, "EVALUASI STOP")])
def test_health_actions(tone, gate, un, act):
    pos = {"ticker": "INDF", "investor": "Lani", "lots": 1, "avg": 6550, "bep": 6559.8, "last": 6750.0, "unreal": 0,
           "unreal_pct": un, "weight": 100.0}
    h = ev.health(pos, {"tone": tone, "gate": gate, "verdict": "X"})
    assert h["act"] == act
    assert h["stop_pct"] == pytest.approx((6240 / 6750 - 1) * 100)


def test_distribution_open_position_fails_flow_rule():
    sig = {"tone": "dist", "gate": GATE_NO, "verdict": "TEKANAN DISTRIBUSI — TUNGGU REDA"}
    r = _eval(sigs={"INDF": sig})
    assert r["health"][0]["act"] == "KURANGI · JANGAN TAMBAH"
    flow = next(x for x in r["rules"] if x["key"] == "flow")
    assert flow["ok"] is False and "INDF" in flow["detail"]
    assert r["total"] == 6 and r["score"] == 0  # alpha N/A tanpa kurva


def test_no_signal_marks_data_kurang():
    r = _eval()
    assert r["health"][0]["act"] == "DATA KURANG"
    assert next(x for x in r["rules"] if x["key"] == "alpha")["ok"] is None
