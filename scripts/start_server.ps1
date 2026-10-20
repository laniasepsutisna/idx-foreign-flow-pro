# Start/restart Foreign Flow Pro server (hidden). Dipakai Task Scheduler "FF Pro Server".
param([int]$Port = 8765)
$py = "C:\Users\Kimia Farma\.local\bin\python3.14.exe"
$script = Join-Path $PSScriptRoot "ff_pro.py"
$log = Join-Path $env:LOCALAPPDATA "ff-pro\server.log"
New-Item -ItemType Directory -Force (Split-Path $log) | Out-Null

Get-CimInstance Win32_Process -Filter "Name like 'python%'" |
    Where-Object { $_.CommandLine -match 'ff_pro.py.*serve|http.server' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }

for ($i = 0; $i -lt 30; $i++) {
    try { (New-Object Net.Sockets.TcpClient).Connect("www.idx.co.id", 443); break } catch { }
    Start-Sleep 10
}

Start-Process -FilePath $py -ArgumentList "-u", "`"$script`"", "serve", "--no-open", "--port", $Port `
    -WindowStyle Hidden -RedirectStandardOutput $log -RedirectStandardError "$log.err"
