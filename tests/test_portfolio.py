import pandas as pd
import pytest

from test_vsa import FIX, fc  # noqa: F401

import portfolio as pf  # noqa: E402
import thresholds as TH  # noqa: E402

DF = pd.read_csv(FIX, parse_dates=["Date"])
MKT = pf.Market(DF)
TODAY = "2026-10-25"


def tx(i, side, date, price, lots, tk="MAPA", inv="Budi", fee=None):
    g = lots * TH.PF_LOT * price
    return {"id": i, "investor": inv, "ticker": tk, "side": side, "date": date, "price": price, "lots": lots,
            "fee": pf.default_fee(side, g) if fee is None else fee, "note": ""}


# MAPA nyata: close 2026-08-03 = 675, 2026-10-01 = 630, 2026-10-22 = 585, 2026-10-23 = 585
MAPA = [tx(1, "BUY", "2026-08-03", 675, 10), tx(2, "BUY", "2026-10-01", 630, 10), tx(3, "SELL", "2026-10-22", 585, 5)]


def test_average_price_and_realized_mapa():
    rows = pf.replay(MAPA)["rows"]
    assert rows[1]["avg_after"] == pytest.approx(652.5)
    assert rows[2]["avg_after"] == pytest.approx(652.5)  # jual tidak mengubah harga rata-rata
    assert rows[2]["lots_after"] == 15
    cost_net = 1000 * 675 * 1.0015 + 1000 * 630 * 1.0015
    exp = 500 * 585 * (1 - TH.PF_FEE_SELL) - cost_net * 500 / 2000
    assert rows[2]["realized"] == pytest.approx(exp)


def test_default_fee():
    assert pf.default_fee("BUY", 1_000_000) == pytest.approx(1500)
    assert pf.default_fee("SELL", 1_000_000) == pytest.approx(2500)


def test_oversell_rejected_and_same_day_buy_first():
    with pytest.raises(ValueError, match="melebihi"):
        pf.replay([tx(1, "BUY", "2026-08-03", 675, 5), tx(2, "SELL", "2026-08-04", 680, 6)])
    r = pf.replay([tx(1, "SELL", "2026-08-03", 680, 5), tx(2, "BUY", "2026-08-03", 675, 5)])
    assert r["rows"][-1]["lots_after"] == 0


def test_tx_watchlist_order():
    txs = [tx(1, "BUY", "2026-08-01", 7000, 1, "INDF"), tx(2, "BUY", "2026-08-03", 675, 5, "MAPA"),
           tx(3, "BUY", "2026-09-01", 650, 3, "MAPA")]
    s = pf.summary(txs, MKT.last(["INDF", "MAPA"]), "2026-10-23", wl_order=["MAPA", "INDF"])
    assert [t["id"] for t in s["tx"]] == [3, 2, 1]


def test_summary_uses_last_close_mapa():
    s = pf.summary(MAPA, MKT.last(["MAPA"]), "2026-10-23")
    p = s["positions"][0]
    assert MKT.last(["MAPA"])["MAPA"] == ("2026-10-23", 585.0)
    assert p["lots"] == 15 and p["last"] == 585 and p["mv"] == pytest.approx(1500 * 585)
    assert p["unreal"] == pytest.approx(p["mv"] - p["cost"]) and p["unreal"] < 0
    assert s["kpi"]["pnl"] == pytest.approx(p["unreal"] + p["realized"])
    assert s["kpi"]["n_tx"] == 3 and s["tx"][0]["id"] == 3


def test_closed_position_realized_pct():
    s = pf.summary([tx(1, "BUY", "2026-08-03", 7075, 2, "INDF", fee=0), tx(2, "SELL", "2026-10-23", 6750, 2, "INDF", fee=0)],
                   {}, "2026-10-23")
    assert not s["positions"] and s["closed"][0]["realized_pct"] == pytest.approx((6750 / 7075 - 1) * 100)


def test_xirr():
    assert pf.xirr([("2025-01-01", -100.0), ("2026-01-01", 110.0)]) == pytest.approx(10.0, abs=1e-6)
    assert pf.xirr([("2026-10-01", -100.0), ("2026-10-10", 110.0)]) is None  # < PF_XIRR_MIN_DAYS


