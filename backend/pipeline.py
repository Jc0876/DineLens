"""Connect the existing collection functions to the analysis engine."""
from contextlib import contextmanager
from difflib import SequenceMatcher
from pathlib import Path
import os
import re
import tempfile
import threading

from .analysis import AnalysisEngine
from .job_manager import JobCancelled, NeedsOperator
from .local_model import OllamaAssessor
from .screening import HybridAssessor
from .settings import Settings

_PROFILE_LOCKS_GUARD = threading.Lock()
_PROFILE_LOCKS: dict[str, threading.Lock] = {}


def max_reviews():
    """Configured per-job review cap: DINELENS_MAX_REVIEWS, default 200, range 1..1000."""
    raw = os.getenv("DINELENS_MAX_REVIEWS", "200")
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return 200
    if value <= 0:
        return 200
    return min(value, 1000)


def _profile_lock(profile_dir: str) -> threading.Lock:
    key = str(Path(profile_dir).resolve())
    with _PROFILE_LOCKS_GUARD:
        lock = _PROFILE_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _PROFILE_LOCKS[key] = lock
        return lock


@contextmanager
def browser_profile_lock(profile_dir: str, *, cancel_check=None, timeout: float | None = None):
    """Serialize Playwright persistent-context access to the same profile directory."""
    lock = _profile_lock(profile_dir)
    if cancel_check is not None:
        while not lock.acquire(timeout=0.2):
            cancel_check()
    else:
        acquired = lock.acquire(timeout=timeout) if timeout is not None else lock.acquire()
        if not acquired:
            raise NeedsOperator("浏览器正在执行其他采集任务，请稍后再试。")
    try:
        yield
    finally:
        lock.release()


class CollectedRows(list):
    """Collected review rows with provenance for fallback and report warnings."""

    def __init__(self, rows=(), *, sources=None, failed_sources=None, effective_branch=None):
        super().__init__(rows)
        self.sources = list(sources or [])
        self.failed_sources = list(failed_sources or [])
        self.effective_branch = effective_branch


def fallback_enabled():
    value = os.getenv("DINELENS_SOURCE_FALLBACK", "true").strip().lower()
    return value not in {"0", "false", "no"}


def _fallback_order(primary):
    return tuple(source for source in ("meituan", "amap", "baidu") if source != primary)


def _normalized_match_text(value):
    return re.sub(r"[\s\W_]+", "", str(value or "").lower(), flags=re.UNICODE)


def _normalized_city(value):
    return _normalized_match_text(value).removesuffix("市")


def _match_fallback_branch(store, city, candidates):
    """Pick a safely matching branch from another source, avoiding wrong restaurants."""
    target_name = _normalized_match_text(store)
    target_city = _normalized_city(city)
    if not target_name:
        return None
    best, best_score = None, (0, 0.0)
    for candidate in candidates or []:
        if not isinstance(candidate, dict) or not candidate.get("id"):
            continue
        name = _normalized_match_text(candidate.get("name"))
        if not name:
            continue
        candidate_city = _normalized_city(candidate.get("city"))
        if target_city and candidate_city and candidate_city != target_city:
            continue
        contains = target_name in name or name in target_name
        ratio = SequenceMatcher(None, target_name, name).ratio()
        if not contains and ratio < 0.8:
            continue
        score = (1 if contains else 0, ratio)
        if score > best_score:
            best, best_score = candidate, score
    return best


