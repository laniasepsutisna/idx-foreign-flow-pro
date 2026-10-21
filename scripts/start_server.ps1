# Start/restart Foreign Flow Pro server (hidden). Dipakai Task Scheduler "FF Pro Server".
param([int]$Port = 8765, [ValidateSet("off", "readonly", "on")][string]$Stockbit = "off")
# Token Stockbit dipegang server prod (Fly.io); refresh dari PC akan merotasi token dan memutus prod.
$env:FF_PRO_STOCKBIT = $Stockbit
$py = "C:\Users\Kimia Farma\.local\bin\python3.14.exe"
$script = Join-Path $PSScriptRoot "ff_pro.py"
$log = Join-Path $env:LOCALAPPDATA "ff-pro\server.log"
New-Item -ItemType Directory -Force (Split-Path $log) | Out-Null

Get-CimInstance Win32_Process -Filter "Name like 'python%'" |
    Where-Object { $_.CommandLine -match 'ff_pro.py.*serve|http.server' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }

# tunggu jaringan maks ±60 dtk; data IDX lama sudah di cache, jadi server tetap bisa jalan tanpa IDX
for ($i = 0; $i -lt 12; $i++) {
    $c = New-Object Net.Sockets.TcpClient
    try { if ($c.ConnectAsync("www.idx.co.id", 443).Wait(3000)) { break } } catch { } finally { $c.Dispose() }
    Start-Sleep 2
}

Start-Process -FilePath $py -ArgumentList "-u", "`"$script`"", "serve", "--no-open", "--port", $Port `
    -WindowStyle Hidden -RedirectStandardOutput $log -RedirectStandardError "$log.err"