def test_twr_ignores_cash_flows_indf():
    # INDF nyata: 7075 (2026-08-03) → 6750 (2026-10-23); tambah posisi di tengah pada harga close, tanpa fee
    c = MKT.closes(["INDF"])["INDF"]
    t = [tx(1, "BUY", "2026-08-03", c["2026-08-03"], 10, "INDF", fee=0),
         tx(2, "BUY", "2026-09-01", c["2026-09-01"], 30, "INDF", fee=0)]
    jk = {"2026-08-03": 7000.0, "2026-10-23": 7350.0}
    cv = pf.curve(t, MKT.closes(["INDF"]), MKT.dates, jk)
    assert cv["start"] == "2026-08-03"
    assert cv["twr"] == pytest.approx((6750 / 7075 - 1) * 100)
    assert cv["ihsg"] == pytest.approx(5.0)
    assert cv["pts"][-1]["v"] == pytest.approx(4000 * 6750)


def test_ohlc_nan_open_is_valid_json():
    import json
    df = DF.copy()
    df.loc[df.StockCode == "MAPA", "OpenPrice"] = float("nan")
    df.loc[df.index[df.StockCode == "MAPA"][:3], "High"] = 0.0
    o = pf.Market(df).ohlc("MAPA")
    json.dumps(o, allow_nan=False)
    assert o[0]["open"] == o[0]["close"] and o[0]["high"] >= o[0]["close"]


def test_ticker_hist_marks_snap_to_trading_day():
    h = pf.ticker_hist([tx(1, "BUY", "2026-08-08", 700, 1)], MKT.ohlc("MAPA"))  # Sabtu
    assert h["marks"][0]["time"] == "2026-08-10" and h["marks"][0]["date"] == "2026-08-08"
    assert h["avg"][0]["value"] == 700 and h["candles"][0]["time"] < "2026-08-08"


@pytest.mark.parametrize("body,msg", [
    ({"ticker": "ZZZZ"}, "tidak ada"),
    ({"date": "2026-10-26"}, "hari ini"),
    ({"lots": 1.5}, "bilangan bulat"),
    ({"investor": " "}, "investor"),
    ({"side": "HOLD"}, "BUY atau SELL"),
    ({"fee": 999999}, "10%"),
])
def test_clean_rejects(body, msg):
    base = {"investor": "Budi", "ticker": "MAPA", "side": "BUY", "date": "2026-10-23", "price": 585, "lots": 10}
    with pytest.raises(ValueError, match=msg):
        pf.clean({**base, **body}, MKT.tickers, TODAY)


def test_clean_default_fee():
    t = pf.clean({"investor": "  Budi   S ", "ticker": "mapa", "side": "SELL", "date": "2026-10-23", "price": "585",
                  "lots": "10", "fee": ""}, MKT.tickers, TODAY)
    assert t["investor"] == "Budi S" and t["ticker"] == "MAPA" and t["fee"] == pytest.approx(585000 * TH.PF_FEE_SELL)


def test_store_owner_isolation_and_delete_guard(tmp_path):
    st = pf.Store(tmp_path / "p.db")
    a = st.add("alice", {k: v for k, v in MAPA[0].items() if k != "id"})
    st.add("alice", {k: v for k, v in tx(0, "SELL", "2026-10-22", 585, 5).items() if k != "id"})
    assert len(st.list("alice")) == 2 and st.list("bob") == []
    with pytest.raises(LookupError):
        st.delete("bob", a)
    with pytest.raises(ValueError, match="melebihi"):
        st.delete("alice", a)  # menghapus BUY membuat SELL sesudahnya tidak sah
    with pytest.raises(ValueError, match="melebihi"):
        st.add("alice", {k: v for k, v in tx(0, "SELL", "2026-10-23", 585, 6).items() if k != "id"})


