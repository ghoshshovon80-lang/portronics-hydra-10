@echo off
setlocal
for %%I in ("%~dp0..") do set "ROOT=%%~fI"
cd /d "%ROOT%"

if exist "%LOCALAPPDATA%\Programs\Python\Python315\pythonw.exe" (
    start "" "%LOCALAPPDATA%\Programs\Python\Python315\pythonw.exe" "%ROOT%\gui_qt.py"
    exit /b 0
)
if exist "%LOCALAPPDATA%\Programs\Python\Python312\pythonw.exe" (
    start "" "%LOCALAPPDATA%\Programs\Python\Python312\pythonw.exe" "%ROOT%\gui_qt.py"
    exit /b 0
)
where pythonw >nul 2>&1
if %errorlevel%==0 (
    start "" pythonw "%ROOT%\gui_qt.py"
    exit /b 0
)
start "" pyw "%ROOT%\gui_qt.py"
