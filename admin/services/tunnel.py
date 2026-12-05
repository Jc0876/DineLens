"""Tunnel/deploy adapters around the existing tools/tunnel.py."""
from __future__ import annotations

import contextlib
import io
import threading
import time

_DEPLOY_LOCK = threading.Lock()
_STDOUT_LOCK = threading.Lock()

_ACTION_LOCK = threading.Lock()
_ACTION_STATE = {"running": False, "action": "", "ok": None, "output": "",
                 "started_at": None, "finished_at": None}
_ACTION_NAMES = {
    "start": "启动隧道",
    "stop": "停止隧道",
    "restart": "重启隧道",
    "service_start": "启动本地服务",
    "service_stop": "停止本地服务",
}

_GUARD_LOCK = threading.Lock()
_GUARD_STOP = threading.Event()
_GUARD_THREAD = None
_GUARD_STATE = {"running": False, "last_check": None, "last_error": None, "restarts": 0}


def _core():
    from tools import tunnel as core
    return core


def status() -> dict:
    try:
        core = _core()
        pids = core.find_tunnel_pids()
        state = core.load_state()
        running = bool(pids) or core.is_tunnel_pid_alive(state.get("last_pid"))
        if not pids and running and state.get("last_pid"):
            pids = [state["last_pid"]]
        name, profile = core.active_profile()
        port = profile.get("port") if profile else None
        return {
            "available": True,
            "running": running,
            "pids": pids,
            "profile": name,
            "hostname": (profile or {}).get("hostname", ""),
            "port": port,
            "listening": bool(port and core.port_listening(port)),
            "public_url": core.public_url() or "",
            "cloudflared": core.resolve_cloudflared() or "",
            "error": None,
        }
    except Exception as exc:
        return {"available": False, "running": False, "pids": [], "profile": None,
                "hostname": "", "port": None, "listening": False,
                "public_url": "", "cloudflared": "", "error": str(exc)}


def test_public() -> dict:
    core = _core()
    url = core.public_url()
    if not url:
        return {"url": "", "ok": False, "error": "未配置公网域名"}
    code, elapsed, headers = core.http_check(url, timeout=10)
    return {
        "url": url,
        "ok": bool(code and 200 <= code < 500),
        "status": code,
        "seconds": round(elapsed, 3),
        "edge": headers.get("cf-ray", ""),
        "ip": headers.get("remote_ip", ""),
        "error": None if code else "请求失败",
    }


def deploy() -> dict:
    try:
        core = _core()
        cfg = core.load_deploy()
        return {"pages_url": cfg.get("pages_url", ""), "branch": cfg.get("branch", ""),
                "repo_dir": cfg.get("repo_dir", ""), "error": None}
    except Exception as exc:
        return {"pages_url": "", "branch": "", "repo_dir": "", "error": str(exc)}


def _run_deploy(dry_run: bool, message: str | None = None) -> dict:
    """Run the existing deploy command and capture its console output."""
    if not _DEPLOY_LOCK.acquire(blocking=False):
        return {"ok": False, "output": "已有部署操作正在进行，请等待完成。"}
    try:
        output = io.StringIO()
        with _STDOUT_LOCK, contextlib.redirect_stdout(output):
            try:
                ok = bool(_core().deploy_frontend(dry_run=dry_run, message=message))
            except Exception as exc:
                output.write(f"部署失败: {exc}\n")
                ok = False
        return {"ok": ok, "output": output.getvalue()}
    finally:
        _DEPLOY_LOCK.release()


def deploy_preview() -> dict:
    return _run_deploy(True)


def deploy_run(message: str | None = None) -> dict:
    return _run_deploy(False, message)


def _capture(function, *args, **kwargs) -> dict:
    output = io.StringIO()
    with _STDOUT_LOCK, contextlib.redirect_stdout(output):
        try:
            ok = bool(function(*args, **kwargs))
        except Exception as exc:
            output.write(f"操作失败: {exc}\n")
            ok = False
    return {"ok": ok, "output": output.getvalue()}


def profiles() -> dict:
    core = _core()
    db = core.load_profile_db()
    active = db.get("active", "")
    items = []
    for name, profile in sorted(db.get("profiles", {}).items()):
        if not isinstance(profile, dict):
            continue
        items.append({"name": name, "hostname": profile.get("hostname", ""),
                      "port": profile.get("port"), "tunnel": profile.get("tunnel", "")})
    return {"active": active, "items": items}


def services() -> dict:
    core = _core()
    items = []
    for service in core.load_services():
        port = service.get("port")
        items.append({"name": service.get("name", ""), "port": port,
                      "listening": bool(port and core.port_listening(port))})
    return {"items": items}


