const $ = (id) => document.getElementById(id);
let token = sessionStorage.getItem("dinelens-admin-token") || "";
let presetData = {};
let statusTimer = null;
let logTimer = null;
let logSource = "backend";
let logLines = 300;
let logAuto = true;
let logPayload = null;
let statusBusy = false;
let logBusy = false;
let tunnelControl = null;
let tunnelActionTimer = null;
let backendBusy = false;

function toast(text, error = false) {
  const node = $("toast");
  node.textContent = text;
  node.className = error ? "toast error" : "toast";
  node.hidden = false;
  clearTimeout(node._timer);
  node._timer = setTimeout(() => { node.hidden = true; }, 4200);
}

function showToken(message = "") {
  $("token-modal").hidden = false;
  $("token-error").textContent = message;
  $("token-input").focus();
}

function clearTimers() {
  if (statusTimer) clearInterval(statusTimer);
  if (logTimer) clearInterval(logTimer);
  statusTimer = null;
  logTimer = null;
}

async function api(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (token) headers["X-Admin-Token"] = token;
  const response = await fetch(path, { ...options, headers, cache: "no-store" });
  let data = null;
  if (response.status !== 204) {
    const text = await response.text();
    try { data = text ? JSON.parse(text) : null; } catch { data = { detail: text }; }
  }
  if (response.status === 401 || response.status === 403 || response.status === 503) {
    token = "";
    sessionStorage.removeItem("dinelens-admin-token");
    showToken(data?.detail || "Token 不正确。");
    throw new Error(data?.detail || "未授权");
  }
  if (!response.ok) {
    throw new Error(data?.detail || ("HTTP " + response.status));
  }
  return data;
}

function fmtBytes(value) {
  if (value === null || value === undefined) return "--";
  if (value < 1024) return value + " B";
  if (value < 1024 * 1024) return (value / 1024).toFixed(1) + " KB";
  return (value / 1024 / 1024).toFixed(1) + " MB";
}

function card(title, tone, value, lines = [], actions = []) {
  const node = document.createElement("article");
  node.className = "card " + tone;
  const head = document.createElement("div");
  head.className = "card-title";
  const h = document.createElement("h3");
  h.textContent = title;
  const dot = document.createElement("span");
  dot.className = "dot " + tone;
  head.append(h, dot);
  node.append(head);

  const valueNode = document.createElement("div");
  valueNode.className = "card-value";
  valueNode.textContent = value;
  node.append(valueNode);

  if (lines.length) {
    const detail = document.createElement("div");
    detail.className = "card-detail";
    for (const line of lines) {
      const p = document.createElement("div");
      p.textContent = line;
      detail.append(p);
    }
    node.append(detail);
  }

  if (actions.length) {
    const row = document.createElement("div");
    row.className = "card-actions";
    for (const action of actions) {
      if (action.href) {
        const a = document.createElement("a");
        a.className = "button-link";
        a.href = action.href;
        a.target = "_blank";
        a.rel = "noopener";
        a.textContent = action.label;
        row.append(a);
      } else {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "ghost";
        b.textContent = action.label;
        b.addEventListener("click", action.onClick);
        row.append(b);
      }
    }
    node.append(row);
  }
  return node;
}

