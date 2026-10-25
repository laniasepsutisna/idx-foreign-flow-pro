"""Peta berita → saham/sektor terdampak (aturan, dikurasi). Logika ada di ihsg.impact(); ubah peta di sini.

THEMES: (nama, regex tema, regex arah naik, regex arah turun, regex netral, [(kelompok, [ticker], sensitivitas)])
- Arah peristiwa e: regex naik → +1, turun → −1, netral → 0; bila tak ada yang cocok → skor sentimen judul.
- Dampak ke kelompok = e × sensitivitas (+1 searah, −1 berlawanan). Semua regex dicocokkan ke judul huruf kecil.
- Saham yang disebut langsung DAN anggota kelompok tema berarah eksplisit (kata arah cocok) memakai arah kelompok.
"""

THEMES = [
    ("Batu bara", r"batu ?bara|\bcoal\b|\bhba\b", "", "", "",
     [("Batu bara", ["ADRO", "AADI", "PTBA", "ITMG", "HRUM", "INDY", "BUMI"], 1)]),
    ("Nikel", r"nikel|nickel", "", "", "",
     [("Nikel", ["INCO", "ANTM", "MBMA", "NCKL", "MDKA"], 1)]),
    ("Emas", r"harga emas|\bemas antam\b|\bgold\b", "", "", "",
     [("Emas", ["ANTM", "MDKA", "BRMS", "ARCI", "PSAB"], 1)]),
    ("Tembaga", r"tembaga|copper", "", "", "",
     [("Tembaga", ["AMMN", "MDKA"], 1)]),
    ("Minyak", r"harga minyak|minyak mentah|\bbrent\b|\bwti\b|crude|\bopec\b", "", "", "",
     [("Migas hulu", ["MEDC", "ENRG", "ELSA"], 1), ("Maskapai", ["GIAA"], -1)]),
    ("CPO", r"\bcpo\b|sawit|palm oil", "", "", "",
     [("Perkebunan sawit", ["AALI", "LSIP", "TAPG", "DSNG", "SSMS"], 1)]),
    ("Rupiah", r"(?<!ribu )(?<!juta )(?<!miliar )(?<!triliun )(?<!jutaan )(?<!miliaran )(?<!triliunan )rupiah|\bkurs\b",
     r"rupiah (?:menguat|naik|perkasa|rebound|bangkit|melesat)|dolar (?:melemah|loyo|keok)",
     r"rupiah (?:melemah|anjlok|ambles|terkapar|tembus|jatuh|merosot|tertekan|loyo|keok|babak belur|terpuruk|dihantam)"
     r"|dolar (?:menguat|perkasa|reli|melonjak)|reli dolar|pelemahan rupiah",
     r"jaga (?:stabilitas )?rupiah|stabilitas rupiah|intervensi",
     [("Importir bahan baku", ["KLBF", "KAEF", "ICBP", "INDF", "MYOR", "UNVR", "ASII"], 1),
      ("Eksportir komoditas", ["ADRO", "PTBA", "ITMG", "AALI", "LSIP", "INCO"], -1)]),
    ("Suku bunga", r"bi rate|suku bunga|interest rate|\bthe fed\b|\bfed\b|\bfomc\b",
     r"(?:naik|kerek|kenaikan|hike)",
     r"(?:turun|pangkas|pemangkasan|penurunan|rate cut|\bcut\b)",
     r"(?:tahan|ditahan|bertahan|tetap|\bhold\b)",
     [("Bank", ["BBCA", "BBRI", "BMRI", "BBNI", "BBTN"], -1),
      ("Properti", ["BSDE", "CTRA", "PWON", "SMRA"], -1)]),
    ("GWM", r"\bgwm\b|giro wajib minimum",
     r"(?:naik|kenaikan)", r"(?:turun|pangkas|penurunan|pelonggaran|longgar)", r"(?:tetap|ditahan)",
     [("Bank", ["BBCA", "BBRI", "BMRI", "BBNI", "BBTN"], -1)]),
    ("Daya beli", r"daya beli|konsumsi rumah tangga|penjualan ritel|retail sales|indeks keyakinan konsumen", "", "", "",
     [("Konsumer & ritel", ["AMRT", "MAPI", "ACES", "ICBP", "UNVR", "ERAA"], 1)]),
    ("Otomotif", r"penjualan mobil|penjualan motor|otomotif|gaikindo|\baisi\b", "", "", "",
     [("Otomotif", ["ASII", "AUTO", "DRMA"], 1)]),
    ("Properti", r"properti|perumahan|\bkpr\b|ppn dtp", "", "", "",
     [("Properti", ["BSDE", "CTRA", "PWON", "SMRA"], 1)]),
    ("Cukai rokok", r"cukai (?:rokok|hasil tembakau)|\bcht\b",
     r"(?:naik|kenaikan)", r"(?:turun|batal naik|tidak naik|tak naik)", r"(?:tetap|ditahan)",
     [("Rokok", ["GGRM", "HMSP", "WIIM"], -1)]),
    ("Kesehatan", r"farmasi|\bobat\b|\bbpjs\b|rumah sakit", "", "", "",
     [("Farmasi & RS", ["KLBF", "KAEF", "SIDO", "MIKA", "HEAL"], 1)]),
    ("MSCI/FTSE", r"\bmsci\b|\bftse\b", "", "", "",
     [("Big cap (bobot indeks global)", ["BBCA", "BBRI", "BMRI", "TLKM", "ASII"], 1)]),
]

