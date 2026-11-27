<#
PhotoLibrary installer (per-user, no admin required).

Copies the app into the user's programs folder, creates Start Menu / Desktop
shortcuts, registers an uninstall entry, and keeps the photo library data in
%LOCALAPPDATA%\PhotoLibrary (or a custom -DataDir).

Usage:
  powershell -ExecutionPolicy Bypass -File install.ps1
  powershell -ExecutionPolicy Bypass -File install.ps1 -InstallDir D:\Apps\PhotoLibrary -NoDesktopShortcut
#>
param(
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA 'Programs\PhotoLibrary'),
    [string]$DataDir = '',
    [switch]$NoShortcuts,
    [switch]$NoDesktopShortcut,
    [switch]$NoRegistry
)

$ErrorActionPreference = 'Stop'
$Source = Join-Path $PSScriptRoot 'PhotoLibrary'
if (-not (Test-Path (Join-Path $Source 'PhotoLibrary.exe'))) {
    throw "App files not found: $Source\PhotoLibrary.exe (extract the full package first)"
}

Write-Host 'Installing PhotoLibrary ...' -ForegroundColor Cyan
New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
Get-ChildItem -LiteralPath $Source -Force | ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination $InstallDir -Recurse -Force }
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'uninstall.ps1') -Destination $InstallDir -Force
if (Test-Path (Join-Path $PSScriptRoot 'README.txt')) { Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'README.txt') -Destination $InstallDir -Force }

Set-Content -LiteralPath (Join-Path $InstallDir 'installed.flag') -Value 'installed' -Encoding ascii
if ($DataDir) {
    New-Item -ItemType Directory -Force -Path $DataDir | Out-Null
    Set-Content -LiteralPath (Join-Path $InstallDir 'datadir.txt') -Value $DataDir -Encoding utf8
}

$Exe = Join-Path $InstallDir 'PhotoLibrary.exe'
$Shell = New-Object -ComObject WScript.Shell
if (-not $NoShortcuts) {
    $StartMenu = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs'
    New-Item -ItemType Directory -Force -Path $StartMenu | Out-Null
    $Shortcut = $Shell.CreateShortcut((Join-Path $StartMenu 'PhotoLibrary.lnk'))
    $Shortcut.TargetPath = $Exe
    $Shortcut.WorkingDirectory = $InstallDir
    $Shortcut.Description = 'PhotoLibrary local photo library'
    $Shortcut.Save()
    Write-Host 'Start Menu shortcut created' -ForegroundColor Green
}
if (-not $NoShortcuts -and -not $NoDesktopShortcut) {
    $Desktop = [Environment]::GetFolderPath('Desktop')
    $Shortcut = $Shell.CreateShortcut((Join-Path $Desktop 'PhotoLibrary.lnk'))
    $Shortcut.TargetPath = $Exe
    $Shortcut.WorkingDirectory = $InstallDir
    $Shortcut.Description = 'PhotoLibrary local photo library'
    $Shortcut.Save()
    Write-Host 'Desktop shortcut created' -ForegroundColor Green
}

if (-not $NoRegistry) {
    $Key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\PhotoLibrary'
    New-Item -Path $Key -Force | Out-Null
    Set-ItemProperty -Path $Key -Name DisplayName -Value 'PhotoLibrary'
    Set-ItemProperty -Path $Key -Name DisplayVersion -Value '0.1.0'
    Set-ItemProperty -Path $Key -Name Publisher -Value 'PhotoLibrary'
    Set-ItemProperty -Path $Key -Name InstallLocation -Value $InstallDir
    Set-ItemProperty -Path $Key -Name DisplayIcon -Value $Exe
    $Uninstall = Join-Path $InstallDir 'uninstall.ps1'
    Set-ItemProperty -Path $Key -Name UninstallString -Value ('powershell -ExecutionPolicy Bypass -File "' + $Uninstall + '"')
    Set-ItemProperty -Path $Key -Name QuietUninstallString -Value ('powershell -ExecutionPolicy Bypass -File "' + $Uninstall + '" -Silent')
}

Write-Host ''
Write-Host 'Install finished:' -ForegroundColor Green
Write-Host "  App folder:  $InstallDir"
if ($DataDir) { Write-Host "  Data folder: $DataDir" } else { Write-Host "  Data folder: $env:LOCALAPPDATA\PhotoLibrary" }
Write-Host '  Launch PhotoLibrary from the Start Menu or desktop shortcut.'