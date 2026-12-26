@echo off
setlocal
cd /d "%~dp0"
python -m PyInstaller --noconfirm --clean --onefile --windowed --name LanDesk ^
  --icon assets\landesk.ico ^
  --add-data "assets;assets" ^
  --hidden-import PIL._tkinter_finder ^
  --hidden-import dxcam.processor._numpy_kernels ^
  --collect-all tkinterdnd2 ^
  --collect-all av ^
  landesk.py
if errorlevel 1 exit /b 1
echo Built: %cd%\dist\LanDesk.exe
endlocal