function renderStatus(data) {
  const grid = $("status-grid");
  const base = data.backend_url || "http://127.0.0.1:8000";
  grid.replaceChildren();

  const backend = data.backend || {};
  grid.append(card(
    "Backend",
    backend.online ? "ok" : "err",
    backend.online ? ("v" + (backend.version || "?")) : "离线",
    [
      backend.online
        ? (backend.worker_alive === null
            ? "worker: 需重启后端启用 /status"
            : "worker: " + (backend.worker_alive ? "alive" : "stopped") + " · queue: " + (backend.queue_size ?? "-"))
        : "启动 start_all.bat 或 uvicorn 后刷新",
      backend.online
        ? ("jobs: " + (Object.entries(backend.jobs || {}).map(([k, v]) => k + " " + v).join(", ") || "暂无任务"))
        : (backend.error || ""),
    ],
    [{ label: "打开分析页", href: base + "/web/analysis.html" }]
  ));

  const web = data.local_web || {};
  grid.append(card(
    "本地前端",
    web.online ? "ok" : "err",
    web.online ? ("HTTP " + web.status) : "不可达",
    [
      web.seconds !== null && web.seconds !== undefined ? "延迟 " + web.seconds + "s" : (web.error || ""),
      base + "/web/analysis.html",
    ],
    [{ label: "打开", href: base + "/web/analysis.html" }]
  ));

  const tunnel = data.tunnel || {};
  const tunnelTone = tunnel.running ? (tunnel.listening ? "ok" : "warn") : "err";
  grid.append(card(
    "Cloudflare Tunnel",
    tunnelTone,
    tunnel.running ? (tunnel.listening ? "运行中" : "运行中，端口未监听") : "未运行",
    [
      tunnel.profile ? (tunnel.profile + " → " + (tunnel.hostname || "-") + " → localhost:" + (tunnel.port || "-")) : "未配置 profile",
      tunnel.running ? "PID " + (tunnel.pids || []).join(", ") : (tunnel.error || ""),
      tunnel.cloudflared ? "cloudflared 已安装" : "cloudflared 未找到",
    ],
    [
      ...(tunnel.public_url ? [{ label: "打开公网地址", href: tunnel.public_url }] : []),
      { label: "公网自检", onClick: testTunnel },
    ]
  ));

  const pages = data.pages || {};
  grid.append(card(
    "Cloudflare Pages",
    pages.configured ? (pages.online ? "ok" : "warn") : "warn",
    pages.configured ? (pages.online ? "在线" : "不可达") : "未配置",
    [
      pages.url || "在 tools/deploy.json 配置 pages_url",
      pages.seconds !== null && pages.seconds !== undefined ? "HTTP " + pages.status + " · " + pages.seconds + "s" : (pages.error || ""),
    ],
    pages.url ? [{ label: "打开 Pages", href: pages.url }] : []
  ));

  const llm = data.llm || {};
  const llmTone = llm.enabled ? (llm.online && llm.model_present ? "ok" : "warn") : "warn";
  grid.append(card(
    "LLM",
    llmTone,
    llm.enabled ? (llm.model || "已启用") : "规则模式",
    [
      llm.enabled ? ("Ollama " + (llm.online ? "在线" : "离线") + " · 模型 " + (llm.model_present ? "存在" : "未找到") + (llm.loaded ? " · 已加载" : "")) : "不确定评论会被排除",
      llm.model || "",
    ],
    [{ label: "配置 LLM", onClick: () => document.getElementById("settings-panel").scrollIntoView({ behavior: "smooth" }) }]
  ));

  const db = data.db || {};
  const counts = db.counts || {};
  grid.append(card(
    "数据库 / 任务",
    db.available ? "ok" : "err",
    db.available ? ((counts.done || 0) + " done") : "无数据库",
    [
      db.available ? "schema v" + (db.schema ?? "?") + " · " + fmtBytes(db.size) : (db.error || ""),
      Object.entries(counts).map(([k, v]) => k + " " + v).join(" · ") || "暂无任务",
    ]
  ));

  const git = data.git || {};
  grid.append(card(
    "Git",
    git.error ? "warn" : (git.dirty ? "warn" : "ok"),
    git.branch || "unknown",
    [
      "commit " + (git.commit || "-"),
      git.dirty ? "工作区有未提交改动" : "工作区干净",
    ]
  ));

  const deployMeta = $("deploy-meta");
  if (deployMeta) {
    const pages = data.pages || {};
    const git = data.git || {};
    deployMeta.textContent = "Pages " + (pages.url || "未配置") + " · " + (git.branch || "-") +
      " @ " + (git.commit || "-") + (git.dirty ? " · 有未提交改动" : " · 工作区干净");
  }

  $("last-refresh").textContent = "刷新 " + new Date().toLocaleTimeString();
}

async function loadStatus() {
  if (statusBusy || !token) return;
  statusBusy = true;
  try {
    renderStatus(await api("/api/status"));
  } catch (error) {
    toast(error.message, true);
  } finally {
    statusBusy = false;
  }
}

async function loadBackendControl() {
  const status = $("backend-supervisor-status");
  const state = $("backend-state");
  const warning = $("backend-warning");
  try {
    const data = await api("/api/backend/status");
    const online = Boolean(data.supervisor_online);
    status.textContent = online ? "supervisor 在线" : "supervisor 离线";
    if (!online) {
      state.textContent = "Supervisor 未启动：" + (data.error || "127.0.0.1:8766 不可达");
    } else {
      const labels = { running: "运行中", starting: "启动中", stopped: "已停止",
        crashed: "已崩溃", failed: "启动失败", unhealthy: "进程未就绪", stop_timeout: "停止超时" };
      state.textContent = (labels[data.state] || data.state) +
        (data.pid ? " · PID " + data.pid : "") + " · 端口 " + data.port +
        " · 崩溃 " + data.crash_count + " 次" +
        (data.last_exit_code !== null && data.last_exit_code !== undefined ? "（最近退出码 " + data.last_exit_code + "）" : "");
      $("backend-guard").textContent = data.guard ? "关闭崩溃守护" : "开启崩溃守护";
    }
    warning.hidden = !(online && data.state === "stop_timeout");
    if (!warning.hidden) $("backend-warning-text").textContent = "优雅停止超时。确认后端已保存检查点后，可执行强制停止。";
    for (const id of ["backend-start", "backend-stop", "backend-drain-stop", "backend-restart", "backend-guard"]) {
      $(id).disabled = backendBusy || !online;
    }
    $("backend-force-stop").disabled = backendBusy || !online;
  } catch (error) {
    status.textContent = "supervisor 状态读取失败";
    state.textContent = error.message;
    warning.hidden = true;
  }
}

