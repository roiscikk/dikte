# Fast Local Release Builder & Publisher for Dikte (PyInstaller + Inno Setup + gh CLI)
# Usage: .\release_local.ps1

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$Py = ".\.venv\Scripts\python.exe"
$Version = (& $Py -c "import version; print(version.APP_VERSION)").Trim()
$Tag = "v$Version"

Write-Host "Building Dikte $Tag locally (PyInstaller -> Inno Setup)..." -ForegroundColor Cyan

# 1. Fast PyInstaller onedir build (~20s)
& $Py build_pyinstaller.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed!" }

# 2. Find Inno Setup ISCC.exe
$Iscc = @(
    "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    "C:\Program Files\Inno Setup 6\ISCC.exe",
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1

if (-not $Iscc) {
    throw "Inno Setup 6 (ISCC.exe) not found! Install via: winget install JRSoftware.InnoSetup"
}

Write-Host "Compiling Windows Setup installer ($Tag)..." -ForegroundColor Cyan
& $Iscc "/DAppVersion=$Version" "installer\dikte_setup.iss"
if ($LASTEXITCODE -ne 0) { throw "Inno Setup build failed!" }

$SetupExe = "dist\Dikte_Setup_v$Version.exe"
if (-not (Test-Path $SetupExe)) { throw "Missing $SetupExe" }
$SizeMB = [math]::Round((Get-Item $SetupExe).Length / 1MB, 1)
Write-Host "Setup ready: $SetupExe ($SizeMB MB)" -ForegroundColor Green

# 3. Publish / update GitHub Release directly via gh CLI
Write-Host "Publishing GitHub Release $Tag..." -ForegroundColor Cyan
$ErrorActionPreference = "Continue"
gh release view $Tag *> $null
$exists = ($LASTEXITCODE -eq 0)
$ErrorActionPreference = "Stop"

if ($exists) {
    gh release upload $Tag $SetupExe --clobber
} else {
    gh release create $Tag $SetupExe --title "Dikte $Tag" --generate-notes
}

Write-Host ""
Write-Host "DONE! Published $Tag -> https://github.com/roiscikk/dikte/releases/tag/$Tag" -ForegroundColor Green
