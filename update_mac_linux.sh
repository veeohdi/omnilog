#!/usr/bin/env bash
echo "==========================================="
echo " Updating OmniLog "
echo "==========================================="
echo ""

APP_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$APP_DIR" || exit 1

PYTHON_BIN=""
if [ -x "$APP_DIR/.venv/bin/python" ]; then
    PYTHON_BIN="$APP_DIR/.venv/bin/python"
elif command -v python3 &> /dev/null; then
    PYTHON_BIN="python3"
fi

if [ -n "$PYTHON_BIN" ] && [ -f "$APP_DIR/update.py" ]; then
    TMP_UPDATER="$(mktemp /tmp/omnilog_update.XXXXXX.py)"
    cp "$APP_DIR/update.py" "$TMP_UPDATER"
    "$PYTHON_BIN" "$TMP_UPDATER" --dir "$APP_DIR"
    UPD_EXIT=$?
    rm -f "$TMP_UPDATER"
    if [ $UPD_EXIT -ne 0 ]; then
        echo ""
        echo "[ERROR] Update failed. Please check the output above and try again."
        exit $UPD_EXIT
    fi
else
    if ! command -v git &> /dev/null; then
        echo "[ERROR] Neither Python 3 nor Git is installed."
        echo "Please install Python 3 or Git first:"
        echo "  Ubuntu/Debian: sudo apt install python3 git"
        echo "  macOS:         xcode-select --install"
        exit 1
    fi

    if ! git pull; then
        echo ""
        echo "[ERROR] Update failed (git pull returned an error)."
        echo "Please check your network connection or local git changes and try again."
        exit 1
    fi

    chmod +x run.sh server.py update_mac_linux.sh 2>/dev/null || true
    [ -f "deps/adb" ] && chmod +x deps/adb 2>/dev/null || true
fi

echo ""
echo "==========================================="
echo "Update Complete!"
echo "You can now close this terminal and launch the app normally."
echo "==========================================="
