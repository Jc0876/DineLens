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


DEFAULTS = {
    "llm_enabled": False,
    "llm_model": "qwen2.5:3b",
    "llm_url": "http://127.0.0.1:11434",
    "llm_num_ctx": 8192,
    "llm_num_predict": 768,
    "llm_fallback_policy": "exclude",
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


def _env_defaults() -> dict:
    enabled = os.getenv("DINELENS_LLM_ENABLED", "").strip().lower() == "true"
    if not enabled and os.getenv("DINELENS_ANALYSIS_MODE", "rules").strip().lower() == "ollama":
        enabled = True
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

    def update(self, *, llm_enabled=None, llm_model=None, llm_url=None,
               llm_num_ctx=None, llm_num_predict=None, llm_fallback_policy=None) -> dict:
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
            self._data.update(changes)
            self._save()
            return dict(self._data)

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + ".tmp")
        temporary.write_text(json.dumps(self._data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary, self.path)
