@echo off
setlocal
for %%I in ("%~dp0..") do set "ROOT=%%~fI"
cd /d "%ROOT%"

python -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name PortronicsHydra10 ^
  --icon assets\app_icon.ico ^
  --add-data "assets;assets" ^
  --add-binary "hidapi.dll;." ^
  --hidden-import hid ^
  --hidden-import PIL.ImageGrab ^
  --hidden-import numpy ^
  --collect-all hid ^
  --collect-all soundcard ^
  --exclude-module PySide6.QtWebEngineCore ^
  --exclude-module PySide6.QtWebEngineWidgets ^
  --exclude-module PySide6.QtWebEngineQuick ^
  --exclude-module PySide6.QtPdf ^
  --exclude-module PySide6.Qt3DCore ^
  --exclude-module PySide6.QtQuick ^
  gui_qt.py
