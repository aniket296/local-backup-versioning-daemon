@echo off
setlocal enabledelayedexpansion

cd /d "%~dp0\.."

if not exist ".venv\Scripts\python.exe" (
    echo [Error] Virtual environment .venv not found. Run run_local.bat or create .venv first.
    exit /b 1
)

call ".venv\Scripts\activate.bat"

echo [1/3] Running automated unit test suite...
pytest -v
if errorlevel 1 (
    echo [Error] Unit tests failed. Aborting executable build.
    exit /b 1
)

echo [2/3] Generating multi-resolution Windows icon...
python scripts\generate_icon.py
if errorlevel 1 (
    echo [Error] Icon generation failed.
    exit /b 1
)

echo [3/3] Building standalone LocalBackupDaemon.exe via PyInstaller...
pyinstaller --clean --noconfirm build_windows.spec
if errorlevel 1 (
    echo [Error] PyInstaller build failed.
    exit /b 1
)

if not exist "dist\LocalBackupDaemon.exe" (
    echo [Error] Expected output dist\LocalBackupDaemon.exe was not created.
    exit /b 1
)

echo [Success] Standalone executable built: dist\LocalBackupDaemon.exe
endlocal
exit /b 0
