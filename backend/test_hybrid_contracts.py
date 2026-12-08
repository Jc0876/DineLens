from contextlib import redirect_stdout
from datetime import datetime, timezone
from io import StringIO
import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from .analysis import AnalysisEngine, normalized_text, review_identity, rule_assessment
from .app import COOKIE, create_app
from .local_model import OllamaAssessor
from .manage import main
from .pipeline import configured_analyser
from .settings import Settings
from .test_analysis import BRANCH, row
from .test_integration import wait

NOW = datetime(2026, 11, 15, tzinfo=timezone.utc)
LONG_TEXT = "食物很好吃，服务人员热情，环境舒适，整体用餐体验非常满意。"


class HybridContractTests(unittest.TestCase):
    def test_observation_metadata_uses_same_unique_branch_population(self):
        rows = [row(LONG_TEXT, 5, "a"), row(LONG_TEXT, 5, "b"), row(LONG_TEXT, 5, "a"),
                row("环境很好，加薇写评有礼。", 4, "c"), row(poi_id="other", rid="outside")]
        original = copy.deepcopy(rows)
        result = AnalysisEngine().analyse(rows, BRANCH, now=NOW)
        observation = result["hybrid_analysis"]
        self.assertEqual(observation["anomalies"]["reviews"], 3)
        self.assertEqual(result["counts"]["unique"], 3)
        self.assertEqual(result["counts"]["duplicates"], 1)
        self.assertEqual(result["counts"]["rejected"], 1)
        self.assertEqual(result["score"]["valid_count"], 3)
        self.assertEqual(observation["semantic_review_candidates"], 3)
        self.assertEqual(rows, original)
        serialized = json.dumps(observation, ensure_ascii=False, allow_nan=False)
        self.assertNotIn(LONG_TEXT, serialized)
        self.assertNotIn("加薇", serialized)
        canonical = {review_identity(r): normalized_text(r["content"]) for r in rows}
        for review in observation["review_signals"]:
            for signal in review["signals"]:
                self.assertTrue(canonical[review["review_id"]][signal["start"]:signal["end"]])

    def test_callable_and_optional_context_interface(self):
        calls = []
        def legacy(text):
            calls.append(text)
            return rule_assessment(text)
        legacy_result = AnalysisEngine(legacy).analyse([row("不是很好吃。")], BRANCH, now=NOW)
        self.assertEqual(calls, ["不是很好吃。"])
        self.assertEqual(legacy_result["hybrid_analysis"]["runtime"]["context_interface"], "callable")
        class ContextAssessor:
            def __call__(self, text):
                raise AssertionError("assess should receive the context")

            def assess(self, text, *, context=None):
                calls.append(context)
                return rule_assessment(text)
        result = AnalysisEngine(ContextAssessor()).analyse([row("不是很好吃。")], BRANCH, now=NOW)
        self.assertEqual(calls[-1]["signals"][0]["code"], "NEGATION_SCOPE")
        self.assertEqual(result["hybrid_analysis"]["runtime"]["context_interface"], "assess")

    def test_provider_batches_once_and_keeps_vectors_private(self):
        provider = Mock(return_value=[[1, 0], [1, 0]])
        engine = AnalysisEngine(embedding_provider=provider, embedding_model="fixture-encoder")
        result = engine.analyse([row(LONG_TEXT, 4, "a"), row(LONG_TEXT + "会再来", 4, "b")], BRANCH, now=NOW)
        provider.assert_called_once()
        self.assertEqual(len(provider.call_args.args[0]), 2)
        observation = result["hybrid_analysis"]
        self.assertEqual(observation["similarity"]["semantic"]["status"], "available")
        self.assertTrue(any(g["method"] == "semantic_embedding" for g in observation["similarity"]["groups"]))
        self.assertEqual(observation["semantic_review_candidates"], 2)
        self.assertNotIn('"embeddings"', json.dumps(observation))

    def test_embedding_failure_and_cancellation(self):
        for provider, reason in ((Mock(side_effect=RuntimeError("offline")), "EMBEDDING_PROVIDER_UNAVAILABLE"),
                                 (Mock(return_value=[]), "INVALID_EMBEDDING_RESPONSE")):
            result = AnalysisEngine(embedding_provider=provider).analyse([row(LONG_TEXT)], BRANCH, now=NOW)
            self.assertEqual(result["score"]["valid_count"], 1)
            self.assertEqual(result["hybrid_analysis"]["similarity"]["semantic"]["reason"], reason)
        with self.assertRaises(InterruptedError):
            AnalysisEngine(embedding_provider=Mock(side_effect=InterruptedError())).analyse([row(LONG_TEXT)], BRANCH)

    def test_invalid_policy_is_rejected_before_provider_work(self):
        provider = Mock()
        for policy in ({"min_text_length": "20"}, {"high_rating": 10}, {"unknown": True}):
            with self.assertRaises(ValueError):
                AnalysisEngine(embedding_provider=provider, review_analysis_policy=policy)
        with self.assertRaises(ValueError):
            AnalysisEngine(embedding_provider="invalid")
        provider.assert_not_called()

    def test_settings_snapshot_and_pipeline_task_switch(self):
        class FakeModel:
            version = "fixture"
            def __init__(self, *args, **kwargs):
                pass
            def screen(self, text, rule):
                return {"decision": "retained", "reasons": [],
                        "spans": [{"aspect": "other", "polarity": "neutral", "quote": text}]}
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"DINELENS_ANALYSIS_MODE": "rules", "DINELENS_LLM_ENABLED": "false"}):
            settings = Settings(Path(directory) / "settings.json")
            snapshot = settings.as_dict()
            analyser = configured_analyser(settings)
            off = analyser([row("一般般")], BRANCH, now=NOW)
            self.assertEqual(off["counts"]["uncertain"], 1)
            self.assertEqual(settings.as_dict(), snapshot)
            self.assertEqual(set(snapshot), {"llm_enabled", "llm_model", "llm_url", "llm_num_ctx",
                                             "llm_num_predict", "llm_fallback_policy",
                                             "score_method", "share_days", "raw_days",
                                             "report_days", "cache_days", "allowed_origins",
                                             "cookie_secure", "web_url"})
            settings.update(llm_enabled=True)
            with patch("backend.pipeline.OllamaAssessor", FakeModel):
                on = analyser([row("一般般")], BRANCH, now=NOW)
            self.assertEqual(on["counts"]["retained"], 1)
            self.assertEqual(on["hybrid_analysis"]["runtime"]["screening_mode"], "rules+llm")

    def test_embedding_http_adapter_and_cli_entry_point(self):
        session = Mock()
        session.post.return_value.json.return_value = {"embeddings": [[1, 0], [1, 0]]}
        model = OllamaAssessor("fixture-embedding", session=session)
        self.assertEqual(model.embed([LONG_TEXT, LONG_TEXT]), [[1, 0], [1, 0]])
        self.assertTrue(session.post.call_args.args[0].endswith("/api/embed"))
        self.assertFalse(session.post.call_args.kwargs["json"]["truncate"])
        with tempfile.TemporaryDirectory() as directory:
            source, output = Path(directory) / "rows.jsonl", Path(directory) / "report.json"
            source.write_text("\n".join(json.dumps(row(LONG_TEXT, 5, rid), ensure_ascii=False) for rid in ("a", "b")), encoding="utf-8")
            with patch("backend.manage.configured_engine", return_value=AnalysisEngine()), \
                    patch("backend.manage.OllamaAssessor", return_value=model), redirect_stdout(StringIO()):
                main(["analyse", str(source), "--source", "amap", "--poi-id", "p1", "--store", "Test", "--city", "杭州",
                      "--embedding-model", "fixture-embedding", "--output", str(output)])
            report = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(report["hybrid_analysis"]["similarity"]["semantic"]["vectors"], 2)

    @unittest.skipUnless(os.getenv("DINELENS_EMBEDDING_TESTS") == "1", "Requires a local embedding model")
    def test_real_embedding_provider(self):
        model_name = os.getenv("DINELENS_EMBEDDING_MODEL", "bge-m3")
        model = OllamaAssessor(model_name, os.getenv("DINELENS_OLLAMA_URL", "http://127.0.0.1:11434"))
        result = AnalysisEngine(embedding_provider=model.embed, embedding_model=model_name).analyse(
            [row(LONG_TEXT, 5, "a"), row(LONG_TEXT, 5, "b")], BRANCH, now=NOW)
        similarity = result["hybrid_analysis"]["similarity"]
        self.assertEqual(similarity["semantic"]["status"], "available", similarity["semantic"])
        self.assertGreaterEqual(similarity["semantic"]["dimension"], 64)
        self.assertTrue(any(g["method"] == "semantic_embedding" for g in similarity["groups"]))

    def test_embedding_http_adapter_handles_invalid_inputs_and_responses(self):
        session = Mock()
        model = OllamaAssessor("fixture", session=session)
        self.assertEqual(model.embed([]), [])
        session.post.assert_not_called()
        with self.assertRaises(ValueError):
            model.embed([""])
        for response in ({}, {"embeddings": []}, None):
            session.post.return_value.json.return_value = response
            with self.assertRaises(RuntimeError):
                model.embed([LONG_TEXT])

    def test_private_api_storage_and_public_share_contract(self):
        class Collector:
            source_mode = "fixture"
            def __call__(self, job, check):
                check()
                return [row("环境很好，加薇写评有礼。", 5)]
        with tempfile.TemporaryDirectory() as directory:
            app = create_app(database_path=Path(directory) / "report.db", collector=Collector(), engine=AnalysisEngine(),
                             searcher=lambda *args, **kwargs: [BRANCH], origins=["http://testserver"])
            with TestClient(app) as client:
                session = client.post("/owner-session", headers={"Origin": "http://testserver"}).json()
                headers = {"Origin": "http://testserver", "X-CSRF-Token": session["csrf_token"]}
                branch = client.get("/branches", params={"q": "Test", "city": "杭州"}).json()["items"][0]
                created = client.post("/jobs", headers=headers, json={"store": "Test", "branch_id": branch["branch_id"], "branch_confirmed": True})
                job = wait(app.state.manager, created.json()["id"])
                self.assertEqual(job["state"], "done", job)
                report_id = job["report_id"]
                report = client.get("/reports/" + report_id).json()
                self.assertEqual(report["hybrid_analysis"]["semantic_review_candidates"], 1)
                saved = app.state.storage.report(report_id, app.state.storage.owner(client.cookies.get(COOKIE))["id"])
                self.assertEqual(saved["hybrid_analysis"], report["hybrid_analysis"])
                share = client.post("/reports/" + report_id + "/shares", headers=headers).json()
                bearer = {"Authorization": "Bearer " + share["share_url"].split("=", 1)[1]}
                public = client.get("/shared-report", headers=bearer).json()
                self.assertNotIn("hybrid_analysis", public)
                with app.state.storage.connection() as connection:
                    connection.execute("UPDATE evidence SET expires_at=0 WHERE report_id=?", (report_id,))
                expired = client.get("/reports/" + report_id).json()
                self.assertTrue(all(item["quote"] is None for item in expired["summary"]))
                self.assertNotIn("加薇", json.dumps(expired["hybrid_analysis"], ensure_ascii=False))
                token = client.cookies.get(COOKIE)
                client.cookies.clear()
                self.assertEqual(client.get("/reports/" + report_id).status_code, 401)
                client.post("/owner-session", headers={"Origin": "http://testserver"})
                self.assertEqual(client.get("/reports/" + report_id).status_code, 404)
                client.cookies.clear()
                client.cookies.set(COOKIE, token)
                history_id = client.get("/history").json()["items"][0]["history_id"]
                self.assertEqual(client.delete("/history/" + history_id, headers=headers).status_code, 204)
                self.assertEqual(client.get("/reports/" + report_id).status_code, 404)
