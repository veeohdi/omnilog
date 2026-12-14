#!/bin/bash
echo "==========================================="
echo " Installing OmniLog "
echo "==========================================="
echo ""

# Check for Python and install if missing
if ! command -v python3 &> /dev/null; then
    echo "Python3 not found. Installing..."
    sudo apt update
    sudo apt install -y python3
fi

echo "Installing Flask backend dependencies..."
# Use pip (with --break-system-packages on PEP 668 distros, falling back to plain pip install)
python3 -m pip --version >/dev/null 2>&1 || python3 -m ensurepip --upgrade >/dev/null 2>&1
if ! python3 -m pip install flask --break-system-packages 2>/dev/null; then
    python3 -m pip install flask
fi

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
mkdir -p "$HOME/.local/share/applications"
DESKTOP_FILE="$HOME/.local/share/applications/omnilog.desktop"
ICON_PATH="$APP_DIR/icon.svg"

# Create a simple placeholder icon if one doesn't exist
if [ ! -f "$ICON_PATH" ]; then
    echo '<svg width="256" height="256" xmlns="http://www.w3.org/2000/svg"><rect width="100%" height="100%" fill="#E95420"/><text x="50%" y="50%" font-family="Ubuntu, sans-serif" font-size="48" fill="white" text-anchor="middle" dy=".3em">LOG</text></svg>' > "$APP_DIR/icon.svg"
    ICON_PATH="$APP_DIR/icon.svg"
fi

cat <<EOF > "$DESKTOP_FILE"
[Desktop Entry]
Version=1.0
Name=OmniLog
Comment=OmniLog Multi-OS Device Log Tool
Exec="$APP_DIR/run.sh"
Icon=$ICON_PATH
Terminal=true
Type=Application
Categories=Utility;Development;
EOF

chmod +x "$DESKTOP_FILE"
chmod +x "$APP_DIR/run.sh"
chmod +x "$APP_DIR/server.py"
if [ -f "$APP_DIR/update_mac_linux.sh" ]; then
    chmod +x "$APP_DIR/update_mac_linux.sh"
fi

# Ensure the bundled Linux ADB binary is executable
if [ -f "$APP_DIR/deps/adb" ]; then
    chmod +x "$APP_DIR/deps/adb"
fi

echo "Installation Complete!"
echo "You can now find 'OmniLog' in your application menu."
echo "You never have to run this script or touch the terminal again!"
echo "==========================================="