async function backendAction(path, payload, label) {
  if (backendBusy) return;
  backendBusy = true;
  await loadBackendControl();
  try {
    const data = await api(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload || {}),
    });
    if (data.state === "stop_timeout" || data.state === "port_occupied" || data.ok === false) {
      toast(data.message || data.error || (label + "失败"), true);
    } else {
      toast(label + "完成。");
    }
  } catch (error) {
    toast(error.message, true);
  } finally {
    backendBusy = false;
    await loadBackendControl();
    await loadStatus();
  }
}

async function loadSettings() {
  try {
    const data = await api("/api/settings");
    $("llm-enabled").checked = Boolean(data.llm_enabled);
    $("llm-model").value = data.llm_model || "";
    $("llm-url").value = data.llm_url || "";
    $("llm-num-ctx").value = data.llm_num_ctx ?? 8192;
    $("llm-num-predict").value = data.llm_num_predict ?? 768;
    $("llm-fallback-policy").value = data.llm_fallback_policy || "exclude";
    $("score-method").value = data.score_method || "bayesian_time_v1";
    $("share-days").value = data.share_days ?? 30;
    $("raw-days").value = data.raw_days ?? 90;
    $("report-days").value = data.report_days ?? 365;
    $("cache-days").value = data.cache_days ?? 30;
    $("allowed-origins").value = data.allowed_origins || "";
    $("cookie-secure").checked = Boolean(data.cookie_secure);
    $("web-url").value = data.web_url || "";
    const sourceText = data.source === "backend"
      ? "来源：运行中的后端"
      : "来源：本地 settings 文件（" + (data.backend_error || "后端离线") + "）";
    $("settings-source").textContent = sourceText;
    $("policy-source").textContent = sourceText;
    renderPolicyRestart(data);
  } catch (error) {
    toast(error.message, true);
  }
}

const RESTART_FIELD_LABELS = {
  share_days: "分享有效期",
  raw_days: "原始评论保留",
  report_days: "报告保留",
  cache_days: "同门店缓存",
  allowed_origins: "允许来源",
  cookie_secure: "HTTPS Cookie",
  web_url: "分享根 URL",
};

function renderPolicyRestart(data) {
  const banner = $("policy-restart-banner");
  const fields = data.pending_restart_fields || [];
  if (!data.restart_required || !fields.length) {
    banner.hidden = true;
    return;
  }
  const labels = fields.map(field => RESTART_FIELD_LABELS[field] || field);
  $("policy-restart-text").textContent =
    "以下配置已保存，但需重启后端后生效：" + labels.join("、");
  banner.hidden = false;
}

async function loadPresets() {
  try {
    const data = await api("/api/llm/presets");
    const select = $("llm-preset");
    select.replaceChildren();
    presetData = {};
    for (const preset of data.items || []) {
      presetData[preset.id] = preset.settings || {};
      const option = document.createElement("option");
      option.value = preset.id;
      option.textContent = preset.name;
      option.title = preset.description || "";
      select.append(option);
    }
  } catch {
    /* presets are optional; manual settings still work */
  }
}

function applyLLMPreset() {
  const select = $("llm-preset");
  const preset = [...select.options].find(option => option.value === select.value);
  if (!preset) return;
  const data = presetData[preset.value];
  if (!data) return;
  $("llm-enabled").checked = Boolean(data.llm_enabled);
  if (data.llm_model) $("llm-model").value = data.llm_model;
  if (data.llm_num_ctx) $("llm-num-ctx").value = data.llm_num_ctx;
  if (data.llm_num_predict) $("llm-num-predict").value = data.llm_num_predict;
  toast("已填入预设：" + preset.textContent + "。点击保存设置后生效。");
}