# nama populer → kode (regex dicocokkan ke judul huruf kecil)
ALIAS = {
    r"\bbca\b|bank central asia": "BBCA", r"\bbri\b(?! ?rate)|bank rakyat": "BBRI", r"bank mandiri": "BMRI",
    r"\bbni\b|bank negara indonesia": "BBNI", r"\bbtn\b|bank tabungan negara": "BBTN", r"telkom\b": "TLKM",
    r"astra international|\bastra\b(?! agro| otoparts)": "ASII", r"astra agro": "AALI", r"astra otoparts": "AUTO",
    r"\bantam\b|aneka tambang": "ANTM", r"vale indonesia": "INCO", r"\btimah\b": "TINS", r"bukit asam": "PTBA",
    r"\badaro\b|alamtri resources": "ADRO", r"indo tambangraya": "ITMG", r"harum energy": "HRUM", r"indika": "INDY",
    r"merdeka copper": "MDKA", r"amman mineral": "AMMN", r"medco": "MEDC", r"\bpgn\b|perusahaan gas negara": "PGAS",
    r"indofood cbp": "ICBP", r"indofood(?! cbp)": "INDF", r"unilever": "UNVR", r"kalbe": "KLBF", r"kimia farma": "KAEF",
    r"sido muncul": "SIDO", r"mayora": "MYOR", r"gudang garam": "GGRM", r"sampoerna": "HMSP",
    r"semen indonesia": "SMGR", r"indocement": "INTP", r"jasa marga": "JSMR", r"united tractors": "UNTR",
    r"indosat": "ISAT", r"\bxl\b|xlsmart": "EXCL", r"\bgoto\b|gojek|tokopedia": "GOTO", r"bukalapak": "BUKA",
    r"barito pacific": "BRPT", r"chandra asri": "TPIA", r"ciputra": "CTRA", r"bumi serpong": "BSDE",
    r"pakuwon": "PWON", r"summarecon": "SMRA", r"alfamart|sumber alfaria": "AMRT", r"mitra adiperkasa": "MAPI",
    r"map aktif": "MAPA", r"erajaya": "ERAA", r"charoen": "CPIN", r"japfa": "JPFA", r"lonsum|london sumatra": "LSIP",
    r"garuda indonesia": "GIAA",
}

# kode 4 huruf yang lazim muncul KAPITAL sebagai singkatan/kata biasa di judul → jangan dianggap ticker
CODE_STOP = {"IHSG", "MSCI", "FTSE", "APBN", "BUMN", "SBSN", "SRBI", "FOMC", "OPEC", "KPPU", "BPJS", "DPRD", "PSSI",
             "BANK", "MEGA", "BELI", "HERO", "META", "ASIA", "BUMD", "LPEI", "INDO", "JAWA", "SOHO", "FAST", "GOOD"}
