import os
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from admin.server import app
from admin.services import backend as backend_service
from admin.services import llm as llm_service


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

    def test_llm_presets_and_benchmark_endpoints(self):
        fake = {
            "model": "qwen2.5:7b", "url": "http://127.0.0.1:11434", "num_ctx": 8192,
            "num_predict": 768, "total_samples": 6, "completed": 5, "json_failures": 1,
            "json_failure_rate": 0.1667, "screening_accuracy": 0.8, "total_seconds": 1.2,
            "avg_seconds": 0.2, "p95_seconds": 0.4, "samples": [],
        }
        with patch.dict(os.environ, {"DINELENS_ADMIN_TOKEN": "test-admin"}, clear=False):
            client = TestClient(app)
            self.assertEqual(client.get("/api/llm/presets").status_code, 403)
            presets = client.get("/api/llm/presets", headers={"X-Admin-Token": "test-admin"})
            self.assertEqual(presets.status_code, 200)
            self.assertEqual({item["id"] for item in presets.json()["items"]},
                             {"rules_only", "qwen3b_fast", "qwen7b_balanced", "qwen7b_long"})
            self.assertEqual(client.post("/api/llm/benchmark").status_code, 403)
            with patch("admin.services.llm.benchmark", return_value=fake) as benchmark:
                response = client.post("/api/llm/benchmark", headers={"X-Admin-Token": "test-admin"})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["json_failures"], 1)
                benchmark.assert_called_once()

    def test_benchmark_counts_json_failures_and_accuracy(self):
        class FakeAssessor:
            def __init__(self):
                self.calls = 0
            def screen(self, text, rule):
                self.calls += 1
                if self.calls == 4:
                    raise RuntimeError("bad json")
                decision = "retained"
                return {"decision": decision, "spans": [{"aspect": "food", "polarity": "positive", "quote": text}]}

        result = llm_service.benchmark("qwen2.5:7b", "http://127.0.0.1:11434", assessor=FakeAssessor())
        self.assertEqual(result["total_samples"], 6)
        self.assertEqual(result["completed"], 5)
        self.assertEqual(result["json_failures"], 1)
        self.assertAlmostEqual(result["json_failure_rate"], round(1 / 6, 4))
        self.assertAlmostEqual(result["screening_accuracy"], 0.8)
        self.assertEqual(len(result["samples"]), 6)
        self.assertEqual(sum(1 for item in result["samples"] if not item["ok"]), 1)
        self.assertIn("p95_seconds", result)

    def test_backend_control_routes_require_token_and_proxy_or_degrade(self):
        with patch.dict(os.environ, {"DINELENS_ADMIN_TOKEN": "test-admin"}, clear=False):
            client = TestClient(app)
            self.assertEqual(client.get("/api/backend/status").status_code, 403)
            self.assertEqual(client.post("/api/backend/start").status_code, 403)
            with patch("admin.services.backend.status",
                       return_value={"supervisor_online": True, "state": "running", "pid": 1}):
                response = client.get("/api/backend/status", headers={"X-Admin-Token": "test-admin"})
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.json()["supervisor_online"])
            with patch("admin.services.backend.start", return_value={"ok": True, "state": "running"}):
                self.assertEqual(client.post("/api/backend/start",
                                             headers={"X-Admin-Token": "test-admin"}).status_code, 200)
            with patch("admin.services.backend.stop", return_value={"ok": True}):
                self.assertEqual(client.post("/api/backend/stop", headers={"X-Admin-Token": "test-admin"},
                                             json={"drain": True}).status_code, 200)
            with patch("admin.services.backend.restart", return_value={"ok": True}):
                self.assertEqual(client.post("/api/backend/restart",
                                             headers={"X-Admin-Token": "test-admin"}).status_code, 200)
            with patch("admin.services.backend.set_guard", return_value={"guard": True}):
                self.assertEqual(client.post("/api/backend/guard", headers={"X-Admin-Token": "test-admin"},
                                             json={"enabled": True}).status_code, 200)
            with patch("admin.services.backend.start",
                       side_effect=backend_service.BackendServiceError("Supervisor 未启动", 503)):
                self.assertEqual(client.post("/api/backend/start",
                                             headers={"X-Admin-Token": "test-admin"}).status_code, 503)

    def test_backend_service_degrades_when_supervisor_is_offline(self):
        import requests
        with patch("admin.services.backend.requests.request",
                   side_effect=requests.ConnectionError("offline")):
            status = backend_service.status()
            self.assertFalse(status["supervisor_online"])
            self.assertEqual(status["state"], "supervisor_offline")
            with self.assertRaises(backend_service.BackendServiceError):
                backend_service.start()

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
