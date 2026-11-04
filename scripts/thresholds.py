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
GOOD_ROE_LV = ("high", "solid")    # "perusahaan bagus" (preset Syariah Explorer): ROE ≥ ROE_SOLID
GOOD_DER_LV = ("low", "mod")       # ... dan DER ≤ DER_MOD; tren EPS tidak "down"
DY_HIGH = 5.0                # % dividend yield → "penahan downside kuat"
FUNDA_VALUE_MIN = 10.0       # Rp miliar, avg value 10H minimum (tab Fundamental Explorer)
FUNDA_CHEAP_ZONES = ("deep_acc", "deep", "under", "below_avg")  # bukan Premium (zona fund_read)
SECTOR_MIN_PEERS = 5         # jumlah peer valid minimum (sektor Yahoo, emiten sendiri dikecualikan) agar median sektor ditampilkan
SECTOR_PER_MAX = 100.0       # x; peer PER ≤ 0 atau > ini dibuang dari median (rugi / outlier)
SECTOR_PBV_MAX = 20.0        # x; peer PBV ≤ 0 atau > ini dibuang dari median (ekuitas negatif / outlier)
SECTOR_DISC_PCT = 20.0       # % (nilai ÷ median − 1) ≤ −ini → Diskon vs sektor, ≥ +ini → Premium, selain itu Setara
FP_HFP, FP_MFP = 45.0, 25.0  # Partisipasi Asing 20H (%) → High / Medium / Low Foreign Power
STRUCT_CHG20_DROP = -3.0     # % perubahan harga 20H < ini (+ HFP + NF 5H > 0) → Rotasi Selektif Institusi
CORR_FF_STRONG = 5.0         # Korelasi FF-Harga (×10) ≥ ini → harga dikendalikan asing
MECH_CHG5_DROP = -1.0        # % harga 5H < ini saat NF 5H > 0 → Passive Absorption, selain itu Markup Accumulation
MECH_MARKUP_FCO5_MIN = 0.0   # Rp miliar; Markup Accumulation wajib data broker & Foreign & Co 5H > ini, selain itu Campuran

# --- Dampak berita → saham/sektor (peta di news_map.py, hitung di ihsg.impact) ---
NEWS_IMP_MIN = 0.15          # |arah dampak| ≥ ini → Potensi naik/turun; selain itu Netral (per berita & agregat)
NEWS_IMP_WIN_H = 48          # jam; jendela agregat panel Dampak ke Saham/Sektor
NEWS_IMP_DIR_WIN = 30        # karakter di kiri/kanan kata tema untuk mencari kata arah (naik/turun/tahan)
NEWS_IMP_TOP = 8             # maks baris per daftar (sektor & saham) di panel

# --- Pembaca artikel IHSG Flow (/ihsgnews, ihsg.article) ---
ART_MIN_PARAS = 2            # paragraf isi minimum agar artikel dianggap terbaca
ART_MIN_CHARS = 400          # total karakter isi (paragraf yang bukan judul) minimum
ART_HEADLINE_MAX = 90        # karakter; paragraf tanpa titik akhir ≤ ini dianggap judul (bukan isi)
ART_MAX_PARAS = 80           # potong isi di sini
ART_TTL = 6 * 3600           # detik; cache pembaca artikel
ART_CACHE = 200              # entri cache memori
ART_MAX_PAGES = 6            # halaman tambahan pagination yang diikuti (selain page=all/single=1)

# --- Heatmap Net Foreign per sektor IDX-IC & grup konglo (nfheat.py; intensitas = Σ NF ÷ Σ value × 100) ---
NFH_INT_FULL = 15.0          # % |intensitas| di mana warna kotak mencapai saturasi penuh
NFH_MIN_VAL = 1.0            # Rp miliar; rata-rata value harian kelompok di bawah ini → intensitas tidak dihitung (abu-abu)
NFH_TOP = 3                  # penyumbang net beli / net jual teratas per kotak
NFH_MKT_TOP = 5              # saham net beli / net jual asing teratas seluruh pasar (kartu Top Saham Asing di IHSG Flow)
NFH_SECTOR_TTL_D = 30        # hari; peta sektor IDX-IC (data/sectors.json) diambil ulang dari IDX bila lebih tua dari ini

# --- Saham syariah (syariah.py; DES OJK / DSN-MUI = konstituen ISSI dari IDX Stock Screener) ---
SYARIAH_INDEX = "ISSI"       # kode indeks penanda saham syariah di kolom indexCode IDX
SYARIAH_TTL_D = 7            # hari; data/syariah.json diambil ulang bila lebih tua dari ini (DES direvisi Mei & Nov + IPO)
SYARIAH_MIN_N = 300          # hasil fetch di bawah ini dianggap gagal/terpotong → cache lama dipertahankan

# --- Bandarmologi periode (MMD): % ÷ total net beli → level 0..4 (Small/Normal/Big/Massive) ---
MMD_TH_MAIN = [5, 20, 30, 40]  # Buyer×Seller & Broker Pengendali
MMD_TH_RET = [3, 10, 20, 30]   # Retail Action
# Mixed/Konflik: level Buyer×Seller dan Broker Pengendali sama-sama ≠ 0 (|%| ≥ MMD_TH_MAIN[0]) tapi berlawanan tanda

