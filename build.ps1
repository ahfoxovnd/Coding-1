# build.ps1 - Windows build script for TFT-Augment-Overlay
# Mirrors the build steps of .github/workflows/build-exe.yml so that build options,
# icon, bundled data files and test steps can be changed here instead of in the workflow.
#
# Usage:
#   pwsh build.ps1                       # BuildNumber = "build-<GITHUB_RUN_NUMBER>" or "build-local"
#   pwsh build.ps1 -BuildNumber build-7  # explicit BuildNumber

param(
    [string]$BuildNumber = ""
)

$ErrorActionPreference = "Stop"

$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"

if (-not $BuildNumber) {
    if ($env:GITHUB_RUN_NUMBER) {
        $BuildNumber = "build-$($env:GITHUB_RUN_NUMBER)"
    } else {
        $BuildNumber = "build-local"
    }
}

function Invoke-Checked {
    param(
        [Parameter(Mandatory = $true)][string]$Label,
        [Parameter(Mandatory = $true)][string]$FilePath,
        [string[]]$Arguments = @()
    )
    Write-Host "==> $Label"
    & $FilePath @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$Label failed (exit code $LASTEXITCODE)"
    }
}

Write-Host "==> BuildNumber: $BuildNumber"

# Step 1: Install dependencies
Invoke-Checked -Label "Install dependencies: upgrade pip" -FilePath "python" -Arguments @("-m", "pip", "install", "--upgrade", "pip")
Invoke-Checked -Label "Install dependencies: requirements + pyinstaller" -FilePath "pip" -Arguments @("install", "-r", "requirements.txt", "pyinstaller")

# Step 2: Run scoring tests
Invoke-Checked -Label "Run scoring tests" -FilePath "python" -Arguments @("test_scoring.py")

# Step 3: Build exe
Invoke-Checked -Label "Generate icon" -FilePath "python" -Arguments @("make_icon.py")
Invoke-Checked -Label "Build exe with PyInstaller" -FilePath "pyinstaller" -Arguments @(
    "--onefile",
    "--windowed",
    "--name", "TFT-Augment-Overlay",
    "--icon", "icon.ico",
    "--add-data", "patch_data.json;.",
    "--add-data", "config.json;.",
    "--add-data", "tier_data.json;.",
    "main.py"
)

# Step 4: Bundle Tesseract OCR with Korean data
Invoke-Checked -Label "Install Tesseract OCR" -FilePath "choco" -Arguments @("install", "tesseract", "-y", "--no-progress")

$src = "C:\Program Files\Tesseract-OCR"
if (-not (Test-Path $src)) { throw "Tesseract install folder not found" }

if (Test-Path -LiteralPath "package") { Remove-Item -LiteralPath "package" -Recurse -Force }
if (Test-Path -LiteralPath "TFT-Augment-Overlay.zip") { Remove-Item -LiteralPath "TFT-Augment-Overlay.zip" -Force }
New-Item -ItemType Directory -Force -Path "package" | Out-Null

Copy-Item "dist\TFT-Augment-Overlay.exe" "package\" -Force
Copy-Item $src "package\tesseract" -Recurse -Force

$kor = "package\tesseract\tessdata\kor.traineddata"
if (-not (Test-Path $kor)) {
    Invoke-WebRequest -Uri "https://github.com/tesseract-ocr/tessdata_fast/raw/main/kor.traineddata" -OutFile $kor
}

Copy-Item "README.md" "package\" -Force
Copy-Item "patch_data.json" "package\" -Force
$BuildNumber | Set-Content "package\version.txt"

Compress-Archive -Path "package\*" -DestinationPath "TFT-Augment-Overlay.zip" -Force

# Report the produced zip
$zipPath = "TFT-Augment-Overlay.zip"
if (-not (Test-Path -LiteralPath $zipPath)) { throw "Output zip not found: $zipPath" }
$zip = Get-Item -LiteralPath $zipPath
Write-Host "Created $($zip.FullName) ($($zip.Length) bytes) [$BuildNumber]"
