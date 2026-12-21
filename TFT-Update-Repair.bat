@echo off
rem TFT Augment Overlay update repair.
rem Use this only when the automatic patch check keeps failing.
rem It downloads the latest release zip from GitHub, verifies its
rem SHA-256 against the release digest, extracts it over this folder,
rem and starts the overlay again.
setlocal
cd /d "%~dp0"
echo Closing the overlay if it is running...
taskkill /IM TFT-Augment-Overlay.exe /F >nul 2>&1
timeout /t 1 /nobreak >nul
echo Downloading the latest release...
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { $r = Invoke-RestMethod 'https://api.github.com/repos/ahfoxovnd/Coding-1/releases/latest' -Headers @{'User-Agent'='TFT-Augment-Overlay'}; $a = $r.assets | Where-Object { $_.name -eq 'TFT-Augment-Overlay.zip' } | Select-Object -First 1; if (-not $a) { throw 'release zip not found' }; Invoke-WebRequest $a.browser_download_url -OutFile '_repair.zip'; $h = (Get-FileHash '_repair.zip' -Algorithm SHA256).Hash.ToLower(); $d = ($a.digest -replace '^sha256:', '').ToLower(); if ($h -ne $d) { throw 'SHA-256 mismatch' }; if (Test-Path '_repair_tmp') { Remove-Item '_repair_tmp' -Recurse -Force }; Expand-Archive '_repair.zip' -DestinationPath '_repair_tmp' -Force; robocopy '_repair_tmp' '.' /E /XF 'TFT-Update-Repair.bat' /NFL /NDL /NJH /NJS >nul; if ($LASTEXITCODE -ge 8) { throw 'copy failed' }; Remove-Item '_repair_tmp' -Recurse -Force; Remove-Item '_repair.zip' -Force; Write-Host ('Patched to ' + $r.tag_name) } catch { Write-Host ('Repair failed: ' + $_.Exception.Message); exit 1 }"
if errorlevel 1 (
  echo.
  echo Repair failed. Check the network and run this file again.
  pause
  exit /b 1
)
echo Starting the overlay...
start "" "TFT-Augment-Overlay.exe"
endlocal
