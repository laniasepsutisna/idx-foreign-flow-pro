---
name: idx-foreign-flow-pro
description: >-
  Analisis Foreign Flow saham IDX ala "Foreign Flow Pro" (versi lokal, rumus
  sendiri): indikator Foreign Flow, Foreign & Co (asing + partner lokal),
  Korban Flow (broker Pahlawan Bursa), Batalion XL, Semi Ritel, partisipasi &
  perubahan kepemilikan asing, korelasi/statistik, plus Foreign Flow Stock
  Screener seluruh saham IDX. Use when user asks foreign flow, aliran asing,
  net buy/sell asing, saham yang dibandari asing, Foreign & Co, Korban Flow,
  Batalion XL, semi ritel, partisipasi asing, kepemilikan asing, atau screener
  akumulasi/distribusi asing, atau Konglo Screener (grup konglomerasi harian).
---

# IDX Foreign Flow Pro (lokal)

Replikasi **konsep** fitur Foreign Flow Pro dengan data publik — bukan rumus proprietary produk aslinya. Paling valid untuk saham berfundamental yang harganya dikendalikan asing (cek `Korel FF-harga` > 0,6).

## Workflow

```
- [ ] 1. Ticker dari user (atau jalankan screener dulu)
- [ ] 2. analyze (IDX foreign flow, 60H) + kelompok broker (Stockbit, 10–20H)
- [ ] 3. Baca 4 lapis: Foreign Flow → Foreign&Co vs Korban/Batalion XL → Partisipasi/Kepemilikan → Korelasi
- [ ] 4. Fase + aksi (TUNGGU / PANTAU / SIAP) + level; harga live via Pluang MCP bila perlu
- [ ] 5. Caveat data + disclaimer
```

## Perintah

```powershell
$py="C:\Users\Kimia Farma\.local\bin\python3.14.exe"; $s="C:\Users\Kimia Farma\.cursor\skills\idx-foreign-flow-pro\scripts\ff_pro.py"
& $py $s analyze --symbols BBRI BMRI --days 60                    # foreign flow saja
& $py $s analyze --symbols BBRI --days 60 --broker-days 20        # + kelompok broker Stockbit
& $py $s screen --days 20 --top 15 --min-value 20 --min-fp 20     # screener semua saham
& $py $s broker-screen --group KORBAN --days 5 --top 15           # ranking kelompok broker (KORBAN/FOREIGN/FOREIGN_CO/BATALION_XL/SEMI_RITEL)
& $py $s chart --symbol BMRI --days 120          # chart interaktif HTML (buka otomatis; --no-open untuk tidak)
& $py $s explorer --days 25                                       # Stock Explorer HTML (preset + custom search)
& $py -u $s serve --days 120 --port 8765        # server lokal: cari ticker apa saja → chart on-demand
& $py $s own --symbol BREN                                        # BEI 1 Persen: kepemilikan KSEI (UI: http://127.0.0.1:8765/own)
& $py $s konglo --period 1H --top 5 [--date 2026-10-20] [--fund]  # Konglo Screener: rekap harian grup konglo (UI: /konglo)
& $py $s premarket --top 15 [--date 2026-10-20]                    # Pre-Market Watchlist: kandidat koleksi besok (UI: /watchlist)
```