async function loadModels() {
  try {
    const data = await api("/api/llm/models");
    const list = $("model-list");
    list.replaceChildren();
    for (const model of data.models || []) {
      const option = document.createElement("option");
      option.value = model.name;
      option.label = [model.parameter_size, model.quantization].filter(Boolean).join(" · ");
      list.append(option);
    }
  } catch {
    /* the test button still gives a useful error */
  }
}

async function saveSettings(event) {
  event.preventDefault();
  const button = event.submitter || event.target.querySelector("button[type=submit]");
  if (button) button.disabled = true;
  try {
    await api("/api/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        llm_enabled: $("llm-enabled").checked,
        llm_model: $("llm-model").value.trim(),
        llm_url: $("llm-url").value.trim(),
        llm_num_ctx: Number($("llm-num-ctx").value),
        llm_num_predict: Number($("llm-num-predict").value),
        llm_fallback_policy: $("llm-fallback-policy").value,
      }),
    });
    toast("LLM 设置已保存，对新任务生效。");
    await loadSettings();
    await loadStatus();
    await loadModels();
  } catch (error) {
    toast(error.message, true);
  } finally {
    if (button) button.disabled = false;
  }
}

async function savePolicy(event) {
  event.preventDefault();
  const button = event.submitter || event.target.querySelector("button[type=submit]");
  if (button) button.disabled = true;
  try {
    const response = await api("/api/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        score_method: $("score-method").value,
        share_days: Number($("share-days").value),
        raw_days: Number($("raw-days").value),
        report_days: Number($("report-days").value),
        cache_days: Number($("cache-days").value),
        allowed_origins: $("allowed-origins").value.trim(),
        cookie_secure: $("cookie-secure").checked,
        web_url: $("web-url").value.trim(),
      }),
    });
    const pending = response.pending_restart_fields || [];
    if (pending.length) {
      const labels = pending.map(field => RESTART_FIELD_LABELS[field] || field);
      toast("已保存。评分方法立即对新任务生效；" + labels.join("、") + " 需重启后端后生效。");
    } else {
      toast("已保存，评分方法立即对新任务生效。");
    }
    await loadSettings();
    await loadStatus();
  } catch (error) {
    toast(error.message, true);
  } finally {
    if (button) button.disabled = false;
  }
}

async function testLLM() {
  const button = $("test-llm");
  const result = $("llm-result");
  button.disabled = true;
  result.hidden = false;
  result.textContent = "测试中...";
  try {
    const data = await api("/api/llm/test", { method: "POST" });
    result.textContent = JSON.stringify(data, null, 2);
    toast("模型测试通过，耗时 " + data.seconds + "s。");
  } catch (error) {
    result.textContent = error.message;
    toast(error.message, true);
  } finally {
    button.disabled = false;
  }
}

async function benchmarkLLM() {
  const button = $("benchmark-llm");
  const result = $("llm-result");
  button.disabled = true;
  result.hidden = false;
  result.textContent = "基准测试中...";
  try {
    const data = await api("/api/llm/benchmark", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        llm_model: $("llm-model").value.trim(),
        llm_url: $("llm-url").value.trim(),
        llm_num_ctx: Number($("llm-num-ctx").value) || undefined,
        llm_num_predict: Number($("llm-num-predict").value) || undefined,
      }),
    });
    const lines = [
      "模型：" + data.model + " · ctx " + data.num_ctx + " · predict " + data.num_predict,
      "完成 " + data.completed + "/" + data.total_samples + " · JSON 失败 " + data.json_failures +
        "（" + (data.json_failure_rate * 100).toFixed(1) + "%）",
      "筛查准确度 " + (data.screening_accuracy * 100).toFixed(1) + "% · 平均 " +
        data.avg_seconds + "s · p95 " + data.p95_seconds + "s · 总计 " + data.total_seconds + "s",
      "",
    ];
    for (const sample of data.samples || []) {
      lines.push("[" + sample.kind + "] " + sample.sample + " -> " + (sample.decision || "error") +
        (sample.decision && sample.decision !== sample.expected_decision ? " (expected " + sample.expected_decision + ")" : "") +
        " · " + sample.seconds + "s" + (sample.error ? " · " + sample.error : ""));
    }
    result.textContent = lines.join("\n");
    toast("基准测试完成。");
  } catch (error) {
    result.textContent = error.message;
    toast(error.message, true);
  } finally {
    button.disabled = false;
  }
}

async function testTunnel() {
  try {
    const data = await api("/api/tunnel/test", { method: "POST" });
    toast(data.ok ? ("公网 HTTP " + data.status + " · " + data.seconds + "s") : (data.error || "公网自检失败"), !data.ok);
    await loadStatus();
  } catch (error) {
    toast(error.message, true);
  }
}

