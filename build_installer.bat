@echo off
REM ==================================================================
REM  Builds the Windows INSTALLER:  installer\MangroveTool_Setup_v1.0.exe
REM
REM  Needs (once, on your PC):
REM    1. Python 3.10 - 3.12   (tick "Add Python to PATH")
REM    2. Inno Setup 6          https://jrsoftware.org/isdl.php  (free)
REM
REM  Send the client ONLY the file in the "installer" folder.
REM ==================================================================
cd /d "%~dp0"

echo.
echo [1/2] Building the program (PyInstaller) ...
echo.
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
pyinstaller --noconfirm --windowed --name MangroveTool ^
  --icon app.ico ^
  --add-data "logo.png;." ^
  --add-data "logo_small.png;." ^
  --add-data "app_icon.png;." ^
  --add-data "app.ico;." ^
  --collect-all rasterio ^
  --hidden-import openpyxl ^
  --hidden-import mangrove_carbon ^
  --hidden-import matplotlib.backends.backend_tkagg ^
  --hidden-import matplotlib.backends.backend_pdf ^
  mangrove_gui.py
if not exist "dist\MangroveTool\MangroveTool.exe" (
  echo.
  echo  ERROR: the program was not built. Scroll up to see the error.
  pause
  exit /b 1
)

echo.
echo [2/2] Building the installer (Inno Setup) ...
echo.
set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" (
  echo.
  echo  ERROR: Inno Setup 6 is not installed.
  echo  Download it free from  https://jrsoftware.org/isdl.php
  echo  install it, then run this file again.
  pause
  exit /b 1
)
if exist installer rmdir /s /q installer
"%ISCC%" installer.iss
if not exist "installer\MangroveTool_Setup_v1.0.exe" (
  echo.
  echo  ERROR: the installer was not created. Scroll up to see the error.
  pause
  exit /b 1
)

echo.
echo ==================================================================
echo  DONE.  Send the client this ONE file:
echo     installer\MangroveTool_Setup_v1.0.exe
echo ==================================================================
explorer installer
pause
