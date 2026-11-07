# IDX Foreign Flow Pro (lokal)

Analisis **Foreign Flow** saham IDX ala "Foreign Flow Pro", dijalankan di komputer sendiri dengan data publik dan rumus sendiri (bukan rumus proprietary produk aslinya).

Fitur utama:

- **Foreign Flow** harian dan kumulatif dari data IDX (net buy/sell asing, streak, partisipasi, proxy perubahan kepemilikan).
- **Kelompok broker** dari broker summary Stockbit: Foreign & Co, Korban Flow (ritel "Pahlawan Bursa"), Batalion XL, Semi Ritel.
- **Screener** seluruh saham IDX (akumulasi/distribusi asing) dan screener per kelompok broker.
- **Chart interaktif HTML** (candlestick + garis flow + indikator) dan **Stock Explorer**.
- **MM Detector** (bandarmologi) dan **Explorer Bandarmologi**.
- **Why & How**: alasan akumulasi/distribusi dari sisi fundamental (valuasi 5 tahun) dan mekanisme broker/VSA.
- **BEI 1 Persen**: dashboard kepemilikan saham dari data KSEI/IDX (asing named/hidden, ritel, big player, konglomerasi, investor, orang terkaya, transaksi ≥5%).
- **Konglo Screener**: rekap harian grup konglomerasi (rotasi grup, sympathy & risk, fundamental grup).
- **Dokumentasi Sistem** (`/docs`): referensi lengkap seluruh fitur, rumus, dan kerangka keputusan untuk awam hingga profesional.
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
13. [Dokumentasi & standar UI](#dokumentasi--standar-ui)
14. [Update ke GitHub](#update-ke-github)

---

## Struktur proyek

```
idx-foreign-flow-pro/
├── SKILL.md                 # Instruksi skill untuk agent Cursor
├── README.md
├── brokers.json             # Daftar kode broker per kelompok (heuristik)
├── konglo.json              # Daftar grup konglomerasi → ticker (heuristik)
├── .cursor/rules/
│   └── docs-sync.mdc        # Rule agent: /docs wajib diupdate + standar desain
└── scripts/
    ├── ff_pro.py            # CLI utama: analyze, screen, broker-screen, chart, explorer, serve, own, konglo
    ├── ff_charts.py         # Pembuat chart/explorer HTML + server HTTP + data Stockbit/valuasi
    ├── mmd.py               # MM Detector & Explorer Bandarmologi
    ├── own.py               # BEI 1 Persen (kepemilikan KSEI/IDX)
    ├── konglo.py            # Konglo Screener
    ├── start_server.ps1     # Start/restart server (dipakai Task Scheduler)
    └── templates/
        ├── chart.html        # Chart foreign flow
        ├── explorer.html     # Stock Explorer
        ├── mmd.html          # MM Detector
        ├── mmd_explorer.html # Explorer Bandarmologi
        ├── own.html          # BEI 1 Persen
        ├── konglo.html       # Konglo Screener
        ├── docs.html         # Dokumentasi Sistem (/docs)
        └── _queue.html       # Popup antrean broker Stockbit
```

## Prasyarat

| Kebutuhan | Keterangan |
|---|---|
| Windows + PowerShell | Skrip `start_server.ps1` dan path default memakai Windows |
| Python 3.11+ | Dikembangkan dengan Python 3.14 |
| Paket Python | `numpy`, `pandas`, `curl_cffi`, `yfinance`, `openpyxl` (BEI 1 Persen) |
| Internet | Data IDX, Stockbit, Yahoo Finance, dan library chart dari unpkg |
| Skill `idx-bandarmologi` (opsional) | Wajib untuk data broker Stockbit; harus ada di folder sejajar: `..\idx-bandarmologi\scripts` |
| Laragon Apache (opsional) | Hanya untuk domain lokal `http://foreign-flow.test/` |

## Instalasi

```powershell
git clone https://github.com/laniasepsutisna/idx-foreign-flow-pro.git "$env:USERPROFILE\.cursor\skills\idx-foreign-flow-pro"
cd "$env:USERPROFILE\.cursor\skills\idx-foreign-flow-pro"
python -m pip install numpy pandas curl_cffi yfinance openpyxl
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

### `own` — BEI 1 Persen (kepemilikan KSEI)

```powershell
& $py $s own                              # ringkasan IHSG
& $py $s own --symbol BREN                # per emiten
& $py $s own --investor "lo kheng hong"   # per investor
& $py $s own --group all                  # konglomerasi (atau --group "Barito Group")
& $py $s own --rich                       # orang terkaya
```

### `konglo` — Konglo Screener

```powershell
& $py $s konglo --period 1H --top 5 [--date 2026-10-20] [--fund]
```

| Opsi | Keterangan |
|---|---|
| `--period` | `1H`, `5H`, atau `20H` |
| `--top` | Jumlah gainer/loser per daftar |
| `--date` | Tanggal bursa (default terakhir) |
| `--fund` | Sertakan ringkasan fundamental grup |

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
- Data IDX dimuat sekali saat start. **Restart server setelah ±17:00 WIB** untuk mendapat data hari ini (otomatis lewat Task Scheduler, lihat di bawah).

### Data IDX hanya dimuat saat start

Saat start, server membaca data IDX EOD (rilis ±17:00 WIB) dan **daftar tanggal sekali saja**. Selama server hidup:

- Pre-Market, Explorer, dan chart tetap memakai tanggal terakhir saat server start.
- Antrean broker tidak pernah mengambil tanggal baru, karena server belum tahu tanggal itu ada.
- Tombol **Sync IDX** di header BEI 1 Persen (`/own`) memuat ulang data KSEI/IDX kepemilikan (bulan + feed ≥5%), **bukan** data harga harian EOD (itu tombol Sync IDX di IHSG Flow / `POST /idxsync`).

Karena itu server perlu di-restart tiap hari setelah EOD rilis (lihat [Autostart dan restart harian](#autostart-dan-restart-harian-task-scheduler)).

### Antrean broker Stockbit (background)

Data broker per saham per hari diambil dari Stockbit dan disimpan sebagai file `data/broker/<KODE>/<YYYY-MM-DD>.json`. Hari yang sudah punya file tidak diambil lagi.

Riwayat panjang (5 tahun, 100 saham paling likuid) diisi oleh `python scripts/backfill_broker.py` ke arsip tahunan `data/broker/<KODE>/<YYYY>.json`. Skrip berhenti selama jam Live dan bisa dihentikan/dilanjutkan; pembacaan memakai file harian lebih dulu, lalu arsip tahunan.

**Kapan saham masuk antrean**

| Pemicu | Prioritas | Keterangan |
|---|---|---|
| Buka `/chart/<KODE>` atau MM Detector | Depan (foreground) | Saham itu langsung didahulukan |
| Prefetch Pre-Market (20 detik setelah start, lalu tiap 30 menit) | Belakang (background) | Semua kandidat watchlist Pre-Market dimasukkan |
| Hari yang gagal | — | Dicoba lagi bila saham masuk antrean lagi, minimal 10 menit setelah job sebelumnya selesai |

- Worker mengambil **1 saham dalam satu waktu**, kecepatan sekitar **3 hari data per menit**.
- Kalau semua hari sudah lengkap, tidak ada request baru ke Stockbit.
- Saham yang tidak masuk watchlist Pre-Market dan tidak pernah dibuka chart-nya **tidak diambil**.

**Memantau antrean**

Buka `http://127.0.0.1:8765/queue` (atau `http://foreign-flow.test/queue`). Status per saham: `/status/<KODE>`.

| Kolom | Arti |
|---|---|
| `state` | `running` sedang diambil, `queued` menunggu, `done` selesai (tampil 30 menit) |
| `bg` | `true` = antrean background dari prefetch Pre-Market |
| `total` / `ok` / `left` | Jumlah hari target / sudah tersimpan / belum ada |
| `tried` / `failed` | Hari yang sudah dicoba / gagal (setelah job selesai) |
| `wait` / `run` | Detik menunggu di antrean / detik berjalan |
| `eta` | Perkiraan menit sampai saham itu selesai |

### Autostart dan restart harian (Task Scheduler)

`scripts/start_server.ps1` mematikan proses server lama, menunggu koneksi ke idx.co.id (maks ±5 menit), lalu menjalankan server tersembunyi. Edit variabel `$py` di skrip tersebut sesuai path Python Anda, lalu daftarkan task (sekali saja):

```powershell
$ps1 = "$env:USERPROFILE\.cursor\skills\idx-foreign-flow-pro\scripts\start_server.ps1"
$act = New-ScheduledTaskAction -Execute "conhost.exe" -Argument "--headless powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$ps1`""
$trg = @((New-ScheduledTaskTrigger -AtLogOn), (New-ScheduledTaskTrigger -Daily -At 17:30), (New-ScheduledTaskTrigger -Daily -At 06:30))
$set = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit 0
Register-ScheduledTask -TaskName "FF Pro Server" -Action $act -Trigger $trg -Settings $set
```

| Jadwal | Fungsi |
|---|---|
| Saat login Windows | Menyalakan server setelah laptop dinyalakan |
| Tiap hari 17:30 | Restart setelah EOD rilis; data hari itu masuk dan broker tanggal baru mulai diambil |
| Tiap hari 06:30 | Cadangan bila EOD terlambat rilis setelah 17:30; Pre-Market pagi tetap memakai data terbaru |

- `StartWhenAvailable`: bila laptop mati/sleep tepat di jam jadwal, restart dijalankan begitu laptop aktif lagi.
- Restart menghentikan pengambilan broker yang sedang jalan, tetapi tidak menghilangkan data: tiap hari tersimpan sebagai file sendiri, jadi setelah start server hanya melanjutkan hari yang belum ada.
- Setelah start: data EOD dimuat → 20 detik kemudian watchlist Pre-Market dihitung → broker tanggal baru masuk antrean.

| Aksi | Perintah |
|---|---|
| Restart manual | `Start-ScheduledTask "FF Pro Server"` |
| Nonaktifkan | `Disable-ScheduledTask "FF Pro Server"` |
| Cek jadwal berikutnya | `Get-ScheduledTaskInfo "FF Pro Server"` |
| Hapus jadwal 06:30 saja | `$t=Get-ScheduledTask "FF Pro Server"; Set-ScheduledTask "FF Pro Server" -Trigger ($t.Triggers \| ? StartBoundary -notmatch 'T06:30')` |
| Log | `%LOCALAPPDATA%\ff-pro\server.log` (dan `server.log.err`) |

### Keep-warm (mencegah loading lama setelah idle)

**Gejala:** halaman dibiarkan idle lalu di-refresh, loading lama atau terlihat stuck.

**Penyebab:** server memegang data IDX di RAM (±500 MB). Bila RAM laptop hampir penuh (Cursor, Chrome, Windows Defender), Windows memindahkan memori proses yang idle ke pagefile di disk. Refresh pertama harus membaca ratusan MB itu kembali dari disk. Selain itu, cache hasil Pre-Market hanya berlaku 5 menit; setelah itu request pertama menghitung ulang (±3–4 detik).

**Solusi:** task `ForeignFlow-KeepWarm` memanggil server langsung tiap 5 menit, tanpa jendela. Tiap panggilan menghitung ulang Pre-Market (cache sudah kedaluwarsa), sehingga data utama tetap di RAM dan cache selalu baru. Server juga punya thread `keep_warm` internal (tiap 180 detik) yang menyentuh kolom angka data IDX.

```powershell
$act = New-ScheduledTaskAction -Execute "conhost.exe" -Argument '--headless curl.exe -s -o NUL -m 120 "http://127.0.0.1:8765/premarketapi?min_value=20&min_fp=20&top=50"'
$trg = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5)
$set = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 3)
Register-ScheduledTask -TaskName "ForeignFlow-KeepWarm" -Action $act -Trigger $trg -Settings $set -Force
```

- Parameter URL sama dengan default halaman Pre-Market (Value ≥ 20, FP ≥ 20, top 50), jadi cache yang dihangatkan adalah cache yang dipakai halaman.
- Hanya menjaga data Pre-Market. Halaman lain (mis. chart per saham) masih bisa lambat sesekali bila RAM terus hampir penuh; menutup tab/aplikasi yang tidak dipakai membantu.
- Tidak mencegah server mati; bila server mati, ping juga gagal (lihat log Apache di bawah).
- Hapus: `Unregister-ScheduledTask ForeignFlow-KeepWarm -Confirm:$false`.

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

Konfigurasi yang terpasang saat ini memakai `ProxyPass / http://127.0.0.1:8765/ retry=0` dan `ProxyTimeout 600`:

