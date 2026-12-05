import json
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from fetchers import meituan

from .analysis import AnalysisEngine, rating_value, review_identity
from .job_manager import JobCancelled
from .manage import main as manage_main


H5_CAPTURE = [
    {
        "url": "https://i.waimai.meituan.com/openh5/poi/comments",
        "body": {
            "data": {
                "comments": [
                    {
                        "commentId": "c1",
                        "userName": "张三",
                        "comment": "味道不错，分量也足",
                        "star": 50,
                        "commentTime": "2026-01-02 12:00:00",
                    },
                    {
                        "commentId": "c2",
                        "nickName": "李四",
                        "content": "上菜有点慢",
                        "score": 35,
                        "addTime": 1735800000000,
                    },
                ],
                "isEnd": True,
            }
        },
    }
]

PC_CAPTURE = [
    {
        "url": "https://www.meituan.com/meishi/123456/",
        "body": {
            "commentList": [
                {
                    "id": 11,
                    "nickName": "王五",
                    "content": "环境一般，服务还行",
                    "score": 45,
                    "addTime": "2026-02-03",
                }
            ]
        },
    }
]

WM_CAPTURE = [
    {
        "url": "https://i.waimai.meituan.com/openh5/poi/comments?x=1",
        "body": {
            "msg": "ok",
            "code": 0,
            "data": {
                "list": [
                    {
                        "wm_comment_id": 987654321,
                        "userName": "用户A",
                        "commentTime": "2026-12-03",
                        "score": 5,
                        "content": "味道不错，配送也快",
                        "isAnonymous": 0,
                        "shopReply": "感谢光临",
                        "shopReplyDesc": "感谢光临",
                        "shopReplyContent": "感谢光临",
                    }
                ],
                "isEnd": False,
                "nextStartIndex": 20,
                "recordCount": 100,
            },
        },
    }
]

SEARCH_POI = {
    "poi_id_str": "V_juOewgOpJVJQs8hGn55AI",
    "id": -100,
    "name": "牛约堡-牛肉汉堡（珠海金鼎店）",
    "address": "珠海市高新区拱星路95号102商铺",
    "wm_poi_score": 4.6,
    "latitude": 22377797,
    "longitude": 113551695,
    "distance": "2.8km",
    "month_sales_tip": "月售2000+",
    "average_price_tip": "人均 ¥28",
    "tel": "0756-1234567",
}

SEARCH_CAPTURE = [
    {
        "url": "https://i.waimai.meituan.com/openh5/search/globalpage?x=1",
        "body": {
            "data": {
                "module_list": [
                    {"module_id": "poi_mode", "string_data": json.dumps(SEARCH_POI, ensure_ascii=False)},
                    {"module_id": "poi_mode", "string_data": json.dumps(SEARCH_POI, ensure_ascii=False)},
                    {"module_id": "other", "string_data": json.dumps({"name": "非门店"}, ensure_ascii=False)},
                ]
            }
        },
    }
]


