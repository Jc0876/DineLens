# DineLens (食鉴)

**A trustworthy restaurant reputation assistant.** DineLens collects publicly available restaurant reviews, filters out advertising and malicious content with a local language model, summarizes what real diners consistently praise or complain about, and produces an explainable weighted score — one clear answer to the question: *is this restaurant worth visiting?*

This document describes how the program is built and how to use it.

## Local control panel

Double-click `start_all.bat` to start the backend (if it is not already running),
the local-only control panel on `127.0.0.1:8765`, and an Edge app window. The
panel shows backend, local web, tunnel, Pages, LLM and database status, exposes
the LLM switch/model settings, tunnel controls (start/stop/restart/guard/profile/port),
frontend deploy preview/confirm, and tails backend/admin/tunnel logs.

It is intentionally local-only and does not expose backend process start/stop
controls. See [`admin/README.md`](admin/README.md) for the admin token setup.

---

## How It Works

```
Restaurant name + city
        │
        ▼
[1] Store search & disambiguation          AMap / Baidu / Meituan sources
        │
        ▼
[2] Review collection                      Playwright + review endpoint
        │
        ▼
[3] Cleaning & screening                   dedup + local LLM filtering
        │
        ▼
[4] Classification & summarization         sentiment, aspects, extractive quotes
        │
        ▼
[5] Weighted score & report                Bayesian average + time decay
```

## Implementation Details

### 1. Store search and disambiguation

- Three sources:
  - **AMap Web Service API** (`/v3/place/text`, `/v3/place/detail`) when an API key is configured;
  - **Browser fallback** (no key required): a real Chromium/Edge instance loads the map site's search page and the program captures the page's own JSON responses to extract the candidate list;
  - **Meituan Takeaway H5** (`h5.waimai.meituan.com`): the CLI opens the search-results page directly and parses `openh5/search/globalpage`. Results follow the account's current delivery location, so switch the address in the H5 page before searching another city.
- Baidu browser search no longer requires `city_code`; the home-page search box is used and `qt=spot` / `qt=s` responses are captured. A `city_code`, when supplied, is still passed through.
- Candidates are normalized to `id / name / address / city / rating / tel`; the target branch is confirmed manually or auto-picked by name/address matching.

### 2. Review collection

- Review data is fetched through the platform's own front-end endpoint. On AMap's PC site the comment module is hidden, but the endpoint it used is still available:

  ```
  GET /detail/get/reviewList?poiid=<poi_id>&pagesize=20&pagenum=<n>&select_mode=<mode>
  # mode: 1 = with photos, 2 = negative, 4 = all, 5 = latest
  ```

- Baidu browser collection prefers the public UGC endpoint
  `https://ugcapi.baidu.com/richindex/2/comment?uid=...&pageIndex=...`; when that
  returns no usable list it falls back to the map-site UGC endpoints.
- Meituan Takeaway collection uses
  `https://i.waimai.meituan.com/openh5/poi/comments` on the H5 menu page. The CLI
  can open the menu page directly from `poi_id_str` (plus optional coordinates);
  the first run needs `--headed` so the operator can complete login/verification.
- If the confirmed source fails or returns no reviews, the collector can try other permitted sources in preference order (Meituan, then AMap, then Baidu) after a safe name/city match. Reports mark this as `DATA_INCOMPLETE` and list the missing source instead of hiding the fallback. Set `DINELENS_SOURCE_FALLBACK=false` to disable it.
- Successful collections are cached per source + branch and reused for up to 30 days (`DINELENS_CACHE_DAYS`, capped by raw-retention days; `0` disables). The report records the original `collected_at`, `sources` and `cache_reused`.
- Sessions are established by driving a real browser via **Playwright** with a persistent profile directory. All JSON responses seen by the page are intercepted and stored verbatim under `raw/` so results can be audited and re-parsed later.
- **Risk-control handling**: the program detects slider/login challenges (including ones rendered inside iframes), waits for manual completion when running in headed mode, then reuses the verified session for subsequent requests.
- Pagination follows `page_total` until exhausted; collected reviews are de-duplicated by `review_id`, with `(text, author, time)` as a fallback key.
- A Baidu Place API wrapper is included for store metadata. Manual review import remains deferred. Existing normalized JSONL outputs can be processed through the analysis CLI.

### 3. Storage and output

Each run writes to `out/<timestamp>-<store>/`:

| File | Content |
|---|---|
| `reviews.json` / `reviews.jsonl` / `reviews.csv` | normalized reviews (one per line in `.jsonl`) |
| `raw/` | raw JSON responses captured from the browser session |

Normalized review fields: `source, store, poi_id, author, rating, date, content, url`. The `.jsonl` file is the input format for the analysis stage.

### 4. Analysis engine

