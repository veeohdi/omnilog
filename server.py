#!/usr/bin/env python3
import os
import sys
import re
import subprocess
import time
import datetime
import shutil
import tempfile
import threading
import queue
import uuid
import io
import json
import shlex
import importlib

APP_DIR = os.path.dirname(os.path.abspath(__file__))


def check_dependencies():
    missing_deps = False

    try:
        import flask  # noqa: F401
    except ImportError:
        print("[!] Missing dependency: Flask")
        missing_deps = True

    # idevicesyslog check (Linux/macOS only, skip on Windows)
    if os.name != 'nt':
        if not shutil.which("idevicesyslog"):
            print("[~] Optional dependency not found: libimobiledevice-utils (iOS support only)")
            print("    To enable iOS logging, run: sudo apt-get install libimobiledevice-utils")

    if missing_deps:
        print("\nAutomating installation of missing dependencies...")
        if os.name == 'nt':
            try:
                subprocess.run([sys.executable, "-m", "pip", "install", "flask"], check=True)
                importlib.invalidate_caches()
                print("\n[+] Dependencies installed successfully!\n")
            except Exception as e:
                print(f"\n[!] Error during installation: {e}")
                sys.exit(1)
        else:
            # Linux & macOS: try --break-system-packages first (PEP 668 on modern Python),
            # then fall back to plain pip install for older pip versions.
            try:
                res = subprocess.run(
                    [sys.executable, "-m", "pip", "install", "flask", "--break-system-packages"],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                )
                if res.returncode != 0:
                    subprocess.run([sys.executable, "-m", "pip", "install", "flask"], check=True)
                print("\n[+] Dependencies installed successfully! Restarting server...\n")
                os.execv(sys.executable, [sys.executable] + sys.argv)
            except Exception as e:
                print(f"\n[!] Error during installation: {e}")
                print("    Try installing Flask manually, e.g.: pip3 install flask --break-system-packages")
                sys.exit(1)


# Check and install Flask (which brings in Werkzeug) before importing them
check_dependencies()

import werkzeug.utils
from flask import Flask, request, jsonify, Response, send_from_directory

app = Flask(__name__)

# Global state
log_process = None
log_file_handle = None
log_thread = None
log_stop_event = threading.Event()
log_state_lock = threading.Lock()
log_subscribers = []
log_subscribers_lock = threading.Lock()

record_process = None
record_device_serial = None  # device targeted by the in-progress recording, if any
record_log_file = None
record_state_lock = threading.Lock()

# Heartbeat & Auto-shutdown state
server_start_time = time.time()
last_heartbeat_time = time.time()
has_client_connected = False
active_clients = {}  # client_id -> last_seen_timestamp
last_tab_closed_time = None
heartbeat_lock = threading.Lock()

INITIAL_LAUNCH_GRACE_SECONDS = 30.0  # Seconds to wait for initial browser launch
TAB_CLOSE_GRACE_SECONDS = 5.0        # Grace window after last tab closes (allows page reloads)
# Seconds without a heartbeat before we treat the browser as gone and auto-shutdown.
# Kept generous on purpose: browsers throttle timers in backgrounded tabs (Chrome's
# "intensive throttling" can drop a repeating setInterval to about once a minute
# after ~5 minutes hidden), and a QA tester alt-tabbing to the device mid-capture
# shouldn't have their session killed. A real tab close is handled immediately and
# separately via /api/tab_closed (see api_tab_closed below), so this timeout only
# has to cover "the tab is still open but throttled/idle", not "the tab closed".
DISCONNECT_TIMEOUT_SECONDS = 90.0


def shutdown_server():
    """Cleanly clean up subprocesses and exit the server process."""
    global log_process, log_file_handle, log_thread, record_process, record_device_serial, record_log_file
    print("\n[!] Browser window closed. Shutting down OmniLog server...")

    # Clean up logcat / sys logging
    try:
        log_stop_event.set()
        if log_process:
            try:
                log_process.terminate()
                log_process.wait(timeout=2)
            except Exception:
                try:
                    log_process.kill()
                except Exception:
                    pass
            log_process = None
        if log_thread and log_thread.is_alive():
            log_thread.join(timeout=1)
            log_thread = None
        if log_file_handle and not log_file_handle.closed:
            try:
                log_file_handle.close()
            except Exception:
                pass
            log_file_handle = None
    except Exception:
        pass

    # Clean up screen recording if running
    try:
        if record_process or record_device_serial:
            serial = record_device_serial
            try:
                subprocess.run(
                    build_adb_cmd(serial, "shell", "pkill", "-2", "screenrecord"),
                    timeout=3,
                    capture_output=True,
                )
            except Exception:
                pass
            try:
                subprocess.run(
                    build_adb_cmd(serial, "shell", "settings", "put", "system", "show_touches", "0"),
                    timeout=3,
                    capture_output=True,
                )
            except Exception:
                pass
            if record_process:
                try:
                    record_process.terminate()
                except Exception:
                    pass
            if record_log_file:
                try:
                    record_log_file.close()
                except Exception:
                    pass
                record_log_file = None
    except Exception:
        pass

    os._exit(0)


def watchdog_worker():
    """Background monitor that triggers shutdown when no browser tabs are active."""
    while True:
        time.sleep(1.0)
        now = time.time()

        should_shutdown = False
        initial_timeout = False

        with heartbeat_lock:
            # Prune stale clients that missed heartbeats beyond disconnect timeout
            stale = [
                cid for cid, seen in active_clients.items()
                if now - seen > DISCONNECT_TIMEOUT_SECONDS
            ]
            for cid in stale:
                del active_clients[cid]

            connected = has_client_connected
            last_ping = last_heartbeat_time
            remaining_clients = len(active_clients)
            closed_at = last_tab_closed_time

        if connected:
            if remaining_clients == 0 and (
                (closed_at is not None and now - closed_at >= TAB_CLOSE_GRACE_SECONDS)
                or (now - last_ping > DISCONNECT_TIMEOUT_SECONDS)
            ):
                should_shutdown = True
        else:
            if now - server_start_time > INITIAL_LAUNCH_GRACE_SECONDS:
                initial_timeout = True
                should_shutdown = True

        if should_shutdown:
            if initial_timeout:
                print("\n[!] No browser connected within initial startup window. Shutting down...")
            shutdown_server()
            break


def start_watchdog():
    t = threading.Thread(target=watchdog_worker, daemon=True)
    t.start()


def _broadcast_log_line(msg):
    """Push a log/status line to all active SSE subscriber queues, dropping oldest if full."""
    with log_subscribers_lock:
        for q in list(log_subscribers):
            try:
                q.put_nowait(msg)
            except queue.Full:
                try:
                    q.get_nowait()
                except queue.Empty:
                    pass
                try:
                    q.put_nowait(msg)
                except Exception:
                    pass
            except Exception:
                pass


def log_reader_worker(proc, file_handle, stop_event, line_filter=None, reconnect_cmd=None, startup_errors=None):
    """
    Background worker that continuously drains the subprocess stdout,
    writes directly to disk with batched flushing, broadcasts to active SSE
    client queues, and auto-reconnects if adb logcat drops unexpectedly.
    """
    filter_lower = line_filter.lower() if line_filter else None
    current_proc = proc
    reconnects = 0
    lines_since_flush = 0
    last_flush = time.monotonic()

    try:
        while True:
            proc_start = time.monotonic()
            for raw_line in iter(current_proc.stdout.readline, ''):
                if not raw_line and current_proc.poll() is not None:
                    break

                clean_line = raw_line.replace('\r', '').rstrip('\n')
                if not clean_line:
                    if stop_event.is_set():
                        break
                    continue

                if startup_errors is not None and len(startup_errors) < 5:
                    startup_errors.append(clean_line)

                if filter_lower and filter_lower not in clean_line.lower():
                    if stop_event.is_set():
                        break
                    continue

                # Persist to disk with batched flushing (every 200 lines or 0.5s)
                if file_handle and not file_handle.closed:
                    try:
                        file_handle.write(clean_line + '\n')
                        lines_since_flush += 1
                        now_mono = time.monotonic()
                        if lines_since_flush >= 200 or (now_mono - last_flush) >= 0.5:
                            file_handle.flush()
                            lines_since_flush = 0
                            last_flush = now_mono
                    except Exception:
                        pass

                _broadcast_log_line(clean_line)

                if stop_event.is_set():
                    break

            if file_handle and not file_handle.closed:
                try:
                    file_handle.flush()
                    lines_since_flush = 0
                    last_flush = time.monotonic()
                except Exception:
                    pass

            if stop_event.is_set():
                break

            exit_code = None
            try:
                exit_code = current_proc.wait(timeout=1)
            except Exception:
                pass

            ran_seconds = time.monotonic() - proc_start
            if ran_seconds >= 10.0:
                reconnects = 0

            # If process exited immediately (<0.5s), it's a startup error (e.g. bad regex); don't reconnect.
            if not reconnect_cmd or ran_seconds < 0.5 or reconnects >= 3:
                if ran_seconds >= 0.5:
                    _broadcast_log_line(f"[SYS] Log process exited unexpectedly (code {exit_code}).")
                break

            reconnects += 1
            _broadcast_log_line(
                f"[SYS] Log process exited unexpectedly (code {exit_code}). Reconnecting ({reconnects}/3)..."
            )
            if stop_event.wait(1.0):
                break

            try:
                new_proc = subprocess.Popen(
                    reconnect_cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding='utf-8',
                    errors='replace',
                    bufsize=1,
                )
            except Exception as e:
                _broadcast_log_line(f"[SYS] Reconnect failed: {e}")
                break

            with log_state_lock:
                if stop_event.is_set():
                    try:
                        new_proc.terminate()
                    except Exception:
                        pass
                    break
                global log_process
                log_process = new_proc

            current_proc = new_proc
            _broadcast_log_line(f"[SYS] Reconnected log stream (attempt {reconnects}/3).")
    except Exception as e:
        print(f"[!] Error in background log reader: {e}")
    finally:
        if file_handle and not file_handle.closed:
            try:
                file_handle.flush()
            except Exception:
                pass
            try:
                file_handle.close()
            except Exception:
                pass
        with log_subscribers_lock:
            for q in list(log_subscribers):
                try:
                    q.put_nowait(None)
                except queue.Full:
                    try:
                        q.get_nowait()
                    except queue.Empty:
                        pass
                    try:
                        q.put_nowait(None)
                    except Exception:
                        pass
                except Exception:
                    pass


# ─────────────────────────────────────────────
# Security & Input Validation
# ─────────────────────────────────────────────
_SERIAL_RE = re.compile(r'^[a-zA-Z0-9._:\-]+$')
_IP_TARGET_RE = re.compile(r'^[a-zA-Z0-9._:\[\]\-]+$')
_PAIR_CODE_RE = re.compile(r'^\d{4,12}$')
_PACKAGE_RE = re.compile(r'^[a-zA-Z0-9_.\-:]+$')


def validate_serial(serial):
    """Validate optional ADB device serial; prevents option/flag injection."""
    if serial is None:
        return None
    serial = str(serial).strip()
    if not serial:
        return None
    if serial.startswith('-') or len(serial) > 128 or not _SERIAL_RE.match(serial):
        raise ValueError("Invalid device serial.")
    return serial


def validate_ip_target(ip):
    """Validate IP/host[:port] target for adb connect / pair."""
    ip = str(ip or '').strip()
    if not ip or ip.startswith('-') or len(ip) > 128 or not _IP_TARGET_RE.match(ip):
        raise ValueError("Invalid IP address or host:port.")
    return ip


def validate_pair_code(code):
    """Validate numeric wireless debugging pairing code."""
    code = str(code or '').strip()
    if not _PAIR_CODE_RE.match(code):
        raise ValueError("Invalid pairing code (digits only).")
    return code


def is_safe_device_path(path):
    """Validate Android device path safely while allowing spaces, parentheses, and Unicode."""
    if not isinstance(path, str) or not path or len(path) > 1024:
        return False
    if not path.startswith('/'):
        return False
    if any(ord(c) < 32 or ord(c) == 127 for c in path):
        return False
    if '..' in path.split('/'):
        return False
    return True


def sanitize_filename(name: str, default: str = "bug_log") -> str:
    """
    Strip extension, validate, and return a safe base filename.
    Rejects anything with path separators, dots, or special characters.
    """
    name = str(name or '').strip()
    for ext in ('.txt', '.mp4', '.png'):
        if name.endswith(ext):
            name = name[:-len(ext)]
    name = re.sub(r'[^a-zA-Z0-9_\-]', '_', name)
    name = re.sub(r'_+', '_', name).strip('_')
    if not name:
        return default
    return name[:64]


def get_session_path(session_name: str, prefix: str, ext: str) -> str:
    """
    Build an absolute path inside collected_data/<session_name> and verify it doesn't escape.
    Raises ValueError on traversal attempts.
    """
    collected_dir = os.path.join(APP_DIR, "collected_data")
    os.makedirs(collected_dir, exist_ok=True)

    safe_session = sanitize_filename(session_name)
    session_dir = os.path.join(collected_dir, safe_session)
    os.makedirs(session_dir, exist_ok=True)

    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"{prefix} {safe_session}_{timestamp}{ext}"
    target = os.path.realpath(os.path.join(session_dir, filename))

    if not target.startswith(os.path.realpath(collected_dir) + os.sep):
        raise ValueError(f"Path traversal attempt detected: {filename!r}")

    return target


# ─────────────────────────────────────────────
# ADB path resolution (bundled or system)
# ─────────────────────────────────────────────
def get_adb_path():
    sys_adb = shutil.which("adb")
    if sys_adb:
        return "adb"

    if os.name == 'nt':
        local_adb = os.path.join(APP_DIR, 'windows', 'deps', 'adb.exe')
        if os.path.exists(local_adb):
            return local_adb
    elif sys.platform.startswith('linux'):
        local_adb = os.path.join(APP_DIR, 'deps', 'adb')
        if os.path.exists(local_adb):
            if not os.access(local_adb, os.X_OK):
                try:
                    os.chmod(local_adb, 0o755)
                except OSError:
                    pass
            return local_adb
    return "adb"


adb_path = get_adb_path()


def build_adb_cmd(serial, *args):
    """
    Build an adb argv list, optionally targeting one device via -s <serial>.
    """
    cmd = [adb_path]
    if serial:
        cmd.extend(["-s", serial])
    cmd.extend(args)
    return cmd


# ─────────────────────────────────────────────
# ADB device check
# ─────────────────────────────────────────────
def check_adb_status(serial=None):
    """Verify an ADB device is connected and authorized. Raises RuntimeError if not."""
    try:
        res = subprocess.run(
            build_adb_cmd(serial, "get-state"),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
        if res.returncode == 0 and res.stdout.strip() == "device":
            return
        detail = res.stderr.strip() or res.stdout.strip()
        if "more than one device" in detail.lower():
            raise RuntimeError("Multiple ADB devices connected. Please select a target device.")
        if "unauthorized" in detail.lower():
            raise RuntimeError("ADB device is unauthorized. Please accept the USB debugging prompt on your device.")
        if "offline" in detail.lower():
            raise RuntimeError("ADB device is offline. Please reconnect your device.")
        raise RuntimeError(detail or "No ADB device connected. Please connect a device and try again.")
    except FileNotFoundError:
        raise RuntimeError("ADB not found. Please install ADB or check bundled dependencies.")
    except subprocess.TimeoutExpired:
        raise RuntimeError("ADB timed out. Is the device connected?")


def _extract_client_id():
    cid = request.args.get('client_id')
    if cid:
        return str(cid)[:64]
    data = request.get_json(silent=True)
    if isinstance(data, dict) and data.get('client_id'):
        return str(data['client_id'])[:64]
    raw = request.get_data(as_text=True) or ''
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict) and parsed.get('client_id'):
                return str(parsed['client_id'])[:64]
        except Exception:
            pass
    return 'default'


# ─────────────────────────────────────────────
# Routes
# ─────────────────────────────────────────────
@app.before_request
def require_json():
    if request.path.startswith('/api/') and request.method == 'POST':
        if request.path in ('/api/files/push', '/api/tab_closed', '/api/heartbeat'):
            return
        if request.content_length and request.content_length > 0:
            if not request.is_json:
                return jsonify({"status": "error", "message": "Content-Type must be application/json"}), 415


@app.route('/api/ping', methods=['GET'])
def api_ping():
    """Readiness probe for wait_for_server.py; does not mark a browser client as connected."""
    return jsonify({"status": "ok"})


@app.route('/api/heartbeat', methods=['GET', 'POST'])
def api_heartbeat():
    global last_heartbeat_time, has_client_connected, last_tab_closed_time
    client_id = _extract_client_id()
    now = time.time()
    with heartbeat_lock:
        active_clients[client_id] = now
        last_heartbeat_time = now
        has_client_connected = True
        last_tab_closed_time = None
    return jsonify({"status": "ok", "time": last_heartbeat_time})


@app.route('/api/tab_closed', methods=['POST'])
def api_tab_closed():
    global last_tab_closed_time
    client_id = _extract_client_id()
    with heartbeat_lock:
        active_clients.pop(client_id, None)
        if not active_clients:
            last_tab_closed_time = time.time()
    return jsonify({"status": "ok"})


@app.route('/api/status', methods=['GET'])
def api_status():
    with log_state_lock:
        logging_active = bool(log_process and log_process.poll() is None)
    with record_state_lock:
        recording_active = bool(record_process and record_process.poll() is None)
        rec_serial = record_device_serial
    return jsonify({
        "status": "ok",
        "logging": logging_active,
        "recording": recording_active,
        "record_device": rec_serial,
    })


@app.route('/api/devices', methods=['GET'])
def list_devices():
    """List connected Android devices/emulators so the UI can offer a picker."""
    try:
        res = subprocess.run(
            [adb_path, "devices", "-l"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
    except FileNotFoundError:
        return jsonify({"status": "error", "message": "ADB executable not found.", "devices": []}), 500
    except subprocess.TimeoutExpired:
        return jsonify({"status": "error", "message": "ADB devices timed out.", "devices": []}), 408
    except Exception as e:
        return jsonify({"status": "error", "message": str(e), "devices": []}), 500

    devices = []
    for line in res.stdout.splitlines()[1:]:
        line = line.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        serial, state = parts[0], parts[1]
        if state != "device":
            continue
        model = next((p.split(':', 1)[1] for p in parts[2:] if p.startswith("model:")), "")
        devices.append({"serial": serial, "model": model})

    return jsonify({"status": "success", "devices": devices})


@app.route('/')
def index():
    global last_heartbeat_time, has_client_connected, last_tab_closed_time
    now = time.time()
    with heartbeat_lock:
        last_heartbeat_time = now
        has_client_connected = True
        last_tab_closed_time = None
    return send_from_directory(APP_DIR, 'index.html')


@app.route('/<path:path>')
def static_files(path):
    allowed_files = {'index.html', 'style.css', 'app.js', 'icon.svg'}
    if path in allowed_files:
        return send_from_directory(APP_DIR, path)
    return jsonify({"status": "error", "message": "Not found"}), 404


@app.route('/api/clear', methods=['POST'])
def clear_logs():
    data = request.get_json(silent=True) or {}
    target_os = data.get('os', 'android')
    try:
        serial = validate_serial(data.get('device'))
    except ValueError as e:
        return jsonify({"status": "error", "message": str(e)}), 400

    if target_os == 'ios':
        return jsonify({"status": "success", "message": "iOS does not require manual clearing."})

    try:
        check_adb_status(serial)
        res = subprocess.run(
            build_adb_cmd(serial, "logcat", "-c"),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        if res.returncode == 0:
            return jsonify({"status": "success", "message": "Logs cleared successfully."})
        return jsonify({"status": "error", "message": res.stderr.strip() or "ADB error."}), 400
    except RuntimeError as e:
        return jsonify({"status": "error", "message": str(e)}), 400
    except subprocess.TimeoutExpired:
        return jsonify({"status": "error", "message": "ADB timed out. Is your device connected?"}), 408
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route('/api/connect_wireless', methods=['POST'])
def connect_wireless():
    data = request.get_json(silent=True) or {}
    try:
        ip = validate_ip_target(data.get('ip'))
    except ValueError:
        return jsonify({"status": "error", "message": "Valid IP address is required"}), 400

    target_ip = ip if ":" in ip else f"{ip}:5555"
    try:
        res = subprocess.run(
            [adb_path, "connect", target_ip],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
        )
        output = res.stdout.strip() or res.stderr.strip()
        if "connected to" in output.lower() or "already connected" in output.lower():
            return jsonify({"status": "success", "message": output})
        return jsonify({"status": "error", "message": output or "Connection failed."}), 400
    except subprocess.TimeoutExpired:
        return jsonify({"status": "error", "message": "Connection timed out."}), 408
    except FileNotFoundError:
        return jsonify({"status": "error", "message": "ADB executable not found."}), 500
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route('/api/disconnect_wireless', methods=['POST'])
def disconnect_wireless():
    try:
        res = subprocess.run(
            [adb_path, "disconnect"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
        )
        output = res.stdout.strip() or res.stderr.strip()
        if res.returncode == 0:
            return jsonify({"status": "success", "message": output or "Disconnected wireless devices."})
        return jsonify({"status": "error", "message": output or "Disconnect failed."}), 400
    except subprocess.TimeoutExpired:
        return jsonify({"status": "error", "message": "Disconnection timed out."}), 408
    except FileNotFoundError:
        return jsonify({"status": "error", "message": "ADB executable not found."}), 500
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route('/api/wireless/tcpip', methods=['POST'])
def wireless_tcpip():
    data = request.get_json(silent=True) or {}
    try:
        serial = validate_serial(data.get('device'))
    except ValueError as e:
        return jsonify({"status": "error", "message": str(e)}), 400

    try:
        check_adb_status(serial)
        res = subprocess.run(
            build_adb_cmd(serial, "tcpip", "5555"),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        output = res.stdout.strip() or res.stderr.strip()
        if res.returncode == 0:
            return jsonify({"status": "success", "message": "ADB restarted in TCP mode. You can now unplug your USB cable."})
        return jsonify({"status": "error", "message": output or "Failed to start TCP mode."}), 400
    except RuntimeError as e:
        return jsonify({"status": "error", "message": str(e)}), 400
    except subprocess.TimeoutExpired:
        return jsonify({"status": "error", "message": "ADB timed out. Is a device connected via USB?"}), 408
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route('/api/wireless/pair', methods=['POST'])
def wireless_pair():
    data = request.get_json(silent=True) or {}
    try:
        ip = validate_ip_target(data.get('ip'))
        code = validate_pair_code(data.get('code'))
    except ValueError as e:
        return jsonify({"status": "error", "message": str(e)}), 400

    try:
        res = subprocess.run(
            [adb_path, "pair", ip, code],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
        )
        output = res.stdout.strip() or res.stderr.strip()
        if "successfully paired" in output.lower() or "success" in output.lower():
            return jsonify({"status": "success", "message": output})
        return jsonify({"status": "error", "message": output or "Pairing failed."}), 400
    except subprocess.TimeoutExpired:
        return jsonify({"status": "error", "message": "Pairing timed out."}), 408
    except FileNotFoundError:
        return jsonify({"status": "error", "message": "ADB executable not found."}), 500
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500


def _stop_log_locked():
    """Stop active log process, thread, and file handle. Caller must hold log_state_lock."""
    global log_process, log_file_handle, log_thread
    log_stop_event.set()
    if log_process:
        try:
            log_process.terminate()
            log_process.wait(timeout=3)
        except Exception:
            try:
                log_process.kill()
                log_process.wait(timeout=1)
            except Exception:
                pass
        log_process = None
    if log_thread and log_thread.is_alive():
        log_thread.join(timeout=2)
        log_thread = None
    if log_file_handle and not log_file_handle.closed:
        try:
            log_file_handle.close()
        except Exception:
            pass
        log_file_handle = None


@app.route('/api/start', methods=['POST'])
def start_logging():
    global log_process, log_file_handle, log_thread
    data = request.get_json(silent=True) or {}
    raw_filename = data.get('filename', 'bug_log.txt')
    target_os = data.get('os', 'android')
    app_filter = str(data.get('app_filter') or '').strip()

    try:
        serial = validate_serial(data.get('device'))
    except ValueError as e:
        return jsonify({"status": "error", "message": str(e)}), 400

    # Pre-flight checks before creating any output file
    if target_os == 'ios':
        if sys.platform == 'win32':
            return jsonify({"status": "error", "message": "iOS live logging is not supported on Windows."}), 400
        if not shutil.which("idevicesyslog"):
            return jsonify({"status": "error", "message": "idevicesyslog not found. Install libimobiledevice-utils."}), 400
    else:
        try:
            check_adb_status(serial)
        except RuntimeError as e:
            return jsonify({"status": "error", "message": str(e)}), 400

    with log_state_lock:
        _stop_log_locked()

        try:
            filepath = get_session_path(raw_filename, "[logs]", ".txt")
        except ValueError as e:
            return jsonify({"status": "error", "message": str(e)}), 400

        try:
            log_file_handle = open(filepath, 'w', encoding='utf-8', errors='replace')

            if target_os == 'ios':
                cmd = ["idevicesyslog"]
                reconnect_cmd = None
                worker_filter = app_filter or None
            else:
                cmd = build_adb_cmd(serial, "logcat", "-v", "threadtime")
                reconnect_cmd = build_adb_cmd(serial, "logcat", "-v", "threadtime", "-T", "1")
                if app_filter:
                    cmd.extend(["-e", app_filter])
                    reconnect_cmd.extend(["-e", app_filter])
                worker_filter = None

            startup_errors = []
            log_process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding='utf-8',
                errors='replace',
                bufsize=1,
            )

            # Start draining stdout immediately so high-volume logs never block the 64 KB pipe
            log_stop_event.clear()
            log_thread = threading.Thread(
                target=log_reader_worker,
                args=(log_process, log_file_handle, log_stop_event, worker_filter, reconnect_cmd, startup_errors),
                daemon=True,
            )
            log_thread.start()

            # Brief check for immediate startup failure (e.g. invalid -e regex)
            time.sleep(0.25)
            if log_process.poll() is not None:
                log_thread.join(timeout=1.0)
                if not log_thread.is_alive():
                    err_output = "\n".join(startup_errors).strip()
                    log_process = None
                    log_thread = None
                    if log_file_handle and not log_file_handle.closed:
                        try:
                            log_file_handle.close()
                        except Exception:
                            pass
                    log_file_handle = None
                    if os.path.exists(filepath):
                        try:
                            os.remove(filepath)
                        except Exception:
                            pass
                    return jsonify({
                        "status": "error",
                        "message": err_output or "Log process exited immediately. Check device connection or filter regex.",
                    }), 400

            return jsonify({"status": "success", "filepath": filepath})
        except FileNotFoundError as e:
            if log_file_handle and not log_file_handle.closed:
                try:
                    log_file_handle.close()
                except Exception:
                    pass
            log_file_handle = None
            if os.path.exists(filepath):
                try:
                    os.remove(filepath)
                except Exception:
                    pass
            return jsonify({"status": "error", "message": f"Command not found: {e.filename}. Is the tool installed?"}), 500
        except Exception as e:
            _stop_log_locked()
            if os.path.exists(filepath):
                try:
                    os.remove(filepath)
                except Exception:
                    pass
            return jsonify({"status": "error", "message": str(e)}), 500


@app.route('/api/stream')
def stream_logs():
    def generate():
        client_queue = queue.Queue(maxsize=10000)
        with log_subscribers_lock:
            log_subscribers.append(client_queue)

        try:
            time.sleep(0.1)
            with log_state_lock:
                proc = log_process
                thread = log_thread
            if not proc or (proc.poll() is not None and (not thread or not thread.is_alive())):
                yield "data: [SYS] No active log process.\n\n"
                return

            while True:
                try:
                    line = client_queue.get(timeout=1.0)
                    batch = [line]
                    while len(batch) < 50:
                        try:
                            batch.append(client_queue.get_nowait())
                        except queue.Empty:
                            break

                    out_chunks = []
                    ended = False
                    for item in batch:
                        if item is None:
                            out_chunks.append("data: [SYS] Log process ended.\n\n")
                            ended = True
                            break
                        out_chunks.append(f"data: {item}\n\n")

                    if out_chunks:
                        yield "".join(out_chunks)
                    if ended:
                        break
                except queue.Empty:
                    with log_state_lock:
                        cur_proc = log_process
                        cur_thread = log_thread
                    if not cur_proc or (cur_proc.poll() is not None and (not cur_thread or not cur_thread.is_alive())):
                        yield "data: [SYS] Log process ended.\n\n"
                        break
                    yield ": heartbeat\n\n"
        finally:
            with log_subscribers_lock:
                if client_queue in log_subscribers:
                    log_subscribers.remove(client_queue)

    return Response(
        generate(),
        mimetype='text/event-stream',
        headers={
            'Cache-Control': 'no-cache',
            'X-Accel-Buffering': 'no',
        },
    )


@app.route('/api/stop', methods=['POST'])
def stop_logging():
    with log_state_lock:
        _stop_log_locked()
    return jsonify({"status": "success", "message": "Log collection stopped."})


@app.route('/api/screenshot', methods=['POST'])
def take_screenshot():
    data = request.get_json(silent=True) or {}
    target_os = data.get('os', 'android')
    session_name = data.get('filename', 'bug_log')
    safe_session = sanitize_filename(session_name)

    try:
        serial = validate_serial(data.get('device'))
    except ValueError as e:
        return jsonify({"status": "error", "message": str(e)}), 400

    if target_os == 'ios':
        if sys.platform == 'win32':
            return jsonify({"status": "error", "message": "iOS screenshots are not supported on Windows."}), 400
    else:
        try:
            check_adb_status(serial)
        except RuntimeError as e:
            return jsonify({"status": "error", "message": str(e)}), 400

    try:
        filepath = get_session_path(session_name, "[image]", ".png")
    except ValueError as e:
        return jsonify({"status": "error", "message": str(e)}), 400

    try:
        if target_os == 'ios':
            res = subprocess.run(
                ["idevicescreenshot", filepath],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
            )
            if res.returncode != 0:
                if os.path.exists(filepath):
                    os.remove(filepath)
                return jsonify({"status": "error", "message": res.stderr.strip() or "Screenshot failed"}), 400
        else:
            with open(filepath, 'wb') as f:
                res = subprocess.run(
                    build_adb_cmd(serial, "exec-out", "screencap", "-p"),
                    stdout=f,
                    stderr=subprocess.PIPE,
                    timeout=10,
                )
            if res.returncode != 0:
                if os.path.exists(filepath):
                    os.remove(filepath)
                err = res.stderr.decode('utf-8', errors='replace').strip() if res.stderr else "Screenshot failed"
                return jsonify({"status": "error", "message": err}), 400

            # Verify a valid non-empty PNG was written (FLAG_SECURE or locked screens can produce 0 bytes)
            valid_png = False
            if os.path.exists(filepath) and os.path.getsize(filepath) >= 8:
                with open(filepath, 'rb') as f:
                    valid_png = f.read(8).startswith(b'\x89PNG')
            if not valid_png:
                if os.path.exists(filepath):
                    os.remove(filepath)
                return jsonify({
                    "status": "error",
                    "message": "Captured empty or invalid screenshot. The screen may be locked or protected by FLAG_SECURE.",
                }), 400

        return jsonify({"status": "success", "message": f"Saved {os.path.basename(filepath)} to collected_data/{safe_session}/"})
    except FileNotFoundError as e:
        if os.path.exists(filepath):
            os.remove(filepath)
        return jsonify({"status": "error", "message": f"Command not found: {e.filename}."}), 400
    except subprocess.TimeoutExpired:
        if os.path.exists(filepath):
            os.remove(filepath)
        return jsonify({"status": "error", "message": "Screenshot timed out. Is the device connected?"}), 408
    except Exception as e:
        if os.path.exists(filepath):
            os.remove(filepath)
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route('/api/record/start', methods=['POST'])
def start_record():
    global record_process, record_device_serial, record_log_file
    data = request.get_json(silent=True) or {}
    target_os = data.get('os', 'android')
    if target_os == 'ios':
        return jsonify({"status": "error", "message": "Screen recording not supported on iOS via this tool"}), 400

    try:
        serial = validate_serial(data.get('device'))
    except ValueError as e:
        return jsonify({"status": "error", "message": str(e)}), 400

    try:
        check_adb_status(serial)
    except RuntimeError as e:
        return jsonify({"status": "error", "message": str(e)}), 400

    with record_state_lock:
        if record_process and record_process.poll() is None:
            return jsonify({"status": "error", "message": "Recording already in progress"}), 400

        rec_tmp = None
        try:
            subprocess.run(
                build_adb_cmd(serial, "shell", "settings", "put", "system", "show_touches", "1"),
                timeout=5,
                capture_output=True,
            )
            time.sleep(0.5)
            rec_tmp = tempfile.TemporaryFile(mode='w+', encoding='utf-8', errors='replace')
            proc = subprocess.Popen(
                build_adb_cmd(serial, "shell", "screenrecord", "--bit-rate", "2000000", "/sdcard/bug_record.mp4"),
                stdout=rec_tmp,
                stderr=rec_tmp,
            )

            time.sleep(1.0)
            if proc.poll() is not None:
                err_out = ""
                try:
                    rec_tmp.seek(0)
                    err_out = rec_tmp.read().strip()
                except Exception:
                    pass
                try:
                    rec_tmp.close()
                except Exception:
                    pass
                try:
                    subprocess.run(
                        build_adb_cmd(serial, "shell", "settings", "put", "system", "show_touches", "0"),
                        timeout=5,
                        capture_output=True,
                    )
                except Exception:
                    pass
                return jsonify({
                    "status": "error",
                    "message": err_out or "Failed to start screen recording. Device might be disconnected or screenrecord not supported.",
                }), 400

            record_process = proc
            record_device_serial = serial
            record_log_file = rec_tmp
            return jsonify({"status": "success", "message": "Screen recording started (touches visible)"})
        except Exception as e:
            if rec_tmp:
                try:
                    rec_tmp.close()
                except Exception:
                    pass
            try:
                subprocess.run(
                    build_adb_cmd(serial, "shell", "settings", "put", "system", "show_touches", "0"),
                    timeout=5,
                    capture_output=True,
                )
            except Exception:
                pass
            return jsonify({"status": "error", "message": str(e)}), 500


@app.route('/api/record/stop', methods=['POST'])
def stop_record():
    global record_process, record_device_serial, record_log_file
    data = request.get_json(silent=True) or {}
    target_os = data.get('os', 'android')
    if target_os == 'ios':
        return jsonify({"status": "error", "message": "Not supported on iOS"}), 400

    try:
        req_serial = validate_serial(data.get('device'))
    except ValueError as e:
        return jsonify({"status": "error", "message": str(e)}), 400

    session_name = data.get('filename', 'bug_log')
    safe_session = sanitize_filename(session_name)

    with record_state_lock:
        serial = record_device_serial or req_serial

        has_remote_recording = False
        try:
            chk = subprocess.run(
                build_adb_cmd(serial, "shell", "pidof", "screenrecord"),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=3,
            )
            if chk.returncode == 0 and chk.stdout.strip():
                has_remote_recording = True
        except Exception:
            pass

        if not record_process and not has_remote_recording:
            return jsonify({"status": "error", "message": "No recording in progress"}), 400

        try:
            subprocess.run(
                build_adb_cmd(serial, "shell", "pkill", "-2", "screenrecord"),
                timeout=5,
                capture_output=True,
            )
        except Exception:
            pass

        if record_process:
            try:
                record_process.wait(timeout=4)
            except Exception:
                try:
                    record_process.terminate()
                except Exception:
                    pass
            record_process = None
        if record_log_file:
            try:
                record_log_file.close()
            except Exception:
                pass
            record_log_file = None
        record_device_serial = None

    try:
        filepath = get_session_path(session_name, "[video]", ".mp4")
    except ValueError as e:
        try:
            subprocess.run(
                build_adb_cmd(serial, "shell", "settings", "put", "system", "show_touches", "0"),
                timeout=5,
                capture_output=True,
            )
        except Exception:
            pass
        return jsonify({"status": "error", "message": str(e)}), 400

    try:
        time.sleep(1.0)  # Allow device a moment to finalize and flush MP4 index
        res = subprocess.run(
            build_adb_cmd(serial, "pull", "/sdcard/bug_record.mp4", filepath),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        try:
            subprocess.run(build_adb_cmd(serial, "shell", "rm", "-f", "/sdcard/bug_record.mp4"), timeout=5, capture_output=True)
        except Exception:
            pass

        if res.returncode == 0 and os.path.exists(filepath) and os.path.getsize(filepath) > 0:
            return jsonify({"status": "success", "message": f"Saved {os.path.basename(filepath)} to collected_data/{safe_session}/"})

        if os.path.exists(filepath):
            try:
                os.remove(filepath)
            except Exception:
                pass
        err_msg = res.stderr.strip() or res.stdout.strip() or "Pull failed"
        return jsonify({"status": "error", "message": err_msg}), 400
    except subprocess.TimeoutExpired:
        if os.path.exists(filepath):
            try:
                os.remove(filepath)
            except Exception:
                pass
        return jsonify({"status": "error", "message": "Download timed out."}), 408
    except Exception as e:
        if os.path.exists(filepath):
            try:
                os.remove(filepath)
            except Exception:
                pass
        return jsonify({"status": "error", "message": str(e)}), 500
    finally:
        try:
            subprocess.run(
                build_adb_cmd(serial, "shell", "settings", "put", "system", "show_touches", "0"),
                timeout=5,
                capture_output=True,
            )
        except Exception:
            pass


@app.route('/api/crash', methods=['POST'])
def extract_crash():
    data = request.get_json(silent=True) or {}
    target_os = data.get('os', 'android')
    if target_os == 'ios':
        return jsonify({"status": "error", "message": "Not supported on iOS via this tool"}), 400

    try:
        serial = validate_serial(data.get('device'))
    except ValueError as e:
        return jsonify({"status": "error", "message": str(e)}), 400

    try:
        check_adb_status(serial)
    except RuntimeError as e:
        return jsonify({"status": "error", "message": str(e)}), 400

    session_name = data.get('filename', 'bug_log')
    safe_session = sanitize_filename(session_name)
    try:
        filepath = get_session_path(session_name, "[crash]", ".txt")
    except ValueError as e:
        return jsonify({"status": "error", "message": str(e)}), 400

    try:
        res = subprocess.run(
            build_adb_cmd(serial, "logcat", "-b", "crash", "-d"),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        if res.returncode == 0:
            meaningful_lines = [
                line for line in res.stdout.splitlines()
                if line.strip() and not line.startswith("--------- beginning of ")
            ]
            if not meaningful_lines:
                return jsonify({"status": "error", "message": "No crash logs found on device."}), 404
            with open(filepath, 'w', encoding='utf-8', errors='replace') as f:
                f.write(res.stdout)
            return jsonify({"status": "success", "message": f"Saved {os.path.basename(filepath)} to collected_data/{safe_session}/"})
        return jsonify({"status": "error", "message": res.stderr.strip() or "ADB error"}), 400
    except subprocess.TimeoutExpired:
        return jsonify({"status": "error", "message": "ADB timed out."}), 408
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route('/api/meminfo', methods=['POST'])
def get_meminfo():
    data = request.get_json(silent=True) or {}
    target_os = data.get('os', 'android')
    if target_os == 'ios':
        return jsonify({"status": "error", "message": "Memory dumpsys not supported on iOS"}), 400

    try:
        serial = validate_serial(data.get('device'))
    except ValueError as e:
        return jsonify({"status": "error", "message": str(e)}), 400

    pkg = str(data.get('package') or '').strip()
    session_name = data.get('filename', 'bug_log')
    safe_session = sanitize_filename(session_name)
    save_to_file = data.get('save', True)

    if pkg and (pkg.startswith('-') or not _PACKAGE_RE.match(pkg)):
        return jsonify({"status": "error", "message": "Invalid package name."}), 400

    try:
        check_adb_status(serial)
    except RuntimeError as e:
        return jsonify({"status": "error", "message": str(e)}), 400

    adb_args = ["shell", "dumpsys", "meminfo"]
    if pkg:
        adb_args.append(pkg)
        safe_pkg = pkg.replace(':', '_')
        prefix = f"[meminfo_{safe_pkg}]"
    else:
        prefix = "[meminfo_system]"

    try:
        res = subprocess.run(
            build_adb_cmd(serial, *adb_args),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
        )
        if res.returncode == 0:
            output = res.stdout
            if not output.strip():
                return jsonify({"status": "error", "message": "Empty meminfo output received from device."}), 404
            if pkg and "No process found for:" in output:
                return jsonify({"status": "error", "message": f"No running process found for: {pkg}"}), 404

            saved_msg = ""
            if save_to_file:
                try:
                    filepath = get_session_path(session_name, prefix, ".txt")
                    with open(filepath, 'w', encoding='utf-8', errors='replace') as f:
                        f.write(output)
                    saved_msg = f"Saved {os.path.basename(filepath)} to collected_data/{safe_session}/"
                except Exception as save_err:
                    saved_msg = f"Meminfo retrieved, but failed to save file: {save_err}"

            return jsonify({
                "status": "success",
                "package": pkg or "system",
                "meminfo": output,
                "message": saved_msg or "Meminfo retrieved successfully.",
            })
        return jsonify({"status": "error", "message": res.stderr.strip() or "ADB error running meminfo"}), 400
    except subprocess.TimeoutExpired:
        return jsonify({"status": "error", "message": "ADB dumpsys meminfo timed out."}), 408
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route('/api/health', methods=['GET'])
def health_check():
    target_os = request.args.get('os', 'android')
    try:
        serial = validate_serial(request.args.get('device'))
    except ValueError as e:
        return jsonify({"os": target_os, "connected": False, "message": str(e)}), 400

    status_info = {
        "os": target_os,
        "connected": False,
        "message": "",
    }

    try:
        if target_os == 'ios':
            if sys.platform == 'win32':
                status_info["message"] = "iOS not supported on Windows."
            else:
                res = subprocess.run(
                    ["idevice_id", "-l"],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=5,
                )
                if res.returncode == 0 and res.stdout.strip():
                    status_info["connected"] = True
                    status_info["message"] = f"iOS device connected: {res.stdout.strip().splitlines()[0]}"
                else:
                    status_info["message"] = "No iOS device found or device is not trusted."
        else:
            res = subprocess.run(
                build_adb_cmd(serial, "get-state"),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
            )
            if res.returncode == 0 and res.stdout.strip() == "device":
                status_info["connected"] = True
                status_info["message"] = "Android device connected and authorized."
            else:
                status_info["message"] = res.stderr.strip() or res.stdout.strip() or "No Android device connected."
    except FileNotFoundError:
        status_info["message"] = (
            "libimobiledevice (idevice_id) is not installed."
            if target_os == 'ios'
            else "ADB executable not found."
        )
    except subprocess.TimeoutExpired:
        status_info["message"] = "Device check timed out."
    except Exception as e:
        status_info["message"] = f"Error checking connection: {str(e)}"

    return jsonify(status_info)


@app.route('/api/files/push', methods=['POST'])
def api_files_push():
    try:
        serial = validate_serial(request.form.get('device'))
    except ValueError as e:
        return jsonify({"status": "error", "message": str(e)}), 400

    try:
        check_adb_status(serial)
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 400

    dest_dir = request.form.get('path', '/sdcard/Download/')
    if not is_safe_device_path(dest_dir):
        return jsonify({"status": "error", "message": "Invalid destination path."}), 400

    if 'file' not in request.files:
        return jsonify({"status": "error", "message": "No file part"}), 400
    file = request.files['file']
    if not file or file.filename == '':
        return jsonify({"status": "error", "message": "No selected file"}), 400

    raw_filename = os.path.basename(file.filename)
    filename = werkzeug.utils.secure_filename(raw_filename)
    if not filename:
        ext = os.path.splitext(raw_filename)[1] or ".bin"
        filename = f"upload_{int(time.time())}{ext}"

    tmp_path = os.path.join(tempfile.gettempdir(), f"{uuid.uuid4().hex}_{filename}")
    file.save(tmp_path)

    remote_dest = f"{dest_dir.rstrip('/')}/{filename}"

    try:
        subprocess.run(
            build_adb_cmd(serial, "push", tmp_path, remote_dest),
            check=True,
            capture_output=True,
            timeout=120,
        )
        return jsonify({"status": "success", "message": f"Pushed {filename} to {dest_dir.rstrip('/')}/"})
    except subprocess.TimeoutExpired:
        return jsonify({"status": "error", "message": "File push timed out."}), 408
    except subprocess.CalledProcessError as e:
        err = e.stderr.decode('utf-8', errors='replace') if e.stderr else "Push failed"
        return jsonify({"status": "error", "message": f"Push failed: {err}"}), 500
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass


@app.route('/api/files/list', methods=['POST'])
def api_files_list():
    data = request.get_json(silent=True) or {}
    try:
        serial = validate_serial(data.get('device'))
    except ValueError as e:
        return jsonify({"status": "error", "message": str(e)}), 400

    try:
        check_adb_status(serial)
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 400

    path = data.get('path', '/sdcard/Download/')
    if not is_safe_device_path(path):
        return jsonify({"status": "error", "message": "Invalid path characters"}), 400

    list_path = path if path.endswith('/') else path + '/'

    try:
        remote_cmd = f"ls -1p {shlex.quote(list_path)}"
        result = subprocess.run(
            build_adb_cmd(serial, "shell", remote_cmd),
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
        )
        files = result.stdout.strip().split('\n')
        files = [f.strip() for f in files if f.strip() and not f.startswith('ls:')]

        parsed_files = []
        for f in files:
            is_dir = f.endswith('/')
            name = f[:-1] if is_dir else f
            parsed_files.append({"name": name, "is_dir": is_dir})

        return jsonify({"status": "success", "files": parsed_files, "path": list_path})
    except subprocess.TimeoutExpired:
        return jsonify({"status": "error", "message": "Directory listing timed out."}), 408
    except subprocess.CalledProcessError as e:
        detail = (e.stderr or e.stdout or "").strip()
        return jsonify({"status": "error", "message": f"List failed: {detail}"}), 400
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route('/api/files/pull', methods=['GET'])
def api_files_pull():
    try:
        serial = validate_serial(request.args.get('device'))
    except ValueError as e:
        return jsonify({"status": "error", "message": str(e)}), 400

    try:
        check_adb_status(serial)
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 400

    path = request.args.get('path')
    if not path:
        return jsonify({"status": "error", "message": "Missing path parameter"}), 400
    if not is_safe_device_path(path):
        return jsonify({"status": "error", "message": "Invalid path characters"}), 400

    clean_path = path.rstrip('/')
    if not clean_path:
        return jsonify({"status": "error", "message": "Cannot pull root directory"}), 400
    filename = clean_path.split('/')[-1]
    if not filename:
        return jsonify({"status": "error", "message": "Invalid file path"}), 400

    safe_tmp_name = werkzeug.utils.secure_filename(filename) or "downloaded_file"
    tmp_path = os.path.join(tempfile.gettempdir(), f"{uuid.uuid4().hex}_{safe_tmp_name}")

    try:
        subprocess.run(
            build_adb_cmd(serial, "pull", clean_path, tmp_path),
            check=True,
            capture_output=True,
            timeout=120,
        )
    except subprocess.TimeoutExpired:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass
        return jsonify({"status": "error", "message": "File pull timed out."}), 408
    except subprocess.CalledProcessError as e:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass
        err = e.stderr.decode('utf-8', errors='replace') if e.stderr else "Pull failed"
        return jsonify({"status": "error", "message": f"Pull failed: {err.strip()}"}), 500
    except Exception as e:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass
        return jsonify({"status": "error", "message": str(e)}), 500

    def stream_and_cleanup():
        try:
            with open(tmp_path, 'rb') as f:
                while True:
                    chunk = f.read(65536)
                    if not chunk:
                        break
                    yield chunk
        finally:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except Exception:
                    pass

    header_filename = filename.replace('"', '').replace('\r', '').replace('\n', '')
    return Response(
        stream_and_cleanup(),
        mimetype='application/octet-stream',
        headers={
            'Content-Disposition': f'attachment; filename="{header_filename}"',
        },
    )


def is_port_in_use_error(exc):
    """Detect port-already-in-use OSError across Linux (98), macOS (48), and Windows (10048)."""
    return (
        "Address already in use" in str(exc)
        or getattr(exc, 'errno', None) in (98, 48, 10048)
        or getattr(exc, 'winerror', None) == 10048
    )


if __name__ == '__main__':
    start_watchdog()
    print("=====================================================")
    print("OmniLog Web Server")
    print("=====================================================")
    print(f"  ADB path: {adb_path}")
    print("  Starting server on http://127.0.0.1:8085")
    print("  Press Ctrl+C to quit.")
    print("=====================================================")
    try:
        app.run(host='127.0.0.1', port=8085, threaded=True, debug=False)
    except OSError as e:
        if is_port_in_use_error(e):
            print("\n[!] Error: Port 8085 is already in use by another process.")
            print("    Please close the existing OmniLog server or kill the process using port 8085.")
        else:
            print(f"\n[!] Server error: {e}")
        sys.exit(1)
