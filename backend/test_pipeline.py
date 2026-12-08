from datetime import datetime, timezone
from pathlib import Path
import tempfile
import threading
import unittest
from contextlib import contextmanager
from unittest.mock import MagicMock, Mock, patch

from .analysis import AnalysisEngine
from .job_manager import Job, JobCancelled, JobManager, NeedsOperator
from .pipeline import CollectedRows, Collector, configured_engine, max_reviews, search_branches
from .settings import Settings
from .storage import Storage
from .test_analysis import BRANCH, row
from .test_integration import FixedCollector, wait


class PipelineTests(unittest.TestCase):
    def test_cancel_wins_over_inflight_model_failure(self):
        entered, release = threading.Event(), threading.Event()
        def model(text):
            entered.set()
            release.wait(2)
            raise RuntimeError("model timeout")
        with tempfile.TemporaryDirectory() as directory:
            store = Storage(Path(directory) / "test.db")
            manager = JobManager(storage=store, collector=FixedCollector(), analyser=AnalysisEngine(model).analyse)
            manager.start_worker()
            try:
                job = manager.create_job("Test", branch=BRANCH, owner_id="owner")
                self.assertTrue(entered.wait(1))
                self.assertTrue(manager.request_cancel(job["id"])["ok"])
                release.set()
                self.assertEqual(wait(manager, job["id"])["state"], "cancelled")
                self.assertEqual(store.history("owner")["items"], [])
            finally:
                release.set()
                manager.shutdown()

    def test_existing_fetcher_receives_cancellation_callback(self):
        with patch("fetchers.browser_fetch.fetch_amap", return_value=[row()]) as fetch:
            callback = lambda: None
            rows = Collector()(Job("job", "Test", branch=BRANCH), callback)
            self.assertEqual(rows[0]["content"], row()["content"])
            self.assertIs(fetch.call_args.kwargs["cancel_check"], callback)
            self.assertFalse(fetch.call_args.kwargs["headed"])
        with patch("fetchers.browser_fetch.fetch_amap", return_value=[]):
            with self.assertRaises(NeedsOperator):
                Collector(enable_fallback=False)(Job("job", "Test", branch=BRANCH), lambda: None)

    def test_fetcher_cancel_happens_before_browser_launch(self):
        from fetchers.browser_fetch import fetch_amap, fetch_baidu
        def cancel():
            raise JobCancelled()
        for fetch in (fetch_amap, fetch_baidu):
            with self.assertRaises(JobCancelled):
                fetch("p1", ".", cancel_check=cancel)

    def test_max_reviews_environment_bounds(self):
        with patch.dict("os.environ", {"DINELENS_MAX_REVIEWS": "5"}):
            self.assertEqual(max_reviews(), 5)
        with patch.dict("os.environ", {"DINELENS_MAX_REVIEWS": "1001"}):
            self.assertEqual(max_reviews(), 1000)
        for value in ("bad", "0", "-3", ""):
            with self.subTest(value=value):
                with patch.dict("os.environ", {"DINELENS_MAX_REVIEWS": value}):
                    self.assertEqual(max_reviews(), 200)
        with patch.dict("os.environ", {}, clear=True):
            self.assertEqual(max_reviews(), 200)

        with patch.dict("os.environ", {"DINELENS_MAX_REVIEWS": "5"}), \
                patch("fetchers.browser_fetch.fetch_amap",
                      return_value=[row(rid=str(i)) for i in range(20)]):
            rows = Collector()(Job("job", "Test", branch=BRANCH), lambda: None)
            self.assertEqual(len(rows), 5)

    def test_configured_engine_honours_per_job_llm_override(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = Settings(Path(directory) / "settings.json")
            settings.update(llm_enabled=False, llm_num_ctx=4096, llm_num_predict=512,
                            llm_fallback_policy="retain_with_warning")
            enabled = configured_engine(settings, llm_enabled=True)
            self.assertEqual(enabled.screening_mode, "rules+llm")
            self.assertEqual(enabled.assessor.llm.num_ctx, 4096)
            self.assertEqual(enabled.assessor.llm.num_predict, 512)
            self.assertEqual(enabled.assessor.fallback_policy, "retain_with_warning")
            disabled = configured_engine(settings, llm_enabled=False)
            self.assertEqual(disabled.screening_mode, "rules")
            self.assertEqual(disabled.assessor.fallback_policy, "retain_with_warning")

    def test_fallback_to_meituan_when_primary_empty(self):
        branch = {"id": "p1", "source": "amap", "name": "Test", "city": "杭州", "address": "Addr"}
        candidate = {"id": "V1", "source": "meituan", "name": "Test", "city": "杭州", "x": 113.5, "y": 22.3}
        calls = []
        def searcher(query, city, source):
            calls.append((query, city, source))
            return [candidate]
        with patch("fetchers.browser_fetch.fetch_amap", return_value=[]), \
                patch("fetchers.meituan.fetch_meituan",
                      return_value=[row("味道不错", "5", "m1", source="meituan", poi_id="V1")]):
            rows = Collector(enable_fallback=True, searcher=searcher)(
                Job("job", "Test", branch=branch), lambda: None)
        self.assertIsInstance(rows, CollectedRows)
        self.assertEqual(rows.sources, ["meituan"])
        self.assertEqual(rows.failed_sources[0]["source"], "amap")
        self.assertEqual(rows.effective_branch["id"], "V1")
        self.assertEqual(calls, [("Test", "杭州", "meituan")])

    def test_all_sources_fail_lists_attempts(self):
        branch = {"id": "p1", "source": "amap", "name": "Test", "city": "杭州", "address": "Addr"}
        def searcher(query, city, source):
            return [{"id": source + "-id", "source": source, "name": "Test", "city": "杭州"}]
        with patch("fetchers.browser_fetch.fetch_amap", return_value=[]), \
                patch("fetchers.browser_fetch.fetch_baidu", return_value=[]), \
                patch("fetchers.meituan.fetch_meituan", return_value=[]):
            with self.assertRaises(NeedsOperator) as ctx:
                Collector(enable_fallback=True, searcher=searcher)(
                    Job("job", "Test", branch=branch), lambda: None)
        message = str(ctx.exception)
        for source in ("amap", "meituan", "baidu"):
            self.assertIn(source, message)

    def test_cancellation_does_not_trigger_fallback(self):
        branch = {"id": "p1", "source": "amap", "name": "Test", "city": "杭州", "address": "Addr"}
        searcher = Mock(return_value=[])
        with patch("fetchers.browser_fetch.fetch_amap", side_effect=JobCancelled):
            with self.assertRaises(JobCancelled):
                Collector(enable_fallback=True, searcher=searcher)(
                    Job("job", "Test", branch=branch), lambda: None)
        searcher.assert_not_called()

    def test_job_manager_fallback_report_warns_and_skips_cache(self):
        branch = {"id": "p1", "source": "amap", "name": "Test", "city": "杭州", "address": "Addr"}
        candidate = {"id": "V1", "source": "meituan", "name": "Test", "city": "杭州", "x": 113.5, "y": 22.3}
        with tempfile.TemporaryDirectory() as directory, \
                patch("fetchers.browser_fetch.fetch_amap", return_value=[]), \
                patch("fetchers.meituan.fetch_meituan",
                      return_value=[row("味道不错", "5", "m1", source="meituan", poi_id="V1")]):
            store = Storage(Path(directory) / "test.db")
            manager = JobManager(storage=store, collector=Collector(
                enable_fallback=True, searcher=lambda q, c, s: [candidate]),
                analyser=AnalysisEngine().analyse)
            manager.start_worker()
            try:
                created = manager.create_job("Test", branch=branch)
                done = wait(manager, created["id"])
            finally:
                manager.shutdown()
            self.assertEqual(done["state"], "done", done)
            self.assertIn("DATA_INCOMPLETE", done["report"]["warnings"])
            self.assertEqual(done["report"]["failed_sources"][0]["source"], "amap")
            self.assertEqual(done["report"]["sources"], ["meituan"])
            self.assertEqual(done["report"]["cache_reused"], False)
            self.assertEqual(done["report"]["score"]["valid_count"], 1)
            self.assertIsNone(store.branch_cache("amap", "p1"))
            self.assertIsNone(store.branch_cache("meituan", "V1"))

    def test_job_manager_reuses_cache_and_expires(self):
        now = [1790000000.0]
        def fake_now():
            return datetime.fromtimestamp(now[0], timezone.utc).isoformat(timespec="seconds")
        class CountingCollector:
            source_mode = "live"
            def __init__(self):
                self.calls = 0
            def __call__(self, job, check):
                self.calls += 1
                check()
                return [row()]
        with tempfile.TemporaryDirectory() as directory, \
                patch("backend.job_manager._now", side_effect=fake_now):
            store = Storage(Path(directory) / "cache.db", clock=lambda: now[0])
            collector = CountingCollector()
            manager = JobManager(storage=store, collector=collector, analyser=AnalysisEngine().analyse)
            manager.start_worker()
            try:
                first = manager.create_job("Test", branch=BRANCH)
                first_done = wait(manager, first["id"])
                first_at = first_done["report"]["collected_at"]
                self.assertEqual(collector.calls, 1)
                self.assertFalse(first_done["report"]["cache_reused"])

                second = manager.create_job("Test", branch=BRANCH)
                second_done = wait(manager, second["id"])
                self.assertEqual(collector.calls, 1)
                self.assertTrue(second_done["report"]["cache_reused"])
                self.assertEqual(second_done["report"]["collected_at"], first_at)

                now[0] += 31 * 86400
                third = manager.create_job("Test", branch=BRANCH)
                third_done = wait(manager, third["id"])
                self.assertEqual(collector.calls, 2)
                self.assertFalse(third_done["report"]["cache_reused"])
            finally:
                manager.shutdown()

    def test_meituan_collector_passes_contract(self):
        branch = {"id": "V_poi", "source": "meituan", "name": "美团测试店",
                  "city": "珠海", "x": 113.55, "y": 22.37}
        with patch("fetchers.meituan.fetch_meituan", return_value=[row()]) as fetch:
            callback = lambda: None
            rows = Collector()(Job("job", "美团测试店", branch=branch), callback)
            self.assertEqual(rows[0]["content"], row()["content"])
            kwargs = fetch.call_args.kwargs
            self.assertFalse(kwargs["headed"])
            self.assertIs(kwargs["cancel_check"], callback)
            self.assertEqual(kwargs["max_scroll"], 10)
            self.assertEqual(kwargs["store"], "美团测试店")
            self.assertEqual(kwargs["xy"], (113.55, 22.37))
            self.assertEqual(fetch.call_args.args[0], "V_poi")

    def test_search_branches_locks_profile_for_meituan(self):
        lock_calls = []

        @contextmanager
        def fake_lock(profile_dir, timeout=None):
            lock_calls.append(timeout)
            yield

        with patch("main.load_config", return_value={"amap_key": "", "baidu_ak": ""}), \
                patch("main.search", return_value=[]) as search, \
                patch("backend.pipeline.browser_profile_lock", fake_lock):
            search_branches("店", "珠海", "meituan")
            self.assertEqual(lock_calls, [15.0])
            self.assertEqual(search.call_args.args[:3], ("meituan", "店", "珠海"))

    def test_search_branches_baidu_without_city_code(self):
        @contextmanager
        def fake_lock(*args, **kwargs):
            yield

        with patch("main.load_config", return_value={"amap_key": "", "baidu_ak": ""}), \
                patch("main.search", return_value=[]) as search, \
                patch("backend.pipeline.browser_profile_lock", fake_lock):
            search_branches("店", "杭州", "baidu", None)
            self.assertEqual(search.call_args.args[:4], ("baidu", "店", "杭州", None))

    def test_baidu_fetch_prefers_ugcapi(self):
        from fetchers.browser_fetch import fetch_baidu
        payload = {"errno": 0, "data": {"comment_list": [
            {"content": "百度评论", "userName": "用户", "score": 5, "cmt_id": "c1"}
        ], "totalNum": 1}}
        with tempfile.TemporaryDirectory() as directory, \
                patch("fetchers.browser_fetch.BrowserSession") as browser:
            session = browser.return_value.__enter__.return_value
            session.context.request.get.return_value.json.return_value = payload
            rows = fetch_baidu("uid1", directory, max_pages=1)
            self.assertEqual(rows[0]["content"], "百度评论")
            url = session.context.request.get.call_args.args[0]
            self.assertTrue(url.startswith("https://ugcapi.baidu.com/richindex/2/comment"))
            self.assertIn("uid=uid1", url)

    def test_baidu_search_captures_home_qt_spot(self):
        from fetchers.browser_fetch import search_baidu
        handlers = []
        with tempfile.TemporaryDirectory() as directory, \
                patch("fetchers.browser_fetch.BrowserSession") as browser, \
                patch("fetchers.browser_fetch._goto_json") as fallback:
            page = browser.return_value.__enter__.return_value.page
            page.on.side_effect = lambda event, handler: handlers.append(handler)
            page.locator.return_value.first.count.return_value = 1
            page.locator.return_value.first.is_visible.return_value = True

            def goto(url, **kwargs):
                if handlers:
                    response = Mock()
                    response.url = "https://map.baidu.com/?qt=spot&wd=test"
                    response.json.return_value = {"content": [
                        {"uid": "u1", "name": "Test", "addr": "Addr", "x": 1, "y": 2}
                    ]}
                    handlers[0](response)

            page.goto.side_effect = goto
            rows = search_baidu("Test", "", directory, city="珠海")
            self.assertEqual(rows[0]["id"], "u1")
            fallback.assert_not_called()
            self.assertEqual(page.locator.return_value.first.fill.call_args.args[0], "珠海 Test")

    def test_amap_login_redirect_keeps_browser_for_operator(self):
        from unittest.mock import Mock
        from fetchers.browser_fetch import _open_amap_detail
        page = Mock()
        detail = "https://www.amap.com/detail/p1"
        def navigate(*args, **kwargs):
            if page.goto.call_count == 1:
                page.url = "https://id.amap.com/user"
                raise RuntimeError("Navigation is interrupted by another navigation")
            page.url = detail
        page.goto.side_effect = navigate
        with patch("fetchers.browser_fetch._risk_help") as operator:
            _open_amap_detail(page, detail, True, ".")
            operator.assert_called_once_with(True, ".", page=page)
        self.assertEqual(page.goto.call_count, 2)
        page.goto.side_effect = RuntimeError("connection refused")
        with self.assertRaisesRegex(RuntimeError, "connection refused"):
            _open_amap_detail(page, detail, True, ".")

    def test_amap_search_fallback_preserves_existing_candidates(self):
        from unittest.mock import MagicMock
        from fetchers.browser_fetch import search_amap
        payload = {"data": {"poi_list": [{"id": "p1", "name": "Test", "cityname": "杭州"}]}}
        for captured in ([], [{"body": payload}]):
            with tempfile.TemporaryDirectory() as directory, \
                    patch("fetchers.browser_fetch.BrowserSession") as browser, \
                    patch("fetchers.browser_fetch._attach_capture", return_value=(captured, MagicMock())), \
                    patch("fetchers.browser_fetch._wait_risk", return_value=False), \
                    patch("fetchers.browser_fetch._detect_risk", return_value=False):
                request = browser.return_value.__enter__.return_value.context.request.get
                request.return_value.ok = True
                request.return_value.json.return_value = payload
                rows = search_amap("Test", "330100", directory)
                self.assertEqual(rows[0]["id"], "p1")
                self.assertEqual(request.call_count, 0 if captured else 1)
                if not captured:
                    self.assertIn("city=330100", request.call_args.args[0])

    def test_amap_search_fallback_keeps_challenge_handling(self):
        from unittest.mock import MagicMock
        from fetchers.browser_fetch import search_amap
        with tempfile.TemporaryDirectory() as directory, \
                patch("fetchers.browser_fetch.BrowserSession") as browser, \
                patch("fetchers.browser_fetch._attach_capture", return_value=([], MagicMock())), \
                patch("fetchers.browser_fetch._wait_risk", return_value=False), \
                patch("fetchers.browser_fetch._detect_risk", return_value=False), \
                patch("fetchers.browser_fetch._goto_json", return_value={"data": {"poi_list": []}}) as challenge:
            response = browser.return_value.__enter__.return_value.context.request.get.return_value
            response.ok = True
            response.json.return_value = {"need_recaptcha": True}
            self.assertEqual(search_amap("Test", "330100", directory), [])
            challenge.assert_called_once()

    def test_analysis_phase_cancel_and_done_conflict(self):
        entered, release = threading.Event(), threading.Event()
        from .analysis import rule_assessment
        def assess(text):
            entered.set()
            release.wait(2)
            return rule_assessment(text)
        with tempfile.TemporaryDirectory() as directory:
            store = Storage(Path(directory) / "test.db")
            manager = JobManager(storage=store, collector=FixedCollector(), analyser=AnalysisEngine(assess).analyse)
            manager.start_worker()
            try:
                job = manager.create_job("Test", branch=BRANCH, owner_id="owner")
                self.assertTrue(entered.wait(1))
                self.assertEqual(manager.get_job(job["id"])["state"], "analysing")
                self.assertTrue(manager.request_cancel(job["id"])["ok"])
                release.set()
                self.assertEqual(wait(manager, job["id"])["state"], "cancelled")
                self.assertEqual(store.history("owner")["items"], [])
                next_job = manager.create_job("Test", branch=BRANCH, owner_id="owner")
                self.assertEqual(wait(manager, next_job["id"])["state"], "done")
                self.assertFalse(manager.request_cancel(next_job["id"])["ok"])
            finally:
                release.set()
                manager.shutdown()

    def test_browser_profile_lock_serializes_and_supports_cancel(self):
        from .pipeline import browser_profile_lock
        with tempfile.TemporaryDirectory() as directory:
            profile = str(Path(directory) / "profile")
            with browser_profile_lock(profile):
                with self.assertRaises(NeedsOperator):
                    with browser_profile_lock(profile, timeout=0.05):
                        pass
                calls = 0

                def cancel():
                    nonlocal calls
                    calls += 1
                    raise JobCancelled()

                with self.assertRaises(JobCancelled):
                    with browser_profile_lock(profile, cancel_check=cancel):
                        pass
                self.assertEqual(calls, 1)
