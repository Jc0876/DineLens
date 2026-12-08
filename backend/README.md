# DineLens 后端与分析

后端在原有单 worker、`/jobs` 和三阶段取消接口上接入真实采集、评论分析、持久化报告、匿名历史与受控分享。`backend.app:app` 使用实际流水线。`JobManager` 原有定时构造方式继续支持既有取消测试。

## 启动

在仓库根目录使用 Python 3.10 或更高版本运行。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m backend.manage migrate
.\.venv\Scripts\python.exe -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
```

打开 `http://127.0.0.1:8000/web/analysis.html` 搜索餐厅、确认分店并创建分析。`/docs` 提供 OpenAPI 文档。服务启动会自动应用数据库迁移，显式 `migrate` 命令用于预先检查数据库。

Linux 与 macOS 可使用 `.venv/bin/python`。实际采集还需要执行 `python -m playwright install chromium`，或安装系统 Edge/Chrome。运行时保持一个 uvicorn worker，同一数据库的第二个 worker 会被进程锁拒绝。

`.env.example` 提供配置参考，配置通过环境变量读取。PowerShell 使用 `$env:变量名='值'`，Bash 使用 `export 变量名='值'`。

## 数据来源与输入

搜索复用 `main.search`、AMap/Baidu 官方元数据查询、浏览器搜索和美团外卖 H5。高德地图脚本未加载出候选时，使用同一浏览器会话查询地点接口，并保留验证码处理。百度浏览器搜索使用首页搜索框并捕获 `qt=spot`/`qt=s` 响应，评论优先请求 `ugcapi.baidu.com/richindex/2/comment`。美团通过 `fetchers.meituan.search_meituan` 解析 `openh5/search/globalpage`，采集复用 `fetchers.meituan.fetch_meituan`（`openh5/poi/comments`）。新增的 `cancel_check` 参数为可选参数，原有 CLI 调用继续有效。

首选来源不可用或返回空结果时，可在安全匹配店名和城市后按美团、高德、百度顺序自动回退；取消异常立即中止，不回退。替代来源成功时报告写入 `sources`、`failed_sources` 和 `DATA_INCOMPLETE` 警告。成功采集按来源与门店缓存 30 天，报告记录 `collected_at` 与 `cache_reused`。只读分享仅返回短引用，不包含 `full_text`。

规范化输入保持现有 `source / store / poi_id / author / rating / date / content / url / raw` 字段。数字评分字符串会被解析。AMap/Baidu/Meituan 按 1 至 5 分处理，其他来源需声明 `rating_min=1`、`rating_max=5`。无效或缺失评分单独排除，评论文本仍可参与摘要。来源或 `poi_id` 不匹配的记录会被拒收。美团主键支持 `wm_comment_id`，百度支持 `cmt_id` / `uniqkey`。

API 搜索要求餐厅名称和城市。百度浏览器搜索不再要求 `city_code`（首页搜索框会拼接城市和关键词；传入时仍继续透传），高德可使用 `330100`。美团外卖搜索基于账号当前定位的周边范围，换城市需先在 H5 里切换收货地址。搜索结果保存在数据库中，创建任务使用服务器返回的 `branch_id` 并明确确认。

平台要求登录时，先使用原有 CLI 在可见浏览器中完成验证。

```powershell
python main.py reviews --source amap --poi-id B023B09325 --headed
python main.py reviews --source meituan --poi-id V_juOewgOpJVJQs8hGn55AI --headed
```

后台默认复用仓库的 `browser-profile/`，也可设置 `DINELENS_BROWSER_PROFILE`。浏览器搜索与后台采集通过进程内按目录隔离的互斥锁串行访问同一 profile，避免 Chromium `user_data_dir` 锁冲突（搜店等待超时会提示稍后重试，采集等待期间仍响应取消）。本机验证使用 `var/validation/probe-profile`，可将该目录的绝对路径配置为 `DINELENS_BROWSER_PROFILE` 复用已完成的登录与验证。后台遇到验证、来源故障或无可用评论时进入 `needs_operator`，页面显示处理原因。每次默认最多处理 200 条采集结果，可通过 `DINELENS_MAX_REVIEWS` 调整（合法范围 `1..1000`，非法值回退 200）；临时浏览器响应文件在采集结束时清理。

既有 `out/.../reviews.jsonl` 可以通过分析 CLI 处理（可选 `--embedding-model` 启用本地向量模型参与相似度观察分析）。

