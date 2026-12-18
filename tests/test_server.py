import io
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, patch

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_DIR not in sys.path:
    sys.path.insert(0, REPO_DIR)

import server  # noqa: E402


class OmniLogServerTests(unittest.TestCase):
    def setUp(self):
        self.client = server.app.test_client()
        self.tmpdir = tempfile.TemporaryDirectory()
        # Reset heartbeat/client tracking before each test
        with server.heartbeat_lock:
            server.has_client_connected = False
            server.active_clients.clear()
            server.last_tab_closed_time = None
            server.last_heartbeat_time = 0.0

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_sanitize_filename_and_session_path(self):
        self.assertEqual(server.sanitize_filename("my_bug.txt"), "my_bug")
        self.assertEqual(server.sanitize_filename("../../etc/passwd"), "etc_passwd")
        self.assertEqual(server.sanitize_filename("..."), "bug_log")
        self.assertEqual(server.sanitize_filename("   "), "bug_log")
        self.assertEqual(len(server.sanitize_filename("a" * 120)), 64)

        with patch.object(server, "APP_DIR", self.tmpdir.name):
            path = server.get_session_path("../weird name!.txt", "[logs]", ".txt")
            real_base = os.path.realpath(os.path.join(self.tmpdir.name, "collected_data"))
            self.assertTrue(path.startswith(real_base + os.sep))
            self.assertTrue(path.endswith(".txt"))

            with self.assertRaises(ValueError):
                server.get_session_path("valid", "../../escape", ".txt")

    def test_is_safe_device_path(self):
        self.assertTrue(server.is_safe_device_path("/sdcard/Download/"))
        self.assertTrue(server.is_safe_device_path("/sdcard/My Folder/file (1) [v2].txt"))
        self.assertTrue(server.is_safe_device_path("/sdcard/café_résumé.log"))

        self.assertFalse(server.is_safe_device_path(""))
        self.assertFalse(server.is_safe_device_path("relative/path"))
        self.assertFalse(server.is_safe_device_path("/sdcard/../etc/passwd"))
        self.assertFalse(server.is_safe_device_path("/sdcard/bad\x00path"))
        self.assertFalse(server.is_safe_device_path("/sdcard/bad\npath"))

    def test_validation_helpers(self):
        self.assertIsNone(server.validate_serial(None))
        self.assertIsNone(server.validate_serial("   "))
        self.assertEqual(server.validate_serial("emulator-5554"), "emulator-5554")
        self.assertEqual(server.validate_serial("192.168.1.50:5555"), "192.168.1.50:5555")
        with self.assertRaises(ValueError):
            server.validate_serial("--help")
        with self.assertRaises(ValueError):
            server.validate_serial("abc;rm -rf")

        self.assertEqual(server.validate_ip_target("192.168.1.2:5555"), "192.168.1.2:5555")
        with self.assertRaises(ValueError):
            server.validate_ip_target("--disconnect")
        with self.assertRaises(ValueError):
            server.validate_ip_target("127.0.0.1 && ls")

        self.assertEqual(server.validate_pair_code("123456"), "123456")
        with self.assertRaises(ValueError):
            server.validate_pair_code("12")
        with self.assertRaises(ValueError):
            server.validate_pair_code("--flag")

    def test_ping_does_not_mark_client_connected(self):
        res = self.client.get("/api/ping")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()["status"], "ok")
        with server.heartbeat_lock:
            self.assertFalse(server.has_client_connected)
            self.assertEqual(server.active_clients, {})

    def test_multitab_heartbeat_and_tab_closed(self):
        self.client.get("/api/heartbeat?client_id=tab1")
        self.client.get("/api/heartbeat?client_id=tab2")
        with server.heartbeat_lock:
            self.assertTrue(server.has_client_connected)
            self.assertIn("tab1", server.active_clients)
            self.assertIn("tab2", server.active_clients)

        # Simulate navigator.sendBeacon sending text/plain JSON body
        res1 = self.client.post(
            "/api/tab_closed?client_id=tab1",
            data=json.dumps({"client_id": "tab1"}),
            content_type="text/plain",
        )
        self.assertEqual(res1.status_code, 200)
        with server.heartbeat_lock:
            self.assertNotIn("tab1", server.active_clients)
            self.assertIn("tab2", server.active_clients)
            self.assertIsNone(server.last_tab_closed_time)

        # Close second tab via text/plain body only
        res2 = self.client.post(
            "/api/tab_closed",
            data=json.dumps({"client_id": "tab2"}),
            content_type="text/plain",
        )
        self.assertEqual(res2.status_code, 200)
        with server.heartbeat_lock:
            self.assertEqual(server.active_clients, {})
            self.assertIsNotNone(server.last_tab_closed_time)

    def test_start_logging_no_orphan_file_without_device(self):
        with patch.object(server, "APP_DIR", self.tmpdir.name):
            with patch("server.check_adb_status", side_effect=RuntimeError("No ADB device connected.")):
                res = self.client.post(
                    "/api/start",
                    json={"filename": "orphan_test", "os": "android"},
                )
                self.assertEqual(res.status_code, 400)
                self.assertEqual(res.get_json()["status"], "error")
            collected = os.path.join(self.tmpdir.name, "collected_data")
            self.assertFalse(os.path.exists(collected))

    def test_screenshot_rejects_empty_or_non_png_and_cleans_up(self):
        def fake_adb_run(cmd, **kwargs):
            # Write non-PNG bytes to stdout file handle
            stdout_f = kwargs.get("stdout")
            if stdout_f is not None:
                stdout_f.write(b"NOT_A_PNG")
            m = MagicMock()
            m.returncode = 0
            m.stderr = b""
            return m

        with patch.object(server, "APP_DIR", self.tmpdir.name):
            with patch("server.check_adb_status", return_value=None):
                with patch("server.subprocess.run", side_effect=fake_adb_run):
                    res = self.client.post(
                        "/api/screenshot",
                        json={"filename": "shot_test", "os": "android"},
                    )
                    self.assertEqual(res.status_code, 400)
                    self.assertIn("FLAG_SECURE", res.get_json()["message"])
            session_dir = os.path.join(self.tmpdir.name, "collected_data", "shot_test")
            self.assertEqual(os.listdir(session_dir), [])

    def test_record_start_failure_and_stop_timeout_restore_show_touches(self):
        calls = []

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            if "pull" in cmd:
                raise subprocess.TimeoutExpired(cmd=cmd, timeout=30)
            m = MagicMock()
            m.returncode = 0
            m.stdout = ""
            m.stderr = ""
            if "pidof" in cmd:
                m.stdout = "1234"
            return m

        dead_proc = MagicMock()
        dead_proc.poll.return_value = 1

        def fake_dead_popen(cmd, **kwargs):
            if kwargs.get("stderr") is not None:
                kwargs["stderr"].write("screenrecord unsupported\n")
                kwargs["stderr"].flush()
            return dead_proc

        with patch("server.check_adb_status", return_value=None):
            with patch("server.subprocess.run", side_effect=fake_run):
                with patch("server.subprocess.Popen", side_effect=fake_dead_popen):
                    with patch("server.time.sleep", return_value=None):
                        res = self.client.post("/api/record/start", json={"os": "android"})
                        self.assertEqual(res.status_code, 400)
                        self.assertIn("screenrecord unsupported", res.get_json()["message"])

        self.assertTrue(any(c[-4:] == ["settings", "put", "system", "show_touches"] or c[-5:] == ["settings", "put", "system", "show_touches", "0"] for c in calls))
        self.assertTrue(any(c[-5:] == ["settings", "put", "system", "show_touches", "0"] for c in calls))

        calls.clear()
        with patch.object(server, "APP_DIR", self.tmpdir.name):
            with patch("server.subprocess.run", side_effect=fake_run):
                with patch("server.time.sleep", return_value=None):
                    res = self.client.post("/api/record/stop", json={"os": "android", "filename": "rec_test"})
                    self.assertEqual(res.status_code, 408)
        self.assertTrue(any(c[-5:] == ["settings", "put", "system", "show_touches", "0"] for c in calls))

    def test_crash_returns_404_when_only_header_present(self):
        m = MagicMock()
        m.returncode = 0
        m.stdout = "--------- beginning of crash\n"
        m.stderr = ""

        with patch.object(server, "APP_DIR", self.tmpdir.name):
            with patch("server.check_adb_status", return_value=None):
                with patch("server.subprocess.run", return_value=m):
                    res = self.client.post("/api/crash", json={"os": "android", "filename": "crash_test"})
                    self.assertEqual(res.status_code, 404)
                    self.assertIn("No crash logs found", res.get_json()["message"])

    def test_meminfo_no_process_and_colon_sanitization(self):
        no_proc = MagicMock()
        no_proc.returncode = 0
        no_proc.stdout = "No process found for: com.example.missing\n"
        no_proc.stderr = ""

        with patch.object(server, "APP_DIR", self.tmpdir.name):
            with patch("server.check_adb_status", return_value=None):
                with patch("server.subprocess.run", return_value=no_proc):
                    res = self.client.post(
                        "/api/meminfo",
                        json={"os": "android", "package": "com.example.missing", "filename": "mem_test"},
                    )
                    self.assertEqual(res.status_code, 404)
                session_dir = os.path.join(self.tmpdir.name, "collected_data", "mem_test")
                self.assertFalse(os.path.exists(session_dir))

                # Process with colon in name should be sanitized in saved filename
                ok_proc = MagicMock()
                ok_proc.returncode = 0
                ok_proc.stdout = "Applications Memory Usage (in Kilobytes):\nTOTAL: 12345"
                ok_proc.stderr = ""
                with patch("server.subprocess.run", return_value=ok_proc):
                    res2 = self.client.post(
                        "/api/meminfo",
                        json={"os": "android", "package": "com.example.app:remote", "filename": "mem_test"},
                    )
                    self.assertEqual(res2.status_code, 200)
                    files = os.listdir(session_dir)
                    self.assertEqual(len(files), 1)
                    self.assertNotIn(":", files[0])
                    self.assertIn("com.example.app_remote", files[0])

    def test_files_list_uses_shlex_quote_and_trailing_slash(self):
        captured_cmds = []

        def fake_run(cmd, **kwargs):
            captured_cmds.append(cmd)
            m = MagicMock()
            m.returncode = 0
            m.stdout = "file (1).txt\nSubdir/\n"
            m.stderr = ""
            return m

        with patch("server.check_adb_status", return_value=None):
            with patch("server.subprocess.run", side_effect=fake_run):
                res = self.client.post(
                    "/api/files/list",
                    json={"path": "/sdcard/My Docs (1)"},
                )
                self.assertEqual(res.status_code, 200)
                body = res.get_json()
                self.assertEqual(body["path"], "/sdcard/My Docs (1)/")
                self.assertEqual(
                    body["files"],
                    [
                        {"name": "file (1).txt", "is_dir": False},
                        {"name": "Subdir", "is_dir": True},
                    ],
                )
                self.assertIn("ls -1p '/sdcard/My Docs (1)/'", captured_cmds[0])

    def test_files_pull_json_error_and_temp_cleanup(self):
        with patch("server.check_adb_status", return_value=None):
            # Missing / invalid path returns JSON 400
            res_bad = self.client.get("/api/files/pull?path=../etc/passwd")
            self.assertEqual(res_bad.status_code, 400)
            self.assertEqual(res_bad.get_json()["status"], "error")

            # Pull failure cleans up and returns JSON 500
            with patch(
                "server.subprocess.run",
                side_effect=subprocess.CalledProcessError(1, ["adb"], stderr=b"remote object does not exist"),
            ):
                res_err = self.client.get("/api/files/pull?path=/sdcard/Download/missing.txt")
                self.assertEqual(res_err.status_code, 500)
                self.assertIn("remote object does not exist", res_err.get_json()["message"])

            # Pull success streams bytes and deletes temp file afterwards
            created_tmps = []

            def fake_pull_success(cmd, **kwargs):
                tmp_target = cmd[-1]
                created_tmps.append(tmp_target)
                with open(tmp_target, "wb") as f:
                    f.write(b"hello-omnilog")
                m = MagicMock()
                m.returncode = 0
                return m

            with patch("server.subprocess.run", side_effect=fake_pull_success):
                res_ok = self.client.get("/api/files/pull?path=/sdcard/Download/hello.txt")
                self.assertEqual(res_ok.status_code, 200)
                self.assertEqual(res_ok.data, b"hello-omnilog")
                self.assertEqual(len(created_tmps), 1)
                self.assertFalse(os.path.exists(created_tmps[0]))

    def test_wireless_rejects_flag_injection(self):
        res1 = self.client.post("/api/connect_wireless", json={"ip": "--help"})
        self.assertEqual(res1.status_code, 400)

        res2 = self.client.post("/api/wireless/pair", json={"ip": "--evil", "code": "123456"})
        self.assertEqual(res2.status_code, 400)

        res3 = self.client.post("/api/wireless/pair", json={"ip": "192.168.1.10:37123", "code": "--bad"})
        self.assertEqual(res3.status_code, 400)

    def test_static_files_work_regardless_of_cwd(self):
        orig_cwd = os.getcwd()
        try:
            os.chdir(tempfile.gettempdir())
            for route in ("/", "/app.js", "/style.css", "/icon.svg"):
                res = self.client.get(route)
                self.assertEqual(res.status_code, 200, f"Failed serving {route}")
                res.close()
        finally:
            os.chdir(orig_cwd)

    def test_log_reader_auto_reconnects_on_unexpected_exit(self):
        stop_event = threading.Event()
        sub_q = queue.Queue()
        log_path = os.path.join(self.tmpdir.name, "reconnect.txt")
        fh = open(log_path, "w", encoding="utf-8")

        proc1 = MagicMock()
        proc1.stdout = io.StringIO("12-18 10:00:00.000  1  1 I Test: first\n")
        proc1.poll.return_value = 1
        proc1.wait.return_value = 1

        class _StoppingStdout:
            def __init__(self):
                self._calls = 0

            def readline(self):
                self._calls += 1
                if self._calls == 1:
                    return "12-18 10:00:01.000  1  1 I Test: second\n"
                stop_event.set()
                return ""

        proc2 = MagicMock()
        proc2.stdout = _StoppingStdout()
        proc2.poll.return_value = 0

        # Simulate proc1 running for 1.0s (>= 0.5s threshold) before hitting EOF
        mono_values = iter([100.0, 100.1, 100.2, 101.0, 101.1, 101.2, 101.3, 101.4])

        def fake_monotonic():
            return next(mono_values, 102.0)

        with server.log_subscribers_lock:
            server.log_subscribers.append(sub_q)
        try:
            with patch("server.time.monotonic", side_effect=fake_monotonic):
                with patch("server.subprocess.Popen", return_value=proc2) as mock_popen:
                    with patch.object(stop_event, "wait", return_value=False):
                        server.log_reader_worker(
                            proc1,
                            fh,
                            stop_event,
                            reconnect_cmd=["adb", "logcat", "-v", "threadtime", "-T", "1"],
                        )
                    mock_popen.assert_called_once()
        finally:
            with server.log_subscribers_lock:
                if sub_q in server.log_subscribers:
                    server.log_subscribers.remove(sub_q)

        with open(log_path, encoding="utf-8") as rf:
            content = rf.read()
        self.assertIn("Test: first", content)
        self.assertIn("Test: second", content)

        items = []
        while not sub_q.empty():
            items.append(sub_q.get_nowait())
        self.assertIn("12-18 10:00:00.000  1  1 I Test: first", items)
        self.assertTrue(any("Reconnected log stream" in str(x) for x in items if x))
        self.assertIn("12-18 10:00:01.000  1  1 I Test: second", items)
        self.assertIsNone(items[-1])

    def test_log_reader_does_not_reconnect_when_stopped(self):
        stop_event = threading.Event()
        log_path = os.path.join(self.tmpdir.name, "stopped.txt")
        fh = open(log_path, "w", encoding="utf-8")

        class _StopOnReadStdout:
            def __init__(self):
                self._done = False

            def readline(self):
                if not self._done:
                    self._done = True
                    return "12-18 10:00:00.000  1  1 I Test: one\n"
                stop_event.set()
                return ""

        proc = MagicMock()
        proc.stdout = _StopOnReadStdout()
        proc.poll.return_value = 0

        with patch("server.subprocess.Popen") as mock_popen:
            server.log_reader_worker(
                proc,
                fh,
                stop_event,
                reconnect_cmd=["adb", "logcat", "-v", "threadtime", "-T", "1"],
            )
            mock_popen.assert_not_called()

        with open(log_path, encoding="utf-8") as rf:
            self.assertIn("Test: one", rf.read())

    def test_start_record_uses_temp_file_not_pipe(self):
        live_proc = MagicMock()
        live_proc.poll.return_value = None
        captured_kwargs = {}

        def fake_popen(cmd, **kwargs):
            captured_kwargs.update(kwargs)
            return live_proc

        def fake_run(cmd, **kwargs):
            m = MagicMock()
            m.returncode = 0
            m.stdout = ""
            m.stderr = ""
            return m

        with server.record_state_lock:
            server.record_process = None
            server.record_device_serial = None
            server.record_log_file = None

        try:
            with patch("server.check_adb_status", return_value=None):
                with patch("server.subprocess.run", side_effect=fake_run):
                    with patch("server.subprocess.Popen", side_effect=fake_popen):
                        with patch("server.time.sleep", return_value=None):
                            res = self.client.post("/api/record/start", json={"os": "android"})
                            self.assertEqual(res.status_code, 200)
                            self.assertNotEqual(captured_kwargs.get("stdout"), subprocess.PIPE)
                            self.assertNotEqual(captured_kwargs.get("stderr"), subprocess.PIPE)
        finally:
            with server.record_state_lock:
                server.record_process = None
                server.record_device_serial = None
                if server.record_log_file:
                    server.record_log_file.close()
                    server.record_log_file = None


if __name__ == "__main__":
    unittest.main()
