import os
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from admin.server import app


class AdminPanelTests(unittest.TestCase):
    def test_index_and_log_auth(self):
        with patch.dict(os.environ, {"DINELENS_ADMIN_TOKEN": "test-admin"}, clear=False):
            client = TestClient(app)
            self.assertEqual(client.get("/").status_code, 200)
            self.assertEqual(client.get("/api/logs", params={"source": "backend"}).status_code, 403)
            response = client.get("/api/logs", params={"source": "backend"},
                                  headers={"X-Admin-Token": "test-admin"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["source"], "backend")
            self.assertEqual(client.get("/api/logs", params={"source": "../secret"},
                                        headers={"X-Admin-Token": "test-admin"}).status_code, 422)

    def test_deploy_endpoint_requires_token_and_captures_output(self):
        with patch.dict(os.environ, {"DINELENS_ADMIN_TOKEN": "test-admin"}, clear=False):
            client = TestClient(app)
            self.assertEqual(client.post("/api/deploy", json={"dry_run": True}).status_code, 403)
            with patch("admin.services.tunnel._core") as core:
                core.return_value.deploy_frontend.return_value = True
                response = client.post("/api/deploy", json={"dry_run": True},
                                       headers={"X-Admin-Token": "test-admin"})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json(), {"ok": True, "output": ""})
                core.return_value.deploy_frontend.assert_called_once_with(dry_run=True, message=None)

    def test_tunnel_control_requires_token_and_hides_secrets(self):
        class FakeCore:
            def load_profile_db(self):
                return {"active": "main", "profiles": {
                    "main": {"hostname": "app.example.com", "port": 8000,
                             "tunnel": "tunnel-id", "credentials_file": "secret.json"}}}

            def load_services(self):
                return [{"name": "web", "port": 8000, "start_cmd": "secret command"}]

            def port_listening(self, port):
                return port == 8000

        with patch.dict(os.environ, {"DINELENS_ADMIN_TOKEN": "test-admin"}, clear=False):
            client = TestClient(app)
            self.assertEqual(client.get("/api/tunnel/control").status_code, 403)
            with patch("admin.services.tunnel._core", return_value=FakeCore()):
                response = client.get("/api/tunnel/control",
                                      headers={"X-Admin-Token": "test-admin"})
                self.assertEqual(response.status_code, 200)
                data = response.json()
                self.assertEqual(data["profiles"]["active"], "main")
                self.assertEqual(data["services"]["items"][0]["listening"], True)
                self.assertNotIn("secret", str(data))

    def test_tunnel_action_runs_in_background_and_reports_output(self):
        class FakeCore:
            def start_tunnel(self, silent=False):
                print("started from test")
                return True

            def tunnel_running(self):
                return False

        with patch.dict(os.environ, {"DINELENS_ADMIN_TOKEN": "test-admin"}, clear=False):
            client = TestClient(app)
            with patch("admin.services.tunnel._core", return_value=FakeCore()):
                response = client.post("/api/tunnel/action", json={"action": "start"},
                                       headers={"X-Admin-Token": "test-admin"})
                self.assertEqual(response.status_code, 202)
                for _ in range(50):
                    state = client.get("/api/tunnel/action",
                                       headers={"X-Admin-Token": "test-admin"}).json()
                    if not state["running"]:
                        break
                    time.sleep(0.02)
                self.assertFalse(state["running"])
                self.assertTrue(state["ok"])
                self.assertIn("started from test", state["output"])

    def test_deploy_frontend_scopes_git_add_to_frontend_paths(self):
        import io
        import tempfile
        from contextlib import redirect_stdout
        from pathlib import Path
        from types import SimpleNamespace
        from tools import tunnel as core

        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            (repo / ".git").mkdir()
            (repo / "web").mkdir()
            (repo / "functions").mkdir()
            calls = []

            def fake_git(args, cwd, timeout=180):
                calls.append(args)
                if args[:2] == ["status", "--porcelain"] and "--" in args:
                    return SimpleNamespace(returncode=0, stdout=" M web/report.js\n", stderr="")
                if args == ["status", "--porcelain"]:
                    return SimpleNamespace(returncode=0, stdout=" M web/report.js\n M backend/app.py\n", stderr="")
                if args[:2] == ["rev-list", "--count"]:
                    return SimpleNamespace(returncode=0, stdout="0\n", stderr="")
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            cfg = {"repo_dir": str(repo), "web_dir": "web", "pages_url": "https://example.pages.dev"}
            buf = io.StringIO()
            with patch.object(core, "load_deploy", return_value=cfg), \
                    patch.object(core, "_git", side_effect=fake_git), \
                    redirect_stdout(buf):
                ok = core.deploy_frontend(dry_run=False, message="test deploy")
            self.assertTrue(ok)
            self.assertIn(["add", "-A", "--", "web", "functions"], calls)
            self.assertIn(["commit", "-m", "test deploy", "--", "web", "functions"], calls)
            self.assertIn("非前端目录改动", buf.getvalue())