- `retry=0`: Apache langsung mencoba lagi ke server Python (tidak menahan backend sebagai "mati" selama 60 detik setelah gagal).
- `ProxyTimeout 600`: request lambat ditunggu hingga 10 menit. Akibatnya, bila server Python lambat (mis. baru bangun dari pagefile), browser terlihat "loading terus" tanpa pesan error.
- Log: `C:\laragon\bin\apache\<versi>\logs\foreign-flow.test-error.log`. Pesan `AH00957 ... 127.0.0.1:8765 ... actively refused` berarti server Python sedang mati/restart, bukan lambat.

### Hosting di Railway (opsional)

Repo sudah berisi `Dockerfile`, `railway.toml`, dan `deploy/entrypoint.sh`. Modul Stockbit disalin ke `vendor/stockbit/` (sinkronkan manual bila `idx-bandarmologi` berubah).

```powershell
railway login
railway init                                  # buat project baru
railway up --detach                           # build & deploy
railway volume add --mount-path /data         # cache persisten (data/, token Stockbit)
railway variables --set "FF_PRO_AUTH=user:passwordkuat"
railway variables --set "STOCKBIT_TOKEN_B64=$([Convert]::ToBase64String([IO.File]::ReadAllBytes("$env:LOCALAPPDATA\stockbit-agent\token.json")))"
railway domain                                # URL publik *.up.railway.app
```

