<#
.SYNOPSIS
    Creates a Python virtual environment, installs dependencies, and builds
    the standalone dist\YodeckPhotoPrep.exe using PyInstaller.
#>

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

function Find-Python {
    foreach ($candidate in @("py", "python", "python3")) {
        $cmd = Get-Command $candidate -ErrorAction SilentlyContinue
        if ($cmd) {
            try {
                if ($candidate -eq "py") {
                    & py -3 --version 2>$null | Out-Null
                    if ($LASTEXITCODE -eq 0) { return @{ Exe = "py"; Args = @("-3") } }
                } else {
                    & $candidate --version 2>$null | Out-Null
                    if ($LASTEXITCODE -eq 0) { return @{ Exe = $candidate; Args = @() } }
                }
            } catch {
                continue
            }
        }
    }
    $knownPaths = Get-ChildItem "$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe" -ErrorAction SilentlyContinue |
        Sort-Object FullName -Descending
    foreach ($p in $knownPaths) {
        return @{ Exe = $p.FullName; Args = @() }
    }
    throw "Python 3.11+ was not found on PATH. Please install Python 3.11+ from python.org."
}

$py = Find-Python
$venvDir = Join-Path $PSScriptRoot ".venv"
$venvPython = Join-Path $venvDir "Scripts\python.exe"

if (-not (Test-Path $venvPython)) {
    Write-Host "Creating virtual environment in $venvDir..." -ForegroundColor Cyan
    $venvArgs = $py.Args + @("-m", "venv", $venvDir)
    & $py.Exe @venvArgs
}

Write-Host "Upgrading pip and installing dependencies..." -ForegroundColor Cyan
& $venvPython -m pip install --upgrade pip
& $venvPython -m pip install -r requirements.txt

Write-Host "Running pytest verification..." -ForegroundColor Cyan
& $venvPython -m pytest -v

Write-Host "Building standalone YodeckPhotoPrep.exe with PyInstaller..." -ForegroundColor Cyan
& $venvPython -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --windowed `
    --name "YodeckPhotoPrep" `
    --collect-all customtkinter `
    --collect-all pillow_heif `
    main.py

$exePath = Join-Path $PSScriptRoot "dist\YodeckPhotoPrep.exe"
if (-not (Test-Path $exePath)) {
    throw "Build completed but $exePath was not found."
}

$sizeMB = [math]::Round((Get-Item $exePath).Length / 1MB, 2)
Write-Host "`nBuild succeeded! Output: $exePath ($sizeMB MB)" -ForegroundColor Green
