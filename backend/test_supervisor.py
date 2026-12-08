import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from admin.backend_supervisor import BackendSupervisor, create_supervisor_app

FAKE_SERVER = r'''
import http.server, json, os, signal, sqlite3, sys, time
port = int(sys.argv[1])
state_file = sys.argv[2] if len(sys.argv) > 2 else ""
ignore_stop = len(sys.argv) > 3 and sys.argv[3] == "ignore"
if ignore_stop:
    for name in ("SIGTERM", "SIGBREAK"):
        try:
            signal.signal(getattr(signal, name), lambda *args: None)
        except Exception:
            pass

def read_state():
    try:
        return json.load(open(state_file, encoding="utf-8"))
    except Exception:
        return {}

class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        data = {"service": "dinelens-jobs", "status": "ok", "version": "1.0.0",
                **read_state()}
        try:
            db = os.environ.get("FAKE_DB_PATH")
            if db:
                conn = sqlite3.connect(db)
                try:
                    data["db_value"] = conn.execute("SELECT value FROM marker").fetchone()[0]
                finally:
                    conn.close()
        except Exception:
            pass
        body = json.dumps(data).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *args):
        pass

http.server.HTTPServer(("127.0.0.1", port), Handler).serve_forever()
'''


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class SupervisorTests(unittest.TestCase):
    def make(self, port, *, state_file=None, ignore_stop=False, auto_restart=False, graceful=1.0):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        state = state_file or str(root / "state.json")
        Path(state).write_text("{}", encoding="utf-8")
        command = [sys.executable, "-c", FAKE_SERVER, str(port), state,
                   "ignore" if ignore_stop else ""]
        env = {"DINELENS_TEST_MARKER": "preserved", "FAKE_DB_PATH": str(root / "marker.db")}
        supervisor = BackendSupervisor(
            backend_url=f"http://127.0.0.1:{port}", pid_file=root / "backend.pid",
            log_file=root / "backend.log", command=command, cwd=root, env=env,
            graceful_timeout=graceful, ready_timeout=5.0, drain_timeout=1.0,
            backoff_base=0.05, backoff_max=0.2, poll_interval=0.02, stable_after=30.0,
            auto_restart=auto_restart)
        self.addCleanup(self._destroy, supervisor)
        return supervisor, root, Path(state)

    def _destroy(self, supervisor):
        try:
            supervisor.stop(force=True)
        finally:
            supervisor.shutdown()

    def cleanup(self, supervisor):
        try:
            supervisor.stop(force=True)
        finally:
            if supervisor.proc is not None and supervisor.proc.poll() is None:
                supervisor.proc.kill()
            supervisor.shutdown()

    def test_double_start_is_idempotent(self):
        supervisor, _, _ = self.make(free_port())
        try:
            first = supervisor.start()
            self.assertTrue(first["ok"], first)
            pid = supervisor.proc.pid
            second = supervisor.start()
            self.assertTrue(second["ok"], second)
            self.assertEqual(second["pid"], pid)
            self.assertEqual(len([p for p in (supervisor.proc,)]), 1)
        finally:
            self.cleanup(supervisor)

    def test_port_occupied_by_external_process_is_conflict(self):
        port = free_port()
        blocker = socket.socket()
        blocker.bind(("127.0.0.1", port))
        blocker.listen(1)
        supervisor, _, _ = self.make(port)
        try:
            result = supervisor.start()
            self.assertFalse(result["ok"])
            self.assertEqual(result["state"], "port_occupied")
            self.assertIsNone(supervisor.proc)
        finally:
            blocker.close()
            self.cleanup(supervisor)

    def test_graceful_stop_clears_pid(self):
        supervisor, root, _ = self.make(free_port())
        try:
            self.assertTrue(supervisor.start()["ok"])
            pid_file = root / "backend.pid"
            self.assertTrue(pid_file.exists())
            result = supervisor.stop()
            self.assertTrue(result["ok"], result)
            self.assertFalse(pid_file.exists())
            self.assertEqual(supervisor.status()["state"], "stopped")
        finally:
            self.cleanup(supervisor)

    def test_drain_waits_for_queue(self):
        port = free_port()
        supervisor, _, state = self.make(port, graceful=1.0)
        try:
            self.assertTrue(supervisor.start()["ok"])
            state.write_text(json.dumps({"queue_size": 1, "jobs": {"collecting": 1}}), encoding="utf-8")
            result = supervisor.stop(drain=True)
            self.assertEqual(result["state"], "drain_timeout")
            state.write_text(json.dumps({"queue_size": 0, "jobs": {}}), encoding="utf-8")
            result = supervisor.stop(drain=True)
            self.assertTrue(result["ok"], result)
        finally:
            self.cleanup(supervisor)

    def test_stop_timeout_then_force(self):
        supervisor, root, _ = self.make(free_port(), ignore_stop=True, graceful=0.3)
        try:
            self.assertTrue(supervisor.start()["ok"])
            result = supervisor.stop()
            self.assertEqual(result["state"], "stop_timeout")
            self.assertTrue(supervisor.status()["running"])
            forced = supervisor.stop(force=True)
            self.assertTrue(forced["ok"], forced)
            self.assertFalse((root / "backend.pid").exists())
        finally:
            self.cleanup(supervisor)

    def test_restart_preserves_environment_and_database(self):
        port = free_port()
        supervisor, root, state = self.make(port)
        db = root / "marker.db"
        conn = sqlite3.connect(db)
        try:
            conn.execute("CREATE TABLE marker(value TEXT)")
            conn.execute("INSERT INTO marker VALUES ('kept')")
            conn.commit()
        finally:
            conn.close()
        try:
            self.assertTrue(supervisor.start()["ok"])
            first = supervisor.status()
            self.assertEqual(supervisor._status()["db_value"], "kept")
            restarted = supervisor.restart()
            self.assertTrue(restarted["ok"], restarted)
            self.assertEqual(supervisor._status()["db_value"], "kept")
            self.assertNotEqual(first["pid"], restarted["pid"])
        finally:
            self.cleanup(supervisor)

    def test_supervisor_shutdown_leaves_child_running(self):
        port = free_port()
        supervisor, _, _ = self.make(port)
        try:
            self.assertTrue(supervisor.start()["ok"])
            child = supervisor.proc
            supervisor.shutdown()
            self.assertIsNone(child.poll())
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                pass
        finally:
            if supervisor.proc is not None and supervisor.proc.poll() is None:
                supervisor.proc.kill()
            supervisor.shutdown()

    def test_guard_restarts_crash_and_disabled_does_not(self):
        port = free_port()
        supervisor, _, _ = self.make(port, auto_restart=True)
        try:
            self.assertTrue(supervisor.start()["ok"])
            old_pid = supervisor.proc.pid
            supervisor.proc.kill()
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                status = supervisor.status()
                if status["crash_count"] >= 1 and status["running"] and status["pid"] != old_pid:
                    break
                time.sleep(0.05)
            status = supervisor.status()
            self.assertGreaterEqual(status["crash_count"], 1)
            self.assertTrue(status["running"], status)
        finally:
            self.cleanup(supervisor)

        supervisor, _, _ = self.make(free_port(), auto_restart=False)
        try:
            self.assertTrue(supervisor.start()["ok"])
            supervisor.proc.kill()
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline and supervisor.status()["state"] != "crashed":
                time.sleep(0.05)
            self.assertEqual(supervisor.status()["state"], "crashed")
        finally:
            self.cleanup(supervisor)