class MeituanParseTests(unittest.TestCase):
    def test_extract_h5_comments_with_50_scale(self):
        rows = meituan.extract_meituan_reviews(H5_CAPTURE, "楼外楼", "poi-1")
        self.assertEqual(len(rows), 2)
        first, second = rows
        self.assertEqual(first["source"], "meituan")
        self.assertEqual(first["store"], "楼外楼")
        self.assertEqual(first["poi_id"], "poi-1")
        self.assertEqual(first["author"], "张三")
        self.assertEqual(first["rating"], "5")
        self.assertEqual(first["content"], "味道不错，分量也足")
        self.assertEqual(first["date"], "2026-01-02 12:00:00")
        self.assertEqual(second["rating"], "3.5")
        self.assertEqual(second["author"], "李四")
        self.assertTrue(second["date"])

    def test_extract_pc_comment_list(self):
        rows = meituan.extract_meituan_reviews(PC_CAPTURE, "测试店", "123456")
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["author"], "王五")
        self.assertEqual(row["rating"], "4.5")
        self.assertEqual(row["content"], "环境一般，服务还行")
        self.assertEqual(row["url"], "https://www.meituan.com/meishi/123456/")

    def test_extract_waimai_h5_real_fields(self):
        rows = meituan.extract_meituan_reviews(WM_CAPTURE, "外卖店", "poi-1")
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["author"], "用户A")
        self.assertEqual(row["rating"], "5")
        self.assertEqual(row["date"], "2026-12-03")
        self.assertEqual(row["content"], "味道不错，配送也快")
        self.assertIn('"wm_comment_id": 987654321', row["raw"])
        self.assertNotIn("感谢光临", row["content"])

    def test_dedupe_by_wm_comment_id(self):
        first = WM_CAPTURE[0]["body"]["data"]["list"][0]
        changed = dict(first)
        changed["content"] = "同一评论的不同抓取副本"
        captured = [
            {"url": "u1", "body": {"data": {"list": [first]}}},
            {"url": "u2", "body": {"data": {"list": [changed]}}},
        ]
        rows = meituan.extract_meituan_reviews(captured, "店", "p")
        self.assertEqual(len(rows), 1)

    def test_is_anonymous_field(self):
        item = dict(WM_CAPTURE[0]["body"]["data"]["list"][0])
        item["isAnonymous"] = 1
        item["wm_comment_id"] = 111
        rows = meituan.extract_meituan_reviews(
            [{"url": "u", "body": {"data": {"list": [item]}}}], "店", "p"
        )
        self.assertEqual(rows[0]["author"], "匿名用户")

    def test_analysis_engine_accepts_meituan_rows(self):
        rows = meituan.extract_meituan_reviews(WM_CAPTURE, "外卖店", "poi-1")
        self.assertEqual(rating_value(rows[0]), 5.0)
        same = dict(rows[0])
        same["content"] = "不同内容但同一主键"
        same["author"] = "别人"
        same["date"] = "2020-01-01"
        self.assertEqual(review_identity(rows[0]), review_identity(same))
        engine = AnalysisEngine()
        result = engine.analyse(
            rows, {"id": "poi-1", "source": "meituan", "name": "外卖店", "city": "深圳", "address": ""}
        )
        self.assertEqual(result["score"]["valid_count"], 1)
        self.assertEqual(result["counts"]["unique"], 1)

    def test_empty_content_is_skipped(self):
        captured = [{"url": "https://www.meituan.com/x", "body": {"list": [{"id": 1, "comment": "  "}]}}]
        self.assertEqual(meituan.extract_meituan_reviews(captured, "店", "p"), [])

    def test_anonymous_author(self):
        captured = [
            {
                "url": "https://www.meituan.com/x",
                "body": {"comments": [{"commentId": "a1", "comment": "还不错", "anonymous": True, "star": 40}]},
            }
        ]
        rows = meituan.extract_meituan_reviews(captured, "店", "p")
        self.assertEqual(rows[0]["author"], "匿名用户")

    def test_container_wrapper_is_not_treated_as_review(self):
        captured = [
            {
                "url": "https://www.meituan.com/meishi/1/",
                "body": {
                    "code": 0,
                    "id": "resp-1",
                    "text": "ok",
                    "data": {
                        "comments": [
                            {
                                "commentId": "c1",
                                "userName": "张三",
                                "comment": "被包装的真实评论",
                                "star": 50,
                            }
                        ]
                    },
                },
            }
        ]
        rows = meituan.extract_meituan_reviews(captured, "店", "1")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["content"], "被包装的真实评论")
        self.assertEqual(rows[0]["author"], "张三")

    def test_merchant_reply_is_not_a_separate_review(self):
        captured = [
            {
                "url": "https://www.meituan.com/meishi/1/",
                "body": {
                    "comments": [
                        {
                            "commentId": "c1",
                            "userName": "张三",
                            "comment": "顾客的真实评论",
                            "star": 45,
                            "merchantReply": {
                                "id": "reply-1",
                                "userName": "商家",
                                "content": "感谢光临",
                                "score": 50,
                            },
                        }
                    ]
                },
            }
        ]
        rows = meituan.extract_meituan_reviews(captured, "店", "1")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["content"], "顾客的真实评论")
        self.assertEqual(rows[0]["author"], "张三")


