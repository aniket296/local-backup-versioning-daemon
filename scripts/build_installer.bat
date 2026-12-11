@echo off
setlocal enabledelayedexpansion

cd /d "%~dp0\.."

echo [Step 1/2] Building standalone executable via scripts\build_exe.bat...
call scripts\build_exe.bat
if errorlevel 1 (
    echo [Error] Executable build failed. Cannot proceed to installer compilation.
    exit /b 1
)

echo [Step 2/2] Locating Inno Setup 6 Compiler ^(ISCC.exe^)...
set "ISCC_PATH="

if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC_PATH=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not defined ISCC_PATH if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC_PATH=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not defined ISCC_PATH if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC_PATH=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not defined ISCC_PATH (
    for /f "delims=" %%I in ('where ISCC.exe 2^>nul') do set "ISCC_PATH=%%I"
)

if not defined ISCC_PATH goto :no_inno

echo [Build] Compiling installer\setup.iss using "!ISCC_PATH!"...
"!ISCC_PATH!" "installer\setup.iss"
if errorlevel 1 (
    echo [Error] Inno Setup compilation failed.
    exit /b 1
)

echo [Success] Windows installer built: dist_installer\LocalBackupDaemon_Setup.exe
endlocal
exit /b 0

:no_inno
echo.
echo [Notice] Inno Setup 6 ^(ISCC.exe^) was not found on this machine.
echo [Ready]  Your standalone executable is ready to run at: dist\LocalBackupDaemon.exe
echo [Info]   To compile the Windows Setup installer, install Inno Setup 6 from:
echo          https://jrsoftware.org/isdl.php
echo          Then re-run scripts\build_installer.bat.
endlocal
exit /b 0
