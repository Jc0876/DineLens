# DineLens Control Panel (Phase 1)

Local-only dashboard for the backend, local web UI, Cloudflare Tunnel, Pages, LLM and logs.

It is intentionally **not** mounted on the public backend. It listens on
`127.0.0.1:8765` only. Tunnel start/stop, frontend deploy and backend process
control are local; backend start/stop is proxied to a separate supervisor on
`127.0.0.1:8766`.

## Start

Create `var/admin_env.bat` (ignored by Git) if you want to keep the token across launches:

```bat
set DINELENS_ADMIN_TOKEN=replace-with-a-long-random-token
```

Then double-click `start_all.bat`. It:

1. starts the backend on `127.0.0.1:8000` if that port is free;
2. starts this panel on `127.0.0.1:8765` if that port is free;
3. opens Edge in `--app` mode (fallback: default browser).

If `var/admin_env.bat` does not exist, the launcher asks for the token once.
The browser asks for the same token on first load and keeps it in `sessionStorage`
only.

If port 8000 is already occupied by a backend started before this control panel
was added, `start_all.bat` will not restart it. Close that old process and run
the launcher again to enable `/status`, worker state and file logging.

Manual start:

```powershell
.venv\Scripts\python.exe -m uvicorn admin.server:app --host 127.0.0.1 --port 8765
```

## What it shows

- Backend: online/version, worker, queue, job counts
- Local web: `/web/analysis.html` reachability and latency
- Cloudflare Tunnel: cloudflared, profile, PID, local port, listening, public URL
- Tunnel controls: start/stop/restart, guard mode, profile switch, local service and port
- Cloudflare Pages: configured URL and HTTP status
- LLM: enabled/model, Ollama online, model present/loaded
- SQLite: schema version, size, job counts, recent failed/needs_operator jobs
- Git: branch, commit, dirty state
- Logs: backend, tunnel, admin, plus a job-error table

## Settings

Editable settings include the LLM switch, model, URL, `num_ctx`, `num_predict`,
the fallback policy (`exclude` / `retain_with_warning`) and the score method
(`bayesian_time_v1` / `bayesian_v1` / `mean_v1`). These are written through the
backend's `PUT /settings` and take effect for new jobs without restarting the
backend.

The same form also exposes retention and origin settings: share/raw/report
retention, same-branch cache days, allowed origins, secure cookies and the public
share root URL. `Storage`, CORS and cookie settings are read during startup, so
the panel marks them as restart-required and shows the pending field list after
saving. It never claims that these values are hot-reloaded. The panel also exposes four presets (`rules_only`, `qwen3b_fast`,
`qwen7b_balanced`, `qwen7b_long`) and a one-click benchmark covering screening and
aspect samples, latency and JSON-failure rate.

If the backend is offline, the panel reads `var/settings.json` for display but
will not save changes.

## Local API

