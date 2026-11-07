# Cadangan: unduh EOD IDX dari laptop (IP residensial) → upload volume Fly → restart.
# Dipakai Task Scheduler "FF Pro Sync IDX Fly" (AtLogOn) atau klik manual Sync-IDX-Fly.cmd.
param(
    [switch]$Interactive,       # tampilkan ringkasan + jeda (tombol/klik manual)
    [switch]$RegisterTask,      # daftar/update task AtLogon + shortcut Desktop
    [switch]$NoRestart,         # upload saja, jangan restart mesin Fly
    [int]$Limit = 10,           # maks hari kerja terbaru yang dicek/diunggah
    [string]$App = "idx-foreign-flow-pro",
    [string]$RemoteDir = "/data/ff"
)

$ErrorActionPreference = "Continue"
$py = "C:\Users\Kimia Farma\.local\bin\python3.14.exe"
$root = Split-Path $PSScriptRoot -Parent
$data = Join-Path $root "data"
$logDir = Join-Path $env:LOCALAPPDATA "ff-pro"
$log = Join-Path $logDir "sync_idx_fly.log"
New-Item -ItemType Directory -Force $logDir | Out-Null

function Write-Log([string]$msg) {
    $line = "{0:yyyy-MM-dd HH:mm:ss} {1}" -f (Get-Date), $msg
    Add-Content -Path $log -Value $line
    Write-Host $line
}

function Show-Result([string]$title, [string]$body) {
    if (-not $Interactive) { return }
    try {
        Add-Type -AssemblyName PresentationFramework -ErrorAction Stop
        [System.Windows.MessageBox]::Show($body, $title) | Out-Null
    } catch {
        Write-Host "`n$body`n"
        Read-Host "Enter untuk tutup"
    }
}

if ($RegisterTask) {
    $ps1 = Join-Path $PSScriptRoot "sync_idx_fly.ps1"
    $act = New-ScheduledTaskAction -Execute "powershell.exe" `
        -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$ps1`""
    $trg = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
    $trg.Delay = "PT3M"  # tunggu jaringan setelah login
    $set = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 30)
    Register-ScheduledTask -TaskName "FF Pro Sync IDX Fly" -Action $act -Trigger $trg `
        -Settings $set -Force | Out-Null

    $cmd = Join-Path $PSScriptRoot "Sync-IDX-Fly.cmd"
    $desk = [Environment]::GetFolderPath("Desktop")
    $lnkPath = Join-Path $desk "Sync IDX ke Fly.lnk"
    $w = New-Object -ComObject WScript.Shell
    $lnk = $w.CreateShortcut($lnkPath)
    $lnk.TargetPath = $cmd
    $lnk.WorkingDirectory = $PSScriptRoot
    $lnk.Description = "Unduh EOD IDX lokal lalu sync ke Fly.dev (manual)"
    $lnk.Save()

    Write-Log "Task 'FF Pro Sync IDX Fly' (AtLogOn +3m) + shortcut Desktop siap"
    Show-Result "FF Pro Sync IDX Fly" "Task AtLogon terdaftar.`nShortcut: $lnkPath`n`nKlik shortcut kapan saja untuk sync manual."
    return
}

$started = Get-Date
Write-Log "=== mulai sync (limit=$Limit app=$App) ==="

# Tunggu jaringan (maks ±2 menit)
$netOk = $false
for ($i = 0; $i -lt 24; $i++) {
    $c = New-Object Net.Sockets.TcpClient
    try {
        if ($c.ConnectAsync("www.idx.co.id", 443).Wait(3000)) { $netOk = $true; break }
    } catch { } finally { $c.Dispose() }
    Start-Sleep 5
}
if (-not $netOk) {
    Write-Log "ABORT: jaringan/IDX tidak terjangkau"
    Show-Result "Sync IDX Fly gagal" "Jaringan atau idx.co.id tidak terjangkau.`nLihat log: $log"
    exit 1
}

