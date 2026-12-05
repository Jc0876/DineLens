"""美团评论探针与一期 CLI 采集。

设计边界：
- 只做"浏览器里已经发生过的请求"的被动捕获，不构造签名、不破解参数、不绕验证码；
- 复用 ``browser_fetch`` 的持久化 profile、人工登录/验证停顿和响应捕获机制；
- 一期只支持给定门店链接或门店 ID，搜店留到二期。

已知限制：
- 美团登录态和风控策略会变，评论响应可能不在页面上发出；
- 部分页面用字体混淆店名/价格，评论正文一般不受影响；
- 首次运行请带 ``--headed``，手动登录并打开评论列表后再回车。
"""
from __future__ import annotations

import json
import math
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

from .browser_fetch import (
    BrowserSession,
    _attach_capture,
    _detect_risk,
    _pause,
    _wait_risk,
    _write_outputs,
)
from .common import ensure_dir, save_json

MEITUAN_MENU_URL = (
    "https://h5.waimai.meituan.com/waimai/mindex/menu"
    "?poi_id_str={poi_id}&mtShopId=-100&channel=default&source=shoplist"
)
MEITUAN_SEARCH_URL = (
    "https://h5.waimai.meituan.com/waimai/mindex/searchresults"
    "?queryType=12002&keyword={keyword}&entranceId=0&qwTypeId=11002&mode=search"
)
CAPTURE_PATTERN = r"(meituan|dianping)\.com"
COMMENT_ENDPOINT = "/openh5/poi/comments"
SEARCH_ENDPOINT = "/openh5/search/globalpage"
MOBILE_HOSTS = ("h5.waimai.meituan.com", "i.meituan.com", "m.dianping.com")
MOBILE_VIEWPORT = {"width": 430, "height": 900}

CONTENT_KEYS = (
    "comment",
    "userComment",
    "content",
    "commentContent",
    "reviewContent",
    "commentText",
    "contentText",
    "reviewText",
    "text",
)
AUTHOR_KEYS = (
    "userName",
    "username",
    "nickName",
    "nickname",
    "user_name",
    "author",
    "nick",
    "user",
)
AUTHOR_NESTED_KEYS = ("user", "userInfo", "member", "userProfile")
DATE_KEYS = (
    "commentTime",
    "addTime",
    "createTime",
    "create_time",
    "publishTime",
    "reviewTime",
    "time",
    "date",
    "timestamp",
)
RATING_KEYS = (
    "star",
    "score",
    "rating",
    "commentScore",
    "overallScore",
    "reviewScore",
    "avgScore",
)
ID_KEYS = (
    "commentId",
    "comment_id",
    "wm_comment_id",
    "feedbackId",
    "reviewId",
    "review_id",
    "id",
)

CONTAINER_KEYS = (
    "comments",
    "commentList",
    "comment_list",
    "reviews",
    "reviewList",
    "review_list",
    "list",
    "items",
    "records",
    "data",
    "result",
)

# 单条评论里的这些子对象不是独立顾客评论，遍历时跳过。
NESTED_SKIP_KEYS = (
    "merchantReply",
    "merchant_reply",
    "reply",
    "replies",
    "user",
    "userInfo",
    "member",
    "userProfile",
)

GENERIC_TITLES = {"美团", "美团网", "美团外卖", "美团登录", "登录", "大众点评", "点评"}

POI_ID_PATTERNS = (
    r"[?&](?:poi_id_str|poi_id|poiid|mtWmPoiId|shopId|shop_id)=([A-Za-z0-9_-]+)",
    r"/meishi/(\d+)",
    r"/shop/(\d+)",
    r"/poi/(\d+)",
)

TZ = timezone(timedelta(hours=8))


