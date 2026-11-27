<#
Build the per-user installer package.

1. Rebuilds the portable app (PyInstaller) unless -SkipPortable.
2. Assembles release\PhotoLibrary-Setup\ with the app + install/uninstall scripts.
3. Produces release\PhotoLibrary-Setup.zip.

Usage:
  powershell -ExecutionPolicy Bypass -File scripts\build_installer.ps1
#>
param(
    [switch]$SkipPortable
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot

if (-not $SkipPortable) {
    & (Join-Path $PSScriptRoot 'build_portable.ps1') -SkipFrontend
}

$Portable = Join-Path $Root 'release\PhotoLibrary'
if (-not (Test-Path (Join-Path $Portable 'PhotoLibrary.exe'))) { throw 'Portable build missing' }

$Setup = Join-Path $Root 'release\PhotoLibrary-Setup'
if (Test-Path $Setup) { Remove-Item -LiteralPath $Setup -Recurse -Force }
New-Item -ItemType Directory -Force -Path $Setup | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $Setup 'PhotoLibrary') | Out-Null
Get-ChildItem -LiteralPath $Portable -Force | ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $Setup 'PhotoLibrary') -Recurse -Force }
Get-ChildItem -LiteralPath (Join-Path $Root 'installer') -Force | ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination $Setup -Recurse -Force }

$Zip = Join-Path $Root 'release\PhotoLibrary-Setup.zip'
if (Test-Path $Zip) { Remove-Item -LiteralPath $Zip -Force }
Compress-Archive -Path (Join-Path $Setup '*') -DestinationPath $Zip -CompressionLevel Optimal

Write-Host ''
Write-Host 'Installer package ready:' -ForegroundColor Green
Write-Host "  Setup folder: $Setup"
Write-Host "  Setup ZIP:    $Zip"