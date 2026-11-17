import os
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