async function runDeploy(dryRun) {
  if (!dryRun && !confirm("将提交并推送当前改动，Cloudflare Pages 会自动发布。继续？")) return;
  const preview = $("deploy-preview");
  const run = $("deploy-run");
  const out = $("deploy-output");
  preview.disabled = true;
  run.disabled = true;
  out.hidden = false;
  out.textContent = dryRun ? "正在读取 git 状态..." : "正在提交并推送...";
  try {
    const data = await api("/api/deploy", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ dry_run: dryRun }),
    });
    out.textContent = data.output || (data.ok ? "完成" : "失败");
    toast(data.ok ? (dryRun ? "预览完成" : "已推送，Pages 构建中") : "部署失败", !data.ok);
    await loadStatus();
  } catch (error) {
    out.textContent = error.message;
    toast(error.message, true);
  } finally {
    preview.disabled = false;
    run.disabled = false;
  }
}

function setTunnelBusy(busy) {
  for (const id of ["tunnel-start", "tunnel-stop", "tunnel-restart", "tunnel-guard",
    "tunnel-profile-use", "tunnel-service-start", "tunnel-service-stop", "tunnel-port-apply"]) {
    const node = $(id);
    if (node) node.disabled = busy;
  }
}

function tunnelOption(select, items) {
  const current = select.value;
  select.replaceChildren();
  for (const item of items) {
    const option = document.createElement("option");
    option.value = item.value;
    option.textContent = item.label;
    select.append(option);
  }
  if (current && [...select.options].some(option => option.value === current)) {
    select.value = current;
  }
}

function renderTunnelAction(state) {
  const names = { start: "启动隧道", stop: "停止隧道", restart: "重启隧道",
    service_start: "启动本地服务", service_stop: "停止本地服务" };
  const label = $("tunnel-action-state");
  if (state.running) {
    label.textContent = (names[state.action] || "操作") + "中...";
  } else if (state.action) {
    label.textContent = (names[state.action] || "操作") + (state.ok ? "完成" : "失败");
  } else {
    label.textContent = "";
  }
  const out = $("tunnel-output");
  if (state.output) {
    out.hidden = false;
    out.textContent = state.output;
  }
  setTunnelBusy(Boolean(state.running));
}

function renderTunnelControl(data) {
  tunnelControl = data;
  const profiles = data.profiles?.items || [];
  const active = data.profiles?.active || "";
  tunnelOption($("tunnel-profile"), profiles.map(profile => ({
    value: profile.name,
    label: profile.name + (profile.hostname ? " · " + profile.hostname : "") +
      (profile.port ? " → " + profile.port : "") + (profile.name === active ? "（当前）" : ""),
  })));
  if (active) $("tunnel-profile").value = active;

  const services = data.services?.items || [];
  tunnelOption($("tunnel-service"), services.map(service => ({
    value: service.name,
    label: service.name + (service.listening ? " · 监听中" : " · 未监听"),
  })));

  const current = profiles.find(profile => profile.name === active);
  if (current && document.activeElement !== $("tunnel-port")) {
    $("tunnel-port").value = current.port ?? "";
  }
  const guard = data.guard || {};
  $("tunnel-guard").textContent = guard.running ? "关闭守护" : "开启守护";
  const meta = $("tunnel-control-meta");
  meta.textContent = current
    ? current.name + " → " + (current.hostname || "-") + " → localhost:" + (current.port || "-") +
      (guard.running ? " · 守护中（已重连 " + (guard.restarts || 0) + " 次）" : "")
    : "未配置隧道档案";
  renderTunnelAction(data.action || {});
}

async function loadTunnelControl() {
  if (!token) return;
  try {
    renderTunnelControl(await api("/api/tunnel/control"));
  } catch (error) {
    toast("读取隧道控制失败：" + error.message, true);
  }
}

async function pollTunnelAction() {
  clearTimeout(tunnelActionTimer);
  try {
    const state = await api("/api/tunnel/action");
    renderTunnelAction(state);
    if (state.running) {
      tunnelActionTimer = setTimeout(pollTunnelAction, 1000);
      return;
    }
    await loadTunnelControl();
    await loadStatus();
  } catch (error) {
    toast("读取隧道操作状态失败：" + error.message, true);
    setTunnelBusy(false);
  }
}

