"""Proxy calls from the control panel to the local backend supervisor."""
from __future__ import annotations

import requests

from ..config import admin_token, supervisor_url


class BackendServiceError(RuntimeError):
    def __init__(self, message: str, status_code: int = 503):
        super().__init__(message)
        self.status_code = status_code


def _call(method: str, path: str, payload=None):
    try:
        response = requests.request(method, supervisor_url() + path,
                                    headers={"X-Admin-Token": admin_token()},
                                    json=payload, timeout=30)
    except requests.RequestException as exc:
        raise BackendServiceError("Supervisor 未启动或不可达：" + str(exc), 503) from exc
    try:
        data = response.json()
    except ValueError:
        data = {"message": response.text}
    if response.status_code >= 400:
        raise BackendServiceError(str(data.get("message") or data.get("error") or response.text),
                                  response.status_code)
    return data


def status() -> dict:
    try:
        return _call("GET", "/api/backend/status")
    except BackendServiceError as exc:
        return {"supervisor_online": False, "state": "supervisor_offline", "error": str(exc)}


def start() -> dict:
    return _call("POST", "/api/backend/start")


def stop(force: bool = False, drain: bool = False) -> dict:
    return _call("POST", "/api/backend/stop", {"force": force, "drain": drain})


def restart(force: bool = False, drain: bool = False) -> dict:
    return _call("POST", "/api/backend/restart", {"force": force, "drain": drain})


def set_guard(enabled: bool) -> dict:
    return _call("POST", "/api/backend/guard", {"enabled": enabled})
