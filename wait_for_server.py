#!/usr/bin/env python3
"""
Poll the OmniLog server until it responds, instead of guessing with a fixed
sleep before opening the browser. This matters most on the very first run,
when the server may still need to auto-install Flask (which can take far
longer than a second or two) before it's actually ready to serve requests.

Used by run.sh and run.bat. Exits 0 as soon as the server responds, or 1
if it never comes up within MAX_WAIT_SECONDS (or if an optional server PID
passed as positional arg exits prematurely). Passing `--open-browser` opens
http://127.0.0.1:8085 in the default browser once ready.
"""
import argparse
import ctypes
import os
import sys
import time
import urllib.request
import webbrowser

APP_URL = "http://127.0.0.1:8085"
PING_URL = f"{APP_URL}/api/ping"
MAX_WAIT_SECONDS = 30
POLL_INTERVAL_SECONDS = 0.5


def is_pid_alive(pid):
    """Safely check whether a process ID is alive on both POSIX and Windows."""
    if os.name == "nt":
        # Never call os.kill(pid, 0) on Windows — signal 0 sends CTRL_C_EVENT!
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong()
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return exit_code.value == STILL_ACTIVE
            return False
        finally:
            kernel32.CloseHandle(handle)

    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def main(argv=None):
    parser = argparse.ArgumentParser(description="Wait for OmniLog server readiness.")
    parser.add_argument("pid", nargs="?", type=int, help="Optional server PID to monitor")
    parser.add_argument("--open-browser", action="store_true", help="Open OmniLog UI in browser once ready")
    args = parser.parse_args(argv)

    deadline = time.time() + MAX_WAIT_SECONDS
    while time.time() < deadline:
        if args.pid is not None and not is_pid_alive(args.pid):
            return 1
        try:
            with urllib.request.urlopen(PING_URL, timeout=1) as resp:
                if resp.status == 200:
                    if args.open_browser:
                        webbrowser.open(APP_URL)
                    return 0
        except Exception:
            time.sleep(POLL_INTERVAL_SECONDS)
    return 1


if __name__ == "__main__":
    sys.exit(main())
