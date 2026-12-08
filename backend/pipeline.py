"""Connect the existing collection functions to the analysis engine."""
from contextlib import contextmanager
from pathlib import Path
import os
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


class Collector:
    source_mode = "live"

    def __call__(self, job, cancel_check):
        if not job.branch or not job.branch.get("id") or not job.branch.get("city"):
            raise NeedsOperator("请先搜索并确认城市和具体分店，再创建分析任务。")
        from fetchers import browser_fetch, meituan
        cancel_check()
        profile_dir = os.getenv("DINELENS_BROWSER_PROFILE", str(Path("browser-profile").resolve()))
        # Browser captures are temporary. The validated comments and report
        # evidence are retained by the backend's configured database policy.
        try:
            with browser_profile_lock(profile_dir, cancel_check=cancel_check):
                cancel_check()
                with tempfile.TemporaryDirectory(prefix="dinelens-collect-") as output:
                    common = {"out_dir": Path(output), "headed": False, "max_scroll": 10,
                              "profile_dir": profile_dir, "cancel_check": cancel_check}
                    if job.branch["source"] == "amap":
                        rows = browser_fetch.fetch_amap(job.branch["id"], **common)
                    elif job.branch["source"] == "baidu":
                        common.pop("max_scroll")
                        rows = browser_fetch.fetch_baidu(job.branch["id"], max_pages=10, name=job.store,
                                                          xy=(job.branch.get("x"), job.branch.get("y")), **common)
                    elif job.branch["source"] == "meituan":
                        rows = meituan.fetch_meituan(
                            job.branch["id"],
                            Path(output),
                            headed=False,
                            max_scroll=10,
                            profile_dir=profile_dir,
                            cancel_check=cancel_check,
                            store=job.store,
                            xy=(job.branch.get("x"), job.branch.get("y")),
                        )
                    else:
                        raise NeedsOperator("不支持这个评论来源。")
                    if not rows:
                        raise NeedsOperator("来源没有返回可用评论，请核查分店、登录状态及提取规则。")
                    return rows[:max_reviews()]
        except (JobCancelled, InterruptedError, NeedsOperator):
            raise
        except (Exception, SystemExit) as exc:
            cancel_check()
            raise NeedsOperator("评论来源不可用或要求人工验证，请检查采集器配置与浏览器登录状态。") from exc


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


def configured_engine(settings=None):
    settings = settings or Settings()
    method = os.getenv("DINELENS_SCORE_METHOD", "bayesian_time_v1")
    if settings.llm_enabled:
        model = settings.llm_model
        llm = OllamaAssessor(model, settings.llm_url)
        assessor = HybridAssessor(llm=llm, enabled=True)
        return AnalysisEngine(assessor, model_version="hybrid:" + model + ":" + llm.version,
                              score_method=method, screening_mode="rules+llm")
    assessor = HybridAssessor(llm=None, enabled=False)
    return AnalysisEngine(assessor, model_version="rules:vader3.3.2_zh_domain_v1",
                          score_method=method, screening_mode="rules")


def configured_analyser(settings=None):
    """Build an analyser that reads the current LLM switch when a job starts."""
    settings = settings or Settings()

    def analyse(rows, branch, **kwargs):
        return configured_engine(settings).analyse(rows, branch, **kwargs)

    return analyse