def test_api_flow(tmp_path):
    st = pf.Store(tmp_path / "p.db")
    body = {"op": "add", "investor": "Budi", "ticker": "INDF", "side": "BUY", "date": "2026-08-03", "price": 7075,
            "lots": 2}
    assert pf.api_post(st, "alice", body, MKT, TODAY)["ok"]
    g = pf.api_get(st, "alice", {}, MKT)
    assert g["investors"] == ["Budi"] and g["positions"][0]["last"] == 6750 and g["curve"]["pts"]
    assert pf.api_get(st, "bob", {}, MKT)["positions"] == []
    t = pf.api_get(st, "alice", {"op": "ticker", "sym": "INDF"}, MKT)
    assert t["marks"][0]["side"] == "BUY" and t["positions"][0]["lots"] == 2


def test_cross_account_view_is_read_only(tmp_path):
    st = pf.Store(tmp_path / "p.db")
    body = {"op": "add", "investor": "Budi", "ticker": "INDF", "side": "BUY", "date": "2026-08-03", "price": 7075, "lots": 2}
    pf.api_post(st, "lani", body, MKT, TODAY)
    pf.api_post(st, "indra", {**body, "ticker": "MAPA", "price": 675, "lots": 10}, MKT, TODAY)
    acc = ["lani", "indra"]
    g = pf.api_get(st, "indra", {"acc": "lani"}, MKT, acc)
    assert g["readonly"] and [p["ticker"] for p in g["positions"]] == ["INDF"]
    own = pf.api_get(st, "indra", {}, MKT, acc)
    assert not own["readonly"] and [p["ticker"] for p in own["positions"]] == ["MAPA"]
    allv = pf.api_get(st, "indra", {"acc": "*"}, MKT, acc)
    assert allv["investors"] == ["Budi · Indra Maulana", "Budi · Lani Asep Sutisna"] and len(allv["positions"]) == 2
    with pytest.raises(ValueError, match="Akun"):
        pf.api_get(st, "indra", {"acc": "mallory"}, MKT, acc)
    with pytest.raises(LookupError):
        pf.api_post(st, "indra", {"op": "delete", "id": g["tx"][0]["id"]}, MKT, TODAY)


def test_all_accounts_label_uses_full_name(tmp_path):
    st = pf.Store(tmp_path / "p.db")
    body = {"op": "add", "ticker": "INDF", "side": "BUY", "date": "2026-08-03", "price": 7075, "lots": 1}
    pf.api_post(st, "lani", {**body, "investor": "Lani Asep Sutisna"}, MKT, TODAY)
    pf.api_post(st, "lani", {**body, "investor": "Budi"}, MKT, TODAY)
    pf.api_post(st, "indra", {**body, "investor": "Lani Asep Sutisna"}, MKT, TODAY)
    g = pf.api_get(st, "indra", {"acc": "*"}, MKT, ["lani", "indra"])
    assert g["investors"] == ["Budi · Lani Asep Sutisna", "Lani Asep Sutisna", "Lani Asep Sutisna · Indra Maulana"]
    assert pf.account_name("mallory") == "mallory"


class _H:
    def __init__(self, cookie=""):
        self.headers = {"Cookie": cookie}


def test_session_carries_user(monkeypatch):
    monkeypatch.setenv("FF_PRO_SECRET", "t")
    monkeypatch.setattr(fc, "AUTH", "admin:pw")
    monkeypatch.setattr(fc, "USERS", "budi:rahasia, sari:x")
    fc._session_key.clear()
    try:
        assert fc._cred_ok("budi", "rahasia") and not fc._cred_ok("budi", "pw") and fc._cred_ok("admin", "pw")
        exp = 9_999_999_999
        ok = fc._sign("budi", exp)
        assert fc.current_user(_H(f"ffs={ok}")) == "budi"
        forged = fc._b64("admin") + ok[ok.index("."):]
        assert fc.current_user(_H(f"ffs={forged}")) is None
        assert fc.current_user(_H(f"ffs={exp}.{ok.rsplit('.', 1)[1]}")) is None  # format lama tanpa user
        monkeypatch.setattr(fc, "USERS", "sari:x")
        assert fc.current_user(_H(f"ffs={ok}")) is None  # akun dihapus → sesi batal
    finally:
        fc._session_key.clear()


def test_no_auth_is_local(monkeypatch):
    monkeypatch.setattr(fc, "AUTH", "")
    monkeypatch.setattr(fc, "USERS", "")
    assert fc.current_user(_H()) == "local"
