import errno
import http.server
import io
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import zipfile
from unittest.mock import MagicMock, patch

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_DIR not in sys.path:
    sys.path.insert(0, REPO_DIR)

import server  # noqa: E402
import update  # noqa: E402
import wait_for_server  # noqa: E402


class _QuietHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


class OmniLogUpdaterAndPlatformTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmpdir.cleanup()

    def _make_zip_bytes(self, entries):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for arcname, content in entries.items():
                zf.writestr(arcname, content)
        return buf.getvalue()

    def test_update_from_zip_preserves_user_data_and_venv(self):
        app_dir = os.path.join(self.tmpdir.name, "omnilog")
        os.makedirs(os.path.join(app_dir, "collected_data", "bug1"))
        os.makedirs(os.path.join(app_dir, ".venv", "Scripts"))
        with open(os.path.join(app_dir, "collected_data", "bug1", "log.txt"), "w") as f:
            f.write("keep-my-logs")
        with open(os.path.join(app_dir, ".venv", "Scripts", "python.exe"), "w") as f:
            f.write("keep-my-venv")
        with open(os.path.join(app_dir, "server.py"), "w") as f:
            f.write("old-server")

        archive_bytes = self._make_zip_bytes({
            "omnilog-main/server.py": "new-server",
            "omnilog-main/new_file.txt": "hello-update",
            "omnilog-main/collected_data/should_not_overwrite.txt": "bad",
            "omnilog-main/.venv/should_not_overwrite.txt": "bad",
        })

        class ZipHandler(_QuietHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Length", str(len(archive_bytes)))
                self.end_headers()
                self.wfile.write(archive_bytes)

        httpd = http.server.HTTPServer(("127.0.0.1", 0), ZipHandler)
        port = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        try:
            ok, msg = update.update_from_zip(app_dir, zip_url=f"http://127.0.0.1:{port}/main.zip")
            self.assertTrue(ok, msg)
        finally:
            httpd.shutdown()
            httpd.server_close()

        with open(os.path.join(app_dir, "server.py")) as f:
            self.assertEqual(f.read(), "new-server")
        with open(os.path.join(app_dir, "new_file.txt")) as f:
            self.assertEqual(f.read(), "hello-update")
        with open(os.path.join(app_dir, "collected_data", "bug1", "log.txt")) as f:
            self.assertEqual(f.read(), "keep-my-logs")
        self.assertFalse(os.path.exists(os.path.join(app_dir, "collected_data", "should_not_overwrite.txt")))
        self.assertFalse(os.path.exists(os.path.join(app_dir, ".venv", "should_not_overwrite.txt")))

    def test_update_from_zip_rejects_zip_slip(self):
        app_dir = os.path.join(self.tmpdir.name, "omnilog_zipslip")
        os.makedirs(app_dir)
        evil_zip = self._make_zip_bytes({
            "../../evil.txt": "pwned",
        })

        class EvilZipHandler(_QuietHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Length", str(len(evil_zip)))
                self.end_headers()
                self.wfile.write(evil_zip)

        httpd = http.server.HTTPServer(("127.0.0.1", 0), EvilZipHandler)
        port = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        try:
            ok, msg = update.update_from_zip(app_dir, zip_url=f"http://127.0.0.1:{port}/evil.zip")
            self.assertFalse(ok)
            self.assertIn("Unsafe path", msg)
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_update_with_git_stashes_dirty_tree_and_pulls(self):
        cmds = []

        def fake_run(cmd, **kwargs):
            cmds.append(cmd)
            m = MagicMock()
            m.returncode = 0
            if cmd[:2] == ["git", "status"]:
                m.stdout = " M server.py\n"
            elif cmd[:2] == ["git", "pull"]:
                m.stdout = "Updating abc..def\n"
            else:
                m.stdout = ""
            m.stderr = ""
            return m

        with patch("update.subprocess.run", side_effect=fake_run):
            ok, msg = update.update_with_git(self.tmpdir.name)
            self.assertTrue(ok)
            self.assertIn("Updating", msg)

        self.assertEqual(cmds[0], ["git", "fetch", "origin"])
        self.assertEqual(cmds[1], ["git", "status", "--porcelain"])
        self.assertEqual(cmds[2][:3], ["git", "stash", "push"])
        self.assertEqual(cmds[3], ["git", "pull", "--ff-only"])

    def test_wait_for_server_open_browser_flag(self):
        class PingHandler(_QuietHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"status":"ok"}')

        httpd = http.server.HTTPServer(("127.0.0.1", 0), PingHandler)
        port = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        try:
            with patch.object(wait_for_server, "PING_URL", f"http://127.0.0.1:{port}/api/ping"):
                with patch("wait_for_server.webbrowser.open") as mock_open:
                    rc = wait_for_server.main(["--open-browser"])
                    self.assertEqual(rc, 0)
                    mock_open.assert_called_once_with(wait_for_server.APP_URL)
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_server_is_port_in_use_error(self):
        self.assertTrue(server.is_port_in_use_error(OSError(errno.EADDRINUSE, "Address already in use")))
        self.assertTrue(server.is_port_in_use_error(OSError(98, "in use")))
        self.assertTrue(server.is_port_in_use_error(OSError(48, "in use")))

        win_err = OSError("Only one usage of each socket address is normally permitted")
        win_err.winerror = 10048
        self.assertTrue(server.is_port_in_use_error(win_err))

        self.assertFalse(server.is_port_in_use_error(OSError(errno.EACCES, "Permission denied")))


if __name__ == "__main__":
    unittest.main()
