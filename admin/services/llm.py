"""LLM settings and connectivity helpers for the control panel."""
from __future__ import annotations

import time

import requests

from backend.analysis import rule_assessment
from backend.local_model import OllamaAssessor
from backend.settings import RESTART_REQUIRED_FIELDS, Settings

from ..config import admin_token, backend_url, settings_path

PRESETS = [
    {"id": "rules_only", "name": "纯规则快速模式", "description": "关闭本地模型，仅使用确定性规则，速度最快。",
     "settings": {"llm_enabled": False}},
    {"id": "qwen3b_fast", "name": "轻量快速", "description": "Qwen2.5 3B，较小上下文和输出预算，适合低配机器。",
     "settings": {"llm_enabled": True, "llm_model": "qwen2.5:3b", "llm_num_ctx": 4096, "llm_num_predict": 512}},
    {"id": "qwen7b_balanced", "name": "均衡推荐", "description": "Qwen2.5 7B，默认上下文与输出预算。",
     "settings": {"llm_enabled": True, "llm_model": "qwen2.5:7b", "llm_num_ctx": 8192, "llm_num_predict": 768}},
    {"id": "qwen7b_long", "name": "长上下文", "description": "Qwen2.5 7B，扩大上下文与输出预算，适合长评论。",
     "settings": {"llm_enabled": True, "llm_model": "qwen2.5:7b", "llm_num_ctx": 16384, "llm_num_predict": 1024}},
]


def presets():
    return [{"id": item["id"], "name": item["name"], "description": item["description"],
             "settings": dict(item["settings"])} for item in PRESETS]


def _headers() -> dict:
    return {"X-Admin-Token": admin_token()}


def get_settings() -> dict:
    backend_error = "后端离线"
    try:
        response = requests.get(backend_url() + "/settings", headers=_headers(), timeout=2)
        if response.status_code == 200:
            return {"source": "backend", **response.json()}
        backend_error = ("后端 settings 返回 403（token 不一致）"
                         if response.status_code == 403
                         else "后端 settings 返回 HTTP " + str(response.status_code))
    except requests.RequestException:
        pass
    return {"source": "file", "backend_error": backend_error,
            "restart_required_fields": list(RESTART_REQUIRED_FIELDS),
            **Settings(settings_path()).as_dict()}


def save_settings(payload: dict) -> dict:
    try:
        response = requests.put(backend_url() + "/settings", headers=_headers(),
                                json=payload, timeout=3)
    except requests.RequestException as exc:
        raise RuntimeError("后端未运行，暂时不能保存设置。") from exc
    if response.status_code != 200:
        detail = response.json().get("detail") if response.headers.get("content-type", "").startswith("application/json") else response.text
        raise RuntimeError(str(detail or ("HTTP " + str(response.status_code))))
    return {"source": "backend", **response.json()}


def list_models(url: str) -> dict:
    try:
        response = requests.get(url.rstrip("/") + "/api/tags", timeout=3)
        response.raise_for_status()
        models = []
        for item in response.json().get("models", []):
            details = item.get("details") or {}
            models.append({
                "name": item.get("name"),
                "size": item.get("size"),
                "parameter_size": details.get("parameter_size"),
                "quantization": details.get("quantization_level"),
            })
        return {"online": True, "models": models, "error": None}
    except requests.RequestException as exc:
        return {"online": False, "models": [], "error": str(exc)}


def status() -> dict:
    settings = get_settings()
    model = settings.get("llm_model") or ""
    url = settings.get("llm_url") or ""
    listed = list_models(url)
    loaded = []
    if listed["online"]:
        try:
            response = requests.get(url.rstrip("/") + "/api/ps", timeout=3)
            response.raise_for_status()
            loaded = [item.get("name") for item in response.json().get("models", [])]
        except requests.RequestException:
            pass
    return {
        "enabled": bool(settings.get("llm_enabled")),
        "model": model,
        "url": url,
        "num_ctx": int(settings.get("llm_num_ctx", 8192)),
        "num_predict": int(settings.get("llm_num_predict", 768)),
        "fallback_policy": settings.get("llm_fallback_policy", "exclude"),
        "source": settings.get("source"),
        "online": listed["online"],
        "model_present": any(item.get("name") == model for item in listed["models"]),
        "loaded": model in loaded,
        "models": listed["models"],
        "error": listed["error"],
    }