- `backend/analysis.py` consumes the existing normalized review dictionaries or `.jsonl` output. Rules always run first and produce `retained`, `flagged`, or `uncertain` with reasons. The rules use explicit promotional signals, English VADER and a Chinese domain lexicon; duplicate and branch/source mismatches are handled separately.
- Reviews that match a review-manipulation term plus a contact/offer term are sent to the `SUSPICIOUS_PROMOTION` route as `uncertain`, so legitimate complaints that merely mention fake reviews are not automatically flagged.
- Local Ollama is optional. When enabled, only `uncertain` reviews go to the model; clear retained/flagged reviews never call it. When disabled or unavailable, uncertain reviews are excluded from scoring and the report, with explicit counts and warnings.
- The pipeline provides:
  - promotional / suspicious review screening with a strict enum of reasons (`PROMOTIONAL_REVIEW_OFFER`, `SPAM_OR_IRRELEVANT`, `ORGANIZED_FAKE`, `MODEL_FLAGGED`), plus a `HIGH_REMOVAL_RATE` warning when more than half of unique reviews are excluded;
  - positive/negative classification;
  - aspect tagging (`food`, `service`, `price`, `atmosphere`, `hygiene`, `queue`, plus `other`);
  - extractive summarization — preferring informative medium-length quotes (8–40 chars, capped at 120 chars), verified verbatim against original review text.
- See [`backend/README.md`](backend/README.md#规则筛查与-llm-开关) for the exact switch, settings file and report warnings.

### 5. Scoring

- Reviews that fail screening are excluded. The score combines:
  - **Bayesian weighted average** to correct small-sample distortion;
  - **Wilson interval** on the negative-review rate for confidence bounding;
  - **exponential time decay** so recent reviews weigh more.
- The report shows sample size, rating distribution, representative quotes (with collapsible full review text and page-only "disagree" toggles), data sources, collection/analysis timestamps, cache reuse, methodology limitations, and what drives the score. Only the owner's report exposes `full_text`; read-only share pages keep short quotations only. Report and share pages carry `noindex, nofollow` metadata/headers and display scores to 1 decimal place.
- The implemented default is `bayesian_time_v1`. Reviews without a usable date are excluded from numeric scoring and counted separately (`missing_dates`, `MISSING_REVIEW_DATES`); invalid/out-of-range ratings are counted in `invalid_ratings`. Wilson bounds are reported separately for the negative-review rate. Zero valid ratings produce a null score, and 1–4 ratings carry a low-sample warning. Mean-only and Bayesian-only modes support comparison.

### 6. Web application and control panel

- The FastAPI service in `backend/` connects the existing collectors to analysis and SQLite persistence (per-job review cap configurable via `DINELENS_MAX_REVIEWS`, default `200`, range `1..1000`; same-branch cache via `DINELENS_CACHE_DAYS`, default `30`). The single-worker queue supports cooperative cancellation while queued, collecting or analysing, checkpoint recovery, private history, in-app and optional opt-in browser desktop notifications, and revocable read-only sharing with short quotations only.
- The analysis page's source selector offers AMap, Baidu and Meituan Takeaway; the API accepts `/branches?source=meituan`, and `python -m backend.manage analyse --source meituan` analyses exported JSONL directly.
- Open `/web/analysis.html` on the local backend, or `analysis.html` on Pages. See [`backend/README.md`](backend/README.md) for session/CSRF handoff, configuration and API details.
- `admin/` is a local-only control panel on `127.0.0.1:8765` for backend/frontend/tunnel/Pages/LLM/database status, the LLM switch and log tailing. Start it with `start_all.bat`; setup and security notes are in [`admin/README.md`](admin/README.md).
- `docs/personal_delivery.md` records the validation and remaining external dependencies.

### 7. Tunnel tooling (`tools/`)

A companion manager for exposing the app from a home computer through **Cloudflare Tunnel** (no public IP, no port forwarding):

- GUI (`tunnel_gui.py`) and CLI (`tunnel.py`) with the same feature set;
- multi-profile support — each profile stores tunnel name, domain, credentials path, local port and edge settings; per-profile cloudflared configs are generated automatically at start;
- start/stop/restart, local-service switching, status dashboard, end-to-end self-check, log viewer, and a guard mode that reconnects automatically.

- The local control panel also integrates tunnel start/stop/restart, guard mode, profile/port switching, local service controls, public self-check, and frontend deploy preview/confirm (`web/` and `functions/` only). See [`admin/README.md`](admin/README.md) and [`tools/README.md`](tools/README.md) for setup and usage.

## Repository Layout

```
DineLens/
├── main.py                  # CLI entry: search / reviews / run
├── fetchers/
│   ├── browser_fetch.py     # Playwright: AMap/Baidu search and reviews, risk handling
│   ├── meituan.py           # Meituan Takeaway H5 search, menu page and comments
│   ├── amap_official.py     # AMap Web Service API wrapper
│   ├── baidu_official.py    # Baidu Place API wrapper
│   └── common.py            # storage & utility helpers
├── backend/                 # FastAPI job service, analysis and persistence
│   ├── app.py
│   ├── job_manager.py
│   ├── analysis.py
│   ├── review_signals.py    # Phase 1 hybrid observation signals
│   ├── review_similarity.py # lexical + optional embedding similarity
│   ├── review_anomalies.py  # distribution/window/author anomaly stats
│   ├── settings.py
│   ├── screening.py
│   ├── logging_setup.py
│   └── README.md
├── functions/               # Cloudflare Pages /api/* proxy function
├── web/                     # static frontend (analysis, report, guangxiang/)
├── admin/                   # local-only control panel (127.0.0.1:8765)
│   ├── server.py
│   ├── services/
│   ├── static/
│   └── README.md
├── start_all.bat            # start backend + panel and open the dashboard
├── tools/                   # Cloudflare Tunnel manager (GUI + CLI)
│   ├── tunnel.py
│   ├── tunnel_gui.py
│   ├── README.md
│   └── *.example.json
├── config.example.json      # copy to config.json for official API keys
├── requirements.txt         # requests, playwright, fastapi, uvicorn, pydantic, vaderSentiment
└── LICENSE
```

## Getting Started

Requirements: Python 3.10+ (Windows / macOS / Linux) and internet access.

```bash
pip install -r requirements.txt
python -m playwright install chromium
```

Official API keys are optional; without them the tool falls back to browser search:

```
# copy config.example.json to config.json, then fill in amap_key / baidu_ak
```

Typical usage:

```bash
# 1) search a restaurant and list candidates
python main.py search --source amap --keyword "楼外楼 杭州" --city-code 330100 --headed

# 2) fetch reviews for a specific store (--pages controls pagination)
python main.py reviews --source amap --poi-id B023B09325 --pages 10 --headed

# 3) one-shot: search -> pick -> fetch
python main.py run --source amap --keyword "店名 城市" --city-code 330100 --headed

# 4) Meituan Takeaway H5 (search follows the account's current delivery location)
python main.py search --source meituan --keyword "麦当劳 珠海唐家湾" --headed
python main.py run --source meituan --keyword "麦当劳 珠海唐家湾" --headed
python main.py reviews --source meituan --poi-id V_juOewgOpJVJQs8hGn55AI --headed

# Baidu browser search no longer needs --city-code
python main.py search --source baidu --keyword "麦当劳 珠海唐家湾" --headed
```

Note: `--headed` opens a visible browser window so that a CAPTCHA/slider can be completed manually when a platform requires it; the verified session is stored in `browser-profile/` and reused afterwards. The first Meituan run also uses this window to log in and switch the H5 delivery address.

To run the backend and the local control panel:

```bash
# preferred on Windows: starts backend/panel if their ports are free and opens the dashboard
start_all.bat

# or manually
python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
python -m uvicorn admin.server:app --host 127.0.0.1 --port 8765
```

Then open `http://127.0.0.1:8000/web/analysis.html` or `/docs`; the dashboard is
`http://127.0.0.1:8765`. `jobs-demo.html` continues to list and cancel owned jobs.
Browser pages use an anonymous cookie and CSRF token, handled by `web/api.js`.
The control panel is local-only and requires `DINELENS_ADMIN_TOKEN`.

## Roadmap

- **Phase 1 — Data pipeline** (done): AMap, Baidu and Meituan sources, collection, de-duplication, export.
- **Phase 2 — Analysis engine**: rules-first screening with optional Ollama for `uncertain` reviews, constrained source quotations, Phase 1 hybrid observation signals (`hybrid_analysis`, `mode=observe`, optional `--embedding-model`), and real-model regression tests. Public sentiment benchmark results are recorded in `docs/validation/`; screening quality evaluation still awaits independently annotated reviews.
- **Phase 3 — Scoring & report**: weighted scoring, uncertainty bounds and explainable report pages implemented.
- **Phase 4 — Web application**: persistent jobs, three-stage cancellation, private history, controlled sharing, and a standalone error-recovery page (`web/guangxiang/analysis.html`) integrated. Live source verification, production deployment and independent screening evaluation remain team integration work.
- **Phase 5 — Local operations**: local-only control panel with backend/frontend/tunnel/Pages/LLM/database status, tunnel controls and guard mode, frontend deploy preview/confirm, rotating backend/admin logs, tunnel-log viewing, and the optional LLM switch. Supervised one-click backend start/stop and online job retry/diagnostics are the next admin-panel steps.

## Data & Compliance

- Collected data (which contains personal information such as review authors) is deliberately **not** committed to this repository; runtime output, browser profiles and local configuration are git-ignored.
- The tool is intended for personal use with low-frequency collection. Its analysis CLI can process the normalized JSONL files produced by the collectors.
- Anyone reusing this code is responsible for complying with the terms of the data sources and applicable laws.

## License

GPL-3.0 — see [LICENSE](LICENSE).

Built with open-source components including [Playwright](https://playwright.dev), [cloudflared](https://developers.cloudflare.com/cloudflare-one/), VADER, and configurable local models through Ollama.
