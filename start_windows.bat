@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    py -3.12 -m venv .venv 2>nul
    if errorlevel 1 py -3 -m venv .venv
    if errorlevel 1 (
        echo Python 3.10-3.12 not found. Install Python from python.org.
        pause
        exit /b 1
    )
)
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
  echo Error installing dependencies. Check internet and Python.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" stock_qc.py
if errorlevel 1 pause