**Mode `serve` (disarankan untuk eksplor banyak saham):** jalankan di background (`block_until_ms: 0`), buka `http://127.0.0.1:8765/` (Explorer) atau `/chart/{TICKER}`. Kotak "Cari ticker" di chart (autocomplete semua ticker IDX) dan Enter di kotak cari Explorer langsung membuka chart; klik ticker di tabel → chart di tab baru. Chart tampil instan dari cache; hari broker yang belum ada diambil di **background** (antrean 1 saham, 1 request sekaligus — Stockbit men-throttle request harian dan membalas "sukses" tapi kosong) dengan banner progres + auto-refresh; endpoint `/status/{TICKER}`. Balasan kosong tidak pernah di-cache; hari yang tetap gagal muncul sebagai ⚠ di Highlight dan dicoba lagi setelah 10 menit (refresh). Data IDX dimuat sekali saat start → restart server setelah 17:00 untuk data hari ini. **Domain lokal:** `http://foreign-flow.test/` (hosts → 127.0.0.1, Laragon Apache reverse proxy `C:\laragon\etc\apache2\sites-enabled\manual.foreign-flow.test.conf` → :8765). Butuh Laragon Apache aktif; chart: `http://foreign-flow.test/chart/BMRI`. **Autostart:** Task Scheduler "FF Pro Server" menjalankan `scripts/start_server.ps1` saat logon + harian 17:30 (restart → data hari ini); log `%LOCALAPPDATA%\ff-pro\server.log`. Restart manual: `Start-ScheduledTask "FF Pro Server"`; nonaktifkan: `Disable-ScheduledTask "FF Pro Server"`. Jika port bentrok, matikan proses python lama (`http.server`/`ff_pro.py serve`) atau pakai `--port` lain.

