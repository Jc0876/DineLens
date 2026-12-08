"""Local-only supervisor for the DineLens backend process.

The supervisor is deliberately separate from the control panel: it owns the
uvicorn child process and exposes a tiny localhost API on port 8766. The panel
never calls Popen/kill directly.
"""
from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from urllib.error import URLError

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool

from .config import ROOT, admin_token, backend_pid_file, backend_url as default_backend_url, supervisor_port


def _port_from_url(url: str) -> int:
    parsed = urlsplit(url)
    return parsed.port or (443 if parsed.scheme == "https" else 80)


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes
            handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
            if not handle:
                return False
            code = ctypes.c_ulong()
            ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            ctypes.windll.kernel32.CloseHandle(handle)
            return bool(ok) and code.value == 259  # STILL_ACTIVE
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


class BackendSupervisor:
    def __init__(self, *, backend_url=None, pid_file=None, log_file=None, command=None, env=None,
                 cwd=None, graceful_timeout=10.0, ready_timeout=15.0, drain_timeout=30.0,
                 backoff_base=1.0, backoff_max=30.0, poll_interval=0.2, stable_after=60.0,
                 auto_restart=False):
        self.backend_url = (backend_url or default_backend_url()).rstrip("/")
        self.port = _port_from_url(self.backend_url)
        self.host = urlsplit(self.backend_url).hostname or "127.0.0.1"
        self.pid_file = Path(pid_file or backend_pid_file())
        self.log_file = Path(log_file or (ROOT / "var" / "logs" / "backend.log"))
        self.command = list(command or [
            sys.executable, "-m", "uvicorn", "backend.app:app",
            "--host", "127.0.0.1", "--port", str(self.port),
        ])
        self.env = dict(os.environ)
        if env:
            self.env.update({str(k): str(v) for k, v in env.items()})
        self.cwd = str(cwd or ROOT)
        self.graceful_timeout = float(graceful_timeout)
        self.ready_timeout = float(ready_timeout)
        self.drain_timeout = float(drain_timeout)
        self.backoff_base = float(backoff_base)
        self.backoff_max = float(backoff_max)
        self.poll_interval = float(poll_interval)
        self.stable_after = float(stable_after)
        self.auto_restart = bool(auto_restart)
        self.proc = None
        self.state = "stopped"
        self.crash_count = 0
        self.last_exit_code = None
        self._expected_stop = False
        self._backoff_index = 0
        self._running_since = None
        self._lock = threading.RLock()
        self._monitor_stop = threading.Event()
        self._monitor = threading.Thread(target=self._monitor_loop, daemon=True)
        self._monitor.start()

    # ---------- helpers ----------
    def _read_pid(self):
        try:
            data = json.loads(self.pid_file.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except (OSError, ValueError):
            return None

    def _write_pid(self, proc):
        self.pid_file.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.pid_file.with_name(self.pid_file.name + ".tmp")
        temporary.write_text(json.dumps({
            "pid": proc.pid, "started_at": time.time(), "port": self.port,
            "command": " ".join(self.command),
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary, self.pid_file)

    def _clear_pid(self):
        try:
            self.pid_file.unlink()
        except OSError:
            pass

    def _status(self):
        try:
            with urlopen(Request(self.backend_url + "/status", headers={"Accept": "application/json"}),
                         timeout=1.5) as response:
                if response.status != 200:
                    return None
                data = json.loads(response.read().decode("utf-8"))
            return data if isinstance(data, dict) else None
        except (OSError, URLError, ValueError, json.JSONDecodeError):
            return None

    def _is_dineLens(self, data=None):
        data = self._status() if data is None else data
        return bool(data and data.get("service") == "dinelens-jobs")

    def _port_open(self):
        try:
            with socket.create_connection((self.host, self.port), timeout=0.4):
                return True
        except OSError:
            return False

    def _managed_pid(self):
        record = self._read_pid()
        if not record:
            self._clear_pid()
            return None
        pid = record.get("pid")
        if not isinstance(pid, int) or not _pid_alive(pid):
            self._clear_pid()
            return None
        return pid

    def _spawn(self):
        self.log_file.parent.mkdir(parents=True, exist_ok=True)
        log = open(self.log_file, "ab", buffering=0)
        try:
            kwargs = {"cwd": self.cwd, "env": self.env, "stdout": log,
                      "stderr": subprocess.STDOUT, "stdin": subprocess.DEVNULL}
            if os.name == "nt":
                kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
            else:
                kwargs["start_new_session"] = True
            return subprocess.Popen(self.command, **kwargs)
        finally:
            log.close()

    def _wait_ready(self):
        deadline = time.monotonic() + self.ready_timeout
        while time.monotonic() < deadline:
            if self.proc is not None and self.proc.poll() is not None:
                self.last_exit_code = self.proc.returncode
                self.state = "failed"
                return False
            if self._is_dineLens():
                self.state = "running"
                self._running_since = time.monotonic()
                return True
            time.sleep(self.poll_interval)
        self.state = "failed"
        return False

    def _snapshot(self):
        pid = self.proc.pid if self.proc and self.proc.poll() is None else self._managed_pid()
        if self.proc is not None:
            code = self.proc.poll()
            if code is not None and self.state not in {"stopped", "crashed", "failed"}:
                self.last_exit_code = code
        return {
            "supervisor_online": True,
            "state": self.state,
            "running": pid is not None,
            "pid": pid,
            "port": self.port,
            "backend_url": self.backend_url,
            "pid_file": str(self.pid_file),
            "log_file": str(self.log_file),
            "crash_count": self.crash_count,
            "last_exit_code": self.last_exit_code,
            "guard": self.auto_restart,
        }

    def _signal(self, force=False):
        proc = self.proc
        pid = proc.pid if proc and proc.poll() is None else self._managed_pid()
        if proc and proc.poll() is None:
            try:
                if force:
                    proc.kill()
                elif os.name == "nt":
                    try:
                        proc.send_signal(signal.CTRL_BREAK_EVENT)
                    except Exception:
                        proc.terminate()
                else:
                    proc.terminate()
            except ProcessLookupError:
                pass
            return
        if pid and _pid_alive(pid):
            try:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/PID", str(pid), "/T"] + (["/F"] if force else []),
                                   capture_output=True, check=False)
                else:
                    os.kill(pid, signal.SIGKILL if force else signal.SIGTERM)
            except OSError:
                pass

    def _wait_exit(self, timeout):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.proc is not None:
                if self.proc.poll() is not None:
                    return True
            elif not _pid_alive(self._managed_pid() or -1):
                return True
            time.sleep(self.poll_interval)
        return False

    def _wait_drain(self):
        deadline = time.monotonic() + self.drain_timeout
        while time.monotonic() < deadline:
            data = self._status()
            if not data:
                return {"ok": False, "state": "drain_failed", "message": "后端状态不可用"}
            jobs = data.get("jobs") or {}
            active = sum(int(jobs.get(name, 0)) for name in ("queued", "collecting", "analysing"))
            if int(data.get("queue_size") or 0) == 0 and active == 0:
                return None
            time.sleep(self.poll_interval)
        return {"ok": False, "state": "drain_timeout", "message": "等待当前任务结束超时"}

    def _monitor_loop(self):
        while not self._monitor_stop.is_set():
            restart = False
            with self._lock:
                proc = self.proc
                if proc is not None and proc.poll() is not None:
                    code = proc.returncode
                    expected = self._expected_stop
                    self.proc = None
                    self._clear_pid()
                    self.last_exit_code = code
                    if expected:
                        self.state = "stopped"
                        self._running_since = None
                    else:
                        self.state = "crashed"
                        self.crash_count += 1
                        self._running_since = None
                        if self.auto_restart:
                            delay = min(self.backoff_base * (2 ** self._backoff_index), self.backoff_max)
                            self._backoff_index += 1
                            restart_at = time.monotonic() + delay
                        else:
                            restart_at = None
                else:
                    restart_at = None
                    if proc is not None and self._running_since and \
                            time.monotonic() - self._running_since > self.stable_after:
                        self._backoff_index = 0
            if restart_at is not None:
                while not self._monitor_stop.is_set() and time.monotonic() < restart_at:
                    time.sleep(min(self.poll_interval, 0.2))
                if not self._monitor_stop.is_set():
                    self.start()
            time.sleep(self.poll_interval)

    # ---------- public operations ----------
    def shutdown(self):
        self._monitor_stop.set()
        if self._monitor.is_alive() and self._monitor is not threading.current_thread():
            self._monitor.join(timeout=2)

    def status(self):
        with self._lock:
            if self.proc is None:
                pid = self._managed_pid()
                if pid:
                    self.state = "running"
                elif self.state not in {"crashed", "failed"}:
                    self.state = "stopped"
            return self._snapshot()

    def start(self):
        with self._lock:
            if self.proc is not None and self.proc.poll() is None:
                self.state = "running"
                return {"ok": True, **self._snapshot()}
            managed = self._managed_pid()
            if managed and self._is_dineLens():
                self.state = "running"
                return {"ok": True, "already_running": True, **self._snapshot()}
            if managed:
                return {"ok": False, "state": "unhealthy",
                        "message": f"PID {managed} 仍存在但后端未通过 /status 就绪检查"}
            if self._port_open():
                if self._is_dineLens():
                    self.state = "running"
                    return {"ok": True, "already_running": True, **self._snapshot()}
                return {"ok": False, "state": "port_occupied", "error": "port_occupied",
                        "message": f"端口 {self.port} 已被非 DineLens 进程占用，拒绝启动"}
            self._expected_stop = False
            self.proc = self._spawn()
            self._write_pid(self.proc)
            self.state = "starting"
            if not self._wait_ready():
                return {"ok": False, "state": self.state,
                        "exit_code": self.last_exit_code,
                        "message": "后端未能通过 /status 就绪检查", **self._snapshot()}
            return {"ok": True, **self._snapshot()}

    def stop(self, *, force=False, drain=False):
        with self._lock:
            if drain:
                drained = self._wait_drain()
                if drained:
                    return drained
            if self.proc is None and not self._managed_pid():
                self._clear_pid()
                self.state = "stopped"
                return {"ok": True, **self._snapshot()}
            self._expected_stop = True
            self._signal(force=False)
            if self._wait_exit(self.graceful_timeout):
                self.proc = None
                self._clear_pid()
                self.state = "stopped"
                return {"ok": True, "stopped": True, **self._snapshot()}
            if not force:
                return {"ok": False, "state": "stop_timeout",
                        "message": "优雅停止超时，可确认后强制停止"}
            self._signal(force=True)
            self._wait_exit(3.0)
            self.proc = None
            self._clear_pid()
            self.state = "stopped"
            return {"ok": True, "forced": True, **self._snapshot()}

    def restart(self, *, force=False, drain=False):
        stopped = self.stop(force=force, drain=drain)
        if not stopped.get("ok"):
            return stopped
        return self.start()

    def set_guard(self, enabled):
        with self._lock:
            self.auto_restart = bool(enabled)
        return self.status()


def _require_admin(x_admin_token: str | None = Header(default=None)):
    expected = admin_token()
    if not expected:
        raise HTTPException(503, "DINELENS_ADMIN_TOKEN is not configured.")
    import secrets
    if not x_admin_token or not secrets.compare_digest(x_admin_token, expected):
        raise HTTPException(403, "Invalid admin token.")
    return True


class BackendActionRequest(BaseModel):
    force: StrictBool = False
    drain: StrictBool = False


class GuardRequest(BaseModel):
    enabled: StrictBool


def create_supervisor_app(supervisor=None):
    supervisor = supervisor or BackendSupervisor()
    app = FastAPI(title="DineLens Backend Supervisor", version="1.0.0")

    @app.middleware("http")
    async def no_store(request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/backend/status")
    def status(_=Depends(_require_admin)):
        return supervisor.status()

    @app.post("/api/backend/start")
    def start(_=Depends(_require_admin)):
        result = supervisor.start()
        return JSONResponse(status_code=409 if result.get("state") == "port_occupied" else 200,
                            content=result)

    @app.post("/api/backend/stop")
    def stop(payload: BackendActionRequest | None = None, _=Depends(_require_admin)):
        body = payload or BackendActionRequest()
        return supervisor.stop(force=body.force, drain=body.drain)

    @app.post("/api/backend/restart")
    def restart(payload: BackendActionRequest | None = None, _=Depends(_require_admin)):
        body = payload or BackendActionRequest()
        return supervisor.restart(force=body.force, drain=body.drain)

    @app.post("/api/backend/guard")
    def guard(payload: GuardRequest, _=Depends(_require_admin)):
        return supervisor.set_guard(payload.enabled)

    return app


app = create_supervisor_app()


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=supervisor_port())