def use_profile(name: str) -> dict:
    core = _core()
    db = core.load_profile_db()
    if name not in db.get("profiles", {}):
        return {"ok": False, "output": f"档案 {name} 不存在。"}
    return _capture(core.cmd_use, name)


def set_port(port: int) -> dict:
    core = _core()
    name, profile = core.active_profile()
    if not profile:
        return {"ok": False, "output": "还没有活动的隧道档案。"}
    profile["port"] = port
    db = core.load_profile_db()
    db["profiles"][name] = profile
    core.save_profile_db(db)
    core.generate_config(name, profile)
    note = "（隧道正在运行，重启后生效）" if core.tunnel_running() else ""
    return {"ok": True, "output": f"已把档案 {name} 指向 localhost:{port}{note}\n"}


def action_state() -> dict:
    with _ACTION_LOCK:
        return dict(_ACTION_STATE)


def _action_update(**values):
    with _ACTION_LOCK:
        _ACTION_STATE.update(values)


def start_action(action: str, *, name: str | None = None, port: int | None = None) -> dict:
    if action not in _ACTION_NAMES:
        return {"started": False, "error": "不支持的操作。"}
    with _ACTION_LOCK:
        if _ACTION_STATE["running"]:
            return {"started": False, "error": "已有隧道操作正在进行，请等待完成。"}
        _ACTION_STATE.update(running=True, action=action, ok=None, output="",
                             started_at=time.time(), finished_at=None)
    threading.Thread(target=_action_worker, args=(action, name, port), daemon=True).start()
    return {"started": True}


def _action_worker(action: str, name: str | None, port: int | None):
    core = _core()
    output = io.StringIO()
    ok = False
    try:
        with _STDOUT_LOCK, contextlib.redirect_stdout(output):
            if action == "start":
                ok = bool(core.start_tunnel(silent=True))
            elif action == "stop":
                ok = True if not core.tunnel_running() else bool(core.stop_tunnel())
            elif action == "restart":
                core.stop_tunnel()
                ok = bool(core.start_tunnel(silent=True))
            elif action == "service_start":
                service = next((item for item in core.load_services()
                                if item.get("name") == name), None)
                if service is None:
                    output.write("未找到本地服务。\n")
                else:
                    ok = bool(core.start_local_service(service))
            elif action == "service_stop":
                target = port
                if name:
                    service = next((item for item in core.load_services()
                                    if item.get("name") == name), None)
                    if service is None:
                        output.write("未找到本地服务。\n")
                        target = None
                    else:
                        target = service.get("port")
                if not name or target is not None:
                    ok = bool(core.stop_local_service(target))
    except Exception as exc:
        output.write(f"操作失败: {exc}\n")
        ok = False
    finally:
        _action_update(running=False, ok=ok, output=output.getvalue(),
                       finished_at=time.time())


def guard_state() -> dict:
    with _GUARD_LOCK:
        state = dict(_GUARD_STATE)
    state["running"] = bool(_GUARD_THREAD and _GUARD_THREAD.is_alive())
    return state


def start_guard() -> dict:
    global _GUARD_THREAD
    with _GUARD_LOCK:
        if _GUARD_THREAD and _GUARD_THREAD.is_alive():
            return {"ok": True, "running": True}
        _GUARD_STOP.clear()
        _GUARD_STATE.update(running=True, last_error=None)
        _GUARD_THREAD = threading.Thread(target=_guard_loop, daemon=True)
        _GUARD_THREAD.start()
    return {"ok": True, "running": True}


def stop_guard() -> dict:
    _GUARD_STOP.set()
    with _GUARD_LOCK:
        _GUARD_STATE["running"] = False
    return {"ok": True, "running": False}


def _guard_loop():
    core = _core()
    while not _GUARD_STOP.is_set():
        try:
            if not core.tunnel_running():
                sink = io.StringIO()
                with _STDOUT_LOCK, contextlib.redirect_stdout(sink):
                    core.start_tunnel(silent=True)
                with _GUARD_LOCK:
                    _GUARD_STATE["restarts"] += 1
            with _GUARD_LOCK:
                _GUARD_STATE["last_check"] = time.time()
                _GUARD_STATE["last_error"] = None
        except Exception as exc:
            with _GUARD_LOCK:
                _GUARD_STATE["last_error"] = str(exc)
        _GUARD_STOP.wait(30)
    with _GUARD_LOCK:
        _GUARD_STATE["running"] = False


def control() -> dict:
    result = {"action": action_state(), "guard": guard_state()}
    for key, function in (("profiles", profiles), ("services", services)):
        try:
            result[key] = function()
        except Exception as exc:
            result[key] = {"items": [], "error": str(exc)}
    return result