| Env | Default di image | Fungsi |
|---|---|---|
| `FF_PRO_AUTH` | – | `user:pass` untuk halaman `/login` (sesi cookie 7 hari, maks 5 gagal/IP/15 menit, keluar via `/logout`); **wajib** diisi bila URL publik |
| `FF_PRO_SECRET` | acak, disimpan di `data/.session_key` | Kunci tanda tangan cookie sesi; ganti untuk memaksa semua sesi logout |
| `STOCKBIT_TOKEN_B64` | – | `token.json` lokal dalam base64 (JSON mentah rusak lewat PowerShell); ditulis ke volume bila token di sana belum ada/rusak/**access token expired**, lalu di-refresh otomatis via API. Token volume yang masih VALID tidak ditimpa secret (hasil auto-refresh menang). |
| `IDX_HTTP_PROXY` | – | Proxy HTTP(S) residensial untuk API Ringkasan Saham IDX (`curl_cffi`). **Wajib di Fly/cloud**: IP datacenter biasanya kena Cloudflare 403 tanpa proxy. Fallback: `HTTPS_PROXY`. Tanpa ini, EOD IDX di server bisa macet meski broker Stockbit jalan. |
| `FF_PRO_RESTART_AT` | `06:30,17:30` | Jam restart (WIB) untuk memuat data EOD baru |
| `FF_PRO_DAYS` | `120` | Hari data IDX saat start |
| `FF_PRO_STOCKBIT` | `on` (lokal via `start_server.ps1`: `off`) | `on` ambil + refresh token; `readonly` pakai token valid tanpa refresh; `off` tanpa Stockbit. Refresh token Stockbit berotasi, jadi **hanya satu mesin** (prod) yang boleh `on` |
| `FF_PRO_BROKER_BF` | `off` | `on` = jalankan `backfill_broker.py` di latar saat container start (log `$FF_PRO_DATA/broker_bf.log`); melanjutkan sendiri setelah restart |

Server memakai RAM ±500 MB–1 GB; di paket Hobby biaya kira-kira $5–10/bulan.

### Hosting di Fly.io (opsional)

`fly.toml` memakai `Dockerfile` yang sama (region Singapura, VM 1 GB, volume `ffdata` di `/data`, mesin tidak pernah di-stop).

```powershell
fly auth login
fly apps create idx-foreign-flow-pro           # ganti nama bila sudah dipakai orang (ubah juga `app` di fly.toml)
fly secrets set "FF_PRO_AUTH=user:passwordkuat" "STOCKBIT_TOKEN_B64=$([Convert]::ToBase64String([IO.File]::ReadAllBytes("$env:LOCALAPPDATA\stockbit-agent\token.json")))"
fly secrets set "IDX_HTTP_PROXY=http://user:pass@host:port"   # proxy residensial — tanpa ini IDX di Fly sering 403 Cloudflare
fly deploy                                     # volume ffdata dibuat otomatis
fly logs
```

Prod mandiri (tanpa sync dari laptop): setelah `IDX_HTTP_PROXY` valid, worker EOD di server (~17:05 WIB hari kerja) mengisi `idx_*.json` hari ini + gap terbaru, lalu restart memuat data; `FF_PRO_BROKER_BF=on` mengisi broker. Hanya Fly yang `FF_PRO_STOCKBIT=on` (lokal `off`) supaya refresh token tidak saling invalidasi.

**Tombol Sync IDX (UI):** di header IHSG Flow (`/`), tombol **Sync IDX** memanggil `POST /idxsync` (login) untuk mengisi gap EOD di server lalu restart bila tanggal baru. Di Fly tanpa `IDX_HTTP_PROXY` unduh tetap 403 — pakai cadangan laptop di bawah.

**Cadangan tanpa proxy (laptop pagi):** bila Fly kena Cloudflare 403, unduh EOD dari PC lalu unggah volume. Skrip `scripts/sync_idx_fly.ps1` mengisi gap lokal → `fly sftp put` ke `/data/ff/` → restart mesin. Log: `%LOCALAPPDATA%\ff-pro\sync_idx_fly.log`.

```powershell
# sekali: daftar Task Scheduler AtLogon (+3 menit) + shortcut Desktop "Sync IDX ke Fly"
powershell -NoProfile -ExecutionPolicy Bypass -File "$env:USERPROFILE\.cursor\skills\idx-foreign-flow-pro\scripts\sync_idx_fly.ps1" -RegisterTask

# manual kapan saja: klik shortcut Desktop, atau Sync-IDX-Fly.cmd, atau:
powershell -NoProfile -ExecutionPolicy Bypass -File "...\scripts\sync_idx_fly.ps1" -Interactive
```

Cocok jika laptop hidup pagi (~07:00) setelah EOD kemarin sudah rilis. Tidak menggantikan analisa after market malam (butuh proxy atau PC nyala lewat ±17:30).

URL: `https://<app>.fly.dev`. Perkiraan biaya ±$6–7/bulan (VM 1 GB + volume 3 GB).

Deploy rutin (tanpa GitHub Actions): commit dulu, lalu jalankan

```powershell
.\deploy.ps1          # cek bersih + di main + tidak tertinggal origin, push, deploy, cek /healthz
.\deploy.ps1 -NoPush  # deploy HEAD yang sudah ada di GitHub
```

Yang di-deploy adalah `git archive` dari commit HEAD (bukan folder kerja), jadi prod selalu sama dengan commit di GitHub; perubahan lokal di `data/` tidak ikut. Image diberi label `git-<sha>` (lihat `fly releases --image`). Rollback cepat: `fly deploy --image <image lama> -a idx-foreign-flow-pro`; rollback permanen: `git revert` lalu `.\deploy.ps1`.

`.github/workflows/fly-deploy.yml` hanya bisa dijalankan manual dari tab Actions (butuh billing Actions aktif dan secret `FLY_API_TOKEN` dari `fly tokens create deploy -a idx-foreign-flow-pro`).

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
| `/own` | BEI 1 Persen — dashboard kepemilikan (API `/ownapi/{status\|summary\|konglo\|group\|stock\|investor\|search\|rich\|stocks\|feed\|reload}`) |
| `/konglo` | Konglo Screener (API `/kongloapi?date=&period=1H\|5H\|20H&top=`) |
| `/queue` | Status antrean pengambilan broker Stockbit (JSON) |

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

### BEI 1 Persen

Kepemilikan saham dari IDX *Pemegang Saham di Atas 1%* (bulanan), KSEI *Balancepos* (bulanan), dan IDX *Pemegang Saham di Atas 5%* (harian). Halaman: Ringkasan IHSG, Konglomerasi, Emiten, Investor, Orang Terkaya, Screener Kepemilikan, Transaksi Big Player ≥5%. Rumus (% saham scripless): Foreign Hidden = asing total − asing ≥1%; Retail = individu lokal − individu lokal ≥1%; Free Float = 100 − Σ pemegang ≥5%. Run pertama ±3 menit; tombol **Sync IDX** di header = sync manual (`/ownapi/reload`); job latar tiap 30 menit tetap cek bulan baru.

### Konglo Screener

Rekap EOD per grup `konglo.json`: kartu grup terbaik/terburuk, tab Top Gainer & Loser, Rotasi Grup (Δ market cap, RS vs IHSG proxy, breadth, value share), Sympathy & Risk (kandidat lagging, flag ARA/ARB, VOL3x), Funda Report (median PER/PBV/ROE/DER/DY + band 5Y). Δ MC = (Close − base) × ListedShares.

### Dokumentasi Sistem (`/docs`)

Ikon buku di bagian bawah rail. Berisi peta menu, glosarium, sumber data, penjelasan tiap fitur, referensi rumus lengkap, kerangka keputusan (checklist beli/jual), batasan, dan riwayat perubahan. Dilengkapi pencarian istilah, filter tingkat bahasan (Awam/Profesional), daftar isi, dan cetak/PDF.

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
| Data hari ini belum ada | Tunggu ±17:00 WIB lalu restart server (otomatis 17:30 dan 06:30 via `FF Pro Server`) |
| Halaman tidak bisa dibuka tak lama setelah laptop dinyalakan | Server masih memuat data IDX (beberapa menit setelah login); tunggu lalu refresh |
| Loading lama/stuck setelah idle lalu refresh | Memori server dipindah ke pagefile karena RAM penuh; pastikan task `ForeignFlow-KeepWarm` aktif, tutup aplikasi yang tidak dipakai |
| Request pertama Pre-Market ±3–4 detik | Cache 5 menit kedaluwarsa atau valuasi masih diambil (cache dilewati selama `fund_pending` belum kosong) |
| Apache: `AH00957 ... actively refused` | Server Python mati/sedang restart; `Start-ScheduledTask "FF Pro Server"` |
| Broker tanggal baru tidak pernah diambil | Server belum di-restart sejak EOD rilis; daftar tanggal hanya dimuat saat start |
| Broker saham tertentu tidak diambil | Saham tidak di watchlist Pre-Market dan belum pernah dibuka chart-nya; buka `/chart/<KODE>` |
| Cek progres pengambilan broker | Buka `/queue` (lihat [Antrean broker Stockbit](#antrean-broker-stockbit-background)) |
| Chart kosong / tidak ter-render | Butuh internet untuk library lightweight-charts dari unpkg |
| Valuasi 5Y kosong | `yfinance` belum terpasang atau data Yahoo tidak tersedia |
| BEI 1 Persen tidak memuat | `openpyxl` belum terpasang; run pertama ±3 menit |

## Dokumentasi & standar UI

- Setiap fitur baru, perubahan rumus, ambang, preset, atau label vonis **wajib** ikut diperbarui di `scripts/templates/docs.html` (section terkait + tabel *Referensi Rumus* + *Riwayat Perubahan* + `DOC_VERSION`). Aturan ini juga ada di `.cursor/rules/docs-sync.mdc` agar agent Cursor menjalankannya otomatis.
- Halaman baru memakai design system `konglo.html`/`own.html` (token warna, `.top`, `.nav`, `.card`, tabel, `.badge`, `.seg`, `.warn`).
- Ikon = flat icon SVG garis (`stroke="currentColor" stroke-width="2"`, ujung bulat), bukan emoji.
- Rail identik di semua halaman: lebar 52px (`flex-shrink:0`), tombol 34×34, ikon 17×17 (logo 22×22); urutan menu → garis → ⟳ → ☀ → Dokumentasi di paling bawah.

## Update ke GitHub

```powershell
git add -A
git commit -m "deskripsi perubahan"
git push
```

---

**Disclaimer:** alat bantu analisis pribadi, bukan rekomendasi beli/jual. Selalu verifikasi data dan kelola risiko sendiri.
