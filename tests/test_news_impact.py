import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import ihsg as ih  # noqa: E402
import thresholds as TH  # noqa: E402

TKS = {"BBNI", "BBRI", "BBCA", "BMRI", "BBTN", "ADRO", "PTBA", "KLBF", "TLKM", "BUMI", "AALI", "LSIP", "GGRM", "HMSP"}


def imp(title: str) -> dict:
    return {i["k"]: i for i in ih.impact(title, ih.score(title), TKS)}


# --- judul nyata Google News (portal whitelist), ditarik 2026-10-25 ---

def test_gwm_cut_is_positive_for_banks_and_overrides_title_sentiment():
    t = "Bank Indonesia Turunkan GWM, BNI Dorong Pembiayaan ke Sektor Produktif"
    assert ih.score(t) == -1.0  # kata "turun" → judul negatif menurut skor kata kunci
    r = imp(t)
    assert r["Bank"]["d"] == 1.0 and r["Bank"]["g"] == 1
    assert r["BBNI"]["g"] == 0 and r["BBNI"]["d"] == 1.0 and "GWM" in r["BBNI"]["why"]


def test_rupiah_keok_favours_exporters_hurts_importers():
    r = imp("Nasib Mata Uang Asia Sepekan: Rupiah Keok, Peso Filipina Lebih Parah")
    assert r["Eksportir komoditas"]["d"] == 1.0
    assert r["Importir bahan baku"]["d"] == -1.0


def test_rupiah_babak_belur_dollar_rally_is_rupiah_down():
    t = "Rupiah Babak Belur Dihantam Reli Dolar"
    assert ih.score(t) == 1.0  # kata "reli" → judul positif menurut skor kata kunci
    r = imp(t)
    assert r["Importir bahan baku"]["d"] == -1.0 and r["Eksportir komoditas"]["d"] == 1.0


def test_ticker_in_title_takes_title_sentiment():
    assert imp("Rekap Kinerja Pasar Sepekan: IHSG Naik 4,9%, BMRI Pimpin Top Leaders")["BMRI"]["d"] == 1.0


def test_rupiah_amount_is_not_currency_theme():
    assert imp("Parah! Militer Main Judi Pakai Info Orang Dalam, Cuan Miliaran Rupiah") == {}
    assert imp("Diiming-imingi Kerja di Pertamina, Puluhan Orang Tertipu Miliaran Rupiah, Pelaku Ditangkap") == {}


def test_rupiah_stabilisation_is_neutral_not_positive():
    r = imp("BI Perkuat SRBI dan Intervensi Pasar untuk Jaga Stabilitas Rupiah")
    assert r["Importir bahan baku"]["d"] == 0.0 and r["Eksportir komoditas"]["d"] == 0.0


def test_msci_downgrade_threat_negative_for_big_caps():
    r = imp("MSCI Ancam Turunkan Status Bursa RI, OJK Laporkan Pembenahan Pasar Modal ke Presiden")
    assert r["Big cap (bobot indeks global)"]["d"] <= -TH.NEWS_IMP_MIN


def test_msci_neutral_title_stays_neutral():
    r = imp("Dasco Respons MSCI: Indonesia Akan Tentukan Rating Bursa Sendiri")
    assert r["Big cap (bobot indeks global)"]["d"] == 0.0


# --- aturan arah & kode ---

def test_rate_cut_positive_rate_hold_neutral():
    assert imp("IHSG Naik Usai BI Pangkas Suku Bunga")["Bank"]["d"] == 1.0
    assert imp("IHSG Naik Usai BI Tahan Suku Bunga")["Bank"]["d"] == 0.0
    assert imp("The Fed Naikkan Suku Bunga, Saham Properti Tertekan")["Properti"]["d"] == -1.0


def test_ticker_code_uppercase_only_and_stoplist():
    r = imp("Saham BUMI Melonjak, IHSG Ikut Menguat")
    assert r["BUMI"]["d"] == 1.0 and "IHSG" not in r
    assert "BUMI" not in imp("Bumi Makin Panas, Harga Pangan Naik")
    assert "BUMI" not in imp("SAHAM BUMI MELONJAK")  # judul kapital semua → kode tidak bisa dibedakan


def test_alias_name_detection():
    r = imp("Laba Bank Rakyat Indonesia Naik 10%")
    assert r["BBRI"]["d"] == 1.0 and r["BBRI"]["g"] == 0


def test_impact_sum_weighted_and_windowed():
    now = 1_000_000.0
    news = [
        {"id": "a", "ts": now - 3600, "hi": True, "imp": [{"k": "Bank", "g": 1, "tk": ["BBRI"], "d": 1.0}]},
        {"id": "b", "ts": now - 7200, "hi": False, "imp": [{"k": "Bank", "g": 1, "tk": ["BBRI"], "d": -1.0}]},
        {"id": "c", "ts": now - (TH.NEWS_IMP_WIN_H + 1) * 3600, "hi": False,
         "imp": [{"k": "Bank", "g": 1, "tk": ["BBRI"], "d": -1.0}]},
    ]
    r = ih.impact_sum(news, now)
    b = r["grp"][0]
    assert b["k"] == "Bank" and b["n"] == 2 and b["avg"] == round((2 - 1) / 3, 2) and b["dir"] == 1
    assert b["pos"] == 1 and b["neg"] == 1 and b["ids"] == ["a", "b"]
