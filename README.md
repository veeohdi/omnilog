# OmniLog

A local web interface for capturing live logs from Android and iOS devices. Supports real-time log streaming and includes tools for screenshots, screen recording, memory inspection (`dumpsys meminfo`), file transfer, and crash dump extraction.

## Features
- **Cross-Platform**: Collect logs from Android and iOS devices.
- **Live Terminal**: Streams device logs in real-time directly into the browser with search and log-level filters.
- **Advanced Tools**: Take screenshots, record screen videos, inspect memory, pull crash dumps, transfer files, and connect via Wi-Fi.

---

## Installation & Usage

This application is designed to be self-configuring. You only need to run the installer script for your operating system **once** — it creates an isolated local Python environment (`.venv`) inside this folder and installs a Desktop or Application Menu shortcut.

### Windows Users
1. Double-click `install_windows.bat`.
   * If Python 3 isn't installed yet, the installer automatically attempts to install it via `winget` (or opens the Python download page as a fallback — check **"Add python.exe to PATH"** if installing manually).
   * It then sets up a local `.venv`, installs Flask, and creates an **OmniLog** shortcut on your Desktop (including OneDrive-synced Desktops).
2. Double-click the **OmniLog** shortcut on your Desktop to start the app.

### macOS Users
1. Open your terminal, navigate to this folder, and run the macOS installer:
   ```bash
   chmod +x install_mac.sh run.sh
   ./install_mac.sh
   ```
   *(Automatically configures Homebrew on Apple Silicon/Intel, installs Python 3, `adb`, and `libimobiledevice`, creates `.venv`, and places **OmniLog.app** on your Desktop).*
2. Double-click **OmniLog.app** on your Desktop whenever you want to use the application.

### Ubuntu / Linux Users
1. Open your terminal, navigate to this folder, and run the Linux installer:
   ```bash
   chmod +x install_ubuntu.sh run.sh
   ./install_ubuntu.sh
   ```
   *(Ensures Python 3, `python3-venv`, and Flask are installed in `.venv`, configures Android USB permissions where available, and adds **OmniLog** to your Application Menu).*
2. Press the Super/Windows key, search for **OmniLog**, and click it to launch the app.

---

## Updating OmniLog
- **Windows**: Double-click `update_windows.bat`
- **macOS / Linux**: Run `./update_mac_linux.sh`

The updater works whether you cloned the repo with Git or downloaded it as a ZIP archive (no Git required), automatically stops locked ADB daemons on Windows before updating, preserves your `collected_data/` and `.venv/` folders, and refreshes Python dependencies.

---

## Advanced Tools (Android Only)
- **Screenshot**: Captures the current device screen and saves it to `collected_data`.
- **Screen Record**: Records a video of the device screen until you click "Stop Recording".
- **Memory Monitor**: Runs `dumpsys meminfo` on demand or on a 5-second poll.
- **Crash Dump**: Extracts recent fatal crash logs.
- **File Transfer**: Push files to `/sdcard/Download/` or browse and pull files from the device.
- **Wireless Connect**: Pair and connect to Android devices over Wi-Fi.

## Data Storage
All logs, screenshots, meminfo snapshots, and videos are saved directly into the `collected_data` directory within this folder.
