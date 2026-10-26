import pandas as pd

from test_vsa import FIX  # noqa: F401  (menambahkan scripts/ ke sys.path)

import live  # noqa: E402
import premarket as pm  # noqa: E402
import thresholds as TH  # noqa: E402

DF = pd.read_csv(FIX, parse_dates=["Date"]).assign(
    nf=lambda d: (d.ForeignBuy - d.ForeignSell) * d.Close / 1e9)
# Rencana INDF EOD 2026-10-23 (tab Monitor) dan IHSG proxy pasar EOD 2026-10-23 (+4,57% 5H, −13,09% 20H)
INDF_PLAN = {"e_lo": 6525, "e_hi": 6750, "stop": 6325, "tgt": 7100, "gap": 6975}
MKT_1023 = {1: 1.05, 5: 4.57, 20: -13.09}


def test_ihsg_20h_terkoreksi_jadi_mode_koreksi_lot_nol():
    m = pm.market(DF, MKT_1023)
    assert (m["mode"], m["size"], m["mkt20"], m["corr"]) == ("KOREKSI", 0, -13.09, TH.MKT_CORRECTION_PCT)


def test_di_atas_ambang_koreksi_kembali_ke_aturan_lama():
    m = pm.market(DF, {**MKT_1023, 20: TH.MKT_CORRECTION_PCT + 0.01})
    assert m["mode"] in ("RISK-ON", "HATI-HATI", "RISK-OFF") and m["size"] > 0


def test_monitor_koreksi_entry_jadi_wait_tapi_stop_target_tetap():
    # INDF last 26-10 14:05 = 6.675 (di zona) → ENTRY pada mode biasa
    assert live.action(INDF_PLAN, 6675) == "ENTRY"
    assert live.action(INDF_PLAN, 6675, "KOREKSI") == "WAIT"
    assert live.action(INDF_PLAN, 6400, "KOREKSI") == "WAIT"   # dulu ENTRY bertahap
    assert live.action(INDF_PLAN, 6900, "KOREKSI") == "WAIT"   # dulu ANTRE
    assert live.action(INDF_PLAN, 6300, "KOREKSI") == "BATAL"
    assert live.action(INDF_PLAN, 7100, "KOREKSI") == "TARGET"
    assert live.action(INDF_PLAN, 7000, "KOREKSI") == "KEJAR"