class SupervisorEndpointTests(unittest.TestCase):
    def test_routes_require_token_and_return_no_store(self):
        fake = Mock()
        fake.status.return_value = {"state": "stopped", "supervisor_online": True}
        fake.start.return_value = {"ok": True, "state": "running"}
        fake.stop.return_value = {"ok": True}
        fake.restart.return_value = {"ok": True}
        fake.set_guard.return_value = {"guard": True}
        with patch.dict(os.environ, {"DINELENS_ADMIN_TOKEN": "test-admin"}, clear=False):
            client = __import__("fastapi.testclient", fromlist=["TestClient"]).TestClient(create_supervisor_app(fake))
            self.assertEqual(client.get("/api/backend/status").status_code, 403)
            response = client.get("/api/backend/status", headers={"X-Admin-Token": "test-admin"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["cache-control"], "no-store")
            self.assertEqual(client.post("/api/backend/start", headers={"X-Admin-Token": "test-admin"}).status_code, 200)
            self.assertEqual(client.post("/api/backend/stop", headers={"X-Admin-Token": "test-admin"}, json={"drain": True}).status_code, 200)
            self.assertEqual(client.post("/api/backend/restart", headers={"X-Admin-Token": "test-admin"}).status_code, 200)
            self.assertEqual(client.post("/api/backend/guard", headers={"X-Admin-Token": "test-admin"}, json={"enabled": True}).status_code, 200)