# --- Riwayat data (backfill_idx.py + candle IHSG di ihsg.py) ---
HIST_YEARS = 5               # tahun ke belakang untuk backfill ringkasan saham IDX & candle IHSG
HIST_PAUSE_S = 1.5           # detik jeda antar request IDX saat backfill (hindari blokir)
IDX_EMPTY_RECHECK_D = 7      # hari; arsip idx_*.json kosong yang lebih baru dari ini diambil ulang (bisa jadi IDX belum publish, bukan libur)
IDX_EMPTY_RECHECK_MAX = 3    # maks pengambilan ulang arsip kosong per pemuatan data (1 percobaan per hari) agar startup server tetap cepat
IDX_EOD_START_H = 17         # jam WIB mulai worker EOD IDX (hari kerja)
IDX_EOD_START_M = 5          # menit; sedikit setelah tutup agar IDX sempat publish
IDX_EOD_LIMIT = 10           # maks hari hilang (terbaru) yang diambil per putaran backfill EOD
IDX_EOD_FAIL_MAX = 5         # gagal beruntun (hari ini belum ada) → berhenti mencoba sampai besok
IDX_EOD_RETRY_S = 180        # detik jeda antar putaran worker EOD saat masih gagal/belum publish
JKSE_PERIOD_TOP = "1mo"      # periode Yahoo ^JKSE untuk refresh rutin bila riwayat HIST_YEARS sudah ada di cache

# --- Backfill broker summary Stockbit (backfill_broker.py → data/broker/<KODE>/<YYYY>.json) ---
BROKER_BF_TOP = 100          # jumlah saham paling likuid yang di-backfill
BROKER_BF_LIQ_DAYS = 250     # hari bursa terakhir untuk ranking likuiditas (rata-rata Value harian)
BROKER_BF_PAUSE_S = 1.0      # detik jeda antar request Stockbit
BROKER_BF_FLUSH = 50         # data tertunda (saham×hari) minimal sebelum arsip ditulis di akhir tanggal
BROKER_BF_WAIT_S = 300       # detik tunggu saat jam Live (kuota Stockbit dipakai server) atau token kosong

# --- Portofolio (portfolio.py; buku transaksi per akun → posisi metode harga rata-rata) ---
PF_LOT = 100                 # lembar per lot
PF_FEE_BUY = 0.0015          # fee beli (fraksi nilai transaksi) bila kolom fee dikosongkan
PF_FEE_SELL = 0.0025         # fee jual termasuk PPh final 0,1% bila kolom fee dikosongkan
PF_XIRR_MIN_DAYS = 30        # hari; XIRR (disetahunkan) hanya ditampilkan bila rentang arus kas ≥ ini
PF_MAX_TX = 5000             # transaksi maksimum per akun
PF_PRICE_MAX = 1_000_000     # Rp per lembar, batas atas validasi harga
PF_LOTS_MAX = 10_000_000     # lot per transaksi, batas atas validasi
PF_MIN_DATE = "2000-01-01"   # tanggal transaksi paling awal yang diterima
PF_TX_WL_SORT = True         # riwayat transaksi urut watchlist live (pin + Rencana A/B), lalu tanggal terbaru per saham
PF_ACCOUNT_NAMES = {         # username login → nama lengkap yang ditampilkan; akun lain tampil sebagai username
    "lani": "Lani Asep Sutisna",
    "indra": "Indra Maulana",
}

# --- Portofolio · Evaluasi (rapor) ---
PF_EV_CUT_PCT = -8.0          # % rugi per posisi/round-trip; ≤ ini = melewati batas cut loss
PF_EV_WEIGHT_MAX = 35.0       # % bobot satu saham maksimum di posisi terbuka
PF_EV_WHIPSAW_DAYS = 10       # hari kalender; jual lalu beli lagi saham yang sama ≤ ini = re-entry cepat
PF_EV_CLUSTER_N = 3           # ≥ N saham berbeda dijual di hari yang sama = jual serentak
PF_EV_ALPHA_TOL = 1.0         # poin %; TWR − IHSG ≥ −ini dianggap setara/lebih baik
PF_EV_MIN_TRADES = 10         # round-trip minimal agar win rate/payoff dianggap bermakna
PF_EV_XIRR_RELIABLE_DAYS = 365  # hari; XIRR di bawah rentang ini disetahunkan berlebihan

# --- Mode pasar Watchlist (premarket.market) ---
MKT_CORRECTION_PCT = -10.0   # % IHSG proxy 20H ≤ ini → mode KOREKSI: lot 0%, Monitor WAIT & SEE (tanpa entry baru)

# --- Backtest Watchlist (wl_backtest.py; rencana premarket_data tanggal D disimulasikan dengan aturan Monitor) ---
BT_HOLD_DAYS = 10            # hari bursa maksimum posisi dipegang setelah fill; lewat ini keluar di close
BT_WARMUP_DAYS = 40          # hari bursa awal riwayat yang tidak dijadikan tanggal sinyal (indikator butuh riwayat)
BT_CHG5_RUN = 10.0           # % harga 5H > ini → ember "sudah lari" pada pemecahan hasil
BT_MIN_N = 20                # trade minimal per ember agar win rate dianggap bermakna (di bawah ini ditandai *)
