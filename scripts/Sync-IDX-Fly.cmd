@echo off
title Sync IDX ke Fly
cd /d "%~dp0"
echo Mengunduh EOD IDX lokal lalu mengunggah ke Fly.dev ...
echo.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0sync_idx_fly.ps1" -Interactive
echo.
pause
