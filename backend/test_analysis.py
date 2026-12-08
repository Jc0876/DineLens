import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from .analysis import AnalysisEngine, calculate_score, normalized_text, rule_assessment, sentiment, wilson_interval
from .local_model import SCREENING_REASONS, OllamaAssessor, ScreeningResult
from .screening import HybridAssessor
from .settings import Settings


def row(text="食物很好，但服务很慢。", rating="4", rid="r1", date="2026-11-13", **extra):
    return {"source": "amap", "poi_id": "p1", "content": text, "rating": rating, "review_id": rid, "date": date, **extra}


BRANCH = {"id": "p1", "source": "amap", "name": "Test", "city": "杭州", "address": "Test address"}


class AnalysisTests(unittest.TestCase):
    def test_score_boundaries(self):
        for n in (0, 1, 4, 5):
            with self.subTest(n=n):
                score = calculate_score([row(rid=str(i)) for i in range(n)])
                self.assertEqual(score["valid_count"], n)
                self.assertEqual(score["sample_status"], "none" if not n else ("low" if n < 5 else "adequate"))
                self.assertEqual(score["value"] is None, n == 0)

    def test_shrinkage_examples_and_time_decay(self):
        score = calculate_score([row(rating=5, rid=str(i)) for i in range(3)], method="bayesian_v1")
        self.assertAlmostEqual(score["value"], 50 / 13)
        rows = [row(rating=5, date="2020-01-01"), row(rating=1, rid="r2", date="2026-11-13")]
        value = calculate_score(rows, now=datetime(2026, 11, 13, tzinfo=timezone.utc))
        self.assertLess(value["value"], 3.5)
        self.assertAlmostEqual(calculate_score(rows, method="mean_v1")["value"], 3)

    def test_mixed_aspects_quotes_and_counts(self):
        result = AnalysisEngine().analyse([row(), row(), row("Selling fake reviews. Contact our agency.", 5, "r2"), row("环境很好", None, "r3"), row(poi_id="other", rid="r4")], BRANCH)
        self.assertEqual(result["counts"], {"received": 5, "unique": 3, "duplicates": 1, "rejected": 1, "retained": 2, "flagged": 1, "uncertain": 0, "text_eligible": 2, "rating_eligible": 1})
        labels = {a["aspect"]: a for a in result["aspects"]}
        self.assertEqual(labels["food"]["positive"], 1)
        self.assertEqual(labels["service"]["negative"], 1)
        self.assertEqual(sum(result["rating_distribution"].values()), result["score"]["valid_count"])
        for quote in result["summary"]:
            text = result["evidence"][quote["review_id"]]["text"]
            self.assertEqual(text[quote["start"]:quote["end"]], quote["quote"])

    def test_missing_and_invalid_ratings(self):
        rows = [row(rating=x, rid=str(i)) for i, x in enumerate((None, "", "NaN", True, "99", "bad"))]
        result = AnalysisEngine().analyse(rows, BRANCH)
        self.assertIsNone(result["score"]["value"])
        self.assertTrue(result["summary"])

    def test_missing_dates_are_excluded_from_score_and_distribution(self):
        rows = [row(date=None, rid="a"), row(date="", rid="b"), row(date="bad", rid="c"),
                row(date="2026-11-13", rid="d")]
        result = AnalysisEngine().analyse(rows, BRANCH)
        self.assertEqual(result["score"]["valid_count"], 1)
        self.assertEqual(result["counts"]["rating_eligible"], 1)
        self.assertEqual(sum(result["rating_distribution"].values()), 1)
        self.assertEqual(result["score"]["missing_dates"], 3)
        self.assertIn("MISSING_REVIEW_DATES", result["warnings"])
        reasons = {item["rating_reason"] for item in result["screening"]["assessments"]}
        self.assertIn("NO_USABLE_DATE", reasons)

    def test_invalid_ratings_are_counted_separately(self):
        rows = [row(rating=None, rid="n"), row(rating="", rid="e"),
                row(rating="NaN", rid="nan"), row(rating=True, rid="bool"),
                row(rating="99", rid="range"), row(rating="bad", rid="bad"),
                row(rating="4", rid="scale", source="unknown")]
        score = calculate_score(rows)
        self.assertEqual(score["valid_count"], 0)
        self.assertEqual(score["invalid_ratings"], 5)
        self.assertEqual(score["missing_dates"], 0)
        self.assertEqual(calculate_score([row(rating=None), row(rating="")])["invalid_ratings"], 0)

    def test_hygiene_queue_aspects_and_new_lexicon(self):
        hygiene = rule_assessment("卫生很差，菜里有头发")
        self.assertIn("hygiene", {span["aspect"] for span in hygiene["spans"]})
        queue = rule_assessment("排队等了很久，出餐很慢")
        self.assertIn("queue", {span["aspect"] for span in queue["spans"]})
        service = rule_assessment("服务很慢")
        self.assertEqual({span["aspect"] for span in service["spans"]}, {"service"})
        self.assertEqual(sentiment("性价比很高"), "positive")
        self.assertEqual(sentiment("照骗"), "negative")
        self.assertEqual(sentiment("加入回购清单，所见即所得，餐品分量非常扎实"), "positive")
        self.assertEqual(sentiment("吃完拉肚子"), "negative")

    def test_high_removal_rate_warning_and_summary(self):
        retained = row("食物很好", "5", "ok")
        flagged = [row("出售好评，联系微信 abc", "5", f"f{i}") for i in range(2)]
        result = AnalysisEngine().analyse([retained, *flagged], BRANCH)
        self.assertEqual(result["counts"]["flagged"], 2)
        self.assertIn("HIGH_REMOVAL_RATE", result["warnings"])
        summary = result["screening"]["removal_summary"]
        self.assertEqual(summary["flagged"], 2)
        self.assertEqual(summary["uncertain"], 0)
        self.assertEqual(summary["excluded_ratio"], 0.6667)
        half = AnalysisEngine().analyse([retained, flagged[0]], BRANCH)
        self.assertNotIn("HIGH_REMOVAL_RATE", half["warnings"])

    def test_summary_prefers_informative_quote_and_trims_long_quote(self):
        medium = "菜味道非常好菜品新鲜分量也很足"
        text = f"菜好。{medium}"
        result = AnalysisEngine().analyse([row(text, "5")], BRANCH)
        quotes = [item["quote"] for item in result["summary"]]
        self.assertIn(medium, quotes)
        self.assertNotIn("菜好", quotes)

        from dataclasses import asdict
        from .job_manager import Job
        from .storage import Storage

        long_text = "食物" + "非常" * 80 + "好吃"
        long_result = AnalysisEngine().analyse([row(long_text, "5", "long")], BRANCH)
        item = long_result["summary"][0]
        self.assertEqual(len(item["quote"]), 120)
        evidence = long_result["evidence"][item["review_id"]]["text"]
        self.assertEqual(evidence[item["start"]:item["end"]], item["quote"])
        with tempfile.TemporaryDirectory() as directory:
            store = Storage(Path(directory) / "test.db")
            _, owner, _ = store.create_owner()
            job = Job("long", "Test", owner_id=owner, branch=BRANCH, state="analysing")
            store.save_job(asdict(job))
            report_id = store.complete({**asdict(job), "state": "done"}, long_result)
            saved = store.report(report_id, owner)
            self.assertEqual(saved["summary"][0]["quote"], item["quote"])

    def test_screening_schema_rejects_fabricated_reason(self):
        from unittest.mock import Mock

        schema = ScreeningResult.model_json_schema()
        self.assertEqual(schema["properties"]["reasons"]["items"]["enum"], list(SCREENING_REASONS))
        aspects = schema["$defs"]["AspectOpinion"]["properties"]["aspect"]["enum"]
        self.assertIn("hygiene", aspects)
        self.assertIn("queue", aspects)
        self.assertEqual(OllamaAssessor.version, "aspects_v6_rules_v2")

        bad = Mock()
        bad.json.return_value = {"message": {"content":
            '{"decision":"flagged","reasons":["NEGATIVE_EXPERIENCE"],"spans":[]}'}}
        good = Mock()
        good.json.return_value = {"message": {"content":
            '{"decision":"retained","reasons":[],"spans":[{"aspect":"hygiene","polarity":"negative","quote_id":0}]}'}}
        session = Mock()
        session.post.side_effect = [bad, good]
        result = OllamaAssessor("test", session=session)("一般般")
        self.assertEqual(result["decision"], "retained")
        self.assertEqual(result["spans"][0]["aspect"], "hygiene")
        self.assertEqual(session.post.call_count, 2)

        session.post.side_effect = [bad, bad]
        with self.assertRaises(RuntimeError):
            OllamaAssessor("test", session=session)("一般般")

    def test_retained_clears_model_reasons(self):
        from unittest.mock import Mock

        session = Mock()
        session.post.return_value.json.return_value = {"message": {"content":
            '{"decision":"retained","reasons":["MODEL_FLAGGED"],"spans":[]}'}}
        result = OllamaAssessor("test", session=session)("服务一般")
        self.assertEqual(result["decision"], "retained")
        self.assertEqual(result["reasons"], [])

    def test_negation_and_legitimate_complaint(self):
        self.assertEqual(sentiment("食物不好"), "negative")
        self.assertEqual(sentiment("the service was not good"), "negative")
        result = AnalysisEngine().analyse([row("Terrible food. Very bad service.", 1)], BRANCH)
        self.assertEqual(result["counts"]["flagged"], 0)
        criticism = AnalysisEngine().analyse([row("They buy fake reviews. Terrible food.", 1)], BRANCH)
        self.assertEqual(criticism["counts"]["flagged"], 0)

    def test_unknown_scale_and_empty_input(self):
        self.assertIsNone(calculate_score([row(source="unknown")])["value"])
        self.assertIn("NO_USABLE_EVIDENCE", AnalysisEngine().analyse([], BRANCH)["warnings"])
        self.assertIsNone(wilson_interval(0, 0))
        self.assertAlmostEqual(wilson_interval(5, 10)["lower"], 0.23658959)

    def test_bad_model_evidence_and_cancellation(self):
        engine = AnalysisEngine(assessor=lambda text: {"decision": "retained", "reasons": [], "spans": [{"quote": "invented", "aspect": "food", "polarity": "positive"}]})
        with self.assertRaises(ValueError):
            engine.analyse([row()], BRANCH)
        def cancel():
            raise InterruptedError()
        with self.assertRaises(InterruptedError):
            AnalysisEngine().analyse([row()], BRANCH, cancel_check=cancel)

    def test_ollama_adapter_validates_schema(self):
        from unittest.mock import Mock
        session = Mock()
        session.post.return_value.json.return_value = {"message": {"content": '{"spans":[{"aspect":"food","polarity":"positive","quote_id":0}]}'}}
        self.assertEqual(OllamaAssessor("test", session=session)("food good")["decision"], "retained")
        choices = session.post.call_args.kwargs["json"]["format"]["$defs"]["AspectOpinion"]["properties"]["quote_id"]["enum"]
        self.assertEqual(choices, [0])
        session.post.return_value.json.return_value = {"message": {"content": '{"spans":[{"aspect":"food","polarity":"positive","quote_id":999}]}'}}
        with self.assertRaises(RuntimeError):
            OllamaAssessor("test", session=session)("different text")

    def test_settings_llm_parameters_roundtrip_and_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            settings = Settings(path)
            self.assertEqual(settings.llm_num_ctx, 8192)
            self.assertEqual(settings.llm_num_predict, 768)
            self.assertEqual(settings.llm_fallback_policy, "exclude")
            settings.update(llm_num_ctx=4096, llm_num_predict=512,
                            llm_fallback_policy="retain_with_warning")
            reloaded = Settings(path)
            self.assertEqual(reloaded.llm_num_ctx, 4096)
            self.assertEqual(reloaded.llm_num_predict, 512)
            self.assertEqual(reloaded.llm_fallback_policy, "retain_with_warning")
            for kwargs in ({"llm_num_ctx": 100}, {"llm_num_ctx": 40000},
                           {"llm_num_predict": 10}, {"llm_num_predict": 5000},
                           {"llm_fallback_policy": "keep"}):
                with self.subTest(kwargs=kwargs):
                    with self.assertRaises(ValueError):
                        reloaded.update(**kwargs)
            from unittest.mock import patch

            with patch.dict(os.environ, {
                    "DINELENS_OLLAMA_NUM_CTX": "bad",
                    "DINELENS_OLLAMA_NUM_PREDICT": "99999",
                    "DINELENS_LLM_FALLBACK_POLICY": "unknown"}, clear=False):
                fallback = Settings(Path(directory) / "env.json")
                self.assertEqual(fallback.llm_num_ctx, 8192)
                self.assertEqual(fallback.llm_num_predict, 768)
                self.assertEqual(fallback.llm_fallback_policy, "exclude")

    def test_settings_policy_roundtrip_and_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            with patch.dict(os.environ, {}, clear=True):
                settings = Settings(path)
                self.assertEqual(settings.score_method, "bayesian_time_v1")
                self.assertEqual(settings.share_days, 30)
                self.assertEqual(settings.raw_days, 90)
                self.assertEqual(settings.report_days, 365)
                self.assertEqual(settings.cache_days, 30)
                self.assertEqual(settings.allowed_origins,
                                 "http://127.0.0.1:8000,http://localhost:8000")
                self.assertFalse(settings.cookie_secure)
                self.assertEqual(settings.web_url, "")
                settings.update(
                    score_method="mean_v1", share_days=10, raw_days=20,
                    report_days=400, cache_days=5,
                    allowed_origins="https://panel.example/,http://127.0.0.1:8000/",
                    cookie_secure=True, web_url="https://share.example/app")
                reloaded = Settings(path)
                self.assertEqual(reloaded.score_method, "mean_v1")
                self.assertEqual(reloaded.share_days, 10)
                self.assertEqual(reloaded.raw_days, 20)
                self.assertEqual(reloaded.report_days, 400)
                self.assertEqual(reloaded.cache_days, 5)
                self.assertEqual(reloaded.allowed_origins,
                                 "https://panel.example,http://127.0.0.1:8000")
                self.assertTrue(reloaded.cookie_secure)
                self.assertEqual(reloaded.web_url, "https://share.example/app")
                for kwargs in (
                        {"score_method": "average"},
                        {"share_days": 0}, {"raw_days": 3651},
                        {"report_days": 0}, {"cache_days": -1},
                        {"allowed_origins": "not-a-url"},
                        {"allowed_origins": "http://example.com/path"},
                        {"allowed_origins": "http://example.com, "},
                        {"web_url": "ftp://example.com"},
                        {"web_url": "https://example.com bad"}):
                    with self.subTest(kwargs=kwargs):
                        with self.assertRaises(ValueError):
                            reloaded.update(**kwargs)

    def test_settings_policy_environment_defaults_and_compatibility(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "env.json"
            with patch.dict(os.environ, {
                    "DINELENS_SCORE_METHOD": "mean_v1",
                    "DINELENS_SHARE_DAYS": "7",
                    "DINELENS_RAW_DAYS": "8",
                    "DINELENS_REPORT_DAYS": "9",
                    "DINELENS_CACHE_DAYS": "0",
                    "DINELENS_ORIGINS": "https://panel.example/,http://127.0.0.1:8000/",
                    "DINELENS_WEB_URL": "https://share.example/root"}, clear=True):
                settings = Settings(path)
                self.assertEqual(settings.score_method, "mean_v1")
                self.assertEqual(settings.share_days, 7)
                self.assertEqual(settings.raw_days, 8)
                self.assertEqual(settings.report_days, 9)
                self.assertEqual(settings.cache_days, 0)
                self.assertEqual(settings.allowed_origins,
                                 "https://panel.example,http://127.0.0.1:8000")
                self.assertTrue(settings.cookie_secure)
                self.assertEqual(settings.web_url, "https://share.example/root")

            with patch.dict(os.environ, {
                    "DINELENS_ORIGINS": "https://panel.example",
                    "DINELENS_COOKIE_SECURE": "false"}, clear=True):
                self.assertFalse(Settings(path).cookie_secure)

            with patch.dict(os.environ, {
                    "DINELENS_SCORE_METHOD": "bad",
                    "DINELENS_SHARE_DAYS": "0",
                    "DINELENS_RAW_DAYS": "bad",
                    "DINELENS_REPORT_DAYS": "9999",
                    "DINELENS_CACHE_DAYS": "-1",
                    "DINELENS_ORIGINS": "not-a-url",
                    "DINELENS_WEB_URL": "ftp://bad"}, clear=True):
                invalid = Settings(path)
                self.assertEqual(invalid.score_method, "bayesian_time_v1")
                self.assertEqual(invalid.share_days, 30)
                self.assertEqual(invalid.raw_days, 90)
                self.assertEqual(invalid.report_days, 365)
                self.assertEqual(invalid.cache_days, 30)
                self.assertEqual(invalid.allowed_origins,
                                 "http://127.0.0.1:8000,http://localhost:8000")
                self.assertEqual(invalid.web_url, "")

            path.write_text('{"llm_enabled": true, "llm_model": "qwen2.5:3b"}',
                            encoding="utf-8")
            with patch.dict(os.environ, {"DINELENS_SHARE_DAYS": "11"}, clear=True):
                compatible = Settings(path)
                self.assertTrue(compatible.llm_enabled)
                self.assertEqual(compatible.share_days, 11)
                self.assertEqual(compatible.score_method, "bayesian_time_v1")

    def test_ollama_uses_configured_parameters(self):
        from unittest.mock import Mock
        session = Mock()
        session.post.return_value.json.return_value = {"message": {"content":
            '{"spans":[{"aspect":"food","polarity":"positive","quote_id":0}]}'}}
        OllamaAssessor("test", session=session, num_ctx=4096, num_predict=512)("food good")
        options = session.post.call_args.kwargs["json"]["options"]
        self.assertEqual(options["num_ctx"], 4096)
        self.assertEqual(options["num_predict"], 1024)
        with self.assertRaises(ValueError):
            OllamaAssessor("test", session=session, num_ctx=100)
        with self.assertRaises(ValueError):
            OllamaAssessor("test", session=session, num_predict=9999)

    def test_hybrid_retain_with_warning_policy(self):
        assessor = HybridAssessor(llm=None, enabled=False, fallback_policy="retain_with_warning")
        result = assessor("一般般")
        self.assertEqual(result["decision"], "retained")
        self.assertIn("LLM_DISABLED", result["reasons"])
        self.assertIn("LLM_FALLBACK_RETAINED", result["reasons"])
        self.assertEqual(result["method"], "rules_fallback")
        analysis = AnalysisEngine(assessor).analyse([row("一般般", "4")], BRANCH)
        self.assertIn("LLM_FALLBACK_RETAINED", analysis["warnings"])
        self.assertIn("LLM_DISABLED", analysis["warnings"])

        class DownLLM:
            def __init__(self):
                self.calls = 0
            def screen(self, text, rule):
                self.calls += 1
                raise RuntimeError("down")

        llm = DownLLM()
        result = HybridAssessor(llm=llm, enabled=True,
                                fallback_policy="retain_with_warning")("一般般")
        self.assertEqual(result["decision"], "retained")
        self.assertIn("LLM_UNAVAILABLE", result["reasons"])
        self.assertIn("LLM_FALLBACK_RETAINED", result["reasons"])
        with self.assertRaises(ValueError):
            HybridAssessor(llm=None, enabled=False, fallback_policy="invalid")

    def test_ollama_uses_conservative_screening_and_preserves_complaints(self):
        from unittest.mock import Mock
        session = Mock()
        session.post.return_value.json.return_value = {"message": {"content": '{"spans":[]}'}}
        assessor = OllamaAssessor("test", session=session)
        for text in ("等了一个小时，菜还是凉的，不会再来。", "我怀疑这家店在刷好评，服务很差。", "The food was not good and the staff ignored us."):
            self.assertEqual(assessor(text)["decision"], "retained")
        session.post.reset_mock()
        self.assertEqual(assessor("Selling fake reviews. Contact our agency.")["decision"], "flagged")
        session.post.assert_not_called()

    def test_ollama_retries_invalid_evidence_once(self):
        from unittest.mock import Mock
        bad, good, session = Mock(), Mock(), Mock()
        bad.json.return_value = {"message": {"content": '{"spans":[{"aspect":"food","polarity":"positive","quote_id":999}]}'}}
        good.json.return_value = {"message": {"content": '{"spans":[{"aspect":"food","polarity":"positive","quote_id":0}]}'}}
        session.post.side_effect = [bad, good]
        result = OllamaAssessor("test", session=session)("good food")
        self.assertEqual(result["spans"][0]["quote"], "good food")
        self.assertEqual(session.post.call_count, 2)
        session.post.reset_mock(side_effect=True)
        session.post.return_value = bad
        with self.assertRaises(RuntimeError):
            OllamaAssessor("test", session=session)("good food")
        self.assertEqual(session.post.call_count, 2)

    def test_ollama_restores_long_source_quote_from_short_index(self):
        from unittest.mock import Mock
        text = "食物" + "非常" * 600 + "好吃"
        session = Mock()
        session.post.return_value.json.return_value = {"message": {"content": '{"spans":[{"aspect":"food","polarity":"positive","quote_id":0}]}'}}
        result = OllamaAssessor("test", session=session)(text)
        self.assertEqual(result["spans"][0]["quote"], text)

    def test_rule_uncertain_cases(self):
        self.assertEqual(rule_assessment("一般般")["decision"], "uncertain")
        self.assertEqual(rule_assessment("服务一般")["decision"], "uncertain")
        self.assertEqual(rule_assessment("食物很好")["decision"], "retained")
        self.assertEqual(rule_assessment("出售好评，联系微信 abc")["decision"], "flagged")
        routed = rule_assessment("这家店可以帮忙写好评，加微信返现")
        self.assertEqual(routed["decision"], "uncertain")
        self.assertIn("SUSPICIOUS_PROMOTION", routed["reasons"])
        complaint = rule_assessment("我怀疑这家店在刷好评，服务很差。")
        self.assertEqual(complaint["decision"], "retained")

    def test_ollama_screens_uncertain_review(self):
        from unittest.mock import Mock
        session = Mock()
        session.post.return_value.json.return_value = {"message": {"content":
            '{"decision":"retained","reasons":[],"spans":[{"aspect":"other","polarity":"neutral","quote_id":0}]}'}}
        result = OllamaAssessor("test", session=session)("一般般")
        self.assertEqual(result["decision"], "retained")
        self.assertEqual(result["spans"][0]["quote"], "一般般")
        session.post.reset_mock()
        session.post.return_value.json.return_value = {"message": {"content":
            '{"decision":"flagged","reasons":["PROMOTIONAL_REVIEW_OFFER"],"spans":[]}'}}
        result = OllamaAssessor("test", session=session)("服务一般")
        self.assertEqual(result["decision"], "flagged")
        self.assertEqual(result["reasons"], ["PROMOTIONAL_REVIEW_OFFER"])

    def test_uncertain_is_excluded_without_llm(self):
        result = AnalysisEngine(HybridAssessor(llm=None, enabled=False)).analyse(
            [row("一般般", "4")], BRANCH)
        self.assertEqual(result["counts"]["retained"], 0)
        self.assertEqual(result["counts"]["uncertain"], 1)
        self.assertEqual(result["counts"]["rating_eligible"], 0)
        self.assertIsNone(result["score"]["value"])
        self.assertIn("UNCERTAIN_REVIEWS_EXCLUDED", result["warnings"])
        self.assertIn("LLM_DISABLED", result["warnings"])
        self.assertEqual(result["screening"]["assessments"][0]["method"], "rules_fallback")

    def test_hybrid_uses_llm_only_for_uncertain(self):
        class FakeLLM:
            def __init__(self):
                self.calls = []

            def screen(self, text, rule):
                self.calls.append(text)
                return {"decision": "retained", "reasons": [],
                        "spans": [{"quote": "一般般", "aspect": "other", "polarity": "neutral"}]}

        llm = FakeLLM()
        engine = AnalysisEngine(HybridAssessor(llm=llm, enabled=True))
        result = engine.analyse([row("食物很好", "5", "clear"), row("一般般", "4", "hard")], BRANCH)
        self.assertEqual(llm.calls, ["一般般"])
        self.assertEqual(result["counts"]["retained"], 2)
        self.assertEqual(result["counts"]["uncertain"], 0)
        self.assertEqual(result["screening"]["assessments"][0]["method"], "rules")
        self.assertEqual(result["screening"]["assessments"][1]["method"], "llm")

    def test_hybrid_marks_uncertain_review_flagged(self):
        class FakeLLM:
            def screen(self, text, rule):
                return {"decision": "flagged", "reasons": ["MODEL_FLAGGED"], "spans": []}

        result = AnalysisEngine(HybridAssessor(llm=FakeLLM(), enabled=True)).analyse(
            [row("一般般", "4")], BRANCH)
        self.assertEqual(result["counts"]["flagged"], 1)
        self.assertEqual(result["counts"]["uncertain"], 0)
        self.assertEqual(result["counts"]["rating_eligible"], 0)

    def test_suspicious_promotion_is_routed_to_llm(self):
        class FakeLLM:
            def __init__(self):
                self.calls = []

            def screen(self, text, rule):
                self.calls.append(text)
                return {"decision": "flagged", "reasons": ["PROMOTIONAL_REVIEW_OFFER"], "spans": []}

        llm = FakeLLM()
        text = "这家店可以帮忙写好评，加微信返现"
        result = AnalysisEngine(HybridAssessor(llm=llm, enabled=True)).analyse(
            [row(text, "5")], BRANCH)
        self.assertEqual(llm.calls, [normalized_text(text)])
        self.assertEqual(result["counts"]["flagged"], 1)
        self.assertEqual(result["counts"]["retained"], 0)
        self.assertEqual(result["screening"]["assessments"][0]["method"], "llm")

    def test_hybrid_falls_back_and_opens_circuit(self):
        class DownLLM:
            def __init__(self):
                self.calls = 0

            def screen(self, text, rule):
                self.calls += 1
                raise RuntimeError("down")

        llm = DownLLM()
        result = AnalysisEngine(HybridAssessor(llm=llm, enabled=True)).analyse(
            [row("一般般", "4", "a"), row("服务一般", "4", "b")], BRANCH)
        self.assertEqual(llm.calls, 1)
        self.assertEqual(result["counts"]["uncertain"], 2)
        self.assertIn("LLM_UNAVAILABLE", result["warnings"])

    def test_settings_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            settings = Settings(path)
            self.assertFalse(settings.llm_enabled)
            settings.update(llm_enabled=True, llm_model="qwen2.5:3b",
                            llm_url="http://127.0.0.1:11434")
            loaded = Settings(path)
            self.assertTrue(loaded.llm_enabled)
            self.assertEqual(loaded.llm_model, "qwen2.5:3b")
            self.assertEqual(loaded.llm_url, "http://127.0.0.1:11434")
            loaded.update(llm_enabled=False)
            self.assertFalse(Settings(path).llm_enabled)

    def test_chinese_extended_negation_and_duplicate_clause_offsets(self):
        self.assertEqual(sentiment("味道不是很好"), "negative")
        self.assertEqual(sentiment("不是很好吃"), "negative")
        self.assertEqual(sentiment("食材不够新鲜"), "negative")
        self.assertEqual(sentiment("菜没那么好吃"), "negative")
        self.assertEqual(sentiment("价格不算贵"), "positive")
        text = "不错，服务不错，不错"
        result = AnalysisEngine().analyse([row(text, "5")], BRANCH)
        aspects = result["screening"]["assessments"][0]["aspects"]
        starts = [item["start"] for item in aspects]
        self.assertEqual(len(starts), len(set(starts)))
        for item in aspects:
            self.assertEqual(text[item["start"]:item["end"]], "不错" if item["aspect"] == "other" else "服务不错")
