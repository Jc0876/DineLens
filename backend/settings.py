"""Runtime settings stored in a small JSON file.

Environment variables provide defaults so the service can still be configured
without writing a settings file. The JSON file is the runtime source used by
the control panel.
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from urllib.parse import urlsplit


HOT_FIELDS = (
    "llm_enabled", "llm_model", "llm_url", "llm_num_ctx", "llm_num_predict",
    "llm_fallback_policy", "score_method",
)
RESTART_REQUIRED_FIELDS = (
    "share_days", "raw_days", "report_days", "cache_days", "allowed_origins",
    "cookie_secure", "web_url",
)
SCORE_METHODS = ("mean_v1", "bayesian_v1", "bayesian_time_v1")
RETENTION_RANGE = (1, 3650)
CACHE_DAYS_RANGE = (0, 3650)
DEFAULT_ORIGINS = "http://127.0.0.1:8000,http://localhost:8000"

DEFAULTS = {
    "llm_enabled": False,
    "llm_model": "qwen2.5:3b",
    "llm_url": "http://127.0.0.1:11434",
    "llm_num_ctx": 8192,
    "llm_num_predict": 768,
    "llm_fallback_policy": "exclude",
    "score_method": "bayesian_time_v1",
    "share_days": 30,
    "raw_days": 90,
    "report_days": 365,
    "cache_days": 30,
    "allowed_origins": DEFAULT_ORIGINS,
    "cookie_secure": False,
    "web_url": "",
}
LLM_NUM_CTX_RANGE = (1024, 32768)
LLM_NUM_PREDICT_RANGE = (128, 4096)
LLM_FALLBACK_POLICIES = ("exclude", "retain_with_warning")


def _valid_int(value, low, high):
    if isinstance(value, bool):
        raise ValueError("expected an integer")
    number = int(value)
    if not low <= number <= high:
        raise ValueError(f"expected {low}..{high}")
    return number


def _safe_int(value, low, high, default):
    try:
        return _valid_int(value, low, high)
    except (TypeError, ValueError):
        return default


def _safe_policy(value, default="exclude"):
    return value if value in LLM_FALLBACK_POLICIES else default


def _safe_score_method(value, default="bayesian_time_v1"):
    return value if value in SCORE_METHODS else default


def _normalise_origins(value) -> str:
    if not isinstance(value, str):
        raise ValueError("allowed_origins must be a comma-separated list of URLs")
    parts = [part.strip() for part in value.split(",")]
    if not parts or any(not part for part in parts):
        raise ValueError("allowed_origins must be a comma-separated list of non-empty URLs")
    normalised = []
    for part in parts:
        if any(character.isspace() for character in part):
            raise ValueError("allowed_origins entries must not contain whitespace")
        if not part.startswith(("http://", "https://")):
            raise ValueError("allowed_origins entries must start with http:// or https://")
        parsed = urlsplit(part)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("allowed_origins entries must be absolute URLs")
        if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
            raise ValueError("allowed_origins entries must not contain a path, query or fragment")
        normalised.append(part.rstrip("/"))
    return ",".join(normalised)


def _safe_origins(value, default=DEFAULT_ORIGINS) -> str:
    try:
        return _normalise_origins(value)
    except (TypeError, ValueError):
        return default


def _valid_web_url(value) -> str:
    if not isinstance(value, str):
        raise ValueError("web_url must be a string")
    value = value.strip()
    if not value:
        return ""
    if any(character.isspace() for character in value):
        raise ValueError("web_url must not contain whitespace")
    if not value.startswith(("http://", "https://")):
        raise ValueError("web_url must start with http:// or https://")
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("web_url must be an absolute URL")
    return value


def _safe_web_url(value, default="") -> str:
    try:
        return _valid_web_url(value)
    except (TypeError, ValueError):
        return default


def _bool_value(value, default=False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return default


def _https_default(origins: str) -> bool:
    return any(origin.startswith("https://") for origin in origins.split(","))


def _env_defaults() -> dict:
    enabled = os.getenv("DINELENS_LLM_ENABLED", "").strip().lower() == "true"
    if not enabled and os.getenv("DINELENS_ANALYSIS_MODE", "rules").strip().lower() == "ollama":
        enabled = True
    origins = _safe_origins(os.getenv("DINELENS_ORIGINS", DEFAULT_ORIGINS))
    secure_raw = os.getenv("DINELENS_COOKIE_SECURE")
    secure_cookie = (_bool_value(secure_raw) if secure_raw not in (None, "")
                     else _https_default(origins))
    return {
        "llm_enabled": enabled,
        "llm_model": os.getenv("DINELENS_OLLAMA_MODEL", DEFAULTS["llm_model"]).strip() or DEFAULTS["llm_model"],
        "llm_url": os.getenv("DINELENS_OLLAMA_URL", DEFAULTS["llm_url"]).strip() or DEFAULTS["llm_url"],
        "llm_num_ctx": _safe_int(os.getenv("DINELENS_OLLAMA_NUM_CTX"), *LLM_NUM_CTX_RANGE,
                                 DEFAULTS["llm_num_ctx"]),
        "llm_num_predict": _safe_int(os.getenv("DINELENS_OLLAMA_NUM_PREDICT"), *LLM_NUM_PREDICT_RANGE,
                                     DEFAULTS["llm_num_predict"]),
        "llm_fallback_policy": _safe_policy(os.getenv("DINELENS_LLM_FALLBACK_POLICY"),
                                            DEFAULTS["llm_fallback_policy"]),
        "score_method": _safe_score_method(os.getenv("DINELENS_SCORE_METHOD"),
                                           DEFAULTS["score_method"]),
        "share_days": _safe_int(os.getenv("DINELENS_SHARE_DAYS"), *RETENTION_RANGE,
                                DEFAULTS["share_days"]),
        "raw_days": _safe_int(os.getenv("DINELENS_RAW_DAYS"), *RETENTION_RANGE,
                              DEFAULTS["raw_days"]),
        "report_days": _safe_int(os.getenv("DINELENS_REPORT_DAYS"), *RETENTION_RANGE,
                                 DEFAULTS["report_days"]),
        "cache_days": _safe_int(os.getenv("DINELENS_CACHE_DAYS"), *CACHE_DAYS_RANGE,
                                DEFAULTS["cache_days"]),
        "allowed_origins": origins,
        "cookie_secure": secure_cookie,
        "web_url": _safe_web_url(os.getenv("DINELENS_WEB_URL", ""), ""),
    }


class Settings:
    """Thread-safe JSON-backed settings with environment defaults."""

    def __init__(self, path: str | Path | None = None):
        self.path = Path(path or os.getenv("DINELENS_SETTINGS_PATH", "var/settings.json"))
        self._lock = threading.RLock()
        self._data = self._load()

    def _load(self) -> dict:
        data = _env_defaults()
        try:
            stored = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return data
        if not isinstance(stored, dict):
            return data
        if "llm_enabled" in stored:
            value = stored["llm_enabled"]
            if isinstance(value, str):
                value = value.strip().lower() == "true"
            data["llm_enabled"] = bool(value)
        for key in ("llm_model", "llm_url"):
            value = stored.get(key)
            if isinstance(value, str) and value.strip():
                data[key] = value.strip()
        if "llm_num_ctx" in stored:
            data["llm_num_ctx"] = _safe_int(stored["llm_num_ctx"], *LLM_NUM_CTX_RANGE,
                                            DEFAULTS["llm_num_ctx"])
        if "llm_num_predict" in stored:
            data["llm_num_predict"] = _safe_int(stored["llm_num_predict"], *LLM_NUM_PREDICT_RANGE,
                                                DEFAULTS["llm_num_predict"])
        if "llm_fallback_policy" in stored:
            data["llm_fallback_policy"] = _safe_policy(stored["llm_fallback_policy"],
                                                       DEFAULTS["llm_fallback_policy"])
        if "score_method" in stored:
            data["score_method"] = _safe_score_method(stored["score_method"],
                                                      DEFAULTS["score_method"])
        for key in ("share_days", "raw_days", "report_days"):
            if key in stored:
                data[key] = _safe_int(stored[key], *RETENTION_RANGE, DEFAULTS[key])
        if "cache_days" in stored:
            data["cache_days"] = _safe_int(stored["cache_days"], *CACHE_DAYS_RANGE,
                                           DEFAULTS["cache_days"])
        if "allowed_origins" in stored:
            data["allowed_origins"] = _safe_origins(stored["allowed_origins"],
                                                    DEFAULTS["allowed_origins"])
        if "cookie_secure" in stored:
            data["cookie_secure"] = _bool_value(stored["cookie_secure"],
                                                DEFAULTS["cookie_secure"])
        elif os.getenv("DINELENS_COOKIE_SECURE") in (None, ""):
            data["cookie_secure"] = _https_default(data["allowed_origins"])
        if "web_url" in stored:
            data["web_url"] = _safe_web_url(stored["web_url"], "")
        return data

    def as_dict(self) -> dict:
        with self._lock:
            return dict(self._data)

    @property
    def llm_enabled(self) -> bool:
        with self._lock:
            return bool(self._data.get("llm_enabled"))

    @property
    def llm_model(self) -> str:
        with self._lock:
            return str(self._data.get("llm_model") or DEFAULTS["llm_model"])

    @property
    def llm_url(self) -> str:
        with self._lock:
            return str(self._data.get("llm_url") or DEFAULTS["llm_url"])

    @property
    def llm_num_ctx(self) -> int:
        with self._lock:
            return int(self._data.get("llm_num_ctx", DEFAULTS["llm_num_ctx"]))

    @property
    def llm_num_predict(self) -> int:
        with self._lock:
            return int(self._data.get("llm_num_predict", DEFAULTS["llm_num_predict"]))

    @property
    def llm_fallback_policy(self) -> str:
        with self._lock:
            return str(self._data.get("llm_fallback_policy") or DEFAULTS["llm_fallback_policy"])

    @property
    def score_method(self) -> str:
        with self._lock:
            return str(self._data.get("score_method") or DEFAULTS["score_method"])

    @property
    def share_days(self) -> int:
        with self._lock:
            return int(self._data.get("share_days", DEFAULTS["share_days"]))

    @property
    def raw_days(self) -> int:
        with self._lock:
            return int(self._data.get("raw_days", DEFAULTS["raw_days"]))

    @property
    def report_days(self) -> int:
        with self._lock:
            return int(self._data.get("report_days", DEFAULTS["report_days"]))

    @property
    def cache_days(self) -> int:
        with self._lock:
            return int(self._data.get("cache_days", DEFAULTS["cache_days"]))

    @property
    def allowed_origins(self) -> str:
        with self._lock:
            return str(self._data.get("allowed_origins") or DEFAULTS["allowed_origins"])

    @property
    def cookie_secure(self) -> bool:
        with self._lock:
            return bool(self._data.get("cookie_secure"))

    @property
    def web_url(self) -> str:
        with self._lock:
            return str(self._data.get("web_url") or "")

    def update(self, *, llm_enabled=None, llm_model=None, llm_url=None,
               llm_num_ctx=None, llm_num_predict=None, llm_fallback_policy=None,
               score_method=None, share_days=None, raw_days=None, report_days=None,
               cache_days=None, allowed_origins=None, cookie_secure=None,
               web_url=None) -> dict:
        with self._lock:
            changes = {}
            if llm_enabled is not None:
                changes["llm_enabled"] = bool(llm_enabled)
            if llm_model is not None:
                value = str(llm_model).strip()
                if value:
                    changes["llm_model"] = value
            if llm_url is not None:
                value = str(llm_url).strip()
                if value:
                    changes["llm_url"] = value
            if llm_num_ctx is not None:
                changes["llm_num_ctx"] = _valid_int(llm_num_ctx, *LLM_NUM_CTX_RANGE)
            if llm_num_predict is not None:
                changes["llm_num_predict"] = _valid_int(llm_num_predict, *LLM_NUM_PREDICT_RANGE)
            if llm_fallback_policy is not None:
                if llm_fallback_policy not in LLM_FALLBACK_POLICIES:
                    raise ValueError("llm_fallback_policy must be exclude or retain_with_warning")
                changes["llm_fallback_policy"] = llm_fallback_policy
            if score_method is not None:
                if score_method not in SCORE_METHODS:
                    raise ValueError("score_method must be mean_v1, bayesian_v1 or bayesian_time_v1")
                changes["score_method"] = score_method
            if share_days is not None:
                changes["share_days"] = _valid_int(share_days, *RETENTION_RANGE)
            if raw_days is not None:
                changes["raw_days"] = _valid_int(raw_days, *RETENTION_RANGE)
            if report_days is not None:
                changes["report_days"] = _valid_int(report_days, *RETENTION_RANGE)
            if cache_days is not None:
                changes["cache_days"] = _valid_int(cache_days, *CACHE_DAYS_RANGE)
            if allowed_origins is not None:
                changes["allowed_origins"] = _normalise_origins(allowed_origins)
            if cookie_secure is not None:
                changes["cookie_secure"] = _bool_value(cookie_secure)
            if web_url is not None:
                changes["web_url"] = _valid_web_url(web_url)
            self._data.update(changes)
            self._save()
            return dict(self._data)

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + ".tmp")
        temporary.write_text(json.dumps(self._data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary, self.path)
