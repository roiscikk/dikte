# Dikte One-Line Silent Installer for Windows
# PowerShell: iwr -useb https://raw.githubusercontent.com/roiscikk/dikte/main/install.ps1 | iex
# CMD:        powershell -NoProfile -ExecutionPolicy Bypass -Command "iwr -useb https://raw.githubusercontent.com/roiscikk/dikte/main/install.ps1 | iex"

$ErrorActionPreference = "Stop"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$Repo = "roiscikk/dikte"
$ApiUrl = "https://api.github.com/repos/$Repo/releases/latest"

Write-Host ""
Write-Host "=========================================" -ForegroundColor Cyan
Write-Host "       Dikte - Silent Installer          " -ForegroundColor Cyan
Write-Host "=========================================" -ForegroundColor Cyan
Write-Host ""

$TempFile = $null

try {
    Write-Host "[1/4] Checking latest release on GitHub ($Repo)..." -ForegroundColor Yellow
    $Headers = @{
        "Accept"     = "application/vnd.github+json"
        "User-Agent" = "Dikte-Installer"
    }
    $Release = Invoke-RestMethod -Uri $ApiUrl -Headers $Headers -TimeoutSec 20
    $Tag = $Release.tag_name
    if (-not $Tag) {
        throw "Could not read latest release tag from GitHub."
    }

    $SetupAsset = $Release.assets | Where-Object { $_.name -match "(?i)setup.*\.exe$" } | Select-Object -First 1
    $PortableAsset = $Release.assets | Where-Object { $_.name -match "(?i)\.exe$" } | Select-Object -First 1

    if ($SetupAsset) {
        $Asset = $SetupAsset
        $IsSetup = $true
    } elseif ($PortableAsset) {
        $Asset = $PortableAsset
        $IsSetup = $false
    } else {
        throw "No Windows .exe asset found in release $Tag yet. If a build is currently running, wait a few minutes and retry: https://github.com/$Repo/actions"
    }

    $SizeMB = [math]::Round($Asset.size / 1MB, 1)
    Write-Host "      Found: $($Asset.name) ($SizeMB MB) [$Tag]" -ForegroundColor Green

    $TempFile = Join-Path $env:TEMP $Asset.name
    Write-Host "[2/4] Downloading $($Asset.name)..." -ForegroundColor Yellow
    $ProgressPreference = "SilentlyContinue"
    Invoke-WebRequest -Uri $Asset.browser_download_url -OutFile $TempFile -UseBasicParsing -TimeoutSec 300
    $ProgressPreference = "Continue"

    if (-not (Test-Path $TempFile) -or ((Get-Item $TempFile).Length -lt 100000)) {
        throw "Downloaded file is missing or corrupted."
    }
    Write-Host "      Download complete." -ForegroundColor Green

    if ($IsSetup) {
        Write-Host "[3/4] Installing silently in the background (no wizard window)..." -ForegroundColor Yellow
        $ArgsList = "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS /TASKS=startup"
        # Use .WaitForExit() instead of Start-Process -Wait so PowerShell 7 doesn't hang waiting for Dikte.exe!
        $Proc = Start-Process -FilePath $TempFile -ArgumentList $ArgsList -PassThru
        $Proc.WaitForExit()
        if ($Proc.ExitCode -ne 0) {
            throw "Silent installer exited with error code $($Proc.ExitCode)."
        }
        Write-Host "      Installed to $env:LOCALAPPDATA\Programs\Dikte" -ForegroundColor Green
    } else {
        Write-Host "[3/4] Installing portable Dikte.exe..." -ForegroundColor Yellow
        $InstallDir = Join-Path $env:LOCALAPPDATA "Programs\Dikte"
        New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null
        $TargetExe = Join-Path $InstallDir "Dikte.exe"
        Copy-Item -Path $TempFile -Destination $TargetExe -Force
        Start-Process -FilePath $TargetExe
        Write-Host "      Installed and launched $TargetExe" -ForegroundColor Green
    }

    Write-Host "[4/4] Cleaning up temporary files..." -ForegroundColor Yellow
    if ($TempFile -and (Test-Path $TempFile)) {
        Remove-Item -Path $TempFile -Force -ErrorAction SilentlyContinue
    }

    Write-Host ""
    Write-Host "=========================================" -ForegroundColor Green
    Write-Host "  Dikte $Tag kuruldu!                    " -ForegroundColor Green
    Write-Host "  Arka planda calisiyor (AltGr ile ac).  " -ForegroundColor Green
    Write-Host "=========================================" -ForegroundColor Green
    Write-Host ""
    Start-Sleep -Milliseconds 900
    exit 0
}
catch {
    Write-Host ""
    Write-Host "[ERROR] Installation failed!" -ForegroundColor Red
    Write-Host "Reason: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "Releases page: https://github.com/$Repo/releases" -ForegroundColor DarkGray
    Write-Host ""
    if ($TempFile -and (Test-Path $TempFile)) {
        Remove-Item -Path $TempFile -Force -ErrorAction SilentlyContinue
    }
    exit 1
}
