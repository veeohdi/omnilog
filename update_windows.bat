@echo off
setlocal
echo ===========================================
echo  Updating OmniLog (Windows)
echo ===========================================
echo.

set "APP_DIR=%~dp0"
set "APP_DIR_CLEAN=%APP_DIR%"
if "%APP_DIR_CLEAN:~-1%"=="\" set "APP_DIR_CLEAN=%APP_DIR_CLEAN:~0,-1%"
cd /d "%APP_DIR%"

set "PY_EXE="
set "PY_ARGS="

if exist "%APP_DIR%.venv\Scripts\python.exe" (
    set "PY_EXE=%APP_DIR%.venv\Scripts\python.exe"
    goto :found_python
)
python -c "import sys" >nul 2>&1
if %errorlevel% equ 0 (
    set "PY_EXE=python"
    goto :found_python
)
py -3 -c "import sys" >nul 2>&1
if %errorlevel% equ 0 (
    set "PY_EXE=py"
    set "PY_ARGS=-3"
    goto :found_python
)

echo [ERROR] Python 3 could not be found.
echo Please run install_windows.bat first to set up OmniLog.
echo.
echo Press any key to exit...
pause >nul
exit /b 1

:found_python
if not exist "%APP_DIR%update.py" (
    echo [ERROR] update.py is missing from "%APP_DIR%".
    pause
    exit /b 1
)

set "TMP_UPDATER=%TEMP%\omnilog_update_%RANDOM%.py"
copy /y "%APP_DIR%update.py" "%TMP_UPDATER%" >nul
if %errorlevel% neq 0 (
    echo [ERROR] Could not stage temporary updater in "%TEMP%".
    pause
    exit /b 1
)

(
    "%PY_EXE%" %PY_ARGS% "%TMP_UPDATER%" --dir "%APP_DIR_CLEAN%"
    if errorlevel 1 (
        del /f /q "%TMP_UPDATER%" >nul 2>&1
        echo.
        echo ===========================================
        echo  [ERROR] Update failed. See details above.
        echo ===========================================
        pause
        exit /b 1
    ) else (
        del /f /q "%TMP_UPDATER%" >nul 2>&1
        echo.
        echo ===========================================
        echo  Update Complete!
        echo  You can now close this window and launch OmniLog normally.
        echo ===========================================
        pause
        exit /b 0
    )
)
