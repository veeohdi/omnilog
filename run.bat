@echo off
setlocal
title OmniLog Server
set "APP_DIR=%~dp0"
cd /d "%APP_DIR%"

set "PY_EXE="
set "PY_ARGS="

if exist "%APP_DIR%.venv\Scripts\python.exe" (
    set "PY_EXE=%APP_DIR%.venv\Scripts\python.exe"
    goto :run_server
)
python -c "import sys" >nul 2>&1
if %errorlevel% equ 0 (
    set "PY_EXE=python"
    goto :run_server
)
py -3 -c "import sys" >nul 2>&1
if %errorlevel% equ 0 (
    set "PY_EXE=py"
    set "PY_ARGS=-3"
    goto :run_server
)

echo [ERROR] Python could not be found. Please run install_windows.bat first.
pause
exit /b 1

:run_server
echo Starting the OmniLog Web Server...
echo Keep this window open. Press Ctrl+C or close this window to stop.
echo.
start /b "" "%PY_EXE%" %PY_ARGS% wait_for_server.py --open-browser
"%PY_EXE%" %PY_ARGS% server.py
if %errorlevel% neq 0 (
    echo.
    echo [!] OmniLog server exited with an error.
    pause
    exit /b 1
)
exit /b 0