**Chart & Explorer (HTML interaktif, `scripts/ff_charts.py` + `scripts/templates/`)** — output di `~\Documents\ff-pro\`, butuh internet (lightweight-charts dari unpkg).
- `chart`: candlestick + garis kumulatif Foreign Flow (IDX) & Foreign&Co/Korban/XL/Semi Ritel (Stockbit, toggle, opsi skala sama), MA FF, Average Acc N hari, histogram NF harian & Value, strip info (partisipasi, FBS, Δkepemilikan proxy, korelasi), tabel korelasi kumulatif vs harga ×10, statistik "Inflow & Harga Naik" 50/100/200H, highlight (streak, z-score ekstrem, inflow dalam distribusi, divergensi, kombinasi broker). Broker harian di-cache `data\broker\{SYM}\`; run pertama 60H ±30 dtk. Tanpa token → garis broker nonaktif. Ringkasan JSON dicetak ke stdout — pakai untuk narasi laporan.
- Kontrol chart (sidebar): toggle garis flow, **Moving Average** (periode 5–100, *Plot ke* garis mana pun), **Add Indicator** (overlay SMA20/SMA50/EMA20/Bollinger; panel bawah: Foreign Power %, Foreign Buy Share %, korelasi rolling 20H flow vs harga, RSI 14, MACD, Volume, Frekuensi), **Trendline** (regresi linear rentang terlihat, untuk harga/garis flow), **Foreign Flow Harian** (sumber FF/F&Co/Korban/XL/Semi Ritel → strip kotak di bawah candle + histogram harian + Avg Acc N hari), dropdown **Inflow/Outflow & Harga Naik/Turun** 50/100/200H, kotak **Highlight & Alasan Flow** melayang dengan 3 tab (**💡 Why & How**, **Highlight**, **Valuasi 5Y**) + tombol `💡 Why & How` di header, toggle Dark/Light (tersimpan di browser).
- **💡 Why & How (Alasan Akumulasi / Distribusi)** di `/chart/{TICKER}`, `/mmd/{TICKER}`, dan CLI `analyze` (endpoint background `/why/{TICKER}`, cache 24 jam `data\fund\{SYM}.json`):
  - **WHY (Fundamental, Valuasi 5Y & Struktur Indeks):** band valuasi 5Y (PER & PBV saat ini vs avg 5Y, harga @ -1SD/-2SD, deteksi *Deep Value ≤ -2 SD* vs *Premium*), ROE, DER (*neraca benteng* vs leverage tinggi), *Dividend Yield* trailing, tren EPS tahunan, serta konteks partisipasi asing (HFP/MFP/LFP — membedakan *selective accumulation* vs *forced-selling/de-risking* indeks MSCI).
  - **HOW (Mekanisme Eksekusi Bandar, Broker & VSA):** membedakan *Passive Absorption* (tampung di *standing bid* saat harga turun), *Markup Accumulation*, *Distribusi ke Ritel (tangkap pisau)*, dan *Markup Distribution*; menampilkan Top Buyer vs Top Seller, *Buyer×Seller*, *Broker Pengendali*, *Retail Action*, serta sinyal VSA (*Stopping Volume / Climax Absorption*, *High-Volume Distribution*, *Low Volume Test / No Supply*) + rekomendasi taktis & level support/stop. Di `/mmd/{TICKER}`, bagian **HOW** otomatis dihitung ulang sesuai rentang tanggal yang dipilih.
- `explorer`: preset HFP, Inflow Hari Ini >50 M, Inflow 1 Minggu & Harga <2%, Inflow 2 Hari >100 M, Inflow 2 Hari & Harga Tidak Naik, Inflow 3x/5H, Inflow 1 Bulan & Harga <6%, Top Foreign Buy/Sell, Gainer/Loser; custom search; kolom Foreign Acc, Ratio Acc (% nilai transaksi), sparkline NF 20H, badge HFP (FP ≥45%)/MFP (25–45%)/LFP. Klik ticker → command `chart` tersalin.
- Lilin pada hari cache lama (sebelum kolom OpenPrice) memakai close hari sebelumnya sebagai open.

**MM Detector (`scripts/mmd.py` + `templates/mmd.html`, route `/mmd/{TICKER}`):** bandarmologi ala MM Detector Pro dari broker summary Stockbit per hari (cache sama dengan chart). Periode dipilih interaktif (tanggal, preset, atau klik 2 titik di chart); semua hitungan di browser. Denominator = total net beli semua broker di periode. Buyer×Seller = rata-rata Top 3/5/10 (Σ net top-N buyer + Σ net top-N seller); Retail Action = Σ net `MMD_RETAIL` (dibaca terbalik); Broker Pengendali = broker non-ritel yang masuk top 3 harian ≥30% hari; label Small/Normal/Big/Massive ambang 5/20/30/40% (ritel 3/10/20/30%); Result = rata-rata level (ritel dibalik), dibulatkan ke atas. Korelasi = korelasi kumulatif −net ritel vs harga ×10. Ambang & daftar ritel heuristik. Histori Stockbit ≥6 bulan tersedia; hari kosong biasanya karena kuota per menit habis.
- **MM Detector Pro** (halaman `/mmd/{TICKER}`): AI Score 0–100 (rata-rata ternormalisasi Buyer×Seller/Pengendali/−Ritel ×0,75 + arah ritel 5 hari terakhir ×0,25), AI Commentary (aturan lokal, bukan LLM: korelasi, result vs harga/divergensi, ritel, pengendali, konsistensi mingguan, Big Player, likuiditas), Historical Weekly/Monthly (3 minggu/bulan terakhir), tab Big Player (marker di chart + tooltip; 1 broker non-ritel net ≥ 12% value harian dan ≥ 2× median, toggle ON/OFF), checkbox Retail Action untuk menandai broker sebagai BANDAR (dikeluarkan dari ritel, hitung ulang langsung).
- **Pro Max — Quick Analysis** (tombol ⚡ / `?quick=1`): zigzag 4% pada 40 hari broker terakhir → maks 4 periode swing, zona + label di chart, tabel ringkasan (klik baris = set periode).
- **Pro Max — Explorer Bandarmologi** (`/mmd-explorer`, API `/mmdx?mode=normal|advanced|bigplayer&tier=low|mid|high&from&to&cond&brokers`): job background, 1 request rentang Stockbit per saham (cache `data\broker_range\`; pakai cache harian bila lengkap), 2 worker + retry, berhenti setelah 6 balasan kosong berturut-turut (throttle) → ulangi setelah ±10 menit. Pengendali di Explorer = aproksimasi 5 broker non-ritel |net| terbesar. Advanced: Sideways 5/10H + Akumulasi, Turun + Akumulasi, Naik + Distribusi, Breakout 20H + Akumulasi.

**BEI 1 Persen — Dashboard Kepemilikan Saham (`scripts/own.py` + `templates/own.html`, route `/own`, API `/ownapi/{status|summary|konglo|group|stock|investor|search|rich|stocks|feed|reload}`):** data publik KSEI via IDX/KSEI, dimuat background saat server start (run pertama ±3 menit, lalu dari cache `data\own\`; tombol **Sync IDX** di header = `/ownapi/reload` paksa sync; job latar 30 menit tetap cek bulan baru). Butuh `openpyxl`.
- Sumber: IDX *Pemegang Saham di Atas 1%* (bulanan, nama + klasifikasi + L/F + scripless/scrip), KSEI *Balancepos* (bulanan, komposisi lokal/asing per tipe IS/CP/PF/IB/ID/MF/SC/FD/OT + harga), IDX *Pemegang Saham di Atas 5%* (harian, 45 hari terakhir → transaksi big player; mutasi antar rekening investor yang sama dinetkan, broker = kode IDX bila nama rekening cocok).
- Rumus (% dari saham scripless): Foreign Named = asing di daftar ≥1%; Foreign Hidden = asing total − named; Retail (Pahlawan Bursa) = Local ID − individu lokal ≥1%; Lokal Non-Ritel = sisanya; Big Player = Σ% pemegang ≥1% (dari total saham); Free Float = 100 − Σ pemegang ≥5%.
- Halaman: Ringkasan IHSG (scripless vs total, foreign/lokal/ritel, saham foreign ≥50%, tren bulanan, top Δ asing/ritel), Konglomerasi (`konglo.json` heuristik, bisa diedit; Mcap & avg price MTD/5H/20H/60H, Δ big/hidden/retail MoM, detail grup + pemegang utama), Emiten (donut, tren, pemegang ≥1% bulan lalu vs kini, komposisi tipe, transaksi ≥5%), Investor (portofolio, buy/sell/net bulanan estimasi, histori nilai, transaksi T5), Orang Terkaya (individu/korporasi/reksa dana, lokal/asing), Screener Kepemilikan (asing akumulasi/distribusi, hidden naik, ritel naik/turun, big player baru/keluar, konsentrasi, free float rendah), Transaksi Big Player ≥5% (feed + net per investor).
- CLI: `& $py $s own --symbol BREN`, `own --investor "lo kheng hong"`, `own --group all|"Barito Group"`, `own --rich`, `own` (ringkasan IHSG) → JSON untuk narasi.
- Caveat: hanya posisi ≥1% yang bernama; KELUAR = turun di bawah 1% (belum tentu jual habis); Buy/Sell bulanan = Δ saham × harga akhir bulan (estimasi); klasifikasi investor dari KSEI (Feb–Mar 2026 diisi dari bulan lain).

**Konglo Screener — Daily Konglo Report (`scripts/konglo.py` + `templates/konglo.html`, route `/konglo`, API `/kongloapi?date=&period=1H|5H|20H&top=`):** rekap EOD IDX per grup `konglo.json` (dipakai juga oleh `/own`). Periode 1H/5H/20H, pilih tanggal (60 hari bursa terakhir), filter grup (klik badge/kartu).
- Kartu: grup terbaik/terburuk menurut Δ market cap (Rp) & rata-rata % harga. Tab **Top Gainer & Loser** (+ Kenaikan/Penurunan MC terbesar, badge grup & flag). Tab **Rotasi Grup**: Δ MC, % tertimbang MC 1H/5H/20H, RS vs IHSG proxy, breadth naik/flat/turun, streak, value share hari ini vs rata-rata 20H (≥1,5× = uang masuk ke grup), net foreign 1H/5H; klik baris = saham anggota. Tab **Sympathy & Risk**: induk (MC terbesar / top gainer grup) naik ≥5%, saudara −3% s/d ⅓ kenaikan induk & value ≥ Rp1 M = kandidat lagging; flag ARA/ARB (heuristik tier 35/25/20%, ARB ~15%, close = high/low), VOL3x (volume ≥3× avg 20H), FF<15 & BIG≥80 (dari `own`, bila data KSEI siap). Tab **Funda Report**: median PER/PBV/ROE/DER/DY per grup + band 5Y per saham (harga @avg = 2·px1 − px2, 1 SD = px1 − px2 dari `fund_data`; ≤−2 SD Deep Value, ≤−1 Murah, ≥+1 Premium); fundamental yang belum ada di cache diambil di background (1 worker) — refresh beberapa menit. Rasio Yahoo tak masuk akal (emiten berlaporan USD: PBV ≥100, PER ≥1000) dikosongkan. Tab **Konglo Report** → `/own#/konglo` (kepemilikan bulanan).
- Rumus: Δ MC = (Close − base) × ListedShares hari ini (base 1H = Previous IDX); % grup = ΣΔMC / ΣMC base; IHSG proxy = perubahan total market cap seluruh saham IDX (bukan indeks resmi).
- Caveat: grup heuristik (edit `konglo.json`); EOD (data hari ini ±17:00, restart server); bukan rekomendasi.

