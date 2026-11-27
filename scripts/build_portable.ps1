<#
Build a portable PhotoLibrary folder and ZIP.

Usage (from project root):
  powershell -ExecutionPolicy Bypass -File scripts\build_portable.ps1
  powershell -ExecutionPolicy Bypass -File scripts\build_portable.ps1 -SkipFrontend
#>
param(
    [switch]$SkipFrontend
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root '.venv\Scripts\python.exe'
if (-not (Test-Path $Python)) { throw "Virtualenv Python not found: $Python" }

if (-not $SkipFrontend) {
    Write-Host 'Building frontend...' -ForegroundColor Cyan
    Push-Location (Join-Path $Root 'frontend')
    try {
        npm run build
        if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed' }
    } finally {
        Pop-Location
    }
}

$Release = Join-Path $Root 'release'
$Work = Join-Path $Root 'build\pyinstaller'
if (Test-Path $Release) { Remove-Item -LiteralPath $Release -Recurse -Force }
if (Test-Path $Work) { Remove-Item -LiteralPath $Work -Recurse -Force }
New-Item -ItemType Directory -Force -Path $Release | Out-Null

Write-Host 'Packaging PhotoLibrary.exe ...' -ForegroundColor Cyan
Push-Location $Root
try {
    & $Python -m PyInstaller 'packaging\PhotoLibrary.spec' --noconfirm --clean --distpath $Release --workpath $Work
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller build failed' }
} finally {
    Pop-Location
}

$AppDir = Join-Path $Release 'PhotoLibrary'
if (-not (Test-Path (Join-Path $AppDir 'PhotoLibrary.exe'))) { throw 'PhotoLibrary.exe was not produced' }
Copy-Item -LiteralPath (Join-Path $Root 'packaging\PORTABLE_README.txt') -Destination (Join-Path $AppDir 'README-portable.txt') -Force

$Zip = Join-Path $Release 'PhotoLibrary-portable.zip'
if (Test-Path $Zip) { Remove-Item -LiteralPath $Zip -Force }
Compress-Archive -Path $AppDir -DestinationPath $Zip -CompressionLevel Optimal

Write-Host ''
Write-Host 'Build finished:' -ForegroundColor Green
Write-Host "  App folder: $AppDir"
Write-Host "  Portable ZIP: $Zip"
exit 0