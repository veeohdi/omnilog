#!/usr/bin/env python3
"""
Cross-platform updater for OmniLog.

Can run safely from a temporary copy via `--dir <app_dir>` so updating on Windows
never overwrites the running script or gets blocked by cmd.exe batch-offset bugs.
Supports both Git-based clones (`git pull`) and GitHub ZIP downloads (no Git
required), stops bundled ADB daemons beforehand so Windows binaries aren't locked,
preserves `collected_data/` and `.venv/`, and ensures Flask is installed.
"""
import argparse
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile

DEFAULT_ZIP_URL = "https://github.com/veeohdi/omnilog/archive/refs/heads/main.zip"
PRESERVED_DIRS = {"collected_data", ".venv", "venv", ".git", "__pycache__"}


def stop_adb_daemons(app_dir):
    """Stop any running adb server so Windows doesn't lock adb.exe or its DLLs."""
    candidates = []
    if os.name == "nt":
        bundled = os.path.join(app_dir, "windows", "deps", "adb.exe")
        if os.path.exists(bundled):
            candidates.append(bundled)
    else:
        bundled = os.path.join(app_dir, "deps", "adb")
        if os.path.exists(bundled):
            candidates.append(bundled)

    sys_adb = shutil.which("adb")
    if sys_adb:
        candidates.append(sys_adb)

    seen = set()
    for adb_bin in candidates:
        norm = os.path.normcase(os.path.abspath(adb_bin)) if os.path.sep in adb_bin else adb_bin
        if norm in seen:
            continue
        seen.add(norm)
        try:
            subprocess.run(
                [adb_bin, "kill-server"],
                capture_output=True,
                timeout=5,
            )
        except Exception:
            pass

    if os.name == "nt":
        time.sleep(0.5)


def check_running_server():
    """Warn if an OmniLog server is currently active on port 8085."""
    try:
        with urllib.request.urlopen("http://127.0.0.1:8085/api/ping", timeout=1) as resp:
            if resp.status == 200:
                print("[~] Notice: OmniLog server is currently running on port 8085.")
                print("    Please close and restart OmniLog after the update finishes.")
                return True
    except Exception:
        pass
    return False


def update_with_git(app_dir):
    """Update an existing Git clone safely, stashing local changes if needed."""
    try:
        fetch = subprocess.run(
            ["git", "fetch", "origin"],
            cwd=app_dir,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
        if fetch.returncode != 0:
            err = fetch.stderr.strip() or fetch.stdout.strip() or "git fetch failed"
            return False, err

        status = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=app_dir,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
        )
        if status.returncode == 0 and status.stdout.strip():
            print("[~] Local modifications detected; stashing them as 'omnilog-auto-update-backup'...")
            stash = subprocess.run(
                ["git", "stash", "push", "-m", "omnilog-auto-update-backup"],
                cwd=app_dir,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            if stash.returncode != 0:
                err = stash.stderr.strip() or stash.stdout.strip() or "git stash failed"
                return False, f"Failed to stash local changes: {err}"

        pull = subprocess.run(
            ["git", "pull", "--ff-only"],
            cwd=app_dir,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
        if pull.returncode != 0:
            pull = subprocess.run(
                ["git", "pull"],
                cwd=app_dir,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=60,
            )
        if pull.returncode != 0:
            err = pull.stderr.strip() or pull.stdout.strip() or "git pull failed"
            return False, err

        msg = pull.stdout.strip() or "Repository updated via Git."
        return True, msg
    except subprocess.TimeoutExpired:
        return False, "Git update timed out. Please check your network connection."
    except Exception as e:
        return False, str(e)


def _safe_extract_zip(zip_path, extract_dir):
    """Extract zip safely, rejecting Zip-Slip path traversal attempts."""
    real_base = os.path.realpath(extract_dir)
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            member_path = os.path.realpath(os.path.join(extract_dir, member.filename))
            if not (member_path == real_base or member_path.startswith(real_base + os.sep)):
                raise ValueError(f"Unsafe path in update archive: {member.filename!r}")
        zf.extractall(extract_dir)


def _copy_tree_preserving(src_root, dst_root):
    """Copy extracted files into dst_root while preserving user data and venvs."""
    for entry in os.listdir(src_root):
        if entry in PRESERVED_DIRS:
            continue
        src_path = os.path.join(src_root, entry)
        dst_path = os.path.join(dst_root, entry)
        if os.path.isdir(src_path):
            os.makedirs(dst_path, exist_ok=True)
            _copy_tree_preserving(src_path, dst_path)
        else:
            os.makedirs(os.path.dirname(dst_path), exist_ok=True)
            shutil.copy2(src_path, dst_path)


def update_from_zip(app_dir, zip_url=None):
    """Download the latest GitHub ZIP archive and overlay it onto app_dir."""
    url = zip_url or os.environ.get("OMNILOG_UPDATE_ZIP_URL") or DEFAULT_ZIP_URL
    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            zip_path = os.path.join(tmpdir, "omnilog_update.zip")
            extract_dir = os.path.join(tmpdir, "extracted")
            os.makedirs(extract_dir, exist_ok=True)

            print(f"[*] Downloading latest release archive from {url} ...")
            req = urllib.request.Request(url, headers={"User-Agent": "OmniLog-Updater"})
            with urllib.request.urlopen(req, timeout=60) as resp, open(zip_path, "wb") as out_f:
                shutil.copyfileobj(resp, out_f)

            _safe_extract_zip(zip_path, extract_dir)

            # GitHub archives wrap files in a single top-level directory (e.g. omnilog-main/)
            top_entries = [
                os.path.join(extract_dir, name)
                for name in os.listdir(extract_dir)
                if not name.startswith("__MACOSX")
            ]
            if len(top_entries) == 1 and os.path.isdir(top_entries[0]):
                src_root = top_entries[0]
            else:
                src_root = extract_dir

            try:
                _copy_tree_preserving(src_root, app_dir)
            except PermissionError:
                # Windows file lock fallback (e.g. adb.exe restarted mid-update)
                stop_adb_daemons(app_dir)
                time.sleep(1.0)
                try:
                    _copy_tree_preserving(src_root, app_dir)
                except PermissionError as e:
                    return False, (
                        f"File is locked by another process ({e.filename or e}). "
                        "Please close any running OmniLog/ADB windows and try again."
                    )

        return True, "Updated successfully from GitHub archive (collected_data preserved)."
    except ValueError as e:
        return False, str(e)
    except Exception as e:
        return False, f"Archive update failed: {e}"


def restore_posix_permissions(app_dir):
    """Ensure shell scripts, Python entrypoints, and bundled Linux adb are executable."""
    if os.name == "nt":
        return
    targets = [
        "run.sh",
        "server.py",
        "update.py",
        "update_mac_linux.sh",
        "install_ubuntu.sh",
        "install_mac.sh",
        os.path.join("deps", "adb"),
    ]
    for rel in targets:
        path = os.path.join(app_dir, rel)
        if os.path.exists(path):
            try:
                mode = os.stat(path).st_mode
                os.chmod(path, mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            except OSError:
                pass


def get_preferred_python(app_dir):
    """Return the local .venv python if present, otherwise sys.executable."""
    if os.name == "nt":
        venv_py = os.path.join(app_dir, ".venv", "Scripts", "python.exe")
    else:
        venv_py = os.path.join(app_dir, ".venv", "bin", "python")
    if os.path.exists(venv_py):
        return venv_py
    return sys.executable


def ensure_flask_installed(app_dir):
    """Verify Flask is importable in the preferred Python, installing if missing."""
    py = get_preferred_python(app_dir)
    chk = subprocess.run(
        [py, "-c", "import flask"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if chk.returncode == 0:
        return True

    print("[*] Installing/updating Flask dependency...")
    cmd = [py, "-m", "pip", "install", "flask"]
    if os.name != "nt" and ".venv" not in py:
        res = subprocess.run(cmd + ["--break-system-packages"], capture_output=True)
        if res.returncode == 0:
            return True
    res = subprocess.run(cmd)
    return res.returncode == 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Update OmniLog installation.")
    parser.add_argument(
        "--dir",
        default=os.path.dirname(os.path.abspath(__file__)),
        help="Target OmniLog installation directory",
    )
    args = parser.parse_args(argv)
    app_dir = os.path.abspath(args.dir)

    if not os.path.isdir(app_dir):
        print(f"[ERROR] Directory not found: {app_dir}")
        return 1

    print(f"[*] Target directory: {app_dir}")
    stop_adb_daemons(app_dir)
    check_running_server()

    git_dir = os.path.join(app_dir, ".git")
    if os.path.isdir(git_dir) and shutil.which("git"):
        print("[*] Git repository detected — pulling latest changes...")
        ok, msg = update_with_git(app_dir)
    else:
        print("[*] Using Git-free archive update...")
        ok, msg = update_from_zip(app_dir)

    if not ok:
        print(f"\n[ERROR] {msg}")
        return 1

    print(f"[+] {msg}")
    restore_posix_permissions(app_dir)
    if not ensure_flask_installed(app_dir):
        print("[~] Warning: Could not verify Flask installation automatically.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