def test(model: str, url: str, *, num_ctx: int = 8192, num_predict: int = 768) -> dict:
    sample = "服务一般"
    assessor = OllamaAssessor(model, url, timeout=60, num_ctx=num_ctx, num_predict=num_predict)
    rule = rule_assessment(sample)
    started = time.perf_counter()
    result = assessor.screen(sample, rule)
    elapsed = time.perf_counter() - started
    return {
        "sample": sample,
        "decision": result.get("decision"),
        "reasons": result.get("reasons", []),
        "spans": result.get("spans", []),
        "num_ctx": num_ctx,
        "num_predict": num_predict,
        "seconds": round(elapsed, 3),
    }


BENCHMARK_SAMPLES = [
    {"kind": "screening", "sample": "出售好评，联系微信 abc，五星返现", "expected_decision": "flagged"},
    {"kind": "screening", "sample": "吃完拉肚子，求商家往里加点止泻药吧", "expected_decision": "retained"},
    {"kind": "screening", "sample": "加入回购清单，所见即所得，餐品分量非常扎实", "expected_decision": "retained"},
    {"kind": "screening", "sample": "一般般", "expected_decision": "retained"},
    {"kind": "aspects", "sample": "食物很好，但服务很慢，环境干净", "expected_decision": "retained"},
    {"kind": "aspects", "sample": "卫生很差，排队等了很久，菜里有头发", "expected_decision": "retained"},
]


def benchmark(model: str, url: str, *, num_ctx: int = 8192, num_predict: int = 768, assessor=None):
    """Run a small deterministic screening/aspect benchmark; never aborts the whole batch."""
    assessor = assessor or OllamaAssessor(model, url, timeout=60, num_ctx=num_ctx, num_predict=num_predict)
    samples, durations, completed, json_failures, correct = [], [], 0, 0, 0
    for item in BENCHMARK_SAMPLES:
        started = time.perf_counter()
        result, error = None, None
        try:
            if hasattr(assessor, "screen"):
                result = assessor.screen(item["sample"], rule_assessment(item["sample"]))
            else:
                result = assessor(item["sample"])
        except (RuntimeError, ValueError) as exc:
            error = str(exc)
            json_failures += 1
        elapsed = time.perf_counter() - started
        durations.append(elapsed)
        decision = (result or {}).get("decision")
        spans = (result or {}).get("spans") or []
        ok = error is None
        if ok:
            completed += 1
            if decision == item["expected_decision"]:
                correct += 1
        samples.append({
            "kind": item["kind"],
            "sample": item["sample"],
            "ok": ok,
            "seconds": round(elapsed, 3),
            "decision": decision,
            "expected_decision": item["expected_decision"],
            "spans_count": len(spans),
            "error": error,
        })
    ordered = sorted(durations)
    p95_index = max(0, min(len(ordered) - 1, int(len(ordered) * 0.95 + 0.9999) - 1))
    total_seconds = sum(durations)
    return {
        "model": model,
        "url": url,
        "num_ctx": num_ctx,
        "num_predict": num_predict,
        "total_samples": len(BENCHMARK_SAMPLES),
        "completed": completed,
        "json_failures": json_failures,
        "json_failure_rate": round(json_failures / len(BENCHMARK_SAMPLES), 4),
        "screening_accuracy": round(correct / completed, 4) if completed else 0.0,
        "total_seconds": round(total_seconds, 3),
        "avg_seconds": round(total_seconds / len(BENCHMARK_SAMPLES), 3),
        "p95_seconds": round(ordered[p95_index], 3) if ordered else 0.0,
        "samples": samples,
    }
