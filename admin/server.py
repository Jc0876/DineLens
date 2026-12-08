"""Local-only DineLens control panel.

Run with:
    .venv\\Scripts\\python.exe -m uvicorn admin.server:app --host 127.0.0.1 --port 8765
"""
from __future__ import annotations

import json
import re
import secrets
from pathlib import Path
from typing import Literal

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StrictBool

from backend.logging_setup import configure_logging

from .config import ADMIN_VERSION, admin_port, admin_token
from .services import backend as backend_service
from .services import jobs as jobs_service
from .services import llm, logs, status, tunnel

configure_logging("admin")

STATIC = Path(__file__).resolve().parent / "static"
app = FastAPI(title="DineLens Control Panel", version=ADMIN_VERSION)


class SettingsUpdate(BaseModel):
    llm_enabled: StrictBool | None = None
    llm_model: str | None = Field(default=None, max_length=200)
    llm_url: str | None = Field(default=None, max_length=500)
    llm_num_ctx: int | None = Field(default=None, ge=1024, le=32768)
    llm_num_predict: int | None = Field(default=None, ge=128, le=4096)
    llm_fallback_policy: Literal["exclude", "retain_with_warning"] | None = None
    score_method: Literal["mean_v1", "bayesian_v1", "bayesian_time_v1"] | None = None
    share_days: int | None = Field(default=None, ge=1, le=3650)
    raw_days: int | None = Field(default=None, ge=1, le=3650)
    report_days: int | None = Field(default=None, ge=1, le=3650)
    cache_days: int | None = Field(default=None, ge=0, le=3650)
    allowed_origins: str | None = Field(default=None, max_length=2000)
    cookie_secure: StrictBool | None = None
    web_url: str | None = Field(default=None, max_length=500)


class BenchmarkRequest(BaseModel):
    llm_model: str | None = Field(default=None, max_length=200)
    llm_url: str | None = Field(default=None, max_length=500)
    llm_num_ctx: int | None = Field(default=None, ge=1024, le=32768)
    llm_num_predict: int | None = Field(default=None, ge=128, le=4096)


class JobRetryRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


class BackendActionRequest(BaseModel):
    force: StrictBool = False
    drain: StrictBool = False


class BackendGuardRequest(BaseModel):
    enabled: StrictBool


class DeployRequest(BaseModel):
    dry_run: StrictBool = False
    message: str | None = Field(default=None, max_length=200)


class TunnelProfileRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class TunnelPortRequest(BaseModel):
    port: int = Field(ge=1, le=65535)


class TunnelActionRequest(BaseModel):
    action: Literal["start", "stop", "restart"]


class TunnelGuardRequest(BaseModel):
    enabled: StrictBool


class TunnelServiceRequest(BaseModel):
    action: Literal["start", "stop"]
    name: str | None = Field(default=None, max_length=100)
    port: int | None = Field(default=None, ge=1, le=65535)


def require_admin(x_admin_token: str | None = Header(default=None)):
    expected = admin_token()
    if not expected:
        raise HTTPException(503, "DINELENS_ADMIN_TOKEN is not configured.")
    if not x_admin_token or not secrets.compare_digest(x_admin_token, expected):
        raise HTTPException(403, "Invalid admin token.")
    return True


