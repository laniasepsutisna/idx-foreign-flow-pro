from test_vsa import fc  # noqa: F401  (sys.path → scripts)

import syariah as sy  # noqa: E402

# Cuplikan respons IDX Stock Screener 2026-10-25 (field relevan saja)
ROWS = [
    {"stockCode": "AADI", "indexCode": "COMPOSITE, IDX30, IDX80, IDXENERGY, IDXQ30, IDXV30, ISSI, JII, JII70, KOMPAS100, LQ45, MBX"},
    {"stockCode": "BBRI", "indexCode": "COMPOSITE, IDX30, IDX80, IDXFINANCE, KOMPAS100, LQ45, MBX"},
    {"stockCode": "INDF", "indexCode": "COMPOSITE, IDX80, IDXNONCYC, ISSI, JII70, KOMPAS100, LQ45, MBX"},
    {"stockCode": "MAPA", "indexCode": "COMPOSITE,ISSI,MBX"},
    {"stockCode": "XISS", "indexCode": "COMPOSITE, ISSIX"},
    {"stockCode": "NULL", "indexCode": None},
]


def test_parse_issi_only():
    assert sy.parse(ROWS) == ["AADI", "INDF", "MAPA"]


def test_codes_keeps_cache_on_short_fetch(tmp_path, monkeypatch):
    monkeypatch.setattr(sy, "CACHE", tmp_path / "syariah.json")
    monkeypatch.setattr(sy.fc, "CACHE", tmp_path)
    (tmp_path / "syariah.json").write_text('{"_date": "2000-01-01", "codes": ["INDF"]}', encoding="utf-8")
    monkeypatch.setattr(sy, "fetch", lambda: ["AADI"])
    assert sy.codes(refresh=True) == ["INDF"]
