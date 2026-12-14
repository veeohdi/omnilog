@echo off
setlocal
echo ===========================================
echo  Installing OmniLog (Windows)
echo ===========================================
echo.

set "APP_DIR=%~dp0"
cd /d "%APP_DIR%"

set "PY_EXE="
set "PY_ARGS="

echo Checking for Python...
python -c "import sys" >nul 2>&1
if %errorlevel% equ 0 (
    set "PY_EXE=python"
    goto :python_ready
)
py -3 -c "import sys" >nul 2>&1
if %errorlevel% equ 0 (
    set "PY_EXE=py"
    set "PY_ARGS=-3"
    goto :python_ready
)

where winget >nul 2>&1
if %errorlevel% equ 0 (
    echo [~] Python was not found. Attempting automatic install via winget...
    winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements
    py -3 -c "import sys" >nul 2>&1
    if %errorlevel% equ 0 (
        set "PY_EXE=py"
        set "PY_ARGS=-3"
        goto :python_ready
    )
    python -c "import sys" >nul 2>&1
    if %errorlevel% equ 0 (
        set "PY_EXE=python"
        goto :python_ready
    )
    echo.
    echo [!] Python finished installing, but PATH has not refreshed in this window.
    echo     Please close this window and double-click install_windows.bat once more.
    pause
    exit /b 1
)

echo [ERROR] Python is not installed or not in your PATH.
echo.
echo We will now open the Python download page for you in your browser.
echo IMPORTANT: During installation, you MUST check the box that says
echo "Add python.exe to PATH" at the bottom of the installer!
echo.
echo Press any key to open the download page and exit this window...
pause >nul
start https://www.python.org/downloads/
exit /b 1

:python_ready
echo [+] Python found.
echo.

set "INSTALL_PY=%PY_EXE%"
set "INSTALL_ARGS=%PY_ARGS%"

if not exist "%APP_DIR%.venv\Scripts\python.exe" (
    echo Creating local virtual environment...
    "%PY_EXE%" %PY_ARGS% -m venv "%APP_DIR%.venv" >nul 2>&1
)
if exist "%APP_DIR%.venv\Scripts\python.exe" (
    set "INSTALL_PY=%APP_DIR%.venv\Scripts\python.exe"
    set "INSTALL_ARGS="
)

echo Installing Python dependencies (Flask)...
"%INSTALL_PY%" %INSTALL_ARGS% -m pip install --upgrade pip >nul 2>&1
"%INSTALL_PY%" %INSTALL_ARGS% -m pip install flask
if %errorlevel% neq 0 (
    if defined INSTALL_ARGS (
        "%INSTALL_PY%" %INSTALL_ARGS% -m pip install --user flask
    ) else (
        "%PY_EXE%" %PY_ARGS% -m pip install --user flask
    )
)

"%INSTALL_PY%" %INSTALL_ARGS% -c "import flask" >nul 2>&1
if %errorlevel% neq 0 (
    echo.
    echo [ERROR] Failed to install Flask. Please check your internet connection and try again.
    pause
    exit /b 1
)

echo.
echo Creating Desktop shortcut...
set "VBS_SCRIPT=%TEMP%\OmniLogCreateShortcut_%RANDOM%.vbs"
(
    echo Set oWS = WScript.CreateObject^("WScript.Shell"^)
    echo sDesktop = oWS.SpecialFolders^("Desktop"^)
    echo sLinkFile = sDesktop ^& "\OmniLog.lnk"
    echo Set oLink = oWS.CreateShortcut^(sLinkFile^)
    echo oLink.TargetPath = "%APP_DIR%run.bat"
    echo oLink.WorkingDirectory = "%APP_DIR%"
    echo oLink.Description = "OmniLog Multi-OS Device Log Tool"
    echo oLink.Save
) > "%VBS_SCRIPT%"

cscript //nologo "%VBS_SCRIPT%"
set "SHORTCUT_ERR=%errorlevel%"
del /f /q "%VBS_SCRIPT%" >nul 2>&1

if %SHORTCUT_ERR% neq 0 (
    echo [~] Warning: Could not create Desktop shortcut automatically. You can run run.bat directly.
) else (
    echo [+] Desktop shortcut created!
)

echo.
echo ===========================================
echo  Installation Complete!
echo  You can now double-click 'OmniLog' on your Desktop.
echo ===========================================
pause