async function startTunnelAction(action, prompt) {
  if (prompt && !confirm(prompt)) return;
  setTunnelBusy(true);
  $("tunnel-output").hidden = true;
  $("tunnel-output").textContent = "";
  try {
    await api("/api/tunnel/action", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action }),
    });
    await pollTunnelAction();
  } catch (error) {
    toast(error.message, true);
    setTunnelBusy(false);
  }
}

async function useTunnelProfile() {
  const name = $("tunnel-profile").value;
  if (!name) return;
  if (!confirm("切换到档案 " + name + "？运行中的隧道需要重启后生效。")) return;
  try {
    const data = await api("/api/tunnel/profile", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    });
    toast(data.output || (data.ok ? "档案已切换" : "切换失败"), !data.ok);
    await loadTunnelControl();
    await loadStatus();
  } catch (error) {
    toast(error.message, true);
  }
}

async function applyTunnelPort() {
  const port = Number($("tunnel-port").value);
  if (!Number.isInteger(port) || port < 1 || port > 65535) {
    toast("端口必须是 1-65535 的整数", true);
    return;
  }
  if (!confirm("把当前档案指向 localhost:" + port + "？")) return;
  try {
    const data = await api("/api/tunnel/port", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ port }),
    });
    toast(data.output || (data.ok ? "端口已更新" : "端口更新失败"), !data.ok);
    await loadTunnelControl();
    await loadStatus();
  } catch (error) {
    toast(error.message, true);
  }
}

async function tunnelServiceAction(action) {
  const name = $("tunnel-service").value;
  if (!name) return;
  if (action === "stop" && !confirm("停止本地服务 " + name + "？")) return;
  setTunnelBusy(true);
  try {
    await api("/api/tunnel/service", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action, name }),
    });
    await pollTunnelAction();
  } catch (error) {
    toast(error.message, true);
    setTunnelBusy(false);
  }
}

async function toggleTunnelGuard() {
  const enabled = !(tunnelControl?.guard?.running);
  if (!enabled && !confirm("关闭守护后隧道掉线不会自动重连。继续？")) return;
  setTunnelBusy(true);
  try {
    await api("/api/tunnel/guard", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled }),
    });
    toast(enabled ? "守护已开启" : "守护已关闭");
    await loadTunnelControl();
    await loadStatus();
  } catch (error) {
    toast(error.message, true);
  } finally {
    setTunnelBusy(false);
  }
}

async function retryJob(jobId) {
  const reason = prompt("请输入重试原因（会写入任务事件时间线）：");
  if (!reason || !reason.trim()) return;
  try {
    await api("/api/jobs/" + encodeURIComponent(jobId) + "/retry", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reason: reason.trim() }),
    });
    toast("任务已重新排队。");
    await loadJobErrors();
    await loadStatus();
  } catch (error) {
    toast(error.message, true);
  }
}

async function showJobTimeline(jobId) {
  const container = $("job-timeline");
  try {
    const data = await api("/api/jobs/" + encodeURIComponent(jobId) + "/events");
    container.replaceChildren();
    const title = document.createElement("h3");
    title.textContent = "任务时间线 · " + jobId;
    container.append(title);
    if (!data.events || !data.events.length) {
      const empty = document.createElement("p");
      empty.className = "muted";
      empty.textContent = "暂无事件记录。";
      container.append(empty);
    } else {
      const table = document.createElement("table");
      const head = document.createElement("tr");
      for (const label of ["时间", "状态", "阶段", "详情"]) {
        const th = document.createElement("th");
        th.textContent = label;
        head.append(th);
      }
      table.append(head);
      for (const event of data.events) {
        const row = document.createElement("tr");
        for (const value of [event.created_at || "", event.state || "", event.stage || "", event.detail || ""]) {
          const td = document.createElement("td");
          td.textContent = value;
          row.append(td);
        }
        table.append(row);
      }
      container.append(table);
    }
    container.hidden = false;
  } catch (error) {
    container.hidden = false;
    container.textContent = error.message;
    toast(error.message, true);
  }
}

async function downloadDiagnostics(jobId) {
  try {
    const data = await api("/api/jobs/" + encodeURIComponent(jobId) + "/diagnostics");
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "diagnostics-" + jobId + ".json";
    link.click();
    URL.revokeObjectURL(url);
    toast("诊断包已生成并下载。");
  } catch (error) {
    toast(error.message, true);
  }
}

