@echo off
echo ===========================================
echo  Updating OmniLog (Windows)
echo ===========================================
echo.

cd /d "%~dp0"

git --version >nul 2>&1
if %errorlevel% neq 0 (
    echo [ERROR] Git is not installed.
    echo.
    echo We will now open the Git download page for you in your browser.
    echo Download and install Git, then run this script again.
    echo.
    pause >nul
    start https://git-scm.com/download/win
    exit /b
)

git pull
if %errorlevel% neq 0 (
    echo.
    echo [ERROR] Update failed. Please check your network connection or local git changes.
    pause
    exit /b 1
)

echo.
echo ===========================================
echo Update Complete!
echo You can now close this window and launch the app normally.
echo ===========================================
pause
