@echo off
REM ============================================================
REM  StockSalimata - compilation locale (Windows 10 / 11, 64 bits)
REM  Prerequis : Python 3.10+ 64 bits (python.org, "Add Python to PATH")
REM  Facultatif : Inno Setup 6 (jrsoftware.org) pour creer l'installateur
REM  Placez google_config.json et licence_secret.py dans ce dossier
REM  (ils ne doivent JAMAIS etre publies sur GitHub).
REM ============================================================
cd /d "%~dp0"
python -c "import struct,sys; sys.exit(0 if struct.calcsize('P')*8==64 else 1)"
if errorlevel 1 (
  echo ERREUR : Python 64 bits est requis.
  pause
  exit /b 1
)
python -m pip install --upgrade pip
python -m pip install -r requirements.txt pyinstaller pytest
python -m pytest -q tests
if errorlevel 1 (
  echo ERREUR : des tests ont echoue, compilation arretee.
  pause
  exit /b 1
)
if not exist google_config.json echo ATTENTION : google_config.json absent, la connexion Google sera desactivee.
if not exist licence_secret.py echo ATTENTION : licence_secret.py absent, version SANS licence (developpement).
if not exist icon.ico python -c "from PIL import Image; Image.open('../icon-512.png').convert('RGBA').save('icon.ico', sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])"
set EXTRA=
if exist google_config.json set EXTRA=--add-data "google_config.json;."
python -m PyInstaller --noconfirm --clean --onedir --windowed --name StockSalimata --icon icon.ico --add-data "icon.ico;." %EXTRA% salimata_stock.py
if errorlevel 1 (
  echo ERREUR pendant la creation de l'exe.
  pause
  exit /b 1
)
for /f %%v in ('python -c "import config;print(config.VERSION)"') do set VERSION=%%v
set ISCC="%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if exist %ISCC% (
  %ISCC% /DMyAppVersion=%VERSION% installer.iss
  echo.
  echo Termine : Output\StockSalimata_Setup_%VERSION%.exe
) else (
  echo.
  echo Termine : dist\StockSalimata\StockSalimata.exe
  echo (Installez Inno Setup 6 pour obtenir aussi l'installateur.)
)
pause