**Watchlist (`scripts/premarket.py` + `scripts/live.py` + `templates/watchlist.html`, route `/watchlist` — tab Rencana/Checklist Pagi/Monitor/Intraday Flow/Alert/Tersaring; `/pre-market-watchlist`, `/premarket`, `/live` dialihkan), API `/premarketapi?date=&min_value=&min_fp=&top=`):** mode pasar (NF pasar 5H & IHSG proxy 5H → RISK-ON/HATI-HATI/RISK-OFF, lot 100/75/50%), gerbang gugur (DISTRIBUSI, NF5 ≤ 0 kecuali DIVERGENSI+, ARA kemarin, broker distribusi), skor Flow 40 + Broker 25 (cache Stockbit 10H, min 5) + Valuasi 15 (band 5Y) + Timing 20; grade A ≥65 (wajib broker AKUMULASI & Δ5H ≤6%) / B ≥50 / C ≥35; rencana zona entry/stop/target/R/R/lot (fraksi IDX); tab Checklist Pagi (IEP → BATAL/JANGAN KEJAR/ENTRY/ANTRE). Rumus persis di `/docs#premarket`.

`broker-screen`: 1 request Stockbit (rentang gabungan) per saham likuid (`--min-value`, default Rp30 M/hari). Korban net BELI besar + Foreign&Co net JUAL = distribusi ke ritel (hindari); Korban net JUAL + Foreign&Co net BELI = kandidat akumulasi.