def extract_poi_id(url: str | None) -> str:
    """从美团/点评链接里尽量解析门店 ID，解析不到就返回空字符串。"""
    if not url:
        return ""
    for pattern in POI_ID_PATTERNS:
        match = re.search(pattern, url, re.I)
        if match:
            return match.group(1)
    try:
        query = parse_qs(urlsplit(url).query)
    except ValueError:
        return ""
    for key in ("poi_id_str", "poi_id", "poiid", "mtWmPoiId", "shopId", "id"):
        values = query.get(key)
        if values and values[0]:
            return str(values[0]).strip()
    return ""


def build_meituan_menu_url(poi_id, lat=None, lng=None):
    """生成美团外卖 H5 门店菜单页链接。"""
    url = MEITUAN_MENU_URL.format(poi_id=quote(str(poi_id), safe=""))
    if lat is not None and lng is not None:
        url += (
            f"&actualLat={lat}&actualLng={lng}"
            f"&initialLat={lat}&initialLng={lng}"
        )
    return url


def _json_dict(value):
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            data = json.loads(value)
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}
    return {}


def _iter_module_lists(node):
    if isinstance(node, dict):
        modules = node.get("module_list")
        if isinstance(modules, list):
            yield modules
        for value in node.values():
            yield from _iter_module_lists(value)
    elif isinstance(node, list):
        for value in node:
            yield from _iter_module_lists(value)


def _module_string_data(module):
    if not isinstance(module, dict):
        return {}
    candidates = [module.get("string_data")]
    for key in ("data", "module_data", "content", "poi"):
        nested = module.get(key)
        if isinstance(nested, dict):
            candidates.append(nested.get("string_data"))
    for candidate in candidates:
        data = _json_dict(candidate)
        if data.get("poi_id_str"):
            return data
    if module.get("poi_id_str"):
        return module
    return {}


def _city_from_address(address, fallback=""):
    text = str(address or "")
    match = re.match(r"^(?:[\u4e00-\u9fa5]{2,8}省)?([\u4e00-\u9fa5]{2,8}市)", text)
    if match:
        return match.group(1)[:-1]
    return fallback or ""


