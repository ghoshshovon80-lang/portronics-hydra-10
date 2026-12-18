@echo off
setlocal
for %%I in ("%~dp0..") do set "ROOT=%%~fI"
cd /d "%ROOT%"

echo [0/3] Closing any running PortronicsHydra10.exe instance...
taskkill /IM PortronicsHydra10.exe /T /F >nul 2>&1

echo [1/3] Generating multi-size DIB+PNG Windows icon...
python tools\generate_icon.py
if errorlevel 1 exit /b 1

echo [2/3] Building PortronicsHydra10.exe via PyInstaller spec...
python -m PyInstaller --noconfirm --clean PortronicsHydra10.spec
if errorlevel 1 exit /b 1

echo [3/3] Updating shortcut and refreshing Shell icon cache...
powershell -NoProfile -ExecutionPolicy Bypass -File tools\create_shortcut.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File tools\refresh_icon_cache.ps1

echo.
echo Build complete: %ROOT%\dist\PortronicsHydra10.exe
