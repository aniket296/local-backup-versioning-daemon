@echo off
setlocal enabledelayedexpansion

cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [Setup] Creating Python virtual environment in .venv...
    python -m venv .venv
    if errorlevel 1 (
        echo [Error] Failed to create .venv. Ensure Python 3.11+ is installed and on PATH.
        pause
        exit /b 1
    )
    echo [Setup] Installing runtime dependencies...
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo [Error] Failed to install dependencies from requirements.txt.
        pause
        exit /b 1
    )
)

if not exist "assets\app_icon.ico" (
    echo [Setup] Generating application icon asset...
    ".venv\Scripts\python.exe" scripts\generate_icon.py
    if errorlevel 1 (
        echo [Error] Failed to generate assets\app_icon.ico.
        pause
        exit /b 1
    )
)

echo [Launch] Starting Automated Local Backup ^& Versioning Daemon...
".venv\Scripts\python.exe" -m src.main
endlocal
