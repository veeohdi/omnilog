#!/usr/bin/env bash
set -u

echo "==========================================="
echo " Installing OmniLog (Linux)"
echo "==========================================="
echo ""

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Install Python 3 (and venv/pip on Debian/Ubuntu) if missing
if ! command -v python3 &> /dev/null; then
    echo "Python3 not found. Installing..."
    if command -v apt-get &> /dev/null; then
        sudo apt-get update
        sudo apt-get install -y python3 python3-venv python3-pip
    elif command -v dnf &> /dev/null; then
        sudo dnf install -y python3 python3-pip
    elif command -v pacman &> /dev/null; then
        sudo pacman -Sy --noconfirm python python-pip
    elif command -v zypper &> /dev/null; then
        sudo zypper install -y python3 python3-pip
    else
        echo "[ERROR] Could not detect a supported package manager. Please install Python 3 manually."
        exit 1
    fi
elif command -v apt-get &> /dev/null; then
    # Stock Ubuntu omits python3-venv / ensurepip and python3-pip from base python3
    if ! python3 -m venv --help >/dev/null 2>&1 || ! python3 -m pip --version >/dev/null 2>&1; then
        echo "Installing python3-venv and python3-pip..."
        sudo apt-get update
        sudo apt-get install -y python3-venv python3-pip || true
    fi
    # Optional Android udev rules so USB devices don't show "no permissions"
    if apt-cache show android-sdk-platform-tools-common >/dev/null 2>&1; then
        echo "Installing Android USB udev rules (android-sdk-platform-tools-common)..."
        sudo apt-get install -y android-sdk-platform-tools-common || true
    fi
fi

if ! command -v python3 &> /dev/null; then
    echo "[ERROR] Python 3 is required but could not be installed."
    exit 1
fi

echo "Setting up Python dependencies (Flask)..."
PYTHON_BIN=""
if [ ! -d "$APP_DIR/.venv" ]; then
    python3 -m venv "$APP_DIR/.venv" 2>/dev/null || true
fi

if [ -x "$APP_DIR/.venv/bin/python" ]; then
    PYTHON_BIN="$APP_DIR/.venv/bin/python"
    "$PYTHON_BIN" -m pip install --upgrade pip >/dev/null 2>&1 || true
    "$PYTHON_BIN" -m pip install flask
else
    PYTHON_BIN="python3"
    python3 -m pip --version >/dev/null 2>&1 || python3 -m ensurepip --upgrade >/dev/null 2>&1 || true
    if ! python3 -m pip install flask --break-system-packages 2>/dev/null; then
        if ! python3 -m pip install flask 2>/dev/null; then
            if command -v apt-get &> /dev/null; then
                sudo apt-get install -y python3-flask || true
            fi
        fi
    fi
fi

if ! "$PYTHON_BIN" -c "import flask" >/dev/null 2>&1; then
    echo ""
    echo "[ERROR] Flask could not be installed or imported."
    echo "Please install python3-venv/python3-pip or python3-flask and re-run this script."
    exit 1
fi

mkdir -p "$HOME/.local/share/applications"
DESKTOP_FILE="$HOME/.local/share/applications/omnilog.desktop"
ICON_PATH="$APP_DIR/icon.svg"

if [ ! -f "$ICON_PATH" ]; then
    echo '<svg width="256" height="256" xmlns="http://www.w3.org/2000/svg"><rect width="100%" height="100%" fill="#E95420"/><text x="50%" y="50%" font-family="Ubuntu, sans-serif" font-size="48" fill="white" text-anchor="middle" dy=".3em">LOG</text></svg>' > "$APP_DIR/icon.svg"
fi

cat <<EOF > "$DESKTOP_FILE"
[Desktop Entry]
Version=1.0
Name=OmniLog
Comment=OmniLog Multi-OS Device Log Tool
Path=$APP_DIR
Exec="$APP_DIR/run.sh"
Icon=$ICON_PATH
Terminal=true
Type=Application
Categories=Utility;Development;
EOF

chmod +x "$DESKTOP_FILE"
chmod +x "$APP_DIR/run.sh" "$APP_DIR/server.py"
[ -f "$APP_DIR/update.py" ] && chmod +x "$APP_DIR/update.py"
[ -f "$APP_DIR/update_mac_linux.sh" ] && chmod +x "$APP_DIR/update_mac_linux.sh"
[ -f "$APP_DIR/deps/adb" ] && chmod +x "$APP_DIR/deps/adb"

if command -v update-desktop-database &> /dev/null; then
    update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true
fi

echo ""
echo "==========================================="
echo "Installation Complete!"
echo "You can now find 'OmniLog' in your application menu."
echo "You never have to run this script or touch the terminal again!"
echo "==========================================="
