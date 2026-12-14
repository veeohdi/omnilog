#!/usr/bin/env bash
echo "==========================================="
echo " Updating OmniLog "
echo "==========================================="
echo ""

cd "$(dirname "$0")" || exit 1

if ! command -v git &> /dev/null; then
    echo "[ERROR] Git is not installed."
    echo "Please install Git first:"
    echo "  Ubuntu/Debian: sudo apt install git"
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
if [ -f "deps/adb" ]; then
    chmod +x deps/adb 2>/dev/null || true
fi

echo ""
echo "==========================================="
echo "Update Complete!"
echo "You can now close this terminal and launch the app normally."
echo "==========================================="
