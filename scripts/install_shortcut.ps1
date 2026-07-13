<#
  Creates a "Flujo" shortcut on the Desktop that launches the app windowless
  (tray icon + control panel, no console).

  Usage:
    powershell -ExecutionPolicy Bypass -File scripts\install_shortcut.ps1
    ...\install_shortcut.ps1 -StartOnLogin      # also launch Flujo when you sign in
    ...\install_shortcut.ps1 -Remove            # remove both shortcuts
#>
param(
  [switch]$StartOnLogin,
  [switch]$Remove
)

$ErrorActionPreference = "Stop"
$repo    = Split-Path -Parent $PSScriptRoot
$pythonw = Join-Path $repo ".venv\Scripts\pythonw.exe"
$icon    = Join-Path $repo "assets\flujo.ico"
$desktop = [Environment]::GetFolderPath("Desktop")
$startup = [Environment]::GetFolderPath("Startup")
$deskLnk = Join-Path $desktop "Flujo.lnk"
$autoLnk = Join-Path $startup "Flujo.lnk"

function New-Shortcut($path) {
  $sh = New-Object -ComObject WScript.Shell
  $sc = $sh.CreateShortcut($path)
  $sc.TargetPath       = $pythonw
  $sc.Arguments        = "-m flujo"
  $sc.WorkingDirectory = $repo
  if (Test-Path $icon) { $sc.IconLocation = $icon }
  $sc.Description      = "Flujo - local voice dictation"
  $sc.Save()
}

if ($Remove) {
  Remove-Item $deskLnk, $autoLnk -Force -ErrorAction SilentlyContinue
  Write-Host "[flujo] Shortcuts removed."
  return
}

if (-not (Test-Path $pythonw)) {
  Write-Host "[flujo] .venv not found. Run scripts\setup.bat first." -ForegroundColor Yellow
  exit 1
}

New-Shortcut $deskLnk
Write-Host "[flujo] Desktop shortcut created: $deskLnk"

if ($StartOnLogin) {
  New-Shortcut $autoLnk
  Write-Host "[flujo] Will start automatically when you sign in."
} else {
  Write-Host "[flujo] Tip: add -StartOnLogin to also launch Flujo at sign-in."
}
