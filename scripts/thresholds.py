"""Ambang (threshold) terpusat untuk sinyal screener. Ubah di sini, bukan di dalam logika."""

# --- VSA (rasio volume = Volume hari terakhir ÷ MA20 volume) ---
VSA_VOL_MA = 20
VSA_CLIMAX_VOL_MIN = 1.5      # Stopping Volume / Climax / Capitulation hanya bila volume hari terakhir ≥ ini
VSA_NO_SUPPLY_VOL_MAX = 0.85  # Low Volume Test / No Supply bila volume < ini
VSA_SUPPLY_VOL_MIN = 1.5      # Supply Dominance: volume ≥ ini ...
VSA_SUPPLY_CP_MAX = 0.35      # ... dan close position < ini

# --- Konsentrasi flow (porsi kumulatif net flow dari hari-hari terbesar searah kumulatif) ---
CONC_TOP2_HIGH = 50.0         # % top-2 hari ≥ ini → kumulatif "terkonsentrasi" (bukan akumulasi merata)
CONC_MIN_NET_RATIO = 0.10     # |net kumulatif| ÷ Σ|harian| < ini → arah kumulatif terlalu tipis, % tidak bermakna

# --- Gate "Buy on Weakness" (entry = close terakhir; bid = Support 20H = close terendah 20H; target = Resistance 20H = close tertinggi 20H) ---
CICIL_WIN = 20               # jendela hari untuk support/resistance & rata-rata value
CICIL_BID_DIST_MAX = 5.0     # % (close ÷ bid − 1) maksimum
CICIL_STOP_MULT = 0.96       # stop = bid × ini
CICIL_RR_MIN = 1.5           # (target − close) ÷ (close − stop) minimum
CICIL_VALUE_MIN = 10.0       # Rp miliar, rata-rata value harian 20H minimum
CICIL_SCAN_REFRESH = 600     # detik; Explorer menghitung ulang status cicil semua saham (cache broker terbaru) tiap interval ini

# --- Klasifikasi narasi Why & How (dihitung di wh_result/fund_read, teks hanya membaca) ---
VAL_DEEP_TOL = 1.03          # close ≤ harga band −2SD (PBV/PER) × ini → Deep Value
VAL_UNDER_TOL = 1.02         # close ≤ harga band −1SD (PBV/PER) × ini → Undervalued
VAL_BAND_MIN_PCT = 50.0      # % close; harga band PBV di bawah ini dianggap tidak realistis → tidak ditampilkan di AKSI
ROE_HIGH, ROE_SOLID = 15.0, 10.0   # % → tinggi/efisien, solid, sisanya rendah
DER_LOW, DER_MOD = 0.45, 1.1       # x → neraca benteng, moderat, sisanya leverage tinggi
DY_HIGH = 5.0                # % dividend yield → "penahan downside kuat"
SECTOR_MIN_PEERS = 5         # jumlah peer valid minimum (sektor Yahoo, emiten sendiri dikecualikan) agar median sektor ditampilkan
SECTOR_PER_MAX = 100.0       # x; peer PER ≤ 0 atau > ini dibuang dari median (rugi / outlier)
SECTOR_PBV_MAX = 20.0        # x; peer PBV ≤ 0 atau > ini dibuang dari median (ekuitas negatif / outlier)
SECTOR_DISC_PCT = 20.0       # % (nilai ÷ median − 1) ≤ −ini → Diskon vs sektor, ≥ +ini → Premium, selain itu Setara
FP_HFP, FP_MFP = 45.0, 25.0  # Partisipasi Asing 20H (%) → High / Medium / Low Foreign Power
STRUCT_CHG20_DROP = -3.0     # % perubahan harga 20H < ini (+ HFP + NF 5H > 0) → Rotasi Selektif Institusi
CORR_FF_STRONG = 5.0         # Korelasi FF-Harga (×10) ≥ ini → harga dikendalikan asing
MECH_CHG5_DROP = -1.0        # % harga 5H < ini saat NF 5H > 0 → Passive Absorption, selain itu Markup Accumulation
MECH_MARKUP_FCO5_MIN = 0.0   # Rp miliar; Markup Accumulation wajib data broker & Foreign & Co 5H > ini, selain itu Campuran

# --- Bandarmologi periode (MMD): % ÷ total net beli → level 0..4 (Small/Normal/Big/Massive) ---
MMD_TH_MAIN = [5, 20, 30, 40]  # Buyer×Seller & Broker Pengendali
MMD_TH_RET = [3, 10, 20, 30]   # Retail Action
# Mixed/Konflik: level Buyer×Seller dan Broker Pengendali sama-sama ≠ 0 (|%| ≥ MMD_TH_MAIN[0]) tapi berlawanan tanda
