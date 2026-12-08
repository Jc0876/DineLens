"""Retry, timeline and redacted diagnostics helpers for the control panel."""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timezone

import requests

from ..config import admin_token, backend_url, db_path, settings_path
from . import logs
from backend.settings import Settings


class JobServiceError(RuntimeError):
    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


def redact_text(text: str) -> str:
    value = str(text or "")
    rules = (
        (r"(?i)(Authorization\s*:\s*Bearer\s+)[^\s,;]+", r"\1[REDACTED]"),
        (r"(?i)(X-Admin-Token\s*:\s*)[^\s,;]+", r"\1[REDACTED]"),
        (r"(?i)(CF-Access-Client-Id\s*:\s*)[^\s,;]+", r"\1[REDACTED]"),
        (r"(?i)(CF-Access-Client-Secret\s*:\s*)[^\s,;]+", r"\1[REDACTED]"),
        (r"(?i)(DINELENS_ADMIN_TOKEN\s*=\s*)[^\s,;]+", r"\1[REDACTED]"),
        (r"(?i)((?:amap_key|baidu_ak)\s*[:=]\s*)[\"']?[^\"\'\s,;}]+[\"']?", r"\1[REDACTED]"),
        (r"(?i)(dinelens_owner\s*=\s*)[^;\s]+", r"\1[REDACTED]"),
    )
    for pattern, replacement in rules:
        value = re.sub(pattern, replacement, value)
    token = admin_token()
    if token:
        value = value.replace(token, "[REDACTED]")
    return value


def _headers():
    return {"X-Admin-Token": admin_token()}


def retry(job_id: str, reason: str) -> dict:
    try:
        response = requests.post(backend_url() + f"/admin/jobs/{job_id}/retry",
                                 headers=_headers(), json={"reason": reason}, timeout=10)
    except requests.RequestException as exc:
        raise JobServiceError("后端不可用，暂时不能重试任务：" + str(exc)) from exc
    if response.status_code >= 400:
        try:
            detail = response.json().get("detail")
        except ValueError:
            detail = response.text
        raise JobServiceError(str(detail or ("HTTP " + str(response.status_code))), response.status_code)
    return response.json()


def _local_events(job_id: str) -> dict | None:
    path = db_path()
    if not path.exists():
        return None
    try:
        conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=5)
    except sqlite3.Error:
        return None
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute("SELECT payload FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            return None
        job = json.loads(row["payload"])
        job.pop("owner_id", None)
        job.pop("report", None)
        events = [{"id": item["id"], "job_id": item["job_id"], "state": item["state"],
                   "stage": item["stage"], "detail": item["detail"],
                   "created_at": datetime.fromtimestamp(item["created_at"], timezone.utc).isoformat()}
                  for item in conn.execute("SELECT * FROM job_events WHERE job_id=? ORDER BY id ASC LIMIT 200",
                                           (job_id,))]
        return {"job_id": job_id, "job": job, "events": events}
    except (sqlite3.Error, ValueError, KeyError):
        return None
    finally:
        conn.close()


def events(job_id: str) -> dict:
    try:
        response = requests.get(backend_url() + f"/admin/jobs/{job_id}/events",
                                headers=_headers(), timeout=5)
        if response.status_code == 200:
            return response.json()
        if response.status_code == 404:
            raise JobServiceError("任务不存在", 404)
    except requests.RequestException:
        pass
    local = _local_events(job_id)
    if local is None:
        raise JobServiceError("任务不存在或暂时无法读取时间线", 404)
    return local


def _safe_settings() -> dict:
    data = Settings(settings_path()).as_dict()
    allowed = ("llm_enabled", "llm_model", "llm_url", "llm_num_ctx",
               "llm_num_predict", "llm_fallback_policy", "score_method",
               "share_days", "raw_days", "report_days", "cache_days")
    return {key: data.get(key) for key in allowed}


def diagnostics(job_id: str) -> dict:
    timeline = events(job_id)
    job = dict(timeline.get("job") or {})
    job.pop("owner_id", None)
    job.pop("report", None)
    logs_data = {}
    for source in ("backend", "admin"):
        try:
            content = logs.tail(source, 100).get("lines") or []
        except Exception:
            content = []
        logs_data[source] = [redact_text(line) for line in content]
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "job_id": job_id,
        "job": job,
        "events": timeline.get("events") or [],
        "settings": _safe_settings(),
        "logs": logs_data,
    }
