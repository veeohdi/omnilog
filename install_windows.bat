@echo off
echo ===========================================
echo  Installing OmniLog (Windows)
echo ===========================================
echo.
echo Checking for Python...
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo [ERROR] Python is not installed or not in your PATH.
    echo.
    echo We will now open the Python download page for you in your browser.
    echo IMPORTANT: During installation, you MUST check the box that says 
    echo "Add python.exe to PATH" at the bottom of the installer!
    echo.
    echo Press any key to open the download page and exit this window...
    pause >nul
    start https://www.python.org/downloads/
    exit /b
)
echo.

echo Installing Python dependencies...
python -m pip install --upgrade pip
python -m pip install flask
echo.
set "APP_DIR=%~dp0"
set "SHORTCUT_PATH=%USERPROFILE%\Desktop\OmniLog.lnk"
set "VBS_SCRIPT=%TEMP%\CreateShortcut.vbs"

(
    echo Set oWS = WScript.CreateObject^("WScript.Shell"^)
    echo sLinkFile = "%SHORTCUT_PATH%"
    echo Set oLink = oWS.CreateShortcut^(sLinkFile^)
    echo oLink.TargetPath = "%APP_DIR%run.bat"
    echo oLink.WorkingDirectory = "%APP_DIR%"
    echo oLink.Description = "OmniLog Multi-OS Device Log Tool"
    echo oLink.Save
) > "%VBS_SCRIPT%"

cscript //nologo "%VBS_SCRIPT%"
del "%VBS_SCRIPT%"

echo Installation Complete!
echo You can now find 'OmniLog' on your Desktop.
echo You never have to run this script or touch the terminal again!
echo ===========================================
pause