- Data IDX Ringkasan Saham (semua saham, 1 request/hari) di-cache `data\`; run pertama 60H ±1–4 menit, berikutnya cepat. Data hari ini tersedia setelah ±17:00 WIB.
- Broker summary butuh token Stockbit: cek `stockbit_auth.py status` (skill `idx-bandarmologi`); jika EXPIRED jalankan `login` (`block_until_ms` ≥ 300000, user login di Edge). Tanpa token → bagian broker ditandai "belum terverifikasi"; **jangan mengarang**.
- **Mode tanpa Stockbit (default bila token EXPIRED):** jangan paksa login; jalankan `analyze` tanpa `--broker-days`, tandai modul broker "belum terverifikasi", lalu tambah lapisan live dari Pluang MCP: `indo_stocks_get_price` (harga, IEP/IEV pre-opening), `indo_stocks_get_order_config` (orderbook bid/ask → imbalance antrean), `indo_stocks_get_ohlc` interval FIVE_MINUTES/HOURLY (volume intraday, VSA), `indo_stocks_get_technicals`. Pluang **tidak** menyediakan kode broker/asing — bukan pengganti broker summary.
- Kelompok broker di `brokers.json` (heuristik) — sesuaikan dengan materi workshop user bila ia memberi daftar.

## Dokumentasi Sistem (`/docs`) — WAJIB disinkronkan

Halaman `scripts/templates/docs.html` (route `/docs`, ikon buku di rail) adalah referensi lengkap untuk awam–profesional: peta menu, glosarium, sumber data, tiap fitur, referensi rumus, dan kerangka keputusan. **Setiap kali menambah fitur/halaman/tab, mengubah rumus, ambang, preset, atau label vonis**, dalam perubahan yang sama:
1. Perbarui bagian terkait di `docs.html` (dan tabel *Referensi Rumus* bila menyentuh rumus) — angka harus persis sama dengan kode.
2. Tambah baris di *Riwayat Perubahan* (`#clog`) dan ubah `DOC_VERSION` ke tanggal hari ini.
3. Halaman baru: tambah ikon `/docs` di rail-nya + section baru di `docs.html` (TOC dibuat otomatis dari `<section>`/`<h3 id>`).

