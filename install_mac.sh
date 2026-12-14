#!/usr/bin/env bash
set -u

echo "==========================================="
echo " Installing OmniLog (macOS)"
echo "==========================================="
echo ""

# Ensure Homebrew is on PATH if already installed (Apple Silicon & Intel)
if [ -x /opt/homebrew/bin/brew ]; then
    eval "$(/opt/homebrew/bin/brew shellenv)"
elif [ -x /usr/local/bin/brew ]; then
    eval "$(/usr/local/bin/brew shellenv)"
fi

if ! command -v brew &> /dev/null; then
    echo "[!] Homebrew is not installed. Installing Homebrew first..."
    /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
    if [ -x /opt/homebrew/bin/brew ]; then
        eval "$(/opt/homebrew/bin/brew shellenv)"
    elif [ -x /usr/local/bin/brew ]; then
        eval "$(/usr/local/bin/brew shellenv)"
    fi
fi

if ! command -v brew &> /dev/null; then
    echo "[ERROR] Homebrew installation did not add 'brew' to PATH."
    echo "Please restart your terminal and re-run ./install_mac.sh."
    exit 1
fi

echo "Installing Python 3 and libimobiledevice..."
brew install python3 libimobiledevice

echo "Installing Android Platform Tools (adb)..."
brew install --cask android-platform-tools || true

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

BREW_PREFIX="$(brew --prefix 2>/dev/null || true)"
if [ -n "$BREW_PREFIX" ] && [ -x "$BREW_PREFIX/bin/python3" ]; then
    SYS_PY="$BREW_PREFIX/bin/python3"
else
    SYS_PY="$(command -v python3)"
fi

echo "Setting up isolated Python environment (.venv) and installing Flask..."
if [ ! -d "$APP_DIR/.venv" ]; then
    "$SYS_PY" -m venv "$APP_DIR/.venv" || true
fi

if [ -x "$APP_DIR/.venv/bin/python" ]; then
    PYTHON_BIN="$APP_DIR/.venv/bin/python"
    "$PYTHON_BIN" -m pip install --upgrade pip >/dev/null 2>&1 || true
    "$PYTHON_BIN" -m pip install flask
else
    PYTHON_BIN="$SYS_PY"
    if ! "$PYTHON_BIN" -m pip install flask --break-system-packages 2>/dev/null; then
        "$PYTHON_BIN" -m pip install flask
    fi
fi

if ! "$PYTHON_BIN" -c "import flask" >/dev/null 2>&1; then
    echo "[ERROR] Failed to install Flask. Please check your Python/Homebrew setup."
    exit 1
fi

chmod +x "$APP_DIR/run.sh" "$APP_DIR/server.py"
[ -f "$APP_DIR/update.py" ] && chmod +x "$APP_DIR/update.py"
[ -f "$APP_DIR/update_mac_linux.sh" ] && chmod +x "$APP_DIR/update_mac_linux.sh"

SHORTCUT_DIR="$HOME/Desktop"
RUN_SH_PATH="$APP_DIR/run.sh"
APPLESCRIPT_ESC_PATH="${RUN_SH_PATH//\\/\\\\}"
APPLESCRIPT_ESC_PATH="${APPLESCRIPT_ESC_PATH//\"/\\\"}"

echo "Creating Desktop shortcut..."
APPLESCRIPT_TMP="$(mktemp /tmp/OmniLogShortcut.XXXXXX.applescript)"
cat <<EOF > "$APPLESCRIPT_TMP"
tell application "Terminal"
    do script quoted form of "$APPLESCRIPT_ESC_PATH"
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