```powershell
python -m backend.manage analyse out/example/reviews.jsonl --source amap --poi-id B023B09325 --store 楼外楼 --city 杭州 --output out/example/report.json
python -m backend.manage analyse out/meituan/reviews.jsonl --source meituan --poi-id V_juOewgOpJVJQs8hGn55AI --store 麦当劳 --city 珠海 --output out/example/meituan-report.json
```

## 分析与评分

默认 `DINELENS_ANALYSIS_MODE=rules` 使用明确的促销模式筛查、英文 VADER 和中文领域词典（支持常见否定结构与原文精确偏移），覆盖 6 个方面（`food` / `service` / `price` / `atmosphere` / `hygiene` / `queue`，其余归 `other`）。每条保留评论可包含多个方面及混合情感。摘要仅抽取实际文本，优先选择 8–40 字有信息量的原句、硬上限 120 字符，每段引用返回评论标识、Unicode 码点位置与完整评论原文 `full_text`（供报告页折叠查看，证据到期后 `quote` 与 `full_text` 同步置空）。报告展示数量、筛查原因与 `removal_summary`、评分资格、分布、原文引用、采集时间 `collected_at`、数据来源 `sources`、数据哈希及算法版本；私有报告另附第一阶段混合分析观察字段 `hybrid_analysis`（`review_signals.py` / `review_similarity.py` / `review_anomalies.py`，当前为 `mode=observe`，不改变自动决策与评分资格，详见 `docs/hybrid_review_analysis_phase1.md`）。

设置以下变量可以使用本地 Ollama 模型。模型须事先安装，模型名可替换为团队实际选定的名称。

```powershell
$env:DINELENS_ANALYSIS_MODE='ollama'
$env:DINELENS_OLLAMA_MODEL='qwen2.5:3b'
$env:DINELENS_OLLAMA_URL='http://127.0.0.1:11434'
```

