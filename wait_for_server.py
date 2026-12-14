#!/usr/bin/env python3
"""
Poll the OmniLog server until it responds, instead of guessing with a fixed
sleep before opening the browser. This matters most on the very first run,
when the server may still need to auto-install Flask (which can take far
longer than a second or two) before it's actually ready to serve requests.

Used by run.sh and run.bat. Exits 0 as soon as the server responds, or 1
if it never comes up within MAX_WAIT_SECONDS (or if an optional server PID
passed as argv[1] exits prematurely).
"""
import os
import sys
import time
import urllib.request

URL = "http://127.0.0.1:8085/api/ping"
MAX_WAIT_SECONDS = 30
POLL_INTERVAL_SECONDS = 0.5


def is_pid_alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def main():
    server_pid = None
    if len(sys.argv) > 1:
        try:
            server_pid = int(sys.argv[1])
        except ValueError:
            server_pid = None

    deadline = time.time() + MAX_WAIT_SECONDS
    while time.time() < deadline:
        if server_pid is not None and not is_pid_alive(server_pid):
            return 1
        try:
            urllib.request.urlopen(URL, timeout=1)
            return 0
        except Exception:
            time.sleep(POLL_INTERVAL_SECONDS)
    return 1


if __name__ == "__main__":
    sys.exit(main())
