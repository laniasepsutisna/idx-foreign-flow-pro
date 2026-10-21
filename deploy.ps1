# Deploy prod (Fly.io) dari commit yang sudah ada di GitHub (origin/main).
# data/ tidak ikut image (lihat .dockerignore); data prod hidup di volume /data/ff.
# Pakai: .\deploy.ps1            -> push main lalu deploy HEAD
#        .\deploy.ps1 -NoPush    -> deploy HEAD yang sudah ada di origin/main tanpa push
param([switch]$NoPush, [string]$App = "idx-foreign-flow-pro")
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

function Fail($m) { Write-Host "x $m" -ForegroundColor Red; exit 1 }
function Run-Git { $ErrorActionPreference = "Continue"; $o = & git.exe @args 2>&1 | % { "$_" }; if ($LASTEXITCODE) { Fail "git $($args -join ' '): $o" }; $o }

$fly = (Get-Command flyctl, fly -ErrorAction SilentlyContinue | Select-Object -First 1).Source
if (-not $fly) { $fly = "$env:USERPROFILE\.fly\bin\flyctl.exe" }
if (-not (Test-Path $fly)) { Fail "flyctl tidak ditemukan" }

if ((Run-Git branch --show-current) -ne "main") { Fail "harus di branch main" }
$dirty = Run-Git status --porcelain -- . ":!data"
if ($dirty) { Fail "ada perubahan kode belum di-commit:`n$($dirty -join "`n")" }
if (Run-Git status --porcelain -- data) { Write-Host "! perubahan lokal di data/ tidak ikut deploy" -ForegroundColor Yellow }

Run-Git fetch -q origin main | Out-Null
if ([int](Run-Git rev-list --count HEAD..origin/main)) { Fail "lokal tertinggal dari origin/main, jalankan git pull dulu" }
if ([int](Run-Git rev-list --count origin/main..HEAD)) {
    if ($NoPush) { Fail "HEAD belum ada di GitHub (hapus -NoPush)" }
    Run-Git push -q origin main | Out-Null
    Write-Host "ok push origin main"
}

$sha = (Run-Git rev-parse --short HEAD).Trim()
$msg = (Run-Git log -1 --format=%s).Trim()
$tmp = Join-Path $env:TEMP "ffpro-deploy-$sha"
Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
Run-Git archive --format=zip -o "$tmp.zip" HEAD -- . ":(exclude)data" | Out-Null
Expand-Archive "$tmp.zip" $tmp
Remove-Item "$tmp.zip"

Write-Host "-> deploy $sha ($msg) ke $App"
Push-Location $tmp
try { & $fly deploy --remote-only -a $App --image-label "git-$sha"; $rc = $LASTEXITCODE } finally { Pop-Location }
Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
if ($rc) { Fail "flyctl deploy gagal (exit $rc)" }

$h = (Invoke-WebRequest "https://$App.fly.dev/healthz" -UseBasicParsing -TimeoutSec 30).Content
if ($h -ne "ok") { Fail "healthz: $h" }
Write-Host "ok prod = $sha - https://$App.fly.dev" -ForegroundColor Green
