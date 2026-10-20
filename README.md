# IDX Foreign Flow Pro (lokal)

Analisis **Foreign Flow** saham IDX ala "Foreign Flow Pro", dijalankan di komputer sendiri dengan data publik dan rumus sendiri (bukan rumus proprietary produk aslinya).

Fitur utama:

- **Foreign Flow** harian dan kumulatif dari data IDX (net buy/sell asing, streak, partisipasi, proxy perubahan kepemilikan).
- **Kelompok broker** dari broker summary Stockbit: Foreign & Co, Korban Flow (ritel "Pahlawan Bursa"), Batalion XL, Semi Ritel.
- **Screener** seluruh saham IDX (akumulasi/distribusi asing) dan screener per kelompok broker.
- **Chart interaktif HTML** (candlestick + garis flow + indikator) dan **Stock Explorer**.
- **MM Detector** (bandarmologi) dan **Explorer Bandarmologi**.
- **Why & How**: alasan akumulasi/distribusi dari sisi fundamental (valuasi 5 tahun) dan mekanisme broker/VSA.
- **Server lokal** untuk membuka chart ticker apa saja secara on-demand.

> Bukan rekomendasi investasi. Kode broker ≠ identitas investor; kepemilikan asing di sini adalah proxy dari flow, bukan data KSEI.

---

## Daftar isi

