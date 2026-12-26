@echo off
setlocal
cd /d "%~dp0"
python -m PyInstaller --noconfirm --clean --onefile --windowed --name LanDesk ^
  --icon assets\landesk.ico ^
  --add-data "assets;assets" ^
  --add-data "landesk_core/vigem;landesk_core/vigem" ^
  --hidden-import PIL._tkinter_finder ^
  --hidden-import dxcam.processor._numpy_kernels ^
  --hidden-import win32clipboard ^
  --hidden-import win32api ^
  --hidden-import win32con ^
  --collect-all tkinterdnd2 ^
  --collect-all av ^
  --collect-all soundcard ^
  --collect-all qrcode ^
  landesk.py
if errorlevel 1 exit /b 1
echo Built: %cd%\dist\LanDesk.exe
endlocal