两种模式复用明确促销模式的保守筛查。Ollama 负责保留评论的方面与情感，以及 `uncertain` 评论的二阶段复核（模型版本 `aspects_v6_rules_v2`），使用 `/api/chat` 返回 JSON Schema 结构化结果。筛查理由通过枚举严格限定为 `PROMOTIONAL_REVIEW_OFFER` / `SPAM_OR_IRRELEVANT` / `ORGANIZED_FAKE` / `MODEL_FLAGGED`，保留评论强制清空 `reasons`，避免误标真实差评与平台快捷好评。模型返回的引用编号通过 schema 枚举限制为候选原文片段，后端按编号还原引用并逐字校验。格式或引用错误会提示模型修正一次，再次失败时任务进入失败状态。单次调用超时为 60 秒，取消在当前评论处理后的检查点生效。[Ollama 接口说明](https://docs.ollama.com/api/chat)

本机验证使用项目内的 Windows 便携运行时及模型目录，服务监听 `127.0.0.1:11435`。RTX 4060 通过 Vulkan 执行推理。重新启动该运行时可使用以下命令，随后在另一个终端设置上述 DineLens 变量，将 URL 改为 `http://127.0.0.1:11435`。

```powershell
$env:OLLAMA_HOST='127.0.0.1:11435'
$env:OLLAMA_MODELS=(Join-Path (Get-Location) 'var\ollama-models')
$env:OLLAMA_NO_CLOUD='1'
$env:OLLAMA_VULKAN='1'
$env:OLLAMA_CONTEXT_LENGTH='4096'
.\var\ollama-runtime\bin\ollama.exe serve
```

其他机器可下载官方 Windows 便携 ZIP 并解压至 `var/ollama-runtime/bin`，或使用已安装的 Ollama。在服务启动后，使用同一 `OLLAMA_HOST` 执行 `ollama pull qwen2.5:3b`。项目运行数据由 `.gitignore` 排除。[Windows 运行说明](https://docs.ollama.com/windows)

默认评分方法 `bayesian_time_v1` 使用 3.5 的参考均值、10 的参考强度及 180 天时间半衰期。缺少可用日期的评论不计入综合评分与评分分布，单独计入 `missing_dates` 并输出 `MISSING_REVIEW_DATES` 警告（`rating_reason="NO_USABLE_DATE"`）；未来日期年龄按 0 处理；非空但非法/越界/未知量表的评分单独计入 `invalid_ratings`。当去重后超过 50% 的评论被标记或排除时，报告追加 `HIGH_REMOVAL_RATE` 警告。报告返回这些参数、原始均值、有效数量和时间权重总量。`DINELENS_SCORE_METHOD` 还支持 `mean_v1` 和 `bayesian_v1`，可用于对照评估。参数为当前实现默认值，仍需团队用开发数据校准。

有效数字评分为 0 时综合分为 `null`，1 至 4 条提示样本少，至少 5 条标为 `adequate`。报告还单独给出已分类正负面评论中负面比例的 95% Wilson 区间。混合及未知情感单独保留。

## 规则筛查与 LLM 开关

实现位于 `backend/analysis.py`、`backend/local_model.py`、`backend/screening.py` 和 `backend/settings.py`；`backend/pipeline.py` 在每个任务启动时读取当前开关。

规则筛查始终开启。每条评论先经过规则层，结果只有三种：

- `retained`：规则能明确保留；
- `flagged`：规则能明确标记（促销/代刷评论等）；
- `uncertain`：规则无法确定情感或方面，或命中 `SUSPICIOUS_PROMOTION` 预路由。

`SUSPICIOUS_PROMOTION` 只在一句话里同时出现“写/代写/刷/招 + 好评/评论/评价”和“微信/联系/返现/下单”等邀约词时触发；单纯抱怨“怀疑这家店刷好评”不会被这条规则带走。

`uncertain` 评论的处理方式：

- LLM 开关打开：交给本地模型判断 `retained` / `flagged`，保留的评论再抽取方面与原文片段；
- LLM 开关关闭，或模型不可用：默认策略 `exclude` 将这些评论排除出评分、摘要和最终报告，计数写入 `counts.uncertain`，报告带 `UNCERTAIN_REVIEWS_EXCLUDED` 警告；若设置 `llm_fallback_policy=retain_with_warning`，则保留为 `retained` 并追加 `LLM_FALLBACK_RETAINED` 警告；
- 模型调用失败会打开本轮任务的熔断，后续 `uncertain` 评论直接排除，不重复等待超时。

开关、`llm_num_ctx`、`llm_num_predict` 与 `llm_fallback_policy` 保存在 `var/settings.json`（可用 `DINELENS_SETTINGS_PATH` 修改），启动时读取；环境变量 `DINELENS_OLLAMA_NUM_CTX`、`DINELENS_OLLAMA_NUM_PREDICT`、`DINELENS_LLM_FALLBACK_POLICY` 只作为默认值。规则模式不需要 Ollama。后台面板可通过以下接口读写：

```text
GET /settings
PUT /settings
X-Admin-Token: <DINELENS_ADMIN_TOKEN>
```

`PUT` 示例：

```json
{"llm_enabled": true, "llm_model": "qwen2.5:3b", "llm_url": "http://127.0.0.1:11434"}
```

`DINELENS_ADMIN_TOKEN` 未配置时，两个接口返回 403；带有 `CF-Connecting-IP` 的公网隧道请求也会被直接拒绝（仅允许本地调用）。`DINELENS_LLM_ENABLED=true` 或旧的 `DINELENS_ANALYSIS_MODE=ollama` 只作为**默认值**；如果 `settings.json` 已存在，以文件为准。开关按任务启动时读取，修改后对之后创建的任务生效。

`GET/PUT /settings` 还支持 `score_method`、`share_days`、`raw_days`、`report_days`、`cache_days`、`allowed_origins`、`cookie_secure` 和 `web_url`。`score_method` 在下一个任务启动时读取，修改后无需重启；保留期限、允许来源、Cookie 和分享根 URL 在 `Storage` / CORS / 会话初始化时读取，需重启后端。响应包含 `restart_required`、`pending_restart_fields` 与 `restart_required_fields`，面板据此明确提示待重启字段。

## 本地控制面板与日志

`admin/` 是只监听 `127.0.0.1:8765` 的本地控制面板，不通过公网后端暴露。双击根目录的 `start_all.bat` 会在 8000/8765 端口空闲时启动后端和面板，并用 Edge app 模式打开面板。面板需要 `DINELENS_ADMIN_TOKEN`，同时用于后端的 `/settings`。

面板提供：

- 后端、本地 `/web/analysis.html`、Cloudflare Tunnel、Pages、LLM、SQLite 和 Git 状态；
- LLM 开关/模型/URL/生成参数/降级策略的保存与真实 screening 测试；
- 模型预设与一键基准测试（筛查/方面样本、延迟、JSON 失败率）；
- 单任务 `llm_enabled` 覆盖用于 A/B 对照；
- 隧道启停/重启/守护模式、档案与端口切换、本地服务启停及前端部署预览/确认；
- 后端、隧道、Admin 日志查看和最近失败任务。

后端自身的控制/日志接口：

- `GET /status`：版本、worker、队列和任务计数，不包含所有者数据；
- 日志默认写入 `var/logs/backend.log`，可用 `DINELENS_LOG_DIR` 修改；后端和 Admin 日志使用 `backend/logging_setup.py` 的 5MB × 3 轮转；
- 隧道日志仍在 `tools/tunnel.log`。

面板的启动、权限、配置和后续计划见 [`admin/README.md`](../admin/README.md)。日志目录 `var/` 已被 Git 忽略。

## 会话与权限

匿名用户先调用 `POST /owner-session`。服务器设置 HttpOnly、SameSite Cookie，并返回 CSRF token。所有者写操作带 `Origin` 和 `X-CSRF-Token`，私有资源按 Cookie 中的随机凭证隔离。数据库保存凭证哈希。

`web/api.js` 自动处理会话和 CSRF。原有任务列表页面已接入该客户端。页面可从本地 `/web/` 或 Cloudflare Pages 打开。已有 API 客户端需要增加匿名会话与 CSRF 交接。

清除浏览器数据会丢失本地凭证，服务器记录和既有分享按各自规则保留。主动删除历史会立即关闭报告访问、删除其原文证据并撤销关联分享。跨设备找回匿名凭证尚无产品入口。

生产环境将 `DINELENS_ORIGINS` 设置为实际 Pages HTTPS 域名，并设置 `DINELENS_COOKIE_SECURE=true`。`DINELENS_WEB_URL` 可明确指定分享页面所在的根 URL。代理继续将浏览器的 `/api/jobs` 转到后端 `/jobs`。

## API

| 方法 | 路径 | 成功状态 | 用途 |
| --- | --- | --- | --- |
| GET | `/` | 200 | 健康检查 |
| GET | `/status` | 200 | worker、队列和任务计数（本地面板/监控用） |
| GET | `/settings` | 200 | 读取 LLM、评分、保留与来源配置及待重启字段（需 admin token，仅本地访问） |
| PUT | `/settings` | 200 | 部分更新设置（需 admin token，仅本地访问）；`score_method` 对新任务热生效，其余字段需重启 |
| POST GET | `/owner-session` | 201 或 200 | 建立或读取匿名会话 |
| GET | `/branches?q=名称&city=城市&source=amap` | 200 | 搜索分店，`source` 支持 `amap`/`baidu`/`meituan`，可附 `city_code`（需匿名会话，每分钟限流 20 次） |
| POST | `/jobs` | 201 | 创建任务，可带 `Idempotency-Key` |
| GET | `/jobs` | 200 | 当前所有者的任务列表 |
| GET | `/jobs/{id}` | 200 | 查询任务与已有结果 |
| POST | `/jobs/{id}/cancel` | 200 | 请求取消 |
| POST | `/admin/jobs/{id}/retry` | 200 | 带原因重试 failed/needs_operator 任务（需 admin token，仅本地访问） |
| GET | `/admin/jobs/{id}/events` | 200 | 读取单任务阶段事件时间线（需 admin token，仅本地访问） |
| GET | `/reports/{id}` | 200 | 所有者读取报告 |
| GET | `/history?limit=20&offset=0` | 200 | 历史列表和 `next_offset` |
| GET | `/notifications?limit=20&offset=0` | 200 | 报告通知、未读数和 `next_offset` |
| POST | `/notifications/{id}/read` | 204 | 幂等标记已读 |
| DELETE | `/history/{id}` | 204 | 删除历史并关闭访问 |
| POST GET | `/reports/{id}/shares` | 201 或 200 | 创建或列出分享 |
| DELETE | `/shares/{id}` | 204 | 撤销分享 |
| GET | `/shared-report` | 200 | 用 Bearer 分享令牌只读查看 |

创建任务示例包含 `store`、`branch_id` 和 `branch_confirmed=true`。仅含 `store` 的旧请求仍可创建任务，随后因缺少已确认分店进入 `needs_operator`。响应继续保留 `id/store/state/cancel_requested/progress/error/report/created_at/started_at/finished_at`，并增加 `branch` 和 `report_id`。

幂等键在同一匿名所有者下唯一，相同内容返回同一任务，不同内容返回 409。键保留至任务元数据清理。`Location` 返回相对路径 `jobs/{id}`，适配直连和 Pages 前缀。状态轮询只读取结果。

分享创建接口返回绝对 `share_url`、`share_id` 和到期时间。令牌位于 URL fragment，页面通过 Authorization 头读取报告。分享列表只返回元数据。公共响应采用字段白名单（包含 `collected_at`、`sources` 与摘要 `full_text`），筛查明细与所有者管理信息保留在私有接口。`/reports/*`、`/shared-report` 与 `/web/report.html` 均返回 `X-Robots-Tag: noindex, nofollow` 响应头，防止搜索引擎收录私有或分享报告。

分析页面每 10 秒轮询站内报告通知，切回页面时立即刷新，并支持点击开启可选的浏览器桌面提醒（Browser `Notification` API，按 `report_id` 去重，拒绝或不支持时自动降级为纯站内通知）。通知按匿名所有者隔离，支持已读状态和分页。读取通知时从已提交报告补齐缺失事件，每份报告唯一一条。通知写入在独立事务中执行，失败后下一次轮询重试，已完成的报告保持可读。删除历史会同时移除通知，报告过期后通知停止展示。

常见错误为 401 会话缺失或过期、403 来源/CSRF/本地管理校验失败、404 资源不可访问、409 幂等或终态冲突、422 输入无效、429 会话创建或分店搜索频率过高（隧道转发场景按 `CF-Connecting-IP` 分桶）、503 搜索来源不可用。

## 持久化 取消与维护

SQLite 文件默认位于 `var/dinelens.sqlite3`。迁移版本记录在 `schema_versions`，初始结构位于 `backend/migrations/001_initial.sql`，版本 2 的通知结构位于 `002_notifications.sql`，版本 3 的同门店采集缓存位于 `003_branch_cache.sql`，版本 4 的任务事件时间线位于 `004_job_events.sql`。迁移器按 `schema_versions` 中缺失的版本逐条重放，旧数据库启动时自动升级，已有报告会在首次通知轮询时补齐事件。

任务、报告及历史通过同一事务提交，原文证据独立存储。取消与结果提交由现有 manager 锁串行化。进程重启后排队及未完成任务重新排队，已收集且未过期的检查点可复用，完成报告保持可读。单 worker 进程锁防止多实例写入同一数据库。

默认期限为分享 30 天、原文与检查点 90 天、报告 365 天，可分别配置 `DINELENS_SHARE_DAYS`、`DINELENS_RAW_DAYS`、`DINELENS_REPORT_DAYS`，也可通过 `PUT /settings` 写入 `settings.json`。同门店采集缓存默认 30 天，由 `DINELENS_CACHE_DAYS` 控制（0 关闭，实际不超过 `raw_days`）。允许来源、HTTPS Cookie 和分享根 URL 分别由 `DINELENS_ORIGINS`、`DINELENS_COOKIE_SECURE`、`DINELENS_WEB_URL` 配置；未设置 Cookie 开关时，只要任一允许来源是 HTTPS 就默认启用。保留与来源配置在启动时读取，修改后需重启。服务启动、任务完成以及空闲时每分钟执行清理，也可手动运行。

```powershell
python -m backend.manage cleanup
```

运营者修正来源或模型问题后，停止服务，再将失败或待人工处理的任务重新排队，随后重启服务。操作通过本机命令行权限执行，原因写入任务记录。

```powershell
python -m backend.manage retry JOB_ID --reason "已完成来源验证"
```

## 验证

```powershell
# default: 152 passed, 24 skipped (browser and live model/embedding tests are opt-in)
python -m pytest -q

# browser E2E (including standalone recovery page in web/guangxiang/)
$env:DINELENS_BROWSER_TESTS='1'
$env:DINELENS_BROWSER_CHANNEL='msedge'
python -m pytest backend/test_browser.py backend/test_guangxiang_frontend.py -q

# real local Ollama regression
$env:DINELENS_OLLAMA_TESTS='1'
$env:DINELENS_OLLAMA_MODEL='qwen2.5:7b'
$env:DINELENS_OLLAMA_URL='http://127.0.0.1:11434'
python -m pytest backend/test_local_model_live.py -q
```

默认测试不会启动浏览器或调用本机模型，因此跳过 24 项（22 个浏览器 E2E 测试 + 1 个本地 Ollama 实时测试 + 1 个本地 embedding 模型测试）；当前默认测试为 184 passed、24 skipped、44 subtests passed；开启 `DINELENS_BROWSER_TESTS=1` 后按本机浏览器环境运行完整 E2E；单独开启 `DINELENS_OLLAMA_TESTS=1` 使用本机 `qwen2.5:7b` 可全绿通过（1 passed + 6 subtests）。浏览器测试使用真实页面、API、分析和数据库，并在采集边界注入固定样本。可选择 `chrome` 或安装 Playwright Chromium 后调整测试启动通道。测试、算法指标及真实来源检查记录位于 `docs/personal_delivery.md`、`docs/hybrid_review_analysis_phase1.md` 和 `docs/validation/`。
