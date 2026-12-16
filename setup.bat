@echo off
setlocal
cd /d "%~dp0"
title ProPresenter + AI setup

where python >nul 2>nul
if errorlevel 1 (
  echo Python isn't installed or isn't on PATH.
  echo Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH",
  echo then double-click setup.bat again.
  pause
  exit /b 1
)

python -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)"
if errorlevel 1 (
  echo Python 3.10 or newer is needed. Install a newer one from python.org.
  pause
  exit /b 1
)

echo Installing...
python -m pip install --quiet --upgrade pip
python -m pip install --quiet -e .
if errorlevel 1 (
  echo Install failed. Scroll up for the error.
  pause
  exit /b 1
)

python -m propresenter_mcp.configure
pause
