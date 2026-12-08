@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo First run: creating the Python environment...
  py -3 -m venv .venv 2>nul || python -m venv .venv
  if not exist .venv\Scripts\python.exe (
    echo Could not create the environment. Install Python 3.10 or newer from python.org and try again.
    pause
    exit /b 1
  )
)
.venv\Scripts\python -c "import PySide6, telethon, openpyxl, qrcode" 2>nul
if errorlevel 1 (
  echo Installing Python packages...
  .venv\Scripts\python -m pip install -r requirements.txt
  if errorlevel 1 (
    echo.
    echo Package install failed. Check your internet connection and run this file again.
    pause
    exit /b 1
  )
)
start "" .venv\Scripts\pythonw.exe main.py