@app.middleware("http")
async def no_store(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/status")
def get_status(_=Depends(require_admin)):
    return status.get_status()


@app.get("/api/settings")
def get_settings(_=Depends(require_admin)):
    return llm.get_settings()


@app.put("/api/settings")
def put_settings(payload: SettingsUpdate, _=Depends(require_admin)):
    try:
        return llm.save_settings({key: value for key, value in payload.model_dump().items()
                                  if value is not None})
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.get("/api/backend/status")
def backend_status(_=Depends(require_admin)):
    return backend_service.status()


@app.post("/api/backend/start")
def backend_start(_=Depends(require_admin)):
    try:
        return backend_service.start()
    except backend_service.BackendServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@app.post("/api/backend/stop")
def backend_stop(payload: BackendActionRequest | None = None, _=Depends(require_admin)):
    body = payload or BackendActionRequest()
    try:
        return backend_service.stop(force=body.force, drain=body.drain)
    except backend_service.BackendServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@app.post("/api/backend/restart")
def backend_restart(payload: BackendActionRequest | None = None, _=Depends(require_admin)):
    body = payload or BackendActionRequest()
    try:
        return backend_service.restart(force=body.force, drain=body.drain)
    except backend_service.BackendServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@app.post("/api/backend/guard")
def backend_guard(payload: BackendGuardRequest, _=Depends(require_admin)):
    try:
        return backend_service.set_guard(payload.enabled)
    except backend_service.BackendServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@app.get("/api/llm/models")
def get_models(_=Depends(require_admin)):
    current = llm.get_settings()
    return llm.list_models(current.get("llm_url") or "http://127.0.0.1:11434")


@app.post("/api/llm/test")
def test_llm(_=Depends(require_admin)):
    current = llm.get_settings()
    model = current.get("llm_model") or ""
    url = current.get("llm_url") or ""
    if not model or not url:
        raise HTTPException(422, "llm_model and llm_url are required.")
    try:
        return {"enabled": bool(current.get("llm_enabled")),
                **llm.test(model, url, num_ctx=int(current.get("llm_num_ctx", 8192)),
                           num_predict=int(current.get("llm_num_predict", 768)))}
    except Exception as exc:
        raise HTTPException(502, str(exc)) from exc


@app.get("/api/llm/presets")
def get_llm_presets(_=Depends(require_admin)):
    return {"items": llm.presets()}


@app.post("/api/llm/benchmark")
def benchmark_llm(payload: BenchmarkRequest | None = None, _=Depends(require_admin)):
    current = llm.get_settings()
    body = payload or BenchmarkRequest()
    model = body.llm_model or current.get("llm_model") or ""
    url = body.llm_url or current.get("llm_url") or ""
    if not model or not url:
        raise HTTPException(422, "llm_model and llm_url are required.")
    try:
        return llm.benchmark(
            model, url,
            num_ctx=body.llm_num_ctx or int(current.get("llm_num_ctx", 8192)),
            num_predict=body.llm_num_predict or int(current.get("llm_num_predict", 768)),
        )
    except Exception as exc:
        raise HTTPException(502, str(exc)) from exc


@app.post("/api/jobs/{job_id}/retry")
def retry_job(job_id: str, payload: JobRetryRequest, _=Depends(require_admin)):
    try:
        return jobs_service.retry(job_id, payload.reason.strip())
    except jobs_service.JobServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@app.get("/api/jobs/{job_id}/events")
def job_events(job_id: str, _=Depends(require_admin)):
    try:
        return jobs_service.events(job_id)
    except jobs_service.JobServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@app.get("/api/jobs/{job_id}/diagnostics")
def job_diagnostics(job_id: str, download: int = Query(default=0), _=Depends(require_admin)):
    try:
        payload = jobs_service.diagnostics(job_id)
    except jobs_service.JobServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    content = json.dumps(payload, ensure_ascii=False, indent=2)
    if download:
        safe_id = re.sub(r"[^A-Za-z0-9_.-]+", "_", job_id)[:80] or "job"
        return Response(content=content, media_type="application/json; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="diagnostics-{safe_id}.json"'})
    return Response(content=content, media_type="application/json; charset=utf-8")


@app.get("/api/logs")
def get_logs(source: str = Query(default="backend"), lines: int = Query(default=300),
             _=Depends(require_admin)):
    try:
        return logs.tail(source, lines)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get("/api/job-errors")
def get_job_errors(_=Depends(require_admin)):
    return {"items": status.job_errors()}


@app.post("/api/tunnel/test")
def test_tunnel(_=Depends(require_admin)):
    try:
        return tunnel.test_public()
    except Exception as exc:
        raise HTTPException(502, str(exc)) from exc


@app.post("/api/deploy")
def deploy_frontend(payload: DeployRequest, _=Depends(require_admin)):
    try:
        return tunnel.deploy_preview() if payload.dry_run else tunnel.deploy_run(payload.message)
    except Exception as exc:
        raise HTTPException(502, str(exc)) from exc


@app.get("/api/tunnel/control")
def tunnel_control(_=Depends(require_admin)):
    return tunnel.control()


@app.post("/api/tunnel/profile")
def tunnel_profile(payload: TunnelProfileRequest, _=Depends(require_admin)):
    return tunnel.use_profile(payload.name)


@app.post("/api/tunnel/port")
def tunnel_port(payload: TunnelPortRequest, _=Depends(require_admin)):
    return tunnel.set_port(payload.port)


@app.post("/api/tunnel/action", status_code=202)
def tunnel_action(payload: TunnelActionRequest, _=Depends(require_admin)):
    result = tunnel.start_action(payload.action)
    if not result.get("started"):
        raise HTTPException(409, result.get("error", "操作未启动"))
    return result


@app.get("/api/tunnel/action")
def tunnel_action_state(_=Depends(require_admin)):
    return tunnel.action_state()


@app.post("/api/tunnel/guard")
def tunnel_guard(payload: TunnelGuardRequest, _=Depends(require_admin)):
    return tunnel.start_guard() if payload.enabled else tunnel.stop_guard()


@app.post("/api/tunnel/service", status_code=202)
def tunnel_service(payload: TunnelServiceRequest, _=Depends(require_admin)):
    result = tunnel.start_action("service_" + payload.action, name=payload.name, port=payload.port)
    if not result.get("started"):
        raise HTTPException(409, result.get("error", "操作未启动"))
    return result


app.mount("/static", StaticFiles(directory=STATIC), name="static")


if __name__ == "__main__":
    uvicorn.run("admin.server:app", host="127.0.0.1", port=admin_port(), reload=False)