All endpoints require `X-Admin-Token` and are bound to the local panel:

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/status` | Backend/local web/tunnel/Pages/LLM/DB/Git status |
| GET | `/api/backend/status` | Supervisor and managed-backend status |
| POST | `/api/backend/start` | Start the backend through the supervisor |
| POST | `/api/backend/stop` | Graceful or forced stop (`force`, `drain`) |
| POST | `/api/backend/restart` | Restart through the supervisor |
| POST | `/api/backend/guard` | Enable/disable crash restart guard |
| GET | `/api/settings` | Backend settings, falling back to `var/settings.json` |
| PUT | `/api/settings` | Save LLM, score, retention and origin settings through the backend (partial updates are forwarded) |
| GET | `/api/llm/models` | Ollama model list |
| POST | `/api/llm/test` | Real screening test with the saved model and generation parameters |
| GET | `/api/llm/presets` | Available model presets |
| POST | `/api/llm/benchmark` | One-click screening/aspect benchmark with latency and JSON-failure stats |
| GET | `/api/logs?source={backend,admin,tunnel}` | Tail a known log |
| GET | `/api/job-errors` | Recent failed/needs_operator jobs |
| POST | `/api/jobs/{id}/retry` | Retry a failed/needs_operator job with a reason |
| GET | `/api/jobs/{id}/events` | Per-job stage timeline |
| GET | `/api/jobs/{id}/diagnostics` | Redacted diagnostics bundle (`?download=1` for attachment) |
| POST | `/api/tunnel/test` | Public URL HTTP self-check |
| GET | `/api/tunnel/control` | Profiles, local services, guard and action state |
| POST | `/api/tunnel/profile` | Switch the active profile |
| POST | `/api/tunnel/port` | Point the active profile at a local port |
| POST | `/api/tunnel/action` | Start/stop/restart the tunnel in a background thread |
| GET | `/api/tunnel/action` | Current tunnel action state and captured output |
| POST | `/api/tunnel/guard` | Enable or disable the guard loop |
| POST | `/api/tunnel/service` | Start or stop a local service |
| POST | `/api/deploy` | Frontend deploy: `dry_run` preview or confirmed commit/push |

The panel's `/api/backend/*` endpoints proxy to `DINELENS_SUPERVISOR_URL`. If the
supervisor is offline, status degrades to `supervisor_offline` and write
operations return 503; the other panel sections remain usable.

## Logs

- Backend: `var/logs/backend.log` (rotating, 5 MB × 3)
- Admin: `var/logs/admin.log` (rotating, 5 MB × 3)
- Tunnel: `tools/tunnel.log`

`var/` is ignored by Git. The log viewer only accepts the three source names; it
does not read arbitrary paths.

## Environment

| Variable | Default | Purpose |
|---|---|---|
| `DINELENS_ADMIN_TOKEN` | empty | Required admin token; also used by the backend `/settings` |
| `DINELENS_ADMIN_PORT` | `8765` | Panel port |
| `DINELENS_BACKEND_URL` | `http://127.0.0.1:8000` | Backend base URL |
| `DINELENS_SUPERVISOR_PORT` | `8766` | Local supervisor port |
| `DINELENS_SUPERVISOR_URL` | `http://127.0.0.1:8766` | Supervisor base URL |
| `DINELENS_BACKEND_PID_FILE` | `var/backend.pid` | Managed backend PID file |
| `DINELENS_SCORE_METHOD` | `bayesian_time_v1` | Default score method; hot for new jobs |
| `DINELENS_SHARE_DAYS` | `30` | Share link retention days |
| `DINELENS_RAW_DAYS` | `90` | Raw review/checkpoint retention days |
| `DINELENS_REPORT_DAYS` | `365` | Report retention days |
| `DINELENS_CACHE_DAYS` | `30` | Same-branch review cache days (0 disables) |
| `DINELENS_ORIGINS` | local origins | Comma-separated allowed browser origins |
| `DINELENS_COOKIE_SECURE` | inferred | Force HTTPS-only cookies; defaults to true when an origin uses HTTPS |
| `DINELENS_WEB_URL` | empty | Public share page root URL; empty uses the request origin |
| `DINELENS_SOURCE_FALLBACK` | `true` | Automatic fallback between permitted review sources |
| `DINELENS_LOG_DIR` | `var/logs` | Log directory |
| `DINELENS_SETTINGS_PATH` | `var/settings.json` | Settings file fallback |
| `DINELENS_DB_PATH` | `var/dinelens.sqlite3` | SQLite path |

## Security

- Bind only to `127.0.0.1`.
- Do not expose port 8765 (panel) or 8766 (supervisor) through Cloudflare Tunnel or a public reverse proxy.
- The admin token is sent as `X-Admin-Token`; do not commit `var/admin_env.bat`.
- Backend `/settings` rejects proxied requests carrying `CF-Connecting-IP`, and the Pages `/api/*` proxy blocks `/api/settings`.
- `.env`, `.env.*` and `*.local.json` are ignored, and `var/` covers the
  settings file, the admin token launcher and logs.
- Logs can contain review text; keep the panel local.

## Next updates

Backend process start/stop, job operations, configurable scoring/retention and the LLM upgrades are implemented. The remaining items below are planned follow-ups.

### 1. One-click backend start/stop (implemented)

The admin process never calls `Popen`/`kill` directly. It proxies to the local
supervisor; the backend owns a worker thread, SQLite connections and in-flight
jobs, so a hard kill can leave tasks or the database in a bad state.

```text
Admin panel  →  backend_supervisor (127.0.0.1:8766)  →  uvicorn (127.0.0.1:8000)
```

The supervisor should:

- keep a PID file such as `var/backend.pid` and write the backend console log
  to `var/logs/backend.log`;
- start uvicorn with the project virtualenv, repository working directory and
  inherited `DINELENS_*` environment;
- check port 8000 before starting, and wait for `/status` before reporting
  "running";
- stop gracefully first (Ctrl+C / process-group signal), wait for the worker to
  finish its checkpoint, then offer a clearly labelled forced stop;
- optionally provide "stop after current job" using `/status` queue/job counts;
- detect crashes and restart with backoff only if that mode is explicitly
  enabled;
- expose only local endpoints such as:

```text
GET  /api/backend/status
POST /api/backend/start
POST /api/backend/stop
POST /api/backend/restart
```

The admin UI then adds Start / Stop / Restart buttons with a confirmation
dialog, a transition state and a link to the backend log. Keep the supervisor
local-only and require the same admin token.

Minimum tests for that change:

- double start does not create two listeners;
- port 8000 already occupied by a non-DineLens process;
- graceful stop during a queued job;
- forced stop after the graceful timeout;
- restart preserves the environment and the database;
- supervisor crash does not kill an already running backend.

A simpler intermediate option is a `stop_backend.bat` / `restart_backend.bat`
pair that sends Ctrl+C to the console owning the process. It is less polished
but avoids building a supervisor.

### 2. Tunnel controls (implemented)

Reuse `tools/tunnel.py` rather than the Tkinter layer:

- start / stop / restart and guard mode;
- local service start/stop and port switching;
- profile switching, public self-check, tunnel log;
- run long operations in background threads and expose a transition state;
- require confirmation for stop/restart and never return Cloudflare
  credentials or `tunnels.json` contents.
- The panel exposes `/api/tunnel/*`; profile and service lists omit
  `credentials_file` and `start_cmd`.

### 3. Job operations (implemented)

- Failed / `needs_operator` jobs can be retried with a reason; the reason is
  recorded in `job_events` and a valid checkpoint is reused automatically.
- `backend/migrations/004_job_events.sql` records every stage transition;
  the panel shows a per-job timeline instead of only the final error.
- The diagnostics bundle contains job metadata, the full event timeline, a
  settings summary and the last 100 backend/admin log lines. Tokens, cookies,
  API keys and secrets are replaced with `[REDACTED]`.

### 4. Settings beyond LLM (implemented)

- `score_method` (`mean_v1` / `bayesian_v1` / `bayesian_time_v1`) is read when a
  new job starts, so changing it takes effect without a backend restart.
- `share_days`, `raw_days`, `report_days` and `cache_days` configure `Storage`.
- `allowed_origins`, `cookie_secure` and `web_url` configure CORS, session cookies
  and share links.
- `GET/PUT /settings` returns `restart_required`, `pending_restart_fields` and
  `restart_required_fields`; retention and origin changes are explicitly marked
  as requiring a backend restart.

### 5. LLM upgrades (implemented)

- Model presets and a benchmark button (screening + aspect samples, latency,
  JSON-failure rate).
- Configurable `num_ctx` / `num_predict`; the adapter currently hardcodes 8192
  and 768/1024.
- Per-job `llm_enabled` override for A/B runs.
- A visible fallback policy: when the model is down, drop uncertain reviews
  (current behavior) or retain them with a warning.
- Keep the rules-first routing; do not send clear retained/flagged reviews to
  the model just because a model exists.

### 6. Frontend deploy (implemented)

- Run `tunnel.deploy_frontend(dry_run=True)` first and show the git status/diff for frontend deploy paths (`web/` and `functions/`, or configured `deploy_paths`).
- Require explicit confirmation before commit/push; unrelated dirty files outside the frontend paths are reported and not staged.
- Show the Pages URL and last commit; do not expose repository credentials.
- The panel exposes `POST /api/deploy`; the UI shows the Pages URL, branch and last commit above the preview/deploy buttons.

### 7. Logs and observability

- Stream logs with SSE/WebSocket instead of polling every 2 seconds.
- Add per-job event logs and a level filter.
- Rotate/truncate `tools/tunnel.log`; it is currently unbounded.
- Add basic metrics: backend latency, Ollama latency, DB size, queue depth,
  recent failure rate.

### 8. Packaging and auth

- Optional Tauri/PWA wrapper around the same web UI; keep the web core.
- Move from the manual `X-Admin-Token` prompt to a short-lived admin session
  cookie + CSRF, with rate limiting.
- Keep the panel on `127.0.0.1`; if remote access is ever needed, put it behind
  Cloudflare Access or an SSH tunnel, not the public DineLens tunnel.