## Indikator

| Fitur Foreign Flow Pro | Versi lokal | Sumber |
|---|---|---|
| Foreign Flow | NF harian (FBuy−FSell)×Close, kumulatif 5/20/N hari, streak, hari net buy 5H | IDX |
| Foreign & Co | net FOREIGN + PARTNER (BUMN/lokal institusi: CC, NI, OD, DX, LG, SQ, …) | Stockbit |
| Korban Flow | net broker ritel "Pahlawan Bursa" (YP, PD, XC, CP, EP, …) | Stockbit |
| Batalion XL | net broker XL | Stockbit |
| Semi Ritel | net broker ritel besar (KK, NF, DR, …) | Stockbit |
| Partisipasi asing | FP = (FB+FS)/(2×Vol), FBS = FB/(FB+FS), NFR = (FB−FS)/Vol | IDX |
| Kepemilikan asing | proxy Δ% = Σ(FB−FS) lembar / free float (`WeightForIndex`) — bukan data KSEI | IDX |
| Korelasi & statistik | korel NF vs return, korel FF kumulatif vs harga, z-score NF hari ini | IDX |
| Screener | filter likuid (nilai rata ≥ Rp20 M) & dibandari asing (FP ≥ 20%), skor & fase | IDX |

## Cara baca

**Fase (script):** AKUMULASI (NF5 > 0, ≥3/5 hari buy, FBS3 ≥ 52%) · DIVERGENSI+ (harga di low 20H tapi NF 20H positif) · DISTRIBUSI (NF5 < 0, ≤2/5 hari buy, FBS3 < 45%) · EXHAUSTION? (NF20 negatif tapi NF5 sudah positif) · NETRAL.

**Kombinasi kelompok broker:**

| Foreign&Co | Korban + Batalion XL | Arti |
|---|---|---|
| Beli | Jual | Akumulasi — barang pindah ke tangan kuat (terbaik) |
| Jual | Beli | Distribusi — ritel menampung jualan asing ("nyangkut"), hindari |
| Beli | Beli | Rally ramai, cek valuasi/FOMO |
| Jual | Jual | Panik menyeluruh; tunggu Foreign&Co berbalik |

Semi Ritel searah Foreign&Co = konfirmasi tambahan; Batalion XL besar net buy saat asing jual = red flag.

**Validitas:** Korel FF-harga > 0,6 → foreign flow memimpin harga; < 0,3 → saham digerakkan lokal, bobot ke broker summary (`idx-bandarmologi`). z NF ≤ −3 = jual ekstrem (kapitulasi/event), ≥ +3 = beli ekstrem.

## Template laporan

1. Status 1 kalimat per ticker (fase + aksi)
2. Tabel foreign flow (output script) — sorot NF 5H/20H, FBS, FP, korelasi
3. Kelompok broker: tabel kumulatif + baca kombinasi (atau "belum terverifikasi")
4. Level: harga live (Pluang `indo_stocks_get_price`), support/resistance (`indo_stocks_get_technicals`)
5. Trigger berubah status: mis. NF 5H positif ≥3 hari + FBS ≥ 52% + Foreign&Co kumulatif naik
6. Caveat: kode broker ≠ identitas investor; IDX sembunyikan kode broker intraday (analisis EOD); kepemilikan = proxy flow, bukan KSEI; bukan rekomendasi

## Integrasi

- Sinyal masuk/tranche: skill `idx-bandarmologi` (VSA, matriks keputusan) & `idx-buyback-plan`
- Konteks makro (rupiah, MSCI, yield): `idx-macro-intermarket`
- Eksekusi: Pluang MCP (`indo_stocks_get_order_config` → `indo_stocks_quote_order` → konfirmasi user → place)