async function loadJobErrors() {
  try {
    const data = await api("/api/job-errors");
    const wrap = $("job-errors");
    wrap.replaceChildren();
    if (!data.items.length) {
      const p = document.createElement("p");
      p.className = "muted";
      p.textContent = "暂无失败或待人工处理的任务。";
      wrap.append(p);
      return;
    }
    const table = document.createElement("table");
    const head = document.createElement("tr");
    for (const label of ["时间", "餐厅", "状态", "错误", "操作"]) {
      const th = document.createElement("th");
      th.textContent = label;
      head.append(th);
    }
    table.append(head);
    for (const item of data.items) {
      const tr = document.createElement("tr");
      [item.finished_at || "", item.store || "", item.state || "", item.error || ""].forEach((value, index) => {
        const td = document.createElement("td");
        td.textContent = value;
        if (index === 3) td.className = "err-text";
        tr.append(td);
      });
      const actions = document.createElement("td");
      const retry = document.createElement("button");
      retry.type = "button";
      retry.className = "secondary";
      retry.textContent = "重试";
      retry.addEventListener("click", () => retryJob(item.id));
      const timeline = document.createElement("button");
      timeline.type = "button";
      timeline.className = "secondary";
      timeline.textContent = "时间线";
      timeline.addEventListener("click", () => showJobTimeline(item.id));
      const diagnostics = document.createElement("button");
      diagnostics.type = "button";
      diagnostics.className = "secondary";
      diagnostics.textContent = "诊断包";
      diagnostics.addEventListener("click", () => downloadDiagnostics(item.id));
      actions.append(retry, timeline, diagnostics);
      tr.append(actions);
      table.append(tr);
    }
    wrap.append(table);
  } catch (error) {
    toast(error.message, true);
  }
}

function logLineClass(line) {
  if (/\b(ERROR|CRITICAL)\b/.test(line) || line.includes("Traceback")) return "log-error";
  if (/\b(WARNING|WARN)\b/.test(line)) return "log-warn";
  return "";
}

function renderLog() {
  const output = $("log-output");
  const meta = $("log-meta");
  if (!logPayload) {
    output.textContent = "加载中...";
    return;
  }
  const filter = $("log-filter").value.trim().toLowerCase();
  const lines = (logPayload.lines || []).filter(line => !filter || line.toLowerCase().includes(filter));
  meta.textContent = (logPayload.available ? logPayload.path : "暂无日志文件") +
    (logPayload.modified ? " · " + logPayload.modified : "") +
    " · " + fmtBytes(logPayload.size);
  if (!logPayload.available) {
    const path = logSource === "tunnel" ? "tools/tunnel.log" : "var/logs/" + logSource + ".log";
    output.textContent = "还没有日志。用 start_all.bat 启动后端后，日志会写到 " + path + "。";
    return;
  }
  const previousTop = output.scrollTop;
  const nearBottom = output.scrollHeight - output.scrollTop - output.clientHeight < 40;
  output.replaceChildren();
  if (!lines.length) {
    output.textContent = filter ? "没有匹配的行。" : "日志为空。";
    return;
  }
  for (const line of lines) {
    const span = document.createElement("span");
    const cls = logLineClass(line);
    if (cls) span.className = cls;
    span.textContent = line + "\n";
    output.append(span);
  }
  output.scrollTop = nearBottom ? output.scrollHeight : previousTop;
}

async function loadLogs() {
  if (logBusy || !token) return;
  logBusy = true;
  try {
    logPayload = await api("/api/logs?source=" + encodeURIComponent(logSource) + "&lines=" + logLines);
    renderLog();
  } catch (error) {
    toast(error.message, true);
  } finally {
    logBusy = false;
  }
}

function logText() {
  const filter = $("log-filter").value.trim().toLowerCase();
  return (logPayload?.lines || []).filter(line => !filter || line.toLowerCase().includes(filter)).join("\n");
}

async function copyLog() {
  try {
    await navigator.clipboard.writeText(logText());
    toast("日志已复制。");
  } catch {
    toast("浏览器不允许复制，请手动选择。", true);
  }
}

