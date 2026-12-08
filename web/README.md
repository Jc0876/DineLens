# web/ — Frontend on Cloudflare Pages + backend behind a Function proxy

This folder is deployed to **Cloudflare Pages**. The browser only ever talks to the
Pages domain; requests to `/api/*` are proxied **inside Cloudflare** to the tunnel
backend (the hostname exposed by your tunnel), so:

- the browser sees a single origin — no CORS configuration needed;
- the tunnel hostname is never exposed to the visitor's network (this also bypasses
  the SNI-based interference some mobile carriers apply to the tunnel hostname);
- if the home PC / tunnel is offline, the function returns a friendly
  `503 {"error":"backend_offline"}` instead of a raw error page.

## Layout

```
DineLens/
├── functions/                  # MUST be at the repository root (not inside web/)
│   └── api/
│       └── [[path]].js         # /api/*  ->  $BACKEND_URL/*
└── web/                        # Pages build output directory
    ├── index.html              # entry links and backend health check
    ├── analysis.html           # branch search, analysis and private history
    ├── report.html             # report evidence and read-only sharing
    ├── api.js                  # owner session and CSRF handoff
    ├── jobs-demo.html          # minimal job list + three-stage cancel demo
    └── guangxiang/             # standalone error-recovery analysis page (see guangxiang/README.md)
```

> Cloudflare requirement: the `/functions` directory lives at the **root of the
> Pages project**, not inside the build output directory. The Pages build setting
> keeps `Build output directory: web`.

## Deploy

1. Cloudflare Dashboard → **Workers & Pages** → **Create** → **Pages** → **Connect to Git** → select this repository.
2. Build settings:
   - Framework preset: **None**
   - Build command: *(leave empty)*
   - Build output directory: **`web`**
3. Deploy. You get a `<project>.pages.dev` address.
4. **Custom domains** → add a subdomain that works on your networks,
   e.g. `app.example.com` (Cloudflare creates the DNS record automatically).
5. Open `https://app.example.com` and press the test button — it calls `/api/`,
   which the function proxies to the tunnel. It only succeeds while the home PC
   and the tunnel are running.

## Notes

- **Sources**: the analysis page offers AMap, Baidu and Meituan Takeaway. Meituan search follows the account's current H5 delivery location; the city-code field is optional and only used as a city hint for AMap/Baidu (Baidu browser search no longer requires it). Complete the first Meituan login and address selection from the CLI with `--headed`; the web/backend reuses the same `browser-profile/`.
- **Fallback and cache**: when the confirmed source fails, the backend may safely fall back to another permitted source and reports `DATA_INCOMPLETE` with the missing source. Successful collections are reused for the same branch for up to 30 days (`DINELENS_CACHE_DAYS`); reports show the original collection time and `cache_reused`.
- **Sharing**: owner reports can expand representative evidence to `full_text`; read-only share links expose only short quotations (no `full_text`) and keep the `noindex, nofollow` protection. The “disagree” toggle is page-memory only and resets on refresh, reopening from history or opening a share link.
- The backend address is **not hardcoded**: the function reads the `BACKEND_URL`
  environment variable (Pages → Settings → Environment variables), e.g.
  `BACKEND_URL = https://your-tunnel-host.example.com`. Set it for Production *and*
  Preview if you use preview deployments. Changing an environment variable requires
  a new deployment to take effect.
- If `BACKEND_URL` is missing, `/api/*` returns
  `500 {"error":"backend_not_configured"}` instead of failing silently.
- **Optional (recommended): protect the backend hostname with Cloudflare Access.**
  Create a Zero Trust **service token** and an Access application on the backend
  hostname with a *Service Auth* policy (deny everyone else). Store the token in two
  more environment variables, `CF_ACCESS_CLIENT_ID` and `CF_ACCESS_CLIENT_SECRET`;
  the function attaches them to the proxied request so only it can pass. Direct
  browser visits to the backend hostname are then blocked by Cloudflare.
- **Proxy hardening**: `functions/api/[[path]].js` rejects path traversal (`..`,
  backslashes, malformed encoding), locks the target URL strictly to `BACKEND_URL`'s
  origin so Access credentials can never be redirected elsewhere, and blocks public
  access to `/api/settings` (HTTP 403).
- The minimal demo calls `/api/jobs` and `/api/jobs/{id}/cancel`. The Function
  strips the `/api` prefix, so the FastAPI app exposes `/jobs` and
  `/jobs/{id}/cancel`. The frontend uses relative paths (`/api/...`) and does not
  need to know about the tunnel at all.
- The authenticated `jobs-demo.html` is served from `http://127.0.0.1:8000/web/jobs-demo.html`
  during local development. Use `/web/analysis.html` to confirm a branch before
  creating an analysis job. API requests use an anonymous HttpOnly cookie and
  CSRF token via `api.js`. Configure `DINELENS_ORIGINS` for the Pages domain and
  `DINELENS_COOKIE_SECURE=true` for HTTPS deployment.
- `analysis.html` / `analysis.js` poll in-app report notifications every 10s (and on tab focus) and provide an opt-in Browser `Notification` desktop alert toggle (`#enable-browser-notify`). Permission is only requested on user click, historical notifications are recorded on first load to avoid alert spam, new notifications deduplicate by `report_id`, and unsupported/denied browsers fall back cleanly to in-app notifications.
- `report.html` / `report.js` include `<meta name="robots" content="noindex, nofollow">` (paired with `X-Robots-Tag: noindex, nofollow` from the backend), display scores to 1 decimal place, show report metadata (`sources`, `source_mode`, `collected_at`, `generated_at`, `review_period`, and sample counts) and a methodology & limitations section, render all 6 aspects (including `hygiene` and `queue`), and show `UNCERTAIN_REVIEWS_EXCLUDED`, `LLM_DISABLED`, `LLM_UNAVAILABLE`, `HIGH_REMOVAL_RATE` and `MISSING_REVIEW_DATES` warnings. Each evidence item supports collapsible full-text inspection (`<details>`), validated `http`/`https` source links, and a session-only (`sessionStorage`) "disagree" toggle that does not alter stored reports. Screening assessments distinguish `retained` (`已保留`), `flagged` (`已标记可疑`) and `uncertain` (`未判定（已排除）`). The backend contract is defined in [`backend/README.md`](../backend/README.md#规则筛查与-llm-开关).