class Collector:
    source_mode = "live"

    def __init__(self, *, enable_fallback=None, searcher=None):
        self.enable_fallback = fallback_enabled() if enable_fallback is None else bool(enable_fallback)
        self.searcher = searcher

    def _collect_source(self, branch, store, profile_dir, cancel_check, output):
        from fetchers import browser_fetch, meituan
        with browser_profile_lock(profile_dir, cancel_check=cancel_check):
            cancel_check()
            source = branch.get("source")
            if source == "amap":
                rows = browser_fetch.fetch_amap(
                    branch["id"], out_dir=Path(output), headed=False, max_scroll=10,
                    profile_dir=profile_dir, cancel_check=cancel_check)
            elif source == "baidu":
                rows = browser_fetch.fetch_baidu(
                    branch["id"], out_dir=Path(output), headed=False, max_pages=10, name=store,
                    xy=(branch.get("x"), branch.get("y")), profile_dir=profile_dir,
                    cancel_check=cancel_check)
            elif source == "meituan":
                rows = meituan.fetch_meituan(
                    branch["id"], Path(output), headed=False, max_scroll=10,
                    profile_dir=profile_dir, cancel_check=cancel_check, store=store,
                    xy=(branch.get("x"), branch.get("y")))
            else:
                raise NeedsOperator("不支持这个评论来源。")
            if not rows:
                raise NeedsOperator("来源没有返回可用评论，请核查分店、登录状态及提取规则。")
            return rows

    def __call__(self, job, cancel_check):
        if not job.branch or not job.branch.get("id") or not job.branch.get("city"):
            raise NeedsOperator("请先搜索并确认城市和具体分店，再创建分析任务。")
        cancel_check()
        primary = job.branch.get("source")
        profile_dir = os.getenv("DINELENS_BROWSER_PROFILE", str(Path("browser-profile").resolve()))
        failed_sources = []
        try:
            with tempfile.TemporaryDirectory(prefix="dinelens-collect-") as output:
                rows = self._collect_source(job.branch, job.store, profile_dir, cancel_check, output)
            return CollectedRows(rows[:max_reviews()], sources=[primary], effective_branch=job.branch)
        except (JobCancelled, InterruptedError):
            raise
        except (Exception, SystemExit) as exc:
            failed_sources.append({"source": primary, "reason": str(exc) or exc.__class__.__name__})

        if not self.enable_fallback:
            raise NeedsOperator("首选来源不可用：" + "；".join(
                f"{item['source']}: {item['reason']}" for item in failed_sources))

        searcher = self.searcher or search_branches
        for source in _fallback_order(primary):
            cancel_check()
            try:
                candidates = searcher(job.store, job.branch["city"], source)
                matched = _match_fallback_branch(job.store, job.branch["city"], candidates)
                if not matched:
                    failed_sources.append({"source": source, "reason": "未找到匹配门店"})
                    continue
                branch = {**matched, "source": source}
                with tempfile.TemporaryDirectory(prefix="dinelens-collect-") as output:
                    rows = self._collect_source(branch, job.store, profile_dir, cancel_check, output)
                return CollectedRows(
                    rows[:max_reviews()], sources=[source], failed_sources=failed_sources,
                    effective_branch=branch)
            except (JobCancelled, InterruptedError):
                raise
            except (Exception, SystemExit) as exc:
                failed_sources.append({"source": source, "reason": str(exc) or exc.__class__.__name__})

        details = "；".join(f"{item['source']}: {item['reason']}" for item in failed_sources)
        raise NeedsOperator("所有可用来源均失败：" + details)


def search_branches(query, city, source, city_code=None):
    from main import load_config, search
    config = load_config()
    profile_dir = os.getenv("DINELENS_BROWSER_PROFILE", str(Path("browser-profile").resolve()))
    uses_browser = (
        (source == "amap" and not config["amap_key"])
        or (source == "baidu" and not config["baidu_ak"])
        or source == "meituan"
    )
    with tempfile.TemporaryDirectory(prefix="dinelens-search-") as output:
        if uses_browser:
            with browser_profile_lock(profile_dir, timeout=15.0):
                return search(source, query, city, city_code, False, Path(output), config, profile_dir, "auto")
        return search(source, query, city, city_code, False, Path(output), config, profile_dir, "auto")


def configured_engine(settings=None, *, llm_enabled=None):
    settings = settings or Settings()
    method = os.getenv("DINELENS_SCORE_METHOD", "bayesian_time_v1")
    effective = settings.llm_enabled if llm_enabled is None else bool(llm_enabled)
    if effective:
        model = settings.llm_model
        llm = OllamaAssessor(model, settings.llm_url,
                             num_ctx=settings.llm_num_ctx, num_predict=settings.llm_num_predict)
        assessor = HybridAssessor(llm=llm, enabled=True,
                                  fallback_policy=settings.llm_fallback_policy)
        return AnalysisEngine(assessor, model_version="hybrid:" + model + ":" + llm.version,
                              score_method=method, screening_mode="rules+llm")
    assessor = HybridAssessor(llm=None, enabled=False,
                              fallback_policy=settings.llm_fallback_policy)
    return AnalysisEngine(assessor, model_version="rules:vader3.3.2_zh_domain_v1",
                          score_method=method, screening_mode="rules")


def configured_analyser(settings=None):
    """Build an analyser that reads the current LLM switch when a job starts."""
    settings = settings or Settings()

    def analyse(rows, branch, *, llm_enabled=None, **kwargs):
        return configured_engine(settings, llm_enabled=llm_enabled).analyse(rows, branch, **kwargs)

    return analyse