function downloadLog() {
  const blob = new Blob([logText()], { type: "text/plain;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "dinelens-" + logSource + ".log";
  a.click();
  URL.revokeObjectURL(url);
}

function initTimers() {
  clearTimers();
  statusTimer = setInterval(loadStatus, 5000);
  logTimer = setInterval(() => {
    if (logAuto && !document.hidden) loadLogs();
  }, 2000);
}

async function start() {
  if (!token) {
    showToken();
    return;
  }
  $("token-modal").hidden = true;
  $("logout").hidden = false;
  await Promise.allSettled([loadStatus(), loadSettings(), loadModels(), loadPresets(), loadLogs(), loadJobErrors(),
    loadTunnelControl(), loadBackendControl()]);
  if (!token) {
    $("logout").hidden = true;
    return;
  }
  initTimers();
}

$("token-form").addEventListener("submit", async event => {
  event.preventDefault();
  const value = $("token-input").value.trim();
  if (!value) return;
  token = value;
  sessionStorage.setItem("dinelens-admin-token", token);
  $("token-input").value = "";
  await start();
});

$("llm-form").addEventListener("submit", saveSettings);
$("policy-form").addEventListener("submit", savePolicy);
$("policy-restart").addEventListener("click", async () => {
  if (!confirm("重启后端使评分与保留策略生效？服务会短暂中断。")) return;
  await backendAction("/api/backend/restart", { force: false, drain: false }, "重启后端");
  await loadSettings();
});
$("test-llm").addEventListener("click", testLLM);
$("apply-llm-preset").addEventListener("click", applyLLMPreset);
$("benchmark-llm").addEventListener("click", benchmarkLLM);
$("backend-start").addEventListener("click", () => backendAction("/api/backend/start", null, "启动后端"));
$("backend-stop").addEventListener("click", () => {
  if (confirm("优雅停止后端？正在运行的任务会先完成检查点保存。")) {
    backendAction("/api/backend/stop", { force: false, drain: false }, "停止后端");
  }
});
$("backend-drain-stop").addEventListener("click", () => {
  if (confirm("等待当前任务完成后再停止后端？")) {
    backendAction("/api/backend/stop", { force: false, drain: true }, "等待任务并停止后端");
  }
});
$("backend-restart").addEventListener("click", () => {
  if (confirm("重启后端？服务会短暂中断。")) {
    backendAction("/api/backend/restart", { force: false, drain: false }, "重启后端");
  }
});
$("backend-guard").addEventListener("click", async () => {
  try {
    const data = await api("/api/backend/status");
    await backendAction("/api/backend/guard", { enabled: !data.guard },
      data.guard ? "关闭崩溃守护" : "开启崩溃守护");
  } catch (error) { toast(error.message, true); }
});
$("backend-force-stop").addEventListener("click", () => {
  if (confirm("强制停止后端？未保存的检查点可能丢失。")) {
    backendAction("/api/backend/stop", { force: true, drain: false }, "强制停止后端");
  }
});
$("backend-log").addEventListener("click", () => {
  const tab = $("log-tabs").querySelector('button[data-source="backend"]');
  if (tab) tab.click();
  $("log-tabs").closest("section").scrollIntoView({ behavior: "smooth" });
});
$("deploy-preview").addEventListener("click", () => runDeploy(true));
$("deploy-run").addEventListener("click", () => runDeploy(false));
$("tunnel-start").addEventListener("click", () => startTunnelAction("start"));
$("tunnel-stop").addEventListener("click", () => startTunnelAction("stop", "停止正在运行的隧道？"));
$("tunnel-restart").addEventListener("click", () => startTunnelAction("restart", "重启隧道会短暂中断公网访问。继续？"));
$("tunnel-guard").addEventListener("click", toggleTunnelGuard);
$("tunnel-profile-use").addEventListener("click", useTunnelProfile);
$("tunnel-service-start").addEventListener("click", () => tunnelServiceAction("start"));
$("tunnel-service-stop").addEventListener("click", () => tunnelServiceAction("stop"));
$("tunnel-port-apply").addEventListener("click", applyTunnelPort);
$("refresh").addEventListener("click", () => { loadStatus(); loadLogs(); loadJobErrors(); loadTunnelControl(); loadBackendControl(); });
$("refresh-errors").addEventListener("click", loadJobErrors);
$("logout").addEventListener("click", () => {
  clearTimers();
  token = "";
  sessionStorage.removeItem("dinelens-admin-token");
  $("logout").hidden = true;
  showToken();
});

$("log-tabs").addEventListener("click", event => {
  const button = event.target.closest("button[data-source]");
  if (!button) return;
  logSource = button.dataset.source;
  for (const item of $("log-tabs").querySelectorAll("button")) {
    item.classList.toggle("active", item === button);
  }
  loadLogs();
});
$("log-lines").addEventListener("change", event => {
  logLines = Number(event.target.value);
  loadLogs();
});
$("log-auto").addEventListener("change", event => {
  logAuto = event.target.checked;
});
$("log-filter").addEventListener("input", renderLog);
$("log-copy").addEventListener("click", copyLog);
$("log-download").addEventListener("click", downloadLog);

document.addEventListener("visibilitychange", () => {
  if (!document.hidden) {
    loadStatus();
    loadTunnelControl();
    if (logAuto) loadLogs();
  }
});

start();
