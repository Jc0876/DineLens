from dataclasses import asdict
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from .analysis import AnalysisEngine
from .app import COOKIE, create_app
from .job_manager import Job, JobManager
from .pipeline import Collector
from .settings import Settings
from .storage import Storage
from .test_analysis import BRANCH, row


class FixedCollector:
    source_mode = "fixture"

    def __call__(self, job, check):
        check()
        return [row(), row("服务友好，环境舒适。", None, "r2")]


class UncertainCollector:
    source_mode = "fixture"

    def __call__(self, job, check):
        check()
        return [row("一般般", "4", "a"),
                row("这家店可以帮忙写好评，加微信返现", "5", "b")]


def wait(manager, jid, states=("done", "failed", "cancelled", "needs_operator")):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        job = manager.get_job(jid)
        if job["state"] in states:
            return job
        time.sleep(0.005)
    raise AssertionError("Timed out waiting for job")


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "test.db"
        self.settings_path = Path(self.temp.name) / "settings.json"

    def app(self, collector=None, settings_path=None, searcher=None, engine=None):
        path = Path(settings_path or self.settings_path)
        with patch.dict(os.environ, {"DINELENS_SETTINGS_PATH": str(path)}, clear=False):
            return create_app(database_path=self.path, collector=collector or FixedCollector(),
                              engine=engine, searcher=searcher or (lambda q, city, source, **kwargs: [BRANCH]),
                              origins=["http://testserver"])

    def session(self, client):
        response = client.post("/owner-session", headers={"Origin": "http://testserver"})
        self.assertIn(response.status_code, (200, 201))
        return {"Origin": "http://testserver", "X-CSRF-Token": response.json()["csrf_token"]}

    def create(self, client, headers, key=None):
        branch = client.get("/branches", params={"q": "Test", "city": "杭州"}).json()["items"][0]
        payload = {"store": "Test", "branch_id": branch["branch_id"], "branch_confirmed": True}
        response = client.post("/jobs", headers={**headers, **({"Idempotency-Key": key} if key else {})}, json=payload)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json(), payload

    def test_full_flow_ownership_sharing_and_deletion(self):
        app = self.app()
        with TestClient(app) as client:
            headers = self.session(client)
            owner_token = client.cookies.get(COOKIE)
            created, _ = self.create(client, headers)
            done = wait(app.state.manager, created["id"])
            self.assertEqual(done["state"], "done", done)
            rid = done["report_id"]
            self.assertEqual(client.get("/reports/" + rid).json()["source_mode"], "fixture")
            share = client.post(f"/reports/{rid}/shares", headers=headers).json()
            self.assertTrue(share["share_url"].startswith("http://testserver/web/report.html#share="))
            bearer = {"Authorization": "Bearer " + share["share_url"].split("=", 1)[1]}
            client.cookies.clear()
            self.assertEqual(client.get("/reports/" + rid).status_code, 401)
            self.session(client)
            self.assertEqual(client.get("/reports/" + rid).status_code, 404)
            self.assertEqual(client.get("/jobs/" + created["id"]).status_code, 404)
            self.assertEqual(client.get("/history").json()["items"], [])
            public = client.get("/shared-report", headers=bearer)
            self.assertEqual(public.status_code, 200)
            self.assertNotIn("screening", public.json())
            client.cookies.clear()
            client.cookies.set(COOKIE, owner_token)
            hid = client.get("/history").json()["items"][0]["history_id"]
            self.assertEqual(client.delete("/history/" + hid, headers=headers).status_code, 204)
            self.assertEqual(client.get("/shared-report", headers=bearer).status_code, 404)
            self.assertIsNone(client.get("/jobs/" + created["id"]).json()["report"])

    def test_meituan_branch_search_and_report(self):
        branch = {"id": "V_test", "source": "meituan", "name": "美团测试店",
                  "city": "珠海", "address": "测试地址", "x": 113.5, "y": 22.3}
        app = self.app(collector=Collector(),
                       searcher=lambda q, city, source, **kwargs: [branch])
        with TestClient(app) as client:
            headers = self.session(client)
            items = client.get("/branches", params={"q": "Test", "city": "珠海", "source": "meituan"}).json()["items"]
            self.assertEqual(items[0]["source"], "meituan")
            with patch("fetchers.meituan.fetch_meituan",
                       return_value=[row("味道不错", "5", "m1", source="meituan", poi_id="V_test")]) as fetch:
                response = client.post("/jobs", headers=headers,
                                       json={"store": "Test", "branch_id": items[0]["branch_id"], "branch_confirmed": True})
                self.assertEqual(response.status_code, 201, response.text)
                done = wait(app.state.manager, response.json()["id"])
            self.assertEqual(done["state"], "done")
            self.assertFalse(fetch.call_args.kwargs["headed"])
            self.assertEqual(fetch.call_args.kwargs["xy"], (113.5, 22.3))
            report = client.get("/reports/" + done["report_id"]).json()
            self.assertEqual(report["score"]["valid_count"], 1)

    def test_admin_retry_events_and_checkpoint_reuse(self):
        class FlakyAnalyser:
            def __init__(self):
                self.calls = 0
            def analyse(self, rows, branch, **kwargs):
                self.calls += 1
                if self.calls == 1:
                    raise RuntimeError("analysis boom")
                return AnalysisEngine().analyse(rows, branch, **kwargs)

        with patch.dict(os.environ, {"DINELENS_ADMIN_TOKEN": "test-admin"}, clear=False):
            app = self.app(collector=FixedCollector(), engine=FlakyAnalyser())
            with TestClient(app) as client:
                headers = self.session(client)
                branch = client.get("/branches", params={"q": "Test", "city": "杭州"}).json()["items"][0]
                created = client.post("/jobs", headers=headers,
                                      json={"store": "Test", "branch_id": branch["branch_id"],
                                            "branch_confirmed": True})
                failed = wait(app.state.manager, created.json()["id"])
                self.assertEqual(failed["state"], "failed")
                job_id = failed["id"]
                admin = {"X-Admin-Token": "test-admin"}
                self.assertEqual(client.post(f"/admin/jobs/{job_id}/retry", json={"reason": "retry"}).status_code, 403)
                self.assertEqual(client.get(f"/admin/jobs/{job_id}/events").status_code, 403)
                self.assertEqual(client.post(f"/admin/jobs/{job_id}/retry",
                                             headers={**admin, "CF-Connecting-IP": "203.0.113.9"},
                                             json={"reason": "retry"}).status_code, 403)
                response = client.post(f"/admin/jobs/{job_id}/retry", headers=admin,
                                       json={"reason": "analysis configuration corrected"})
                self.assertEqual(response.status_code, 200, response.text)
                done = wait(app.state.manager, job_id)
                self.assertEqual(done["state"], "done", done)
                self.assertEqual(client.post(f"/admin/jobs/{job_id}/retry", headers=admin,
                                             json={"reason": "again"}).status_code, 409)
                timeline = client.get(f"/admin/jobs/{job_id}/events", headers=admin)
                self.assertEqual(timeline.status_code, 200)
                data = timeline.json()
                stages = [event["stage"] for event in data["events"]]
                for expected in ("created", "collecting", "analysing", "failed", "retry", "done"):
                    self.assertIn(expected, stages)
                self.assertNotIn("owner_id", data["job"])
                self.assertNotIn("report", data["job"])
                self.assertEqual(client.get("/admin/jobs/missing/events", headers=admin).status_code, 404)

    def test_report_metadata_and_robots_headers(self):
        app = self.app()
        with TestClient(app) as client:
            headers = self.session(client)
            created, _ = self.create(client, headers)
            done = wait(app.state.manager, created["id"])
            report_id = done["report_id"]
            own = client.get("/reports/" + report_id)
            self.assertEqual(own.headers.get("x-robots-tag"), "noindex, nofollow")
            self.assertTrue(own.json()["collected_at"])
            self.assertEqual(own.json()["sources"], ["amap"])

            share = client.post(f"/reports/{report_id}/shares", headers=headers).json()
            bearer = {"Authorization": "Bearer " + share["share_url"].split("=", 1)[1]}
            shared = client.get("/shared-report", headers=bearer)
            self.assertEqual(shared.headers.get("x-robots-tag"), "noindex, nofollow")
            self.assertTrue(shared.json()["collected_at"])

            static = client.get("/web/report.html")
            self.assertEqual(static.status_code, 200)
            self.assertEqual(static.headers.get("x-robots-tag"), "noindex, nofollow")

    def test_csrf_origin_and_validation(self):
        with TestClient(self.app()) as client:
            self.assertEqual(client.post("/owner-session", headers={"Origin": "https://evil.invalid"}).status_code, 403)
            headers = self.session(client)
            self.assertEqual(client.post("/jobs", json={"store": "Test"}).status_code, 403)
            self.assertEqual(client.get("/branches", params={"q": "Test", "city": " "}).status_code, 422)
            branch = client.get("/branches", params={"q": "Test", "city": "杭州"}).json()["items"][0]
            self.assertEqual(client.post("/jobs", headers=headers, json={"store": "Test", "branch_id": branch["branch_id"]}).status_code, 422)

    def test_idempotency_and_read_only_polling(self):
        app = self.app()
        with TestClient(app) as client:
            headers = self.session(client)
            job, payload = self.create(client, headers, "request-one")
            wait(app.state.manager, job["id"])
            for _ in range(3):
                self.assertEqual(client.post("/jobs", headers={**headers, "Idempotency-Key": "request-one"}, json=payload).json()["id"], job["id"])
                client.get("/jobs/" + job["id"])
            self.assertEqual(len(client.get("/history").json()["items"]), 1)
            self.assertEqual(client.post("/jobs", headers={**headers, "Idempotency-Key": "request-one"}, json={**payload, "store": "Changed"}).status_code, 409)

    def test_completed_report_survives_restart(self):
        app = self.app()
        with TestClient(app) as client:
            headers = self.session(client)
            token = client.cookies.get(COOKIE)
            job, _ = self.create(client, headers)
            result = wait(app.state.manager, job["id"])
        with TestClient(self.app()) as client:
            client.cookies.set(COOKIE, token)
            self.assertEqual(client.get("/jobs/" + job["id"]).json()["state"], "done")
            self.assertEqual(client.get("/reports/" + result["report_id"]).status_code, 200)
            self.assertEqual(len(client.get("/history").json()["items"]), 1)

    def test_notification_api_ownership_csrf_and_read_state(self):
        app = self.app()
        with TestClient(app) as client:
            self.assertEqual(client.get("/notifications").status_code, 401)
            headers = self.session(client)
            token = client.cookies.get(COOKIE)
            job, _ = self.create(client, headers)
            done = wait(app.state.manager, job["id"])
            data = client.get("/notifications?limit=1").json()
            self.assertEqual(data["unread_count"], 1)
            notice = data["items"][0]
            self.assertEqual(notice["report_id"], done["report_id"])
            url = "/notifications/" + notice["notification_id"] + "/read"
            self.assertEqual(client.post(url).status_code, 403)
            client.cookies.clear()
            other_headers = self.session(client)
            self.assertEqual(client.get("/notifications").json()["items"], [])
            self.assertEqual(client.post(url, headers=other_headers).status_code, 404)
            client.cookies.clear()
            client.cookies.set(COOKIE, token)
            self.assertEqual(client.post(url, headers=headers).status_code, 204)
            self.assertEqual(client.post(url, headers=headers).status_code, 204)
            self.assertEqual(client.get("/notifications").json()["unread_count"], 0)
            self.assertEqual(client.get("/notifications?limit=0").status_code, 422)

    def test_pipeline_cancellation_discards_report(self):
        entered, release = threading.Event(), threading.Event()
        class BlockingCollector(FixedCollector):
            def __call__(self, job, check):
                entered.set()
                release.wait(3)
                check()
                return super().__call__(job, check)
        app = self.app(BlockingCollector())
        with TestClient(app) as client:
            headers = self.session(client)
            job, _ = self.create(client, headers)
            self.assertTrue(entered.wait(2))
            self.assertEqual(client.post(f"/jobs/{job['id']}/cancel", headers=headers).status_code, 200)
            release.set()
            self.assertEqual(wait(app.state.manager, job["id"])["state"], "cancelled")
            self.assertEqual(client.get("/history").json()["items"], [])

    def test_model_failure_produces_no_report_or_history(self):
        def broken_model(text):
            raise RuntimeError("invalid model evidence")
        app = create_app(database_path=self.path, collector=FixedCollector(), engine=AnalysisEngine(broken_model),
                         searcher=lambda q, city, source, **kw: [BRANCH], origins=["http://testserver"])
        with TestClient(app) as client:
            headers = self.session(client)
            job, _ = self.create(client, headers)
            failed = wait(app.state.manager, job["id"])
            self.assertEqual(failed["state"], "failed")
            self.assertIsNone(failed["report_id"])
            self.assertEqual(client.get("/history").json()["items"], [])

    def test_recover_collected_checkpoint(self):
        storage = Storage(self.path)
        job = Job("recovered", "Test", owner_id="owner", branch=BRANCH, state="analysing")
        storage.save_job(asdict(job))
        storage.checkpoint(job.id, [row()])
        def unexpected_collect(job, check):
            raise AssertionError("Collected checkpoint should be reused")
        manager = JobManager(storage=storage, collector=unexpected_collect, analyser=AnalysisEngine().analyse)
        manager.start_worker()
        try:
            self.assertEqual(wait(manager, job.id)["state"], "done")
        finally:
            manager.shutdown()

    def test_exclusive_worker_and_unconfigured_branch(self):
        first = JobManager(storage=Storage(self.path), collector=Collector(), analyser=AnalysisEngine().analyse)
        first.start_worker()
        second = JobManager(storage=Storage(self.path))
        try:
            with self.assertRaises(RuntimeError):
                second.start_worker()
            job = first.create_job("Legacy store-only request")
            self.assertEqual(wait(first, job["id"])["state"], "needs_operator")
        finally:
            first.shutdown()

    def test_rules_only_uncertain_review_is_excluded(self):
        app = self.app(collector=UncertainCollector())
        with TestClient(app) as client:
            headers = self.session(client)
            created, _ = self.create(client, headers)
            done = wait(app.state.manager, created["id"])
            self.assertEqual(done["state"], "done")
            report = client.get("/reports/" + done["report_id"]).json()
            self.assertEqual(report["counts"]["uncertain"], 2)
            self.assertEqual(report["score"]["valid_count"], 0)
            self.assertIn("UNCERTAIN_REVIEWS_EXCLUDED", report["warnings"])
            self.assertIn("LLM_DISABLED", report["warnings"])
            reasons = {reason for item in report["screening"]["assessments"] for reason in item["reasons"]}
            self.assertIn("SUSPICIOUS_PROMOTION", reasons)

    def test_status_endpoint_reports_worker(self):
        app = self.app()
        with TestClient(app) as client:
            data = client.get("/status").json()
            self.assertTrue(data["worker_alive"])
            self.assertEqual(data["queue_size"], 0)
            self.assertIn("jobs", data)

    def test_settings_endpoint_requires_admin_and_persists(self):
        settings_path = Path(self.temp.name) / "settings.json"
        with patch.dict(os.environ, {"DINELENS_ADMIN_TOKEN": "test-admin"}, clear=False):
            app = self.app(settings_path=settings_path)
            with TestClient(app) as client:
                self.assertEqual(client.get("/settings").status_code, 403)
                self.assertEqual(client.put("/settings", json={"llm_enabled": True}).status_code, 403)
                headers = {"X-Admin-Token": "test-admin"}
                current = client.get("/settings", headers=headers)
                self.assertEqual(current.status_code, 200)
                self.assertFalse(current.json()["llm_enabled"])
                updated = client.put("/settings", headers=headers,
                                     json={"llm_enabled": True, "llm_model": "qwen2.5:3b",
                                           "llm_url": "http://127.0.0.1:11434",
                                           "llm_num_ctx": 4096, "llm_num_predict": 512,
                                           "llm_fallback_policy": "retain_with_warning"})
                self.assertEqual(updated.status_code, 200, updated.text)
                self.assertTrue(updated.json()["llm_enabled"])
                self.assertEqual(updated.json()["llm_num_ctx"], 4096)
                self.assertEqual(updated.json()["llm_num_predict"], 512)
                self.assertEqual(updated.json()["llm_fallback_policy"], "retain_with_warning")
                saved = Settings(settings_path)
                self.assertTrue(saved.llm_enabled)
                self.assertEqual(saved.llm_num_ctx, 4096)
                self.assertEqual(saved.llm_num_predict, 512)
                self.assertEqual(saved.llm_fallback_policy, "retain_with_warning")
                invalid = client.put("/settings", headers=headers,
                                     json={"llm_enabled": False, "llm_url": "ftp://bad"})
                self.assertEqual(invalid.status_code, 422)
                self.assertEqual(client.put("/settings", headers=headers,
                                            json={"llm_enabled": True, "llm_num_ctx": 100}).status_code, 422)
                self.assertEqual(client.put("/settings", headers=headers,
                                            json={"llm_enabled": True, "llm_fallback_policy": "keep"}).status_code, 422)
                proxied = client.get("/settings", headers={**headers, "CF-Connecting-IP": "203.0.113.9"})
                self.assertEqual(proxied.status_code, 403)

    def test_settings_policy_hot_reload_and_restart_fields(self):
        settings_path = Path(self.temp.name) / "policy-settings.json"
        with patch.dict(os.environ, {"DINELENS_ADMIN_TOKEN": "test-admin"}, clear=False):
            app = self.app(settings_path=settings_path)
            with TestClient(app) as client:
                headers = {"X-Admin-Token": "test-admin"}
                current = client.get("/settings", headers=headers)
                self.assertEqual(current.status_code, 200)
                self.assertFalse(current.json()["restart_required"])
                self.assertEqual(current.json()["pending_restart_fields"], [])
                self.assertIn("share_days", current.json()["restart_required_fields"])

                updated = client.put("/settings", headers=headers,
                                     json={"score_method": "mean_v1"})
                self.assertEqual(updated.status_code, 200, updated.text)
                self.assertEqual(updated.json()["score_method"], "mean_v1")
                self.assertFalse(updated.json()["restart_required"])
                self.assertEqual(updated.json()["pending_restart_fields"], [])

                created, _ = self.create(client, self.session(client))
                done = wait(app.state.manager, created["id"])
                self.assertEqual(done["state"], "done", done)
                report = client.get("/reports/" + done["report_id"]).json()
                self.assertEqual(report["score"]["method"], "mean_v1")

                policy = client.put("/settings", headers=headers,
                                    json={"share_days": 10, "raw_days": 20})
                self.assertEqual(policy.status_code, 200, policy.text)
                self.assertTrue(policy.json()["restart_required"])
                self.assertEqual(set(policy.json()["pending_restart_fields"]),
                                 {"share_days", "raw_days"})
                self.assertEqual(policy.json()["llm_enabled"],
                                 current.json()["llm_enabled"])

                origins = client.put("/settings", headers=headers,
                                     json={"allowed_origins":
                                           "https://panel.example/,http://127.0.0.1:8000/"})
                self.assertEqual(origins.status_code, 200, origins.text)
                self.assertEqual(origins.json()["allowed_origins"],
                                 "https://panel.example,http://127.0.0.1:8000")
                self.assertIn("allowed_origins", origins.json()["pending_restart_fields"])

                self.assertEqual(client.put("/settings", headers=headers,
                                            json={"allowed_origins": "not-a-url"}).status_code, 422)
                self.assertEqual(client.put("/settings", headers=headers,
                                            json={"raw_days": 0}).status_code, 422)
                self.assertEqual(client.put("/settings", headers=headers,
                                            json={"score_method": "average"}).status_code, 422)
                self.assertEqual(client.put("/settings", headers=headers,
                                            json={"web_url": "ftp://bad"}).status_code, 422)

                share_root = client.put("/settings", headers=headers,
                                        json={"web_url": "https://share.example/root"})
                self.assertEqual(share_root.status_code, 200, share_root.text)
                self.assertIn("web_url", share_root.json()["pending_restart_fields"])
                share = client.post(f"/reports/{done['report_id']}/shares",
                                    headers=self.session(client))
                self.assertEqual(share.status_code, 201, share.text)
                self.assertTrue(share.json()["share_url"].startswith(
                    "https://share.example/root/report.html#share="))

    def test_settings_initialize_storage_and_secure_cookie(self):
        settings_path = Path(self.temp.name) / "boot-settings.json"
        settings_path.write_text(json.dumps({
            "share_days": 11, "raw_days": 12, "report_days": 13, "cache_days": 0,
            "cookie_secure": True, "allowed_origins": "http://testserver",
        }), encoding="utf-8")
        with patch.dict(os.environ, {"DINELENS_ADMIN_TOKEN": "test-admin"}, clear=False):
            app = self.app(settings_path=settings_path)
            with TestClient(app) as client:
                self.assertEqual(app.state.storage.share_days, 11)
                self.assertEqual(app.state.storage.raw_days, 12)
                self.assertEqual(app.state.storage.report_days, 13)
                self.assertEqual(app.state.storage.cache_days, 0)
                response = client.post("/owner-session", headers={"Origin": "http://testserver"})
                self.assertIn(response.status_code, (200, 201))
                self.assertIn("secure", response.headers["set-cookie"].lower())

    def test_job_llm_override_and_idempotency_conflict(self):
        class RecordingEngine:
            def __init__(self):
                self.values = []
            def analyse(self, rows, branch, *, llm_enabled=None, **kwargs):
                self.values.append(llm_enabled)
                return AnalysisEngine().analyse(rows, branch, **kwargs)

        engine = RecordingEngine()
        app = self.app(engine=engine)
        with TestClient(app) as client:
            headers = self.session(client)
            branch = client.get("/branches", params={"q": "Test", "city": "杭州"}).json()["items"][0]
            payload = {"store": "Test", "branch_id": branch["branch_id"], "branch_confirmed": True}
            first = client.post("/jobs", headers=headers, json={**payload, "llm_enabled": True})
            self.assertEqual(first.status_code, 201, first.text)
            self.assertIs(first.json()["llm_enabled"], True)
            wait(app.state.manager, first.json()["id"])
            second = client.post("/jobs", headers=headers, json={**payload, "llm_enabled": False})
            self.assertEqual(second.status_code, 201, second.text)
            self.assertIs(second.json()["llm_enabled"], False)
            wait(app.state.manager, second.json()["id"])
            self.assertEqual(engine.values, [True, False])

            keyed = {**payload, "llm_enabled": True}
            third = client.post("/jobs", headers={**headers, "Idempotency-Key": "llm-key"}, json=keyed)
            self.assertEqual(third.status_code, 201)
            wait(app.state.manager, third.json()["id"])
            conflict = client.post("/jobs", headers={**headers, "Idempotency-Key": "llm-key"},
                                   json={**payload, "llm_enabled": False})
            self.assertEqual(conflict.status_code, 409)

    def test_branches_requires_session_and_rate_limits(self):
        app = self.app()
        with TestClient(app) as client:
            self.assertEqual(client.get("/branches", params={"q": "Test", "city": "杭州"}).status_code, 401)
            self.session(client)
            for _ in range(20):
                self.assertEqual(client.get("/branches", params={"q": "Test", "city": "杭州"}).status_code, 200)
            self.assertEqual(client.get("/branches", params={"q": "Test", "city": "杭州"}).status_code, 429)