1. [Struktur proyek](#struktur-proyek)
2. [Prasyarat](#prasyarat)
3. [Instalasi](#instalasi)
4. [Token Stockbit (opsional)](#token-stockbit-opsional)
5. [Cara pakai (CLI)](#cara-pakai-cli)
6. [Mode server](#mode-server)
7. [Halaman web](#halaman-web)
8. [Indikator](#indikator)
9. [Cara membaca hasil](#cara-membaca-hasil)
10. [Cache dan lokasi output](#cache-dan-lokasi-output)
11. [Kustomisasi kelompok broker](#kustomisasi-kelompok-broker)
12. [Troubleshooting](#troubleshooting)
13. [Update ke GitHub](#update-ke-github)

---

## Struktur proyek

```
idx-foreign-flow-pro/
├── SKILL.md                 # Instruksi skill untuk agent Cursor
├── README.md
├── brokers.json             # Daftar kode broker per kelompok (heuristik)
└── scripts/
    ├── ff_pro.py            # CLI utama: analyze, screen, broker-screen, chart, explorer, serve
    ├── ff_charts.py         # Pembuat chart/explorer HTML + server HTTP + data Stockbit/valuasi
    ├── mmd.py               # MM Detector & Explorer Bandarmologi
    ├── start_server.ps1     # Start/restart server (dipakai Task Scheduler)
    └── templates/
        ├── chart.html        # Chart foreign flow
        ├── explorer.html     # Stock Explorer
        ├── mmd.html          # MM Detector
        └── mmd_explorer.html # Explorer Bandarmologi
```

## Prasyarat

| Kebutuhan | Keterangan |
|---|---|
| Windows + PowerShell | Skrip `start_server.ps1` dan path default memakai Windows |
| Python 3.11+ | Dikembangkan dengan Python 3.14 |
| Paket Python | `numpy`, `pandas`, `curl_cffi`, `yfinance` |
| Internet | Data IDX, Stockbit, Yahoo Finance, dan library chart dari unpkg |
| Skill `idx-bandarmologi` (opsional) | Wajib untuk data broker Stockbit; harus ada di folder sejajar: `..\idx-bandarmologi\scripts` |
| Laragon Apache (opsional) | Hanya untuk domain lokal `http://foreign-flow.test/` |

## Instalasi

```powershell
git clone https://github.com/laniasepsutisna/idx-foreign-flow-pro.git "$env:USERPROFILE\.cursor\skills\idx-foreign-flow-pro"
cd "$env:USERPROFILE\.cursor\skills\idx-foreign-flow-pro"
python -m pip install numpy pandas curl_cffi yfinance
```

Supaya perintah di bawah lebih ringkas, set variabel ini dulu di setiap sesi PowerShell (sesuaikan path Python Anda):

```powershell
$py = "python"   # atau mis. "C:\Users\<user>\.local\bin\python3.14.exe"
$s  = "$env:USERPROFILE\.cursor\skills\idx-foreign-flow-pro\scripts\ff_pro.py"
```

Uji cepat (run pertama mengunduh 60 hari data IDX, ±1–4 menit):

```powershell
& $py $s analyze --symbols BBRI --days 60
```

## Token Stockbit (opsional)

Data kelompok broker (Foreign & Co, Korban, Batalion XL, Semi Ritel, MM Detector) diambil dari Stockbit dan butuh token login. Token dikelola oleh skill `idx-bandarmologi`:

```powershell
& $py "..\idx-bandarmologi\scripts\stockbit_auth.py" status   # cek token
& $py "..\idx-bandarmologi\scripts\stockbit_auth.py" login    # login via Edge bila EXPIRED
```

Tanpa token, semua fitur berbasis data IDX tetap berjalan; bagian broker ditandai "belum terverifikasi" dan garis broker di chart nonaktif.

Catatan Stockbit:

- Histori ≥6 bulan tersedia; hari kosong biasanya karena kuota per menit habis — diulang otomatis saat halaman dibuka lagi.
- Stockbit men-throttle request harian dan kadang membalas "sukses" tapi kosong. Balasan kosong tidak pernah di-cache dan dicoba lagi setelah ±10 menit.

## Cara pakai (CLI)

Semua perintah: `& $py $s <perintah> [opsi]`.

### `analyze` — analisis foreign flow per saham

```powershell
& $py $s analyze --symbols BBRI BMRI --days 60                  # foreign flow saja
& $py $s analyze --symbols BBRI --days 60 --broker-days 20      # + kelompok broker Stockbit
& $py $s analyze --symbols BBRI --json hasil.json               # simpan hasil ke JSON
```

| Opsi | Default | Keterangan |
|---|---|---|
| `--symbols` | wajib | Satu atau lebih ticker |
| `--days` | 60 | Jumlah hari data IDX |
| `--broker-days` | 0 | Hari broker summary Stockbit (0 = lewati) |
| `--json` | – | Path file output JSON |

### `screen` — screener foreign flow semua saham

```powershell
& $py $s screen --days 20 --top 15 --min-value 20 --min-fp 20
```

| Opsi | Default | Keterangan |
|---|---|---|
| `--days` | 20 | Periode analisis |
| `--top` | 15 | Jumlah saham yang ditampilkan |
| `--min-value` | 20 | Rata-rata nilai transaksi 20 hari minimal (Rp miliar) |
| `--min-fp` | 20 | Rata-rata partisipasi asing minimal (%) |

### `broker-screen` — ranking per kelompok broker

```powershell
& $py $s broker-screen --group KORBAN --days 5 --top 15
```

| Opsi | Default | Keterangan |
|---|---|---|
| `--group` | KORBAN | `FOREIGN`, `FOREIGN_CO`, `KORBAN`, `BATALION_XL`, `SEMI_RITEL` |
| `--days` | 5 | Periode |
| `--top` | 15 | Jumlah saham |
| `--min-value` | 30 | Rata nilai transaksi 20 hari minimal (Rp miliar) |

Cara baca: Korban net **beli** besar + Foreign & Co net **jual** = distribusi ke ritel (hindari). Korban net **jual** + Foreign & Co net **beli** = kandidat akumulasi.

### `chart` — chart interaktif HTML

```powershell
& $py $s chart --symbol BMRI --days 120
& $py $s chart --symbol BMRI --no-open        # buat file tanpa membuka browser
```

| Opsi | Default | Keterangan |
|---|---|---|
| `--symbol` | wajib | Ticker |
| `--days` | 120 | Hari data harga & foreign flow |
| `--broker-days` | = `--days` | Hari data broker, default sama dengan Foreign Flow (0 = tanpa garis broker) |
| `--no-open` | – | Jangan buka browser otomatis |

Ringkasan JSON juga dicetak ke stdout (berguna untuk narasi laporan).

### `explorer` — Stock Explorer HTML

```powershell
& $py $s explorer --days 25
```

Berisi preset (HFP, Inflow Hari Ini > 50 M, Inflow 1 Minggu & Harga < 2%, Inflow 2 Hari > 100 M, Top Foreign Buy/Sell, Gainer/Loser, dll.), custom search, sparkline NF 20 hari, dan badge HFP/MFP/LFP.

### `serve` — server lokal

```powershell
& $py -u $s serve --days 120 --port 8765
```

| Opsi | Default | Keterangan |
|---|---|---|
| `--days` | 120 | Hari data IDX yang dimuat saat start |
| `--broker-days` | = `--days` | Hari data broker, default sama dengan Foreign Flow |
| `--port` | 8765 | Port HTTP |
| `--no-open` | – | Jangan buka browser otomatis |

## Mode server

Mode ini paling praktis untuk eksplor banyak saham. Setelah server jalan, buka `http://127.0.0.1:8765/`.

- Chart tampil instan dari cache; hari broker yang belum ada diambil di background (antrean 1 saham, 1 request sekaligus) dengan banner progres dan auto-refresh.
- Data IDX dimuat sekali saat start. **Restart server setelah ±17:00 WIB** untuk mendapat data hari ini.

### Autostart dengan Task Scheduler

`scripts/start_server.ps1` mematikan proses server lama, menunggu koneksi ke idx.co.id, lalu menjalankan server tersembunyi. Edit variabel `$py` di skrip tersebut sesuai path Python Anda, lalu daftarkan task (sekali saja):

```powershell
$ps1 = "$env:USERPROFILE\.cursor\skills\idx-foreign-flow-pro\scripts\start_server.ps1"
$act = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$ps1`""
$trg = @((New-ScheduledTaskTrigger -AtLogOn), (New-ScheduledTaskTrigger -Daily -At 17:30))
Register-ScheduledTask -TaskName "FF Pro Server" -Action $act -Trigger $trg
```

| Aksi | Perintah |
|---|---|
| Restart manual | `Start-ScheduledTask "FF Pro Server"` |
| Nonaktifkan | `Disable-ScheduledTask "FF Pro Server"` |
| Log | `%LOCALAPPDATA%\ff-pro\server.log` (dan `server.log.err`) |

### Domain lokal (opsional)

Untuk memakai `http://foreign-flow.test/`:

1. Tambahkan `127.0.0.1 foreign-flow.test` ke `C:\Windows\System32\drivers\etc\hosts`.
2. Buat reverse proxy Laragon Apache di `C:\laragon\etc\apache2\sites-enabled\manual.foreign-flow.test.conf`:

   ```apache
   <VirtualHost *:80>
       ServerName foreign-flow.test
       ProxyPreserveHost On
       ProxyPass / http://127.0.0.1:8765/
       ProxyPassReverse / http://127.0.0.1:8765/
   </VirtualHost>
   ```

3. Reload Apache di Laragon.

## Halaman web

| URL | Isi |
|---|---|
| `/` | Stock Explorer (Enter di kotak cari langsung membuka chart) |
| `/chart/{TICKER}` | Chart foreign flow + kelompok broker + indikator |
| `/status/{TICKER}` | Status pengambilan data broker di background |
| `/why/{TICKER}` | Data "Why & How" (fundamental + mekanisme broker) |
| `/mmd/{TICKER}` | MM Detector Pro (tambahkan `?quick=1` untuk Quick Analysis) |
| `/mmd-explorer` | Explorer Bandarmologi |
| `/docs` | Dokumentasi sistem lengkap (fitur, rumus, kerangka keputusan) — wajib diupdate tiap ada fitur/rumus baru |
| `/mmdx?mode=normal\|advanced\|bigplayer&tier=low\|mid\|high&from&to&cond&brokers` | API Explorer Bandarmologi |

### Kontrol di chart

- Toggle garis flow: Foreign Flow, Foreign & Co, Korban, Batalion XL, Semi Ritel (opsi skala sama).
- **Moving Average** (periode 5–100, bisa di-plot ke garis mana pun).
- **Add Indicator**: overlay SMA20/SMA50/EMA20/Bollinger; panel bawah Foreign Power %, Foreign Buy Share %, korelasi rolling 20 hari, RSI 14, MACD, Volume, Frekuensi.
- **Trendline** (regresi linear rentang terlihat).
- **Foreign Flow Harian**: strip kotak di bawah candle + histogram + Average Acc N hari.
- Statistik **Inflow/Outflow & Harga Naik/Turun** 50/100/200 hari.
- Panel **Highlight & Alasan Flow**: tab 💡 Why & How, Highlight, Valuasi 5Y.
- Tema Dark/Light (tersimpan di browser).

### MM Detector

Bandarmologi dari broker summary Stockbit per hari. Periode dipilih lewat tanggal, preset, atau klik 2 titik di chart. Menampilkan Buyer×Seller (rata-rata Top 3/5/10), Retail Action, Broker Pengendali, label Small/Normal/Big/Massive, korelasi, AI Score 0–100 (aturan lokal, bukan LLM), AI Commentary, Historical Weekly/Monthly, dan tab Big Player. Broker ritel bisa ditandai sebagai BANDAR lewat checkbox, dan hasil dihitung ulang langsung.

## Indikator

| Fitur | Versi lokal | Sumber |
|---|---|---|
| Foreign Flow | NF harian (FBuy−FSell)×Close, kumulatif 5/20/N hari, streak, hari net buy 5H | IDX |
| Foreign & Co | Net FOREIGN + PARTNER (institusi lokal/BUMN) | Stockbit |
| Korban Flow | Net broker ritel "Pahlawan Bursa" | Stockbit |
| Batalion XL | Net broker XL | Stockbit |
| Semi Ritel | Net broker ritel besar | Stockbit |
| Partisipasi asing | FP = (FB+FS)/(2×Vol), FBS = FB/(FB+FS), NFR = (FB−FS)/Vol | IDX |
| Kepemilikan asing | Proxy Δ% = Σ(FB−FS) lembar / free float | IDX |
| Korelasi & statistik | Korelasi NF vs return, FF kumulatif vs harga, z-score NF | IDX |
| Valuasi 5Y | PER/PBV vs rata-rata 5 tahun, ROE, DER, dividend yield, tren EPS | Yahoo Finance |

## Cara membaca hasil

**Fase dari skrip:**

| Fase | Syarat |
|---|---|
| AKUMULASI | NF5 > 0, ≥ 3/5 hari net buy, FBS3 ≥ 52% |
| DIVERGENSI+ | Harga di low 20 hari tapi NF 20 hari positif |
| DISTRIBUSI | NF5 < 0, ≤ 2/5 hari net buy, FBS3 < 45% |
| EXHAUSTION? | NF20 negatif tapi NF5 sudah positif |
| NETRAL | Selain di atas |

**Kombinasi kelompok broker:**

| Foreign & Co | Korban + Batalion XL | Arti |
|---|---|---|
| Beli | Jual | Akumulasi — barang pindah ke tangan kuat (terbaik) |
| Jual | Beli | Distribusi — ritel menampung jualan asing, hindari |
| Beli | Beli | Rally ramai, cek valuasi/FOMO |
| Jual | Jual | Panik menyeluruh; tunggu Foreign & Co berbalik |

**Validitas sinyal:**

- Korelasi FF-harga > 0,6: foreign flow memimpin harga (sinyal paling valid).
- Korelasi < 0,3: saham digerakkan lokal; beri bobot lebih ke broker summary.
- z NF ≤ −3: jual ekstrem (kapitulasi/event); ≥ +3: beli ekstrem.
- Semi Ritel searah Foreign & Co = konfirmasi; Batalion XL net buy besar saat asing jual = red flag.

## Cache dan lokasi output

Semua data ada di folder `data\` dalam project (ikut di-commit ke git, jadi terbawa ke mesin lain). Override lokasi dengan env `FF_PRO_DATA`.

| Lokasi | Isi |
|---|---|
| `data\` | Cache data IDX harian (semua saham) |
| `data\own\` | Cache kepemilikan KSEI |
| `data\broker\{SYM}\` | Cache broker summary harian per saham |
| `data\broker_range\` | Cache rentang broker untuk Explorer Bandarmologi |
| `data\fund\{SYM}.json` | Cache fundamental/valuasi (24 jam) |
| `%LOCALAPPDATA%\ff-pro\server.log` | Log server |
| `%USERPROFILE%\Documents\ff-pro\` | File HTML hasil `chart` dan `explorer` |

Hapus folder cache untuk memaksa unduh ulang. Data IDX hari ini tersedia setelah ±17:00 WIB.

## Kustomisasi kelompok broker

Daftar kode broker per kelompok ada di `brokers.json`. Daftar ini heuristik; sesuaikan dengan materi atau preferensi Anda, lalu restart server.

## Troubleshooting

| Gejala | Penyebab / solusi |
|---|---|
| `Data IDX kosong (cek koneksi / pip install curl_cffi)` | Pastikan internet aktif dan `curl_cffi` terpasang |
| `Broker summary kosong (cek token ...)` | Token Stockbit expired; jalankan `stockbit_auth.py login` |
| Garis broker tidak muncul di chart | Tidak ada token, atau `idx-bandarmologi` tidak ada di folder sejajar |
| Banyak hari ⚠ di Highlight | Stockbit throttle; refresh setelah ±10 menit |
| Port 8765 sudah dipakai | Matikan proses `ff_pro.py serve` lama, atau pakai `--port` lain |
| Data hari ini belum ada | Tunggu ±17:00 WIB lalu restart server |
| Chart kosong / tidak ter-render | Butuh internet untuk library lightweight-charts dari unpkg |
| Valuasi 5Y kosong | `yfinance` belum terpasang atau data Yahoo tidak tersedia |

## Update ke GitHub

```powershell
git add -A
git commit -m "deskripsi perubahan"
git push
```

---

**Disclaimer:** alat bantu analisis pribadi, bukan rekomendasi beli/jual. Selalu verifikasi data dan kelola risiko sendiri.
