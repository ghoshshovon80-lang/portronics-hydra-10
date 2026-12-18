<#
.SYNOPSIS
    Creates or updates the Desktop and Start Menu shortcuts for Portronics Hydra 10 RGB
    using the embedded multi-size DIB+PNG application icon.
#>
param(
    [switch]$Desktop = $true,
    [switch]$StartMenu
)

$Root = Split-Path -Parent $PSScriptRoot
$ExePath = Join-Path $Root "dist\PortronicsHydra10.exe"
$IconPath = Join-Path $Root "assets\app_icon.ico"
$Shell = New-Object -ComObject WScript.Shell

function Set-HydraShortcut([string]$LnkPath) {
    $sc = $Shell.CreateShortcut($LnkPath)
    if (Test-Path $ExePath) {
        $sc.TargetPath = $ExePath
        $sc.Arguments = ""
        $sc.WorkingDirectory = Split-Path -Parent $ExePath
        $sc.IconLocation = "$ExePath,0"
    } else {
        $pyw = (Get-Command pythonw.exe -ErrorAction SilentlyContinue).Source
        if (-not $pyw) { $pyw = "pythonw.exe" }
        $sc.TargetPath = $pyw
        $sc.Arguments = "`"$(Join-Path $Root 'gui_qt.py')`""
        $sc.WorkingDirectory = $Root
        $sc.IconLocation = "$IconPath,0"
    }
    $sc.Description = "Portronics Hydra 10 RGB Studio"
    $sc.Save()
    Write-Host "Updated shortcut: $LnkPath" -ForegroundColor Green
}

if ($Desktop) {
    $DeskPath = [Environment]::GetFolderPath("Desktop")
    Set-HydraShortcut (Join-Path $DeskPath "Portronics Hydra 10.lnk")
}

if ($StartMenu) {
    $ProgramsPath = [Environment]::GetFolderPath("Programs")
    Set-HydraShortcut (Join-Path $ProgramsPath "Portronics Hydra 10.lnk")
}
