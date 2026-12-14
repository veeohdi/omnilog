#!/usr/bin/env bash
echo "==========================================="
echo " Installing OmniLog (macOS)"
echo "==========================================="
echo ""

if ! command -v brew &> /dev/null; then
    echo "[!] Homebrew is not installed. Installing Homebrew first..."
    /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
fi

echo "Updating Homebrew..."
brew update

echo "Installing Python 3, Android platform tools (adb), and libimobiledevice..."
brew install python3 android-platform-tools libimobiledevice

echo "Installing Python dependencies (Flask)..."
if ! python3 -m pip install flask --break-system-packages 2>/dev/null; then
    python3 -m pip install flask
fi

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
chmod +x "$APP_DIR/run.sh" "$APP_DIR/server.py"
if [ -f "$APP_DIR/update_mac_linux.sh" ]; then
    chmod +x "$APP_DIR/update_mac_linux.sh"
fi

SHORTCUT_DIR="$HOME/Desktop"

echo "Creating Desktop shortcut..."
APPLESCRIPT_TMP="$(mktemp /tmp/OmniLogShortcut.XXXXXX.applescript)"
cat <<EOF > "$APPLESCRIPT_TMP"
tell application "Terminal"
    do script "'$APP_DIR/run.sh'"
    activate
end tell
EOF

rm -rf "$SHORTCUT_DIR/OmniLog.app"
osacompile -o "$SHORTCUT_DIR/OmniLog.app" "$APPLESCRIPT_TMP"
rm -f "$APPLESCRIPT_TMP"

echo ""
echo "==========================================="
echo "Installation Complete!"
echo "You can now double-click the 'OmniLog' app on your Desktop to start it!"
echo "==========================================="
