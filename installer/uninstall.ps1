<#
PhotoLibrary uninstaller. Removes program files, shortcuts and the registry
entry. The photo library data is kept unless -RemoveData is given.
#>
param(
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA 'Programs\PhotoLibrary'),
    [switch]$RemoveData,
    [switch]$Silent
)

$ErrorActionPreference = 'Stop'

if (-not $Silent) {
    $answer = Read-Host 'Uninstall PhotoLibrary? (y/N)'
    if ($answer -notin @('y', 'Y')) { Write-Host 'Cancelled'; exit 0 }
}

$StartMenu = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\PhotoLibrary.lnk'
$Desktop = Join-Path ([Environment]::GetFolderPath('Desktop')) 'PhotoLibrary.lnk'
foreach ($link in @($StartMenu, $Desktop)) {
    if (Test-Path $link) { Remove-Item -LiteralPath $link -Force }
}

Remove-Item -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\PhotoLibrary' -Recurse -Force -ErrorAction SilentlyContinue

$marker = Join-Path $InstallDir 'datadir.txt'
$customData = if (Test-Path $marker) { (Get-Content -LiteralPath $marker -Raw).Trim() } else { '' }
if (Test-Path $InstallDir) { Remove-Item -LiteralPath $InstallDir -Recurse -Force }

$defaultData = Join-Path $env:LOCALAPPDATA 'PhotoLibrary'
$dataKept = @()
foreach ($candidate in @($customData, $defaultData)) {
    if ($candidate -and (Test-Path $candidate)) {
        if ($RemoveData) { Remove-Item -LiteralPath $candidate -Recurse -Force }
        else { $dataKept += $candidate }
    }
}

Write-Host 'PhotoLibrary uninstalled.' -ForegroundColor Green
if ($dataKept.Count -gt 0) {
    Write-Host 'Your photo library data was kept here:'
    $dataKept | ForEach-Object { Write-Host "  $_" }
}