def _scaled_coord(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number / 1_000_000.0 if abs(number) > 180 else number


def extract_meituan_pois(captured, city=None):
    """从美团外卖搜索响应里提取门店候选，字段与高德/百度候选兼容。"""
    pois = []
    seen = set()
    for item in captured:
        for modules in _iter_module_lists(item.get("body")):
            for module in modules:
                data = _module_string_data(module)
                poi_id = str(data.get("poi_id_str") or "").strip()
                if not poi_id or poi_id in seen:
                    continue
                seen.add(poi_id)
                address = str(data.get("address") or "").strip()
                lat = _scaled_coord(data.get("latitude"))
                lng = _scaled_coord(data.get("longitude"))
                has_location = lat is not None and lng is not None
                tags = [
                    str(data.get("month_sales_tip") or "").strip(),
                    str(data.get("distance") or "").strip(),
                ]
                pois.append(
                    {
                        "source": "meituan",
                        "id": poi_id,
                        "name": str(data.get("name") or "").strip(),
                        "address": address,
                        "city": _city_from_address(address, city),
                        "location": f"{lng},{lat}" if has_location else "",
                        "x": lng,
                        "y": lat,
                        "tel": str(data.get("tel") or data.get("phone") or ""),
                        "rating": data.get("wm_poi_score") or "",
                        "cost": str(data.get("average_price_tip") or ""),
                        "tag": " · ".join(tag for tag in tags if tag),
                        "url": build_meituan_menu_url(
                            poi_id, lat=lat if has_location else None, lng=lng if has_location else None
                        ),
                    }
                )
    return pois


def _first_value(obj, keys):
    for key in keys:
        if key not in obj:
            continue
        value = obj.get(key)
        if value is None or value == "":
            continue
        return value
    return None


def _content_of(obj):
    value = _first_value(obj, CONTENT_KEYS)
    if isinstance(value, dict):
        value = _first_value(value, CONTENT_KEYS)
    if isinstance(value, list):
        value = " ".join(str(item) for item in value if isinstance(item, (str, int, float)))
    if value is None:
        return ""
    return str(value).strip()


def _author_of(obj):
    if obj.get("isAnonymous") in (True, 1, "1", "true") or obj.get("anonymous") in (True, 1, "1", "true"):
        return "匿名用户"
    value = _first_value(obj, AUTHOR_KEYS)
    if isinstance(value, dict):
        value = _first_value(value, ("name", "nickName", "nickname", "userName", "user_name"))
    if value is None:
        for key in AUTHOR_NESTED_KEYS:
            nested = obj.get(key)
            if isinstance(nested, dict):
                value = _first_value(
                    nested, ("name", "nickName", "nickname", "userName", "user_name")
                )
                if value is not None:
                    break
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    return str(value).strip() if value is not None else ""


def normalize_rating(value) -> str:
    """把美团的 10-50 分制或 1-5 分制统一成 1-5 的字符串，无效值返回空串。"""
    if value is None or isinstance(value, bool):
        return ""
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return ""
    if not math.isfinite(number):
        return ""
    if 10 <= number <= 50:
        number = number / 10.0
    elif not 1 <= number <= 5:
        return ""
    if not 1 <= number <= 5:
        return ""
    text = f"{number:.1f}".rstrip("0").rstrip(".")
    return text or ""


def normalize_date(value) -> str:
    """把常见时间字段统一成可读字符串；数字或纯数字时间戳按毫秒/秒自动识别。"""
    if value is None or value == "":
        return ""
    number = None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = float(value)
    elif isinstance(value, str):
        text = value.strip()
        if len(text) >= 10 and text.isdigit():
            number = float(text)
    if number is not None:
        if not math.isfinite(number) or number <= 0:
            return ""
        if number > 10_000_000_000:
            number = number / 1000.0
        try:
            moment = datetime.fromtimestamp(number, TZ)
        except (OverflowError, OSError, ValueError):
            return ""
        if not 1970 <= moment.year <= 2100:
            return ""
        return moment.strftime("%Y-%m-%d %H:%M:%S")
    return str(value).strip()


def _is_generic_title(title: str) -> bool:
    text = (title or "").strip()
    if not text or text in GENERIC_TITLES:
        return True
    return any(marker in text for marker in ("登录", "安全验证", "验证"))


def _is_login_page(url: str, title: str = "") -> bool:
    """判断当前页面是否落到了美团/点评登录页。"""
    text = (title or "").strip()
    if "登录" in text or "账号登录" in text:
        return True
    try:
        parts = urlsplit(url or "")
        host = (parts.hostname or "").lower()
        path = (parts.path or "").lower()
    except Exception:
        return False
    if host == "passport.meituan.com" or host.endswith(".passport.meituan.com"):
        return True
    return "ilogin" in path or "login" in path


def _refresh_page_context(page, page_title: str, poi_id: str):
    """在人工登录/滚动之后刷新标题和门店 ID，避免保留登录页信息。"""
    try:
        title = (page.title() or "").strip()
    except Exception:
        title = ""
    if title and not _is_generic_title(title):
        page_title = title
    if not poi_id:
        try:
            url = page.url or ""
            host = (urlsplit(url).hostname or "").lower()
        except Exception:
            url, host = "", ""
        shop_hint = any(part in url for part in ("/meishi/", "/shop/", "/poi")) or any(
            key in url for key in ("poi_id", "poiid", "shopId", "mtWmPoiId")
        )
        if shop_hint and ("meituan.com" in host or "dianping.com" in host):
            found = extract_poi_id(url)
            if found:
                poi_id = found
    return page_title, poi_id


def _mobile_viewport(url: str):
    """移动端 H5 用竖屏视口，避免桌面排版把评论列表挤出首屏。"""
    try:
        host = (urlsplit(url or "").hostname or "").lower()
    except Exception:
        return None
    return dict(MOBILE_VIEWPORT) if host in MOBILE_HOSTS else None


def _comment_response_count(captured):
    return sum(1 for item in captured if COMMENT_ENDPOINT in item.get("url", ""))


def _end_flag(node, depth=0):
    """在评论响应里找 isEnd / has_next_page 一类结束标记。"""
    if depth > 6:
        return None
    if isinstance(node, dict):
        for key, value in node.items():
            if key in ("isEnd", "is_end") and isinstance(value, bool):
                return value
            if key in (
                "hasNextPage",
                "has_next_page",
                "hasNext",
                "has_next",
                "hasMore",
                "has_more",
            ) and isinstance(value, bool):
                return not value
        for value in node.values():
            result = _end_flag(value, depth + 1)
            if result is not None:
                return result
    elif isinstance(node, list):
        for value in node[:5]:
            result = _end_flag(value, depth + 1)
            if result is not None:
                return result
    return None


def _reviews_exhausted(captured):
    for item in reversed(captured):
        if COMMENT_ENDPOINT not in item.get("url", ""):
            continue
        flag = _end_flag(item.get("body"))
        if flag is not None:
            return flag
    return False


def _scroll_reviews_once(page):
    """同时滚动鼠标所在区域、内部滚动容器和 window，触发 H5 触底加载。"""
    try:
        size = page.viewport_size or {}
    except Exception:
        size = {}
    width = int(size.get("width") or 1366)
    height = int(size.get("height") or 900)
    try:
        page.mouse.move(max(1, width // 2), max(1, int(height * 0.65)))
    except Exception:
        pass
    try:
        page.mouse.wheel(0, 1200)
    except Exception:
        pass
    script = """() => {
        const scrolled = [];
        for (const el of document.querySelectorAll('*')) {
            const style = window.getComputedStyle(el);
            const oy = style.overflowY;
            if ((oy === 'auto' || oy === 'scroll') && el.scrollHeight > el.clientHeight + 40 && el.clientHeight > 100) {
                el.scrollTop = el.scrollHeight;
                el.dispatchEvent(new Event('scroll', { bubbles: true }));
                scrolled.push(el.scrollTop);
            }
        }
        window.scrollTo(0, document.documentElement.scrollHeight);
        return scrolled.length;
    }"""
    try:
        return page.evaluate(script)
    except Exception:
        return 0


def _scroll_reviews(page, captured, max_scroll, cancel_check):
    """滚动并等待评论 XHR；连续两次无新响应或接口表示末页时提前停止。"""
    limit = max(1, int(max_scroll))
    last_count = _comment_response_count(captured)
    stale = 0
    steps = 0
    for step in range(limit):
        cancel_check()
        _scroll_reviews_once(page)
        page.wait_for_timeout(1800)
        steps = step + 1
        count = _comment_response_count(captured)
        print(f"  已滚动 {steps}/{limit} 次，累计评论接口 {count} 次")
        if count > last_count:
            stale = 0
            last_count = count
        else:
            stale += 1
            if stale >= 2:
                print("  连续 2 次没有新的评论响应，提前结束滚动")
                break
        if _reviews_exhausted(captured):
            print("  评论接口已返回末页，提前结束滚动")
            break
    return {"steps": steps, "comment_responses": last_count}


def _looks_like_review(obj) -> bool:
    if not isinstance(obj, dict):
        return False
    content = _content_of(obj)
    if len(content) < 2:
        return False
    meta_keys = AUTHOR_KEYS + DATE_KEYS + RATING_KEYS + ID_KEYS
    return any(key in obj for key in meta_keys)


def _container_children(obj):
    """返回对象里的容器字段；外层包装对象应优先向下遍历。"""
    children = []
    for key in CONTAINER_KEYS:
        value = obj.get(key)
        if isinstance(value, (list, dict)):
            children.append(value)
    return children


def _walk_reviews(node, found):
    if isinstance(node, dict):
        children = _container_children(node)
        if children:
            for child in children:
                _walk_reviews(child, found)
            return
        if _looks_like_review(node):
            found.append(node)
            return
        for key, value in node.items():
            if key in NESTED_SKIP_KEYS:
                continue
            _walk_reviews(value, found)
    elif isinstance(node, list):
        for value in node:
            _walk_reviews(value, found)


def _iter_reviews(captured):
    for item in captured:
        found = []
        _walk_reviews(item.get("body"), found)
        seen = set()
        for review in found:
            key = json.dumps(review, ensure_ascii=False, sort_keys=True)
            if key in seen:
                continue
            seen.add(key)
            yield item, review


def extract_meituan_reviews(captured, store, poi_id):
    """从捕获的 JSON 响应里提取并归一化美团评论。"""
    rows = []
    seen_ids = set()
    seen_fallback = set()
    for item, review in _iter_reviews(captured):
        content = _content_of(review)
        if not content:
            continue
        author = _author_of(review)
        date = normalize_date(_first_value(review, DATE_KEYS))
        rating = normalize_rating(_first_value(review, RATING_KEYS))
        review_id = _first_value(review, ID_KEYS)
        review_id = str(review_id).strip() if review_id is not None else ""
        if review_id and review_id in seen_ids:
            continue
        fallback = (content, author, date)
        if fallback in seen_fallback:
            continue
        if review_id:
            seen_ids.add(review_id)
        seen_fallback.add(fallback)
        rows.append(
            {
                "source": "meituan",
                "store": store or poi_id or "",
                "poi_id": poi_id or "",
                "author": author,
                "rating": rating,
                "date": date,
                "content": content,
                "url": item.get("url", ""),
                "raw": json.dumps(review, ensure_ascii=False),
                # 显式声明量纲，方便只读取 rating_min/rating_max 的下游。
                "rating_min": 1,
                "rating_max": 5,
            }
        )
    return rows


def _response_keys(body):
    if isinstance(body, dict):
        return list(body.keys())[:20]
    if isinstance(body, list):
        return [f"<list:{len(body)}>"]
    return []


def build_probe_summary(target_url, poi_id, store, headed, captured, rows, final_url=None):
    """生成首次实测用的探针摘要，便于核对评论字段来自哪个响应。"""
    fields = ("author", "rating", "date", "content", "url")
    total = len(rows)
    completeness = {}
    for field in fields:
        present = sum(1 for row in rows if str(row.get(field) or "").strip())
        completeness[field] = {
            "present": present,
            "total": total,
            "rate": round(present / total, 3) if total else 0.0,
        }
    return {
        "target_url": target_url,
        "final_url": final_url or target_url,
        "poi_id": poi_id or "",
        "store": store or "",
        "headed": bool(headed),
        "captured_responses": len(captured),
        "json_responses": [
            {"url": item.get("url", ""), "top_level_keys": _response_keys(item.get("body"))}
            for item in captured
        ],
        "extracted_reviews": total,
        "field_completeness": completeness,
        "generated_at": datetime.now(TZ).isoformat(timespec="seconds"),
    }


def write_probe_summary(out_dir, summary):
    return save_json(Path(out_dir) / "probe_summary.json", summary)


def _has_search_response(captured):
    return any(SEARCH_ENDPOINT in item.get("url", "") for item in captured)


def search_meituan(
    keyword,
    out_dir,
    *,
    city=None,
    headed=False,
    profile_dir=None,
    channel="auto",
    cancel_check=None,
):
    """按店名搜索美团外卖门店，返回与高德/百度兼容的候选列表。"""
    cancel_check = cancel_check or (lambda: None)
    cancel_check()
    if not keyword:
        raise SystemExit("缺少 --keyword")
    if out_dir is None:
        raise SystemExit("缺少输出目录 out_dir")
    out_dir = ensure_dir(Path(out_dir))
    target_url = MEITUAN_SEARCH_URL.format(keyword=quote(str(keyword), safe=""))

    captured = []
    final_url = target_url
    with BrowserSession(
        headed=headed,
        profile_dir=profile_dir,
        channel=channel,
        viewport=dict(MOBILE_VIEWPORT),
    ) as session:
        page = session.page
        cap, handler = _attach_capture(page, CAPTURE_PATTERN)
        try:
            page.goto(target_url, wait_until="domcontentloaded", timeout=60000)
        except Exception as exc:
            if not headed:
                raise RuntimeError(
                    f"打开美团外卖搜索页失败：{exc}\n"
                    "请加 --headed 重跑，在浏览器里手动打开搜索页。"
                ) from exc
            print(f"[warn] 自动打开搜索页失败：{exc}\n请在浏览器里手动打开。")
        page.wait_for_timeout(2500)
        try:
            title = (page.title() or "").strip()
        except Exception:
            title = ""
        try:
            final_url = page.url or target_url
        except Exception:
            final_url = target_url

        risk = _wait_risk(page, 15) or _detect_risk(page)
        login = _is_login_page(final_url, title)
        if not headed and (risk or login):
            raise RuntimeError(
                "美团外卖搜索要求登录/验证，headless 模式无法完成。\n"
                f"当前页面: {final_url}\n"
                "请加 --headed 重跑，在浏览器里手动登录/过验证后再搜索。"
            )
        if headed and (risk or login):
            _pause(
                "美团外卖搜索要求登录/验证。\n"
                "请在浏览器里完成登录/验证，确认搜索结果已经显示后按回车继续。",
                page=page,
            )
            page.wait_for_timeout(1500)
            try:
                final_url = page.url or final_url
            except Exception:
                pass

        if not _has_search_response(cap):
            try:
                page.goto(target_url, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(3000)
            except Exception as exc:
                print(f"[warn] 重新打开搜索页失败：{exc}")

        cancel_check()
        try:
            page.remove_listener("response", handler)
        except Exception:
            pass
        captured.extend(cap)

    save_json(out_dir / "raw" / "meituan_search_responses.json", captured)
    pois = extract_meituan_pois(captured, city=city)
    print(f"美团外卖搜索到 {len(pois)} 个候选门店")
    print("提示: 美团外卖搜索基于账号当前定位的周边范围；换城市请先在 H5 里切换收货地址。")
    if not pois and not _has_search_response(captured):
        print(
            "提示: 没有捕获到 globalpage 搜索响应。请带 --headed 重跑，"
            "确认搜索结果已经显示后再继续。"
        )
    return pois


def fetch_meituan(
    poi_id=None,
    out_dir=None,
    *,
    url=None,
    headed=True,
    max_scroll=5,
    profile_dir=None,
    channel="auto",
    cancel_check=None,
    store=None,
    xy=None,
):
    """用真实浏览器采集美团门店评论。

    参数：
    - poi_id：门店 ID / poi_id_str；与 url 至少提供一个
    - url：美团外卖 H5 菜单页或 App 分享链接
    - xy：可选 (lng, lat)，仅传 poi_id 时用于生成带定位的菜单页链接
    - headed：默认 True；无头模式遇到登录/风控会直接报错
    - cancel_check：零参数取消回调，启动浏览器前和每次滚动前都会调用
    - store：可选门店名；缺省时用页面标题或 poi_id
    """
    cancel_check = cancel_check or (lambda: None)
    cancel_check()
    if not poi_id and not url:
        raise SystemExit("缺少门店标识：请提供 --poi-id 或 --url")
    if out_dir is None:
        raise SystemExit("缺少输出目录 out_dir")
    out_dir = ensure_dir(Path(out_dir))

    poi_id = str(poi_id or "").strip()
    if url:
        parsed = extract_poi_id(url)
        if parsed and not poi_id:
            poi_id = parsed
        target_url = str(url).strip()
    else:
        lat = lng = None
        if xy and len(xy) >= 2 and xy[0] is not None and xy[1] is not None:
            try:
                lng, lat = float(xy[0]), float(xy[1])
            except (TypeError, ValueError):
                lng = lat = None
        target_url = build_meituan_menu_url(poi_id, lat=lat, lng=lng)

    captured = []
    page_title = ""
    final_url = target_url
    with BrowserSession(
        headed=headed,
        profile_dir=profile_dir,
        channel=channel,
        viewport=_mobile_viewport(target_url),
    ) as session:
        page = session.page
        cap, handler = _attach_capture(page, CAPTURE_PATTERN)
        try:
            page.goto(target_url, wait_until="domcontentloaded", timeout=60000)
        except Exception as exc:
            if not headed:
                raise RuntimeError(
                    f"打开美团页面失败：{exc}\n"
                    "请加 --headed 重跑，在浏览器里手动打开门店或评论页。"
                ) from exc
            print(f"[warn] 自动打开页面失败：{exc}\n请在浏览器里手动打开目标门店页面。")
        page.wait_for_timeout(2500)
        try:
            title = (page.title() or "").strip()
        except Exception:
            title = ""
        page_title = "" if _is_generic_title(title) else title
        try:
            final_url = page.url or target_url
        except Exception:
            final_url = target_url

        risk = _wait_risk(page, 15) or _detect_risk(page)
        login = _is_login_page(final_url, title)
        if not headed and (risk or login):
            raise RuntimeError(
                "美团要求登录/验证，headless 模式无法完成。\n"
                f"当前页面: {final_url}\n"
                "请加 --headed 重跑：在浏览器里手动登录/过验证，"
                "并打开门店评论列表后按回车继续。"
            )
        if headed:
            if risk or login:
                _pause(
                    "美团要求登录/验证。\n"
                    "请在浏览器里完成登录/验证，并打开这家门店的评论列表；\n"
                    "确认评论已经正常显示后，按回车开始采集。",
                    page=page,
                )
            else:
                _pause(
                    "已打开美团页面。\n"
                    "请登录（如需要）并切换到这家门店的评论列表。\n"
                    "确认评论已经正常显示后，按回车开始滚动采集。",
                    page=page,
                )

        if _comment_response_count(cap) == 0:
            for tab_text in ("评价", "评论"):
                try:
                    locator = page.get_by_text(tab_text, exact=False).first
                    if locator.is_visible(timeout=1500):
                        locator.click(timeout=2000)
                        page.wait_for_timeout(2500)
                        break
                except Exception:
                    continue

        _scroll_reviews(page, cap, max_scroll, cancel_check)
        cancel_check()
        page.wait_for_timeout(1200)
        page_title, poi_id = _refresh_page_context(page, page_title, poi_id)
        try:
            final_url = page.url or final_url
        except Exception:
            pass
        try:
            page.remove_listener("response", handler)
        except Exception:
            pass
        captured.extend(cap)

    save_json(out_dir / "raw" / "captured.json", captured)

    resolved_store = (store or page_title or poi_id or "美团门店").strip()
    if _is_generic_title(resolved_store):
        resolved_store = poi_id or "美团门店"
    rows = extract_meituan_reviews(captured, resolved_store, poi_id)
    cancel_check()
    _write_outputs(out_dir, rows)

    summary = build_probe_summary(
        target_url, poi_id, resolved_store, headed, captured, rows, final_url=final_url
    )
    write_probe_summary(out_dir, summary)

    print(f"  探针摘要: {out_dir / 'probe_summary.json'}")
    if not captured:
        print(
            "  提示: 没有捕获到美团 JSON 响应。请重新带 --headed 运行，\n"
            "        登录后手动打开评论列表并多滚动几下；原始响应会保存在 raw/ 下。"
        )
    elif not rows:
        print(
            "  提示: 捕获到了 JSON，但没有识别出评论。请查看 probe_summary.json 的\n"
            "        json_responses，确认评论数据来自哪个 URL 和顶层字段。"
        )
    return rows
