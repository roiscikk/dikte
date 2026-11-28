# Local Release Builder & Publisher for Dikte (Nuitka + Inno Setup + gh CLI)
# Usage: .\release_local.ps1

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$Py = ".\.venv\Scripts\python.exe"
$Version = (& $Py -c "import version; print(version.APP_VERSION)").Trim()
$Tag = "v$Version"

Write-Host "Building Dikte $Tag locally..." -ForegroundColor Cyan

# 1. Build Nuitka standalone (for Setup) + portable onefile
& $Py build_nuitka.py
if ($LASTEXITCODE -ne 0) { throw "Nuitka build failed!" }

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
$PortableExe = "dist\Dikte_Portable_v$Version.exe"

if (-not (Test-Path $SetupExe)) { throw "Missing $SetupExe" }
if (-not (Test-Path $PortableExe)) { throw "Missing $PortableExe" }

# 3. Publish / update GitHub Release directly via gh CLI
Write-Host "Publishing GitHub Release $Tag..." -ForegroundColor Cyan
$existing = gh release view $Tag 2>$null
if ($LASTEXITCODE -eq 0) {
    gh release upload $Tag $SetupExe $PortableExe --clobber
} else {
    gh release create $Tag $SetupExe $PortableExe --title "Dikte $Tag" --generate-notes
}

Write-Host ""
Write-Host "DONE! Published $Tag with:" -ForegroundColor Green
Write-Host "  - $SetupExe" -ForegroundColor Green
Write-Host "  - $PortableExe" -ForegroundColor Green
