<#
.SYNOPSIS
    Safely refreshes the Windows 10/11 Shell icon cache after installing or rebuilding PortronicsHydra10.exe.
#>
param(
    [switch]$RestartExplorer
)

Write-Host "Refreshing Windows Shell icon notifications..." -ForegroundColor Cyan
if (Get-Command ie4uinit.exe -ErrorAction SilentlyContinue) {
    Start-Process -FilePath "ie4uinit.exe" -ArgumentList "-show" -NoNewWindow -ErrorAction SilentlyContinue
}

# Notify Shell of association / icon changes via SHChangeNotify(SHCNE_ASSOCCHANGED)
Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public static class ShellNotify {
    [DllImport("shell32.dll")]
    public static extern void SHChangeNotify(int wEventId, int uFlags, IntPtr dwItem1, IntPtr dwItem2);
}
"@ -ErrorAction SilentlyContinue
if ([System.Management.Automation.PSTypeName]'ShellNotify'.Type) {
    [ShellNotify]::SHChangeNotify(0x08000000, 0x0000, [IntPtr]::Zero, [IntPtr]::Zero)
}

if ($RestartExplorer) {
    Write-Host "Clearing Explorer iconcache_*.db files and restarting Explorer..." -ForegroundColor Yellow
    $cacheDir = Join-Path $env:LOCALAPPDATA "Microsoft\Windows\Explorer"
    Stop-Process -Name explorer -Force -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 600
    Get-ChildItem -Path $cacheDir -Filter "iconcache_*.db" -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue
    Start-Process explorer.exe
} else {
    Write-Host "Done. If a shortcut still shows an old cached icon, re-run with -RestartExplorer." -ForegroundColor Green
}
