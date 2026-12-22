@echo off
rem TFT Augment Overlay update repair.
rem Use this only when the automatic patch check keeps failing.
rem Downloads the latest release zip, verifies SHA-256, extracts it
rem over this folder and starts the overlay again.
rem Every step is logged to repair_log.txt next to this file.
setlocal
cd /d "%~dp0"
echo Closing the overlay if it is running...
taskkill /IM TFT-Augment-Overlay.exe /F >nul 2>&1
timeout /t 2 /nobreak >nul
echo Downloading the latest release...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; $step='start'; $log=Join-Path (Get-Location) 'repair_log.txt'; function Log($m){ $line='['+(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')+'] '+$m; Add-Content -LiteralPath $log -Value $line -Encoding UTF8; Write-Host $m }; try { Log 'repair start'; $step='query release'; $r=Invoke-RestMethod 'https://api.github.com/repos/ahfoxovnd/Coding-1/releases/latest' -Headers @{'User-Agent'='TFT-Augment-Overlay'}; $a=$r.assets | Where-Object { $_.name -eq 'TFT-Augment-Overlay.zip' } | Select-Object -First 1; if (-not $a) { throw 'release zip not found' }; Log ('latest '+$r.tag_name); $step='download'; $zip=Join-Path (Get-Location) '_repair_new.zip'; if (Test-Path -LiteralPath $zip) { Remove-Item -LiteralPath $zip -Force }; Invoke-WebRequest -UseBasicParsing -Uri $a.browser_download_url -OutFile $zip; Log ('downloaded '+(Get-Item -LiteralPath $zip).Length+' bytes'); $step='verify sha256'; $h=(Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLowerInvariant(); $d=([string]$a.digest -replace '^sha256:','').ToLowerInvariant(); if (-not $d) { throw 'release digest missing' }; if ($h -ne $d) { throw 'SHA-256 mismatch' }; Log 'sha256 ok'; $step='extract'; Add-Type -AssemblyName System.IO.Compression.FileSystem; $tmp=Join-Path (Get-Location) ('_repair_tmp_'+(Get-Date -Format 'yyyyMMddHHmmss')); [System.IO.Compression.ZipFile]::ExtractToDirectory($zip,$tmp); Log ('extracted to '+$tmp); $step='copy'; robocopy $tmp (Get-Location).Path /E /XF 'TFT-Update-Repair.bat' '_repair_new.zip' 'repair_log.txt' /XD '_update' '_update_backup' /R:3 /W:2 /NFL /NDL /NJH /NJS | Out-Null; if ($LASTEXITCODE -ge 8) { throw ('robocopy failed code '+$LASTEXITCODE) }; Log 'copy ok'; $step='cleanup'; Remove-Item -LiteralPath $tmp -Recurse -Force; Remove-Item -LiteralPath $zip -Force; Log ('patched to '+$r.tag_name) } catch { Log ('Repair failed at step ['+$step+']: '+$_.Exception.Message); exit 1 }"
if errorlevel 1 (
  echo.
  echo Repair failed. See repair_log.txt in this folder.
  pause
  exit /b 1
)
echo Starting the overlay...
start "" "TFT-Augment-Overlay.exe"
endlocal