class MeituanRatingTests(unittest.TestCase):
    def test_normalize_rating_scales(self):
        cases = [
            (5, "5"),
            ("4.5", "4.5"),
            (4, "4"),
            (1, "1"),
            (50, "5"),
            (45, "4.5"),
            (10, "1"),
            ("35", "3.5"),
            (0, ""),
            (5.5, ""),
            (60, ""),
            (-1, ""),
            (None, ""),
            ("", ""),
            ("abc", ""),
            (True, ""),
        ]
        for value, expected in cases:
            with self.subTest(value=value):
                self.assertEqual(meituan.normalize_rating(value), expected)

    def test_analysis_rating_value_accepts_meituan_rows(self):
        from .analysis import rating_value

        rows = meituan.extract_meituan_reviews(H5_CAPTURE, "楼外楼", "poi-1")
        self.assertEqual(rating_value(rows[0]), 5.0)
        self.assertEqual(rating_value(rows[1]), 3.5)

    def test_normalize_date_accepts_numeric_string_timestamp(self):
        milliseconds = "1735800000000"
        seconds = "1735800000"
        expected = meituan.normalize_date(1735800000000)
        self.assertRegex(expected, r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
        self.assertEqual(meituan.normalize_date(milliseconds), expected)
        self.assertEqual(meituan.normalize_date(seconds), expected)
        self.assertEqual(meituan.normalize_date("2026-01-02"), "2026-01-02")


class MeituanDedupeTests(unittest.TestCase):
    def test_dedupe_by_review_id(self):
        item = H5_CAPTURE[0]["body"]["data"]["comments"][0]
        captured = [
            {"url": "u1", "body": {"data": {"comments": [item]}}},
            {"url": "u2", "body": {"data": {"comments": [dict(item)]}}},
        ]
        rows = meituan.extract_meituan_reviews(captured, "店", "p")
        self.assertEqual(len(rows), 1)

    def test_dedupe_by_content_author_date(self):
        item = {"userName": "张三", "comment": "重复评论", "star": 50, "commentTime": "2026-01-02"}
        captured = [
            {"url": "u1", "body": {"comments": [item]}},
            {"url": "u2", "body": {"comments": [dict(item)]}},
        ]
        rows = meituan.extract_meituan_reviews(captured, "店", "p")
        self.assertEqual(len(rows), 1)


class MeituanSearchTests(unittest.TestCase):
    def test_build_menu_url_without_coords(self):
        url = meituan.build_meituan_menu_url("V_abc-123")
        self.assertEqual(
            url,
            "https://h5.waimai.meituan.com/waimai/mindex/menu"
            "?poi_id_str=V_abc-123&mtShopId=-100&channel=default&source=shoplist",
        )

    def test_build_menu_url_with_coords(self):
        url = meituan.build_meituan_menu_url("V_abc", lat=22.377797, lng=113.551695)
        self.assertIn("poi_id_str=V_abc", url)
        self.assertIn("actualLat=22.377797", url)
        self.assertIn("actualLng=113.551695", url)
        self.assertIn("initialLat=22.377797", url)
        self.assertIn("initialLng=113.551695", url)

    def test_extract_pois_from_globalpage(self):
        pois = meituan.extract_meituan_pois(SEARCH_CAPTURE, city=None)
        self.assertEqual(len(pois), 1)
        poi = pois[0]
        self.assertEqual(poi["source"], "meituan")
        self.assertEqual(poi["id"], "V_juOewgOpJVJQs8hGn55AI")
        self.assertNotEqual(poi["id"], "-100")
        self.assertEqual(poi["name"], "牛约堡-牛肉汉堡（珠海金鼎店）")
        self.assertEqual(poi["address"], "珠海市高新区拱星路95号102商铺")
        self.assertEqual(poi["city"], "珠海")
        self.assertAlmostEqual(poi["x"], 113.551695)
        self.assertAlmostEqual(poi["y"], 22.377797)
        self.assertEqual(poi["location"], "113.551695,22.377797")
        self.assertEqual(poi["rating"], 4.6)
        self.assertEqual(poi["cost"], "人均 ¥28")
        self.assertIn("月售2000+", poi["tag"])
        self.assertIn("2.8km", poi["tag"])
        self.assertIn("actualLat=22.377797", poi["url"])
        self.assertIn("poi_id_str=V_juOewgOpJVJQs8hGn55AI", poi["url"])

    def test_city_falls_back_when_address_has_no_city(self):
        data = dict(SEARCH_POI)
        data["address"] = "高新区拱星路95号"
        data["poi_id_str"] = "V_fallback"
        captured = [
            {"url": "u", "body": {"data": {"module_list": [{"module_id": "poi_mode", "string_data": json.dumps(data, ensure_ascii=False)}]}}}
        ]
        pois = meituan.extract_meituan_pois(captured, city="深圳")
        self.assertEqual(pois[0]["city"], "深圳")

    def test_search_cancel_before_browser_starts(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(meituan, "BrowserSession", side_effect=AssertionError("browser started")):
                with self.assertRaises(JobCancelled):
                    meituan.search_meituan(
                        "牛约堡",
                        Path(directory),
                        cancel_check=lambda: (_ for _ in ()).throw(JobCancelled()),
                    )

    def test_search_headless_login_redirect_raises(self):
        class FakePage:
            url = "https://passport.meituan.com/useraccount/ilogin?backurl=x"

            def goto(self, *args, **kwargs):
                return None

            def wait_for_timeout(self, *args, **kwargs):
                return None

            def title(self):
                return "美团网账号登录-手机美团官网"

            def on(self, *args, **kwargs):
                return None

        class FakeSession:
            def __init__(self, *args, **kwargs):
                self.page = FakePage()

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        with tempfile.TemporaryDirectory() as directory:
            with patch.object(meituan, "BrowserSession", FakeSession), patch.object(
                meituan, "_wait_risk", return_value=False
            ), patch.object(meituan, "_detect_risk", return_value=False):
                with self.assertRaises(RuntimeError) as ctx:
                    meituan.search_meituan("牛约堡", Path(directory), headed=False)
            self.assertIn("--headed", str(ctx.exception))
            self.assertIn("passport.meituan.com", str(ctx.exception))


class MeituanCancelTests(unittest.TestCase):
    def test_cancel_check_before_browser_starts(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(meituan, "BrowserSession", side_effect=AssertionError("browser started")):
                with self.assertRaises(JobCancelled):
                    meituan.fetch_meituan(
                        poi_id="123456",
                        out_dir=Path(directory),
                        cancel_check=lambda: (_ for _ in ()).throw(JobCancelled()),
                    )


class MeituanLoginRedirectTests(unittest.TestCase):
    def test_headless_passport_redirect_raises(self):
        class FakePage:
            url = "https://passport.meituan.com/useraccount/ilogin?backurl=x"

            def goto(self, *args, **kwargs):
                return None

            def wait_for_timeout(self, *args, **kwargs):
                return None

            def title(self):
                return "美团网账号登录-手机美团官网"

            def on(self, *args, **kwargs):
                return None

        class FakeSession:
            def __init__(self, *args, **kwargs):
                self.page = FakePage()

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        with tempfile.TemporaryDirectory() as directory:
            with patch.object(meituan, "BrowserSession", FakeSession), patch.object(
                meituan, "_wait_risk", return_value=False
            ), patch.object(meituan, "_detect_risk", return_value=False):
                with self.assertRaises(RuntimeError) as ctx:
                    meituan.fetch_meituan(poi_id="123456", out_dir=Path(directory), headed=False)
            self.assertIn("--headed", str(ctx.exception))
            self.assertIn("passport.meituan.com", str(ctx.exception))
            self.assertFalse((Path(directory) / "probe_summary.json").exists())


class MeituanProbeTests(unittest.TestCase):
    def test_probe_summary_content(self):
        rows = meituan.extract_meituan_reviews(H5_CAPTURE, "楼外楼", "poi-1")
        summary = meituan.build_probe_summary(
            "https://meishi.meituan.com/i",
            "poi-1",
            "楼外楼",
            True,
            H5_CAPTURE,
            rows,
            final_url="https://passport.meituan.com/useraccount/ilogin",
        )
        self.assertEqual(summary["target_url"], "https://meishi.meituan.com/i")
        self.assertEqual(summary["final_url"], "https://passport.meituan.com/useraccount/ilogin")
        self.assertEqual(summary["poi_id"], "poi-1")
        self.assertEqual(summary["captured_responses"], 1)
        self.assertEqual(summary["extracted_reviews"], 2)
        self.assertEqual(summary["json_responses"][0]["top_level_keys"], ["data"])
        self.assertEqual(summary["field_completeness"]["content"]["present"], 2)
        self.assertEqual(summary["field_completeness"]["content"]["rate"], 1.0)
        self.assertIn("generated_at", summary)

        with tempfile.TemporaryDirectory() as directory:
            path = meituan.write_probe_summary(directory, summary)
            saved = json.loads(Path(path).read_text(encoding="utf-8"))
            self.assertEqual(saved["extracted_reviews"], 2)
            self.assertIn("field_completeness", saved)


class MeituanUrlTests(unittest.TestCase):
    def test_extract_poi_id_from_urls(self):
        cases = {
            "https://www.meituan.com/meishi/123456/": "123456",
            "https://h5.waimai.meituan.com/waimai/mindex/poi?id=98765": "98765",
            "https://i.meituan.com/awp/hfe/block/index.html?poi_id_str=abc123": "abc123",
            "https://www.dianping.com/shop/4567": "4567",
            "https://www.meituan.com/": "",
        }
        for url, expected in cases.items():
            with self.subTest(url=url):
                self.assertEqual(meituan.extract_poi_id(url), expected)

    def test_refresh_page_context_after_manual_login(self):
        class FakePage:
            def __init__(self, title, url):
                self._title = title
                self._url = url

            def title(self):
                return self._title

            @property
            def url(self):
                return self._url

        title, poi = meituan._refresh_page_context(
            FakePage("美团登录", "https://passport.meituan.com/account/login?id=login123"),
            "楼外楼",
            "",
        )
        self.assertEqual(title, "楼外楼")
        self.assertEqual(poi, "")

        title, poi = meituan._refresh_page_context(
            FakePage("楼外楼（西湖店）- 美团", "https://www.meituan.com/meishi/999/"),
            "美团",
            "",
        )
        self.assertEqual(title, "楼外楼（西湖店）- 美团")
        self.assertEqual(poi, "999")

    def test_generic_title_filters_login_page(self):
        self.assertTrue(meituan._is_generic_title("美团网账号登录-手机美团官网"))
        self.assertTrue(meituan._is_generic_title("安全验证"))
        self.assertFalse(meituan._is_generic_title("楼外楼（西湖店）- 美团"))

    def test_login_page_detection(self):
        self.assertTrue(
            meituan._is_login_page("https://passport.meituan.com/useraccount/ilogin", "")
        )
        self.assertTrue(meituan._is_login_page("https://www.meituan.com/useraccount/login", ""))
        self.assertTrue(meituan._is_login_page("https://meishi.meituan.com/i", "美团账号登录"))
        self.assertFalse(meituan._is_login_page("https://meishi.meituan.com/i", "美团"))

    def test_mobile_viewport_for_h5_only(self):
        self.assertEqual(
            meituan._mobile_viewport("https://h5.waimai.meituan.com/waimai/mindex/home")["width"], 430
        )
        self.assertEqual(meituan._mobile_viewport("https://i.meituan.com/x")["height"], 900)
        self.assertIsNone(meituan._mobile_viewport("https://www.meituan.com/meishi/1/"))


class MeituanScrollTests(unittest.TestCase):
    class FakeMouse:
        def __init__(self):
            self.moves = []
            self.wheels = []

        def move(self, x, y):
            self.moves.append((x, y))

        def wheel(self, dx, dy):
            self.wheels.append((dx, dy))

    class FakePage:
        def __init__(self):
            self.viewport_size = {"width": 430, "height": 900}
            self.mouse = MeituanScrollTests.FakeMouse()
            self.evaluations = 0
            self.waits = 0

        def wait_for_timeout(self, milliseconds):
            self.waits += 1

        def evaluate(self, script):
            self.evaluations += 1
            return 2

    def test_scroll_reviews_once_uses_viewport_center_and_containers(self):
        page = self.FakePage()
        meituan._scroll_reviews_once(page)
        self.assertEqual(page.mouse.moves, [(215, 585)])
        self.assertEqual(page.mouse.wheels, [(0, 1200)])
        self.assertEqual(page.evaluations, 1)

    def test_scroll_stops_after_two_stale_rounds(self):
        page = self.FakePage()
        stats = meituan._scroll_reviews(page, [], 5, lambda: None)
        self.assertEqual(stats, {"steps": 2, "comment_responses": 0})
        self.assertEqual(page.evaluations, 2)

    def test_scroll_stops_when_end_flag_is_true(self):
        captured = [
            {
                "url": "https://i.waimai.meituan.com/openh5/poi/comments",
                "body": {"data": {"isEnd": True, "list": []}},
            }
        ]
        page = self.FakePage()
        stats = meituan._scroll_reviews(page, captured, 5, lambda: None)
        self.assertEqual(stats["steps"], 1)


class MeituanManageTests(unittest.TestCase):
    def test_manage_analyse_meituan_source(self):
        rows = meituan.extract_meituan_reviews(WM_CAPTURE, "外卖店", "poi-1")
        with tempfile.TemporaryDirectory() as directory:
            input_path = Path(directory) / "reviews.jsonl"
            output_path = Path(directory) / "report.json"
            input_path.write_text(
                "\n".join(json.dumps(row, ensure_ascii=False) for row in rows), encoding="utf-8"
            )
            with patch.dict("os.environ", {"DINELENS_ANALYSIS_MODE": "rules"}), redirect_stdout(StringIO()):
                manage_main([
                    "analyse", str(input_path), "--source", "meituan",
                    "--poi-id", "poi-1", "--store", "外卖店", "--city", "珠海",
                    "--output", str(output_path),
                ])
            report = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertEqual(report["source_mode"], "file")
            self.assertEqual(report["score"]["valid_count"], 1)


class MeituanCliTests(unittest.TestCase):
    def test_parser_accepts_meituan_url(self):
        from main import build_parser

        args = build_parser().parse_args(
            ["reviews", "--source", "meituan", "--url", "https://meishi.meituan.com/i", "--headed"]
        )
        self.assertEqual(args.source, "meituan")
        self.assertEqual(args.url, "https://meishi.meituan.com/i")
        self.assertTrue(args.headed)

    def test_parser_accepts_meituan_poi_id(self):
        from main import build_parser

        args = build_parser().parse_args(["reviews", "--source", "meituan", "--poi-id", "123456"])
        self.assertEqual(args.source, "meituan")
        self.assertEqual(args.poi_id, "123456")
        self.assertIsNone(args.url)

    def test_parser_accepts_meituan_search_keyword(self):
        from main import build_parser

        args = build_parser().parse_args(
            ["search", "--source", "meituan", "--keyword", "牛约堡", "--headed"]
        )
        self.assertEqual(args.cmd, "search")
        self.assertEqual(args.source, "meituan")
        self.assertEqual(args.keyword, "牛约堡")
        self.assertTrue(args.headed)

    def test_parser_accepts_meituan_run_keyword(self):
        from main import build_parser

        args = build_parser().parse_args(
            ["run", "--source", "meituan", "--keyword", "牛约堡", "--pages", "8"]
        )
        self.assertEqual(args.cmd, "run")
        self.assertEqual(args.source, "meituan")
        self.assertEqual(args.keyword, "牛约堡")
        self.assertEqual(args.pages, 8)


if __name__ == "__main__":
    unittest.main()