if (-not (Get-Command fly -ErrorAction SilentlyContinue)) {
    Write-Log "ABORT: flyctl tidak ada di PATH"
    Show-Result "Sync IDX Fly gagal" "Perintah 'fly' tidak ditemukan. Install flyctl lalu coba lagi."
    exit 1
}

# Isi gap lokal (hari kerja terbaru yang belum ada di data/)
$pyFetch = "import sys; sys.path.insert(0, r'$PSScriptRoot'); import backfill_idx as bf; print('FETCH', bf.run(1, 0.4, $Limit))"
$fetchOut = & $py -c $pyFetch 2>&1
$fetchOut | ForEach-Object { Write-Log ("$_") }

# Hari kerja terbaru → daftar file lokal yang ada
$dates = @()
$d = (Get-Date).Date
while ($dates.Count -lt $Limit) {
    $d = $d.AddDays(-1)
    if ($d.DayOfWeek -eq "Saturday" -or $d.DayOfWeek -eq "Sunday") { continue }
    $dates += $d
}

$uploaded = New-Object System.Collections.Generic.List[string]
$skipped = New-Object System.Collections.Generic.List[string]
$failed = New-Object System.Collections.Generic.List[string]
foreach ($day in $dates) {
    $name = "idx_{0:yyyyMMdd}.json" -f $day
    $local = Join-Path $data $name
    if (-not (Test-Path $local)) {
        [void]$skipped.Add("$name (tidak ada lokal)")
        continue
    }
    $len = (Get-Item $local).Length
    if ($len -lt 3) {
        [void]$skipped.Add("$name (kosong/libur)")
        continue
    }
    $remote = "$RemoteDir/$name"
    $out = & fly sftp put $local $remote -a $App 2>&1 | Out-String
    if ($LASTEXITCODE -eq 0) {
        Write-Log "OK upload $name ($len B)"
        [void]$uploaded.Add($name)
    } else {
        Write-Log "GAGAL upload $name : $($out.Trim())"
        [void]$failed.Add($name)
    }
}

$restarted = $false
if ($uploaded.Count -gt 0 -and -not $NoRestart) {
    $machinesJson = & fly machines list -a $App --json 2>$null
    $mid = $null
    if ($machinesJson) {
        $mid = ($machinesJson | ConvertFrom-Json | Where-Object { $_.state -eq "started" } |
            Select-Object -First 1 -ExpandProperty id)
    }
    if ($mid) {
        & fly machines restart $mid -a $App 2>&1 | ForEach-Object { Write-Log ("$_") }
        if ($LASTEXITCODE -eq 0) {
            $restarted = $true
            Write-Log "restart mesin $mid"
        } else {
            Write-Log "GAGAL restart mesin $mid"
            [void]$failed.Add("restart")
        }
    } else {
        Write-Log "GAGAL restart: tidak ada mesin started"
        [void]$failed.Add("restart")
    }
} elseif ($uploaded.Count -eq 0) {
    Write-Log "tidak ada file diunggah — restart dilewati"
}

$elapsed = [int]((Get-Date) - $started).TotalSeconds
$upList = if ($uploaded.Count) { ($uploaded | ForEach-Object { "  - $_" }) -join "`n" } else { "  (tidak ada)" }
$summary = @"
Upload: $($uploaded.Count)  Gagal: $($failed.Count)  Skip: $($skipped.Count)
Restart Fly: $(if ($restarted) { 'ya' } else { 'tidak' })
Waktu: ${elapsed}s

Diunggah:
$upList

Log: $log
"@
Write-Log (("Upload={0} Gagal={1} Skip={2} Restart={3} {4}s" -f $uploaded.Count, $failed.Count, $skipped.Count, $restarted, $elapsed))
Show-Result "Sync IDX ke Fly selesai" $summary

if ($failed.Count -gt 0) { exit 2 }
exit 0
