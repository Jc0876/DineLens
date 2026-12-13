(() => {
  const api = new DineLensClient();
  const body = document.body;

  // ---------- Hand-drawn Black-Ink Doodle Food SVGs (matching mascot line art) ----------
  const DOODLE_FOODS = [
    // Ramen bowl
    `<svg viewBox="0 0 64 64" fill="none" stroke="#1c1917" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"><path d="M10 30 H54 C53 45 44 53 32 53 C20 53 11 45 10 30 Z" fill="#fff"/><path d="M22 53 L20 57 H44 L42 53" fill="#c2622d"/><path d="M16 30 Q22 22 28 30 Q34 22 40 30 Q46 22 50 30" stroke="#c2622d"/><path d="M24 18 Q22 13 25 9 M33 17 Q31 12 34 8 M42 18 Q40 13 43 9"/><line x1="38" y1="24" x2="56" y2="12"/><line x1="42" y1="27" x2="58" y2="18"/></svg>`,
    // Burger
    `<svg viewBox="0 0 64 64" fill="none" stroke="#1c1917" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 28 C12 16 21 11 32 11 C43 11 52 16 52 28 Z" fill="#fff"/><circle cx="24" cy="19" r="1.4" fill="#c2622d" stroke="none"/><circle cx="33" cy="16" r="1.4" fill="#c2622d" stroke="none"/><circle cx="41" cy="21" r="1.4" fill="#c2622d" stroke="none"/><path d="M10 33 Q17 29 24 33 Q32 29 40 33 Q47 29 54 33" stroke="#c2622d"/><rect x="11" y="36" width="42" height="7" rx="3.5" fill="#c2622d"/><path d="M13 43 H51 V47 C51 51 47 53 42 53 H22 C17 53 13 51 13 47 Z" fill="#fff"/></svg>`,
    // Dumpling / Xiao Long Bao
    `<svg viewBox="0 0 64 64" fill="none" stroke="#1c1917" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"><path d="M11 42 C11 26 20 18 32 18 C44 18 53 26 53 42 C53 49 46 52 32 52 C18 52 11 49 11 42 Z" fill="#fff"/><path d="M24 20 Q28 27 32 20 Q36 27 40 20"/><path d="M27 14 Q32 10 37 14" stroke="#c2622d"/><path d="M20 44 Q32 48 44 44" stroke="#c2622d"/></svg>`,
    // Sushi roll
    `<svg viewBox="0 0 64 64" fill="none" stroke="#1c1917" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"><rect x="12" y="20" width="40" height="28" rx="12" fill="#1c1917"/><ellipse cx="32" cy="24" rx="19" ry="9" fill="#fff"/><ellipse cx="32" cy="24" rx="8" ry="4" fill="#c2622d"/><path d="M13 38 Q32 44 51 38" stroke="#fff" stroke-width="2"/></svg>`,
    // Pizza slice
    `<svg viewBox="0 0 64 64" fill="none" stroke="#1c1917" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 18 Q32 9 52 18 L32 55 Z" fill="#fff"/><path d="M14 23 Q32 15 50 23" stroke="#c2622d" stroke-width="4"/><circle cx="28" cy="31" r="3.4" fill="#c2622d"/><circle cx="38" cy="34" r="3.2" fill="#c2622d"/><circle cx="31" cy="43" r="2.8" fill="#c2622d"/></svg>`,
    // Coffee cup
    `<svg viewBox="0 0 64 64" fill="none" stroke="#1c1917" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"><path d="M15 24 H45 V39 C45 48 39 53 30 53 C21 53 15 48 15 39 Z" fill="#fff"/><path d="M45 28 H51 C55 28 56 32 56 35 C56 39 54 42 50 42 H45"/><path d="M15 33 H45" stroke="#c2622d" stroke-width="4"/><path d="M23 17 Q21 12 24 8 M31 16 Q29 11 32 7 M39 17 Q37 12 40 8"/></svg>`,
    // Hotpot
    `<svg viewBox="0 0 64 64" fill="none" stroke="#1c1917" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 31 H52 V41 C52 49 44 54 32 54 C20 54 12 49 12 41 Z" fill="#fff"/><path d="M6 34 H12 M52 34 H58"/><path d="M16 31 Q24 24 32 31 Q40 24 48 31" fill="#c2622d"/><path d="M24 20 Q22 14 25 10 M33 19 Q31 13 34 9 M42 20 Q40 14 43 10"/></svg>`,
    // BBQ Skewers
    `<svg viewBox="0 0 64 64" fill="none" stroke="#1c1917" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"><line x1="12" y1="52" x2="52" y2="12"/><rect x="19" y="34" width="11" height="11" rx="3" transform="rotate(-45 24 39)" fill="#c2622d"/><rect x="29" y="24" width="11" height="11" rx="3" transform="rotate(-45 34 29)" fill="#fff"/><rect x="39" y="14" width="11" height="11" rx="3" transform="rotate(-45 44 19)" fill="#c2622d"/></svg>`,
    // Cake slice
    `<svg viewBox="0 0 64 64" fill="none" stroke="#1c1917" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 31 L46 18 L52 31 V50 H12 Z" fill="#fff"/><line x1="12" y1="40" x2="52" y2="40" stroke="#c2622d" stroke-width="4"/><circle cx="34" cy="18" r="5" fill="#c2622d"/><path d="M34 13 Q37 9 40 11"/></svg>`,
    // Chicken drumstick
    `<svg viewBox="0 0 64 64" fill="none" stroke="#1c1917" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"><path d="M22 16 C31 9 45 12 49 23 C53 33 44 43 34 40 L25 31 C18 28 16 20 22 16 Z" fill="#c2622d"/><path d="M26 35 L16 45 C12 44 9 47 11 51 C13 54 17 53 18 50 C20 53 24 51 23 47 L31 39" fill="#fff"/></svg>`,
    // Boba milk tea
    `<svg viewBox="0 0 64 64" fill="none" stroke="#1c1917" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"><path d="M18 22 H46 L42 54 H22 Z" fill="#fff"/><path d="M15 22 H49" stroke-width="3.2"/><line x1="34" y1="8" x2="31" y2="28" stroke="#c2622d" stroke-width="3.4"/><path d="M20 35 Q32 39 44 35" stroke="#c2622d"/><circle cx="27" cy="47" r="2.2" fill="#1c1917"/><circle cx="34" cy="48" r="2.2" fill="#1c1917"/><circle cx="38" cy="43" r="2.2" fill="#1c1917"/><circle cx="29" cy="42" r="2.2" fill="#1c1917"/></svg>`,
    // Croissant
    `<svg viewBox="0 0 64 64" fill="none" stroke="#1c1917" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"><path d="M11 40 C12 24 22 18 32 18 C42 18 52 24 53 40 C48 45 42 44 39 39 C35 42 29 42 25 39 C22 44 16 45 11 40 Z" fill="#fff"/><path d="M24 20 Q23 30 26 39 M40 20 Q41 30 38 39" stroke="#c2622d"/></svg>`,
  ];

  // ---------- Labels (exact parity with report.js & analysis.js) ----------
  const aspectLabels = { food: '食物', service: '服务', price: '价格', atmosphere: '环境', hygiene: '卫生', queue: '排队/等待', other: '其他' };
  const sourceLabels = { amap: '高德地图', baidu: '百度地图', meituan: '美团外卖' };
  const polarityLabels = { positive: '正面', negative: '负面', mixed: '褒贬并存', neutral: '中性', unknown: '未确定' };
  const decisionLabels = { retained: '已保留', flagged: '已标记可疑', uncertain: '未判定（已排除）' };
  const methodLabels = { mean_v1: '平均分', bayesian_v1: '考虑样本量', bayesian_time_v1: '考虑样本量与评论时间' };
  const jobStateLabels = {
    queued: '排队中', collecting: '采集中', analysing: '分析中', done: '已完成',
    failed: '失败', cancelled: '已取消', needs_operator: '需要人工处理',
  };
  const reasonLabels = {
    PROMOTIONAL_REVIEW_OFFER: '评论推广或有偿评价邀约', NO_TEXT: '无可分析正文',
    NO_CLEAR_SENTIMENT: '规则无法确定情感', LLM_DISABLED: 'LLM 未启用', LLM_UNAVAILABLE: 'LLM 不可用',
    SUSPICIOUS_PROMOTION: '疑似代写/刷评邀约', MODEL_FLAGGED: '模型判定为可疑',
    SPAM_OR_IRRELEVANT: '垃圾信息或与用餐无关', ORGANIZED_FAKE: '疑似组织化虚假评论',
    NO_USABLE_DATE: '缺少可用评论日期',
    LLM_FALLBACK_RETAINED: '模型未启用或不可用，按降级策略保留了不确定评论。',
  };
  const warningLabels = {
    LOW_RATING_SAMPLE: '有效评分少于 5 条，分数受样本量限制。',
    NO_NUMERIC_RATINGS: '没有可用于计算的数字评分。',
    NO_USABLE_TEXT: '没有可用于生成摘要的评论文本。',
    NO_USABLE_EVIDENCE: '本次数据没有可用的评分或文本证据。',
    EVIDENCE_EXPIRED: '原文证据已到期，引用停止展示。',
    REJECTED_SOURCE_RECORDS: '部分记录因分店或来源不匹配被排除。',
    UNCERTAIN_REVIEWS_EXCLUDED: '部分评论无法由规则确定，已从报告中排除。',
    LLM_DISABLED: 'LLM 未启用，未判定评论已排除。',
    LLM_UNAVAILABLE: 'LLM 不可用，未判定评论已排除。',
    HIGH_REMOVAL_RATE: '超过半数评论在筛查中被剔除或排除，结果仅供参考。',
    MISSING_REVIEW_DATES: '部分评论缺少可用日期，未计入综合评分。',
    DATA_INCOMPLETE: '数据不完整，部分评论来源不可用。',
    LLM_FALLBACK_RETAINED: '模型未启用或不可用，按降级策略保留了不确定评论，结果仅供参考。',
  };

  // ---------- DOM Helpers ----------
  function el(tag, text, className) {
    const node = document.createElement(tag);
    if (text !== undefined && text !== null) node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  function formatDateTime(value) {
    const d = new Date(value);
    return Number.isNaN(d.getTime()) ? String(value || '未提供') : d.toLocaleString();
  }

  function formatDate(value) {
    const d = new Date(value);
    return Number.isNaN(d.getTime()) ? String(value || '') : d.toLocaleDateString();
  }

  function safeHttpUrl(value) {
    try {
      const url = new URL(value);
      return url.protocol === 'http:' || url.protocol === 'https:' ? url.href : null;
    } catch {
      return null;
    }
  }

  // ---------- Elements ----------
  const vortexLayer = document.getElementById('vortex-layer');
  const skipIntroBtn = document.getElementById('skip-intro');
  const replayIntroBtn = document.getElementById('replay-intro');
  const thoughtBox = document.getElementById('thought-box');

  const panelSearch = document.getElementById('panel-search');
  const panelCandidates = document.getElementById('panel-candidates');
  const panelTask = document.getElementById('panel-task');

  const searchForm = document.getElementById('search-form');
  const searchBtn = document.getElementById('search-button');
  const restaurantInput = document.getElementById('restaurant');
  const cityInput = document.getElementById('city');
  const sourceSelect = document.getElementById('source');
  const cityCodeInput = document.getElementById('city-code');
  const messageEl = document.getElementById('message');

  const candidatesEl = document.getElementById('candidates');
  const candidatesHint = document.getElementById('candidates-hint');
  const backToSearchBtn = document.getElementById('back-to-search');

  const taskBranchTitle = document.getElementById('task-branch-title');
  const taskStateEl = document.getElementById('task-state');
  const cancelTaskBtn = document.getElementById('cancel-task');
  const openReadyReportBtn = document.getElementById('open-ready-report');
  const taskNewSearchBtn = document.getElementById('task-new-search');

  const lampBtn = document.getElementById('backend-lamp');
  const lampLabel = document.getElementById('lamp-label');
  const lampPopover = document.getElementById('lamp-popover');
  const lampPopoverTitle = document.getElementById('lamp-popover-title');
  const lampPopoverDetail = document.getElementById('lamp-popover-detail');
  const lampRecheckBtn = document.getElementById('lamp-recheck');

  const drawerToggle = document.getElementById('drawer-toggle');
  const drawerBackdrop = document.getElementById('drawer-backdrop');
  const drawer = document.getElementById('drawer');
  const drawerClose = document.getElementById('drawer-close');
  const unreadBadge = document.getElementById('unread-badge');
  const unreadCount = document.getElementById('unread-count');

  const reportScreen = document.getElementById('report-screen');
  const reportBackBtn = document.getElementById('report-back');
  const reportTopbarTitle = document.getElementById('report-topbar-title');
  const reportStandaloneLink = document.getElementById('report-standalone-link');
  const reportJumpShare = document.getElementById('report-jump-share');
  const reportStatus = document.getElementById('report-status');
  const reportBody = document.getElementById('report-body');
  const reportSharing = document.getElementById('report-sharing');
  const createShareBtn = document.getElementById('create-share');
  const shareResult = document.getElementById('share-result');
  const shareListEl = document.getElementById('share-list');

  // ---------- App State ----------
  let vortexRaf = null;
  let introDone = false;
  let activeJob = null;
  let activeBranchName = '';
  let activeReportId = null;
  let pollingTimer = null;
  let historyOffset = 0;
  let notificationOffset = 0;
  let loadingNotifications = false;
  let notificationsInitialized = false;
  const seenNotificationIds = new Set();
  const notifiedReportIds = new Set();

  const NOTIFY_KEY = 'dinelens-browser-notify-enabled';
  const browserNotifyBtn = document.getElementById('enable-browser-notify');
  const browserNotifyHint = document.getElementById('browser-notify-hint');
  let browserNotifyEnabled = (() => {
    try { const v = localStorage.getItem(NOTIFY_KEY); return v === null ? true : v === '1'; }
    catch { return true; }
  })();

  // ---------- Phase Transitions ----------
  function setPhase(phase) {
    body.classList.remove('phase-vortex', 'phase-dialog', 'phase-expanding', 'phase-report');
    body.classList.add('phase-' + phase);
    if (phase === 'report') {
      body.classList.remove('mode-stage');
    } else {
      body.classList.add('mode-stage');
    }
  }

  function showDialogPanel(name) {
    panelSearch.hidden = name !== 'search';
    panelCandidates.hidden = name !== 'candidates';
    panelTask.hidden = name !== 'task';
  }

  function setBusy(isBusy) {
    body.classList.toggle('is-busy', !!isBusy);
  }

  function setMessage(text, isError = false) {
    messageEl.textContent = text;
    messageEl.className = isError ? 'dialog-status error' : 'dialog-status';
  }

  // ---------- Act 1: Logarithmic Food Vortex Intro ----------
  function finishVortex() {
    if (vortexRaf) {
      cancelAnimationFrame(vortexRaf);
      vortexRaf = null;
    }
    introDone = true;
    vortexLayer.replaceChildren();
    skipIntroBtn.hidden = true;
    replayIntroBtn.hidden = false;
    thoughtBox.classList.remove('vortex-gulp');
    setPhase('dialog');
    setTimeout(() => {
      if (!panelSearch.hidden) restaurantInput.focus({ preventScroll: true });
    }, 320);
  }

  function startVortex() {
    if (vortexRaf) cancelAnimationFrame(vortexRaf);
    introDone = false;
    setPhase('vortex');
    showDialogPanel('search');
    reportScreen.hidden = true;
    skipIntroBtn.hidden = false;
    replayIntroBtn.hidden = true;
    vortexLayer.replaceChildren();

    const prefersReduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (prefersReduced) {
      finishVortex();
      return;
    }

    const totalItems = 22;
    const totalDuration = 2500;
    const items = [];
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const baseRx = Math.min(vw * 0.44, 520);
    const baseRy = Math.min(vh * 0.40, 310);

    // Subtle dashed spiral guide ring centered on the thought cloud
    const ring = document.createElement('div');
    ring.className = 'vortex-swirl-ring';
    ring.innerHTML = `<svg viewBox="0 0 480 360" width="480" height="360" fill="none" stroke="#c2622d" stroke-width="2" stroke-dasharray="8 10" stroke-linecap="round"><ellipse cx="240" cy="180" rx="220" ry="155" opacity="0.55"/><ellipse cx="240" cy="180" rx="150" ry="105" stroke="#1c1917" opacity="0.32"/></svg>`;
    vortexLayer.append(ring);

    for (let i = 0; i < totalItems; i++) {
      const node = document.createElement('div');
      node.className = 'vortex-food';
      node.innerHTML = DOODLE_FOODS[i % DOODLE_FOODS.length];
      vortexLayer.append(node);
      const ringScale = 0.78 + (i % 4) * 0.11;
      items.push({
        node,
        // Golden-angle distribution ensures an even 360-degree whirlpool around all sides
        startAngle: i * 2.3999632,
        rx: baseRx * ringScale,
        ry: baseRy * ringScale,
        delay: (i / totalItems) * 620,
        duration: 1580 + (i % 3) * 100,
        turns: 1.45 + (i % 2) * 0.3,
        spinDir: i % 2 === 0 ? 1 : -1,
        gulped: false,
      });
    }

    let gulpTimeout = null;
    const triggerGulp = () => {
      thoughtBox.classList.add('vortex-gulp');
      clearTimeout(gulpTimeout);
      gulpTimeout = setTimeout(() => thoughtBox.classList.remove('vortex-gulp'), 110);
    };

    const startTime = performance.now();
    function frame(now) {
      const elapsed = now - startTime;
      const boxRect = thoughtBox.getBoundingClientRect();
      const cx = boxRect.left + boxRect.width / 2;
      const cy = boxRect.top + boxRect.height / 2;
      ring.style.left = cx + 'px';
      ring.style.top = cy + 'px';
      ring.style.marginLeft = '-240px';
      ring.style.marginTop = '-180px';
      ring.style.opacity = String(Math.max(0, 0.55 * (1 - elapsed / totalDuration)));

      let allFinished = true;
      for (const item of items) {
        const local = elapsed - item.delay;
        if (local < 0) {
          allFinished = false;
          item.node.style.opacity = '0';
          continue;
        }
        const t = Math.min(1, local / item.duration);
        if (t < 1) allFinished = false;

        // Smooth visible inward logarithmic spiral straight into the center thought cloud
        const easeIn = Math.pow(t, 1.55);
        const shrink = 1 - easeIn;
        const angle = item.startAngle + item.turns * Math.PI * 2 * Math.pow(t, 1.08);
        const x = cx + Math.cos(angle) * item.rx * shrink;
        const y = cy + Math.sin(angle) * item.ry * shrink;
        const scale = t < 0.12 ? (t / 0.12) * 1.0 : Math.max(0.18, 1.0 * (1 - Math.pow(t, 2.4)));
        const opacity = t < 0.10 ? t / 0.10 : (t > 0.85 ? Math.max(0, (1 - t) / 0.15) : 1);
        const rot = item.spinDir * t * 280;

        item.node.style.transform = `translate3d(${x.toFixed(1)}px, ${y.toFixed(1)}px, 0) rotate(${rot.toFixed(1)}deg) scale(${scale.toFixed(3)})`;
        item.node.style.opacity = opacity.toFixed(3);

        if (t >= 0.88 && !item.gulped) {
          item.gulped = true;
          triggerGulp();
        }
      }

      if (allFinished || elapsed >= totalDuration + 240) {
        finishVortex();
        return;
      }
      vortexRaf = requestAnimationFrame(frame);
    }
    vortexRaf = requestAnimationFrame(frame);
  }

  skipIntroBtn.addEventListener('click', finishVortex);
  replayIntroBtn.addEventListener('click', () => {
    closeDrawer();
    startVortex();
  });
  document.addEventListener('click', (event) => {
    if (!introDone && !event.target.closest('.status-lamp-wrap') && !event.target.closest('.topbar')) {
      finishVortex();
    }
  });
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') {
      if (!introDone) finishVortex();
      if (!lampPopover.hidden) toggleLampPopover(false);
      if (drawer.classList.contains('open')) closeDrawer();
    }
  });

  // ---------- Source Pills Sync ----------
  document.querySelectorAll('.source-pill').forEach((btn) => {
    btn.addEventListener('click', () => {
      const value = btn.dataset.source;
      sourceSelect.value = value;
      document.querySelectorAll('.source-pill').forEach((other) => {
        other.setAttribute('aria-pressed', other === btn ? 'true' : 'false');
      });
    });
  });

  // ---------- Bottom-Left Backend Connectivity Lamp ----------
  function backendProbeUrl() {
    return location.pathname.startsWith('/web/') ? '/' : '/api/';
  }

  async function checkBackend() {
    lampBtn.dataset.state = 'checking';
    lampLabel.textContent = '检测后端中';
    lampPopoverTitle.textContent = '正在探测后端服务...';
    lampPopoverDetail.textContent = '请求地址：' + backendProbeUrl();
    const started = performance.now();
    try {
      const resp = await fetch(backendProbeUrl(), { cache: 'no-store' });
      const ms = Math.round(performance.now() - started);
      const text = (await resp.text()).slice(0, 200);
      if (resp.ok) {
        lampBtn.dataset.state = 'ok';
        lampLabel.textContent = '后端已连通';
        lampPopoverTitle.textContent = '后端运行正常（HTTP ' + resp.status + '）';
        lampPopoverDetail.textContent = '响应耗时：' + ms + ' ms\n探测地址：' + backendProbeUrl() + (text ? '\n返回：' + text : '');
      } else {
        lampBtn.dataset.state = 'error';
        lampLabel.textContent = '后端异常 (' + resp.status + ')';
        lampPopoverTitle.textContent = '后端返回非 200 状态（HTTP ' + resp.status + '）';
        lampPopoverDetail.textContent = '响应耗时：' + ms + ' ms\n探测地址：' + backendProbeUrl() + (text ? '\n返回：' + text : '');
      }
    } catch (err) {
      lampBtn.dataset.state = 'error';
      lampLabel.textContent = '后端未连通';
      lampPopoverTitle.textContent = '无法连接到后端服务';
      lampPopoverDetail.textContent = '探测地址：' + backendProbeUrl() + '\n原因：' + (err && err.message ? err.message : String(err));
    }
  }

  function toggleLampPopover(force) {
    const open = force !== undefined ? force : lampPopover.hidden;
    lampPopover.hidden = !open;
    lampBtn.setAttribute('aria-expanded', open ? 'true' : 'false');
  }

  lampBtn.addEventListener('click', (e) => {
    e.stopPropagation();
    toggleLampPopover();
  });
  lampRecheckBtn.addEventListener('click', () => checkBackend());
  document.addEventListener('click', (e) => {
    if (!lampPopover.hidden && !e.target.closest('#status-lamp-wrap')) {
      toggleLampPopover(false);
    }
  });

  // ---------- Browser Notifications & Slide-Over Drawer ----------
  function saveNotifyPreference() {
    try { localStorage.setItem(NOTIFY_KEY, browserNotifyEnabled ? '1' : '0'); } catch {}
  }

  function updateBrowserNotifyUi() {
    if (!browserNotifyBtn || !browserNotifyHint) return;
    if (typeof Notification === 'undefined') {
      browserNotifyBtn.hidden = true;
      browserNotifyHint.textContent = '当前浏览器不支持桌面提醒，站内通知仍正常可用。';
      return;
    }
    if (Notification.permission === 'denied') {
      browserNotifyBtn.disabled = true;
      browserNotifyBtn.textContent = '浏览器桌面提醒已关闭';
      browserNotifyHint.textContent = '浏览器桌面提醒已被拒绝，请在站点设置中开启，站内通知不受影响。';
      return;
    }
    browserNotifyBtn.disabled = false;
    if (Notification.permission === 'granted') {
      browserNotifyBtn.textContent = browserNotifyEnabled ? '暂停桌面提醒' : '开启浏览器桌面提醒';
      browserNotifyHint.textContent = browserNotifyEnabled ? '已开启桌面提醒，仅提醒新完成的报告。' : '桌面提醒已暂停，站内通知仍正常可用。';
    } else {
      browserNotifyBtn.textContent = '开启浏览器桌面提醒';
      browserNotifyHint.textContent = '点击后才会请求浏览器通知权限。';
    }
  }

  async function enableBrowserNotifications() {
    if (typeof Notification === 'undefined') return;
    if (Notification.permission === 'denied') { updateBrowserNotifyUi(); return; }
    if (Notification.permission === 'default') {
      try { await Notification.requestPermission(); } catch {}
      if (Notification.permission === 'granted') {
        browserNotifyEnabled = true;
        saveNotifyPreference();
      }
      updateBrowserNotifyUi();
      return;
    }
    browserNotifyEnabled = !browserNotifyEnabled;
    saveNotifyPreference();
    updateBrowserNotifyUi();
  }

  function showDesktopNotification(reportId, branchName) {
    if (!reportId || notifiedReportIds.has(reportId)) return;
    if (typeof Notification === 'undefined' || Notification.permission !== 'granted' || !browserNotifyEnabled) return;
    try {
      const n = new Notification('DineLens 报告已完成', {
        body: (branchName || '餐厅') + '的评论分析报告已生成',
        tag: 'dinelens-' + reportId,
      });
      notifiedReportIds.add(reportId);
      n.onclick = () => {
        window.focus();
        openReportWithPullAnimation(reportId);
        n.close();
      };
    } catch {}
  }

  function openDrawer() {
    drawerBackdrop.hidden = false;
    drawer.hidden = false;
    requestAnimationFrame(() => drawer.classList.add('open'));
    drawerToggle.setAttribute('aria-expanded', 'true');
    loadHistory(true).catch(() => {});
    loadNotifications(true);
  }

  function closeDrawer() {
    drawer.classList.remove('open');
    drawerToggle.setAttribute('aria-expanded', 'false');
    setTimeout(() => {
      if (!drawer.classList.contains('open')) {
        drawer.hidden = true;
        drawerBackdrop.hidden = true;
      }
    }, 260);
  }

  drawerToggle.addEventListener('click', () => (drawer.classList.contains('open') ? closeDrawer() : openDrawer()));
  drawerClose.addEventListener('click', closeDrawer);
  drawerBackdrop.addEventListener('click', closeDrawer);
  if (browserNotifyBtn) browserNotifyBtn.addEventListener('click', enableBrowserNotifications);

  async function loadHistory(reset = true) {
    const container = document.getElementById('history');
    if (reset) { historyOffset = 0; container.replaceChildren(); }
    const data = await api.request('/history?offset=' + historyOffset);
    if (reset && !data.items.length) {
      container.append(el('p', '当前浏览器还没有历史报告。', 'drawer-note'));
    }
    for (const entry of data.items) {
      const item = el('div', null, 'drawer-item');
      const titleBtn = el('button', entry.branch.name || '餐厅报告', 'drawer-item-title');
      titleBtn.type = 'button';
      titleBtn.addEventListener('click', () => {
        closeDrawer();
        openReportWithPullAnimation(entry.report_id);
      });
      const meta = el('p', formatDateTime(entry.generated_at), 'drawer-item-meta');
      const actions = el('div', null, 'drawer-item-actions');
      const viewBtn = el('button', '展开查看', 'btn-secondary');
      viewBtn.type = 'button';
      viewBtn.addEventListener('click', () => {
        closeDrawer();
        openReportWithPullAnimation(entry.report_id);
      });
      const removeBtn = el('button', '删除', 'btn-danger');
      removeBtn.type = 'button';
      removeBtn.addEventListener('click', async () => {
        if (!confirm('删除后报告和关联分享将停止访问，确定删除吗？')) return;
        try {
          await api.request('/history/' + encodeURIComponent(entry.history_id), { method: 'DELETE' });
          await loadHistory(true);
          await loadNotifications(true);
        } catch (err) {
          setMessage(err.message, true);
        }
      });
      actions.append(viewBtn, removeBtn);
      item.append(titleBtn, meta, actions);
      container.append(item);
    }
    historyOffset = data.next_offset;
    document.getElementById('more-history').hidden = historyOffset === null;
  }

  async function loadNotifications(reset = true) {
    if (loadingNotifications) return;
    loadingNotifications = true;
    const status = document.getElementById('notification-status');
    try {
      const offset = reset ? 0 : notificationOffset;
      const data = await api.request('/notifications?offset=' + offset);
      const firstLoad = reset && !notificationsInitialized;
      if (firstLoad) notificationsInitialized = true;
      for (const entry of data.items) {
        const isNew = !seenNotificationIds.has(entry.notification_id);
        seenNotificationIds.add(entry.notification_id);
        if (isNew && !firstLoad && reset && !entry.read_at && entry.type === 'report_ready') {
          showDesktopNotification(entry.report_id, entry.branch && entry.branch.name);
        }
      }
      const container = document.getElementById('notifications');
      if (reset) container.replaceChildren();
      for (const entry of data.items) {
        const item = el('div', null, 'drawer-item');
        const titleBtn = el('button', (entry.branch.name || '餐厅') + '的报告已完成', 'drawer-item-title');
        titleBtn.type = 'button';
        titleBtn.addEventListener('click', () => {
          closeDrawer();
          openReportWithPullAnimation(entry.report_id);
        });
        const meta = el('p', formatDateTime(entry.created_at), 'drawer-item-meta');
        const actions = el('div', null, 'drawer-item-actions');
        if (entry.read_at) {
          actions.append(el('span', '已读', 'tag-read'));
        } else {
          const readBtn = el('button', '标记已读', 'btn-secondary');
          readBtn.type = 'button';
          readBtn.addEventListener('click', async () => {
            readBtn.disabled = true;
            try {
              await api.request('/notifications/' + encodeURIComponent(entry.notification_id) + '/read', { method: 'POST' });
              await loadNotifications(true);
            } catch (err) { status.textContent = err.message; }
            finally { readBtn.disabled = false; }
          });
          actions.append(readBtn);
        }
        item.append(titleBtn, meta, actions);
        container.append(item);
      }
      const unread = data.unread_count || 0;
      unreadCount.textContent = unread ? '(' + unread + ' 条未读)' : '';
      unreadBadge.textContent = String(unread);
      unreadBadge.hidden = unread <= 0;
      notificationOffset = data.next_offset;
      document.getElementById('more-notifications').hidden = notificationOffset === null;
      status.textContent = reset && !data.items.length ? '暂无报告通知。' : '';
    } catch (err) {
      status.textContent = '通知读取失败，稍后自动重试。';
    } finally {
      loadingNotifications = false;
    }
  }

  document.getElementById('refresh-history').addEventListener('click', () => loadHistory(true).catch(() => {}));
  document.getElementById('more-history').addEventListener('click', () => loadHistory(false).catch(() => {}));
  document.getElementById('more-notifications').addEventListener('click', () => loadNotifications(false));

  // ---------- Act 2: Search -> Branch Confirm -> Task Polling ----------
  function updateStageTrack(state) {
    const order = ['queued', 'collecting', 'analysing'];
    const idx = order.indexOf(state);
    document.querySelectorAll('.stage-step').forEach((step) => {
      const s = step.dataset.stage;
      const sIdx = order.indexOf(s);
      step.classList.remove('active', 'done');
      if (state === 'done') {
        step.classList.add('done');
      } else if (idx >= 0) {
        if (sIdx < idx) step.classList.add('done');
        else if (sIdx === idx) step.classList.add('active');
      }
    });
  }

  async function pollJob() {
    if (!activeJob) return;
    try {
      const job = await api.request('/jobs/' + encodeURIComponent(activeJob));
      const running = ['queued', 'collecting', 'analysing'].includes(job.state);
      setBusy(running);
      updateStageTrack(job.state);
      taskStateEl.textContent = (jobStateLabels[job.state] || job.state)
        + (job.progress ? ' · ' + job.progress : '')
        + (job.error ? ' · ' + job.error : '');
      cancelTaskBtn.hidden = !running;
      cancelTaskBtn.disabled = !!job.cancel_requested;
      cancelTaskBtn.textContent = job.cancel_requested ? '正在安全停止...' : '取消任务';
      taskNewSearchBtn.hidden = running;

      if (job.state === 'done' && job.report_id) {
        activeReportId = job.report_id;
        openReadyReportBtn.hidden = false;
        showDesktopNotification(job.report_id, (job.branch && job.branch.name) || activeBranchName);
        loadHistory(true).catch(() => {});
        loadNotifications(true);
        // Signature payoff: mascot pulls the dialog open into full-screen report!
        await openReportWithPullAnimation(job.report_id);
        return;
      }
      if (running) {
        pollingTimer = setTimeout(pollJob, 2000);
      }
    } catch (err) {
      setBusy(false);
      taskStateEl.textContent = '读取任务状态失败，请稍后重试：' + err.message;
      taskNewSearchBtn.hidden = false;
    }
  }

  async function startJob(branch, button) {
    button.disabled = true;
    activeBranchName = branch.name || '餐厅';
    setBusy(true);
    try {
      const job = await api.request('/jobs', {
        method: 'POST',
        headers: { 'Idempotency-Key': crypto.randomUUID() },
        body: { store: activeBranchName, branch_id: branch.branch_id, branch_confirmed: true },
      });
      clearTimeout(pollingTimer);
      activeJob = job.id;
      taskBranchTitle.textContent = '正在分析 · ' + activeBranchName;
      openReadyReportBtn.hidden = true;
      taskNewSearchBtn.hidden = true;
      showDialogPanel('task');
      updateStageTrack('queued');
      taskStateEl.textContent = '任务已提交，小人正在认真分析评论...';
      await pollJob();
    } catch (err) {
      setBusy(false);
      candidatesHint.textContent = err.message;
      candidatesHint.className = 'dialog-status error';
    } finally {
      button.disabled = false;
    }
  }

  searchForm.addEventListener('submit', async (event) => {
    event.preventDefault();
    const q = restaurantInput.value.trim();
    const city = cityInput.value.trim();
    if (!q || !city) return;

    searchBtn.disabled = true;
    setBusy(true);
    candidatesEl.replaceChildren();
    setMessage('正在搜索候选分店，小人思考中...');

    const params = new URLSearchParams({ q, city, source: sourceSelect.value });
    const code = cityCodeInput.value.trim();
    if (code) params.set('city_code', code);

    try {
      const data = await api.request('/branches?' + params);
      setBusy(false);
      if (!data.items.length) {
        setMessage('未找到匹配分店，请尝试调整餐厅名称、城市或切换平台。', true);
        return;
      }
      setMessage('');
      candidatesHint.textContent = '共找到 ' + data.items.length + ' 家候选分店，请核对地址后确认：';
      candidatesHint.className = 'dialog-status';
      for (const branch of data.items) {
        const card = el('div', null, 'candidate-card');
        const info = el('div', null, 'candidate-info');
        info.append(
          el('h3', branch.name || '餐厅'),
          el('p', [branch.city, branch.address].filter(Boolean).join(' · ') || '地址未提供'),
        );
        const confirmBtn = el('button', '确认并分析', 'btn-primary');
        confirmBtn.type = 'button';
        confirmBtn.addEventListener('click', () => startJob(branch, confirmBtn));
        card.append(info, confirmBtn);
        candidatesEl.append(card);
      }
      showDialogPanel('candidates');
    } catch (err) {
      setBusy(false);
      setMessage(err.message, true);
    } finally {
      searchBtn.disabled = false;
    }
  });

  backToSearchBtn.addEventListener('click', () => {
    showDialogPanel('search');
    restaurantInput.focus();
  });

  taskNewSearchBtn.addEventListener('click', () => {
    clearTimeout(pollingTimer);
    activeJob = null;
    setBusy(false);
    showDialogPanel('search');
  });

  cancelTaskBtn.addEventListener('click', async () => {
    if (!activeJob) return;
    cancelTaskBtn.disabled = true;
    try {
      await api.request('/jobs/' + encodeURIComponent(activeJob) + '/cancel', { method: 'POST' });
      clearTimeout(pollingTimer);
      await pollJob();
    } catch (err) {
      taskStateEl.textContent = '取消请求失败：' + err.message;
    }
  });

  openReadyReportBtn.addEventListener('click', () => {
    if (activeReportId) openReportWithPullAnimation(activeReportId);
  });

  // ---------- Act 4: Mascot Pulls Dialog Open -> Full-Screen Report ----------
  async function openReportWithPullAnimation(reportId) {
    if (!reportId) return;
    activeReportId = reportId;
    if (!introDone) finishVortex();
    setBusy(false);

    // Pre-fetch report while mascot prepares the pull gesture
    let reportData;
    try {
      reportData = await api.request('/reports/' + encodeURIComponent(reportId));
    } catch (err) {
      setMessage('读取报告失败：' + err.message, true);
      showDialogPanel('search');
      return;
    }

    const prefersReduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    renderFullReport(reportData);
    reportTopbarTitle.textContent = (reportData.branch && reportData.branch.name) || '餐厅分析报告';
    reportStandaloneLink.href = 'report.html#report=' + encodeURIComponent(reportId);
    reportStatus.textContent = '';
    reportSharing.hidden = false;
    shareResult.replaceChildren();
    loadShares(reportId).catch(() => {});

    if (prefersReduced) {
      reportScreen.hidden = false;
      setPhase('report');
      return;
    }

    // Step 1: Mascot flashes excited arms-wide pulling pose & box expands toward fullscreen!
    setPhase('expanding');
    setTimeout(() => {
      reportScreen.hidden = false;
      reportScreen.scrollTop = 0;
      requestAnimationFrame(() => setPhase('report'));
    }, 560);
  }

  function collapseReportToDialog() {
    setPhase('dialog');
    showDialogPanel('search');
    setTimeout(() => {
      if (!body.classList.contains('phase-report')) {
        reportScreen.hidden = true;
      }
    }, 340);
  }

  reportBackBtn.addEventListener('click', collapseReportToDialog);
  reportJumpShare.addEventListener('click', () => {
    reportSharing.scrollIntoView({ behavior: 'smooth', block: 'start' });
  });

  // ---------- Render Full-Screen Report (All DineLens features & security invariants) ----------
  function renderFullReport(report) {
    reportBody.replaceChildren();
    const branch = report.branch || {};

    // 1. Hero Overview Card
    const hero = el('section', null, 'report-card report-hero');
    const heroTop = el('div', null, 'hero-top');
    const heroBranch = el('div', null, 'hero-branch');
    heroBranch.append(
      el('h2', branch.name || '餐厅'),
      el('p', [branch.city, branch.address].filter(Boolean).join(' · ') || '地址未提供', 'hero-address'),
    );
    const scoreBox = el('div', null, 'hero-score-box');
    scoreBox.append(
      el('div', report.score.value === null ? '暂无' : report.score.value.toFixed(1) + ' / 5', 'hero-score-val'),
      el('div', methodLabels[report.score.method] || report.score.method, 'hero-score-sub'),
    );
    heroTop.append(heroBranch, scoreBox);
    hero.append(heroTop);

    // KPI chips
    const chips = el('div', null, 'kpi-strip');
    chips.append(
      el('span', '有效评分 ' + (report.score.valid_count ?? 0) + ' 条', 'kpi-chip accent'),
      el('span', '保留评论 ' + (report.counts.retained ?? 0) + ' 条', 'kpi-chip'),
      el('span', '标记可疑 ' + (report.counts.flagged ?? 0) + ' 条', 'kpi-chip'),
    );
    if (report.counts.uncertain) {
      chips.append(el('span', '未判定排除 ' + report.counts.uncertain + ' 条', 'kpi-chip'));
    }
    if (report.score.raw_mean !== null && report.score.raw_mean !== undefined) {
      chips.append(el('span', '原始平均分 ' + report.score.raw_mean.toFixed(1), 'kpi-chip'));
    }
    if (report.negative_rate_interval) {
      const iv = report.negative_rate_interval;
      chips.append(el('span', '95% Wilson 负面区间 ' + (iv.lower * 100).toFixed(1) + '%–' + (iv.upper * 100).toFixed(1) + '%', 'kpi-chip'));
    }
    hero.append(chips);

    // Rating distribution visual bars (5 -> 1)
    const dist = report.rating_distribution || {};
    const distEntries = Object.entries(dist).sort((a, b) => Number(b[0]) - Number(a[0]));
    const totalRated = distEntries.reduce((acc, [, c]) => acc + Number(c || 0), 0);
    if (totalRated > 0) {
      const bars = el('div', null, 'dist-bars');
      for (const [star, count] of distEntries) {
        const row = el('div', null, 'dist-row star-' + star);
        const track = el('div', null, 'dist-track');
        const fill = el('div', null, 'dist-fill');
        fill.style.width = Math.max(2, (Number(count) / totalRated) * 100).toFixed(1) + '%';
        track.append(fill);
        row.append(el('span', star + ' 分'), track, el('span', count + ' 条'));
        bars.append(row);
      }
      hero.append(bars);
    }

    // Warnings
    if (report.source_mode === 'fixture') {
      hero.append(el('div', '本报告使用自动化测试样本。', 'warning-banner'));
    }
    for (const warning of report.warnings || []) {
      let text = warningLabels[warning] || warning;
      if (warning === 'DATA_INCOMPLETE' && Array.isArray(report.failed_sources) && report.failed_sources.length) {
        const missing = [...new Set(report.failed_sources.map((i) => sourceLabels[i.source] || i.source))];
        const used = [...new Set((report.sources || []).map((s) => sourceLabels[s] || s))];
        text = '数据不完整（缺少来源：' + missing.join('、') + '）'
          + (used.length ? '，本次结果来自替代来源：' + used.join('、') + '。' : '。');
      }
      hero.append(el('div', text, 'warning-banner'));
    }

    // Metadata grid
    const meta = el('dl', null, 'meta-grid');
    const addMeta = (label, value) => {
      const item = el('div', null, 'meta-item');
      item.append(el('dt', label), el('dd', value));
      meta.append(item);
    };
    const sources = (Array.isArray(report.sources) && report.sources.length ? report.sources : [branch.source]).filter(Boolean);
    const modeLabel = report.source_mode === 'live' ? '实时采集' : report.source_mode === 'fixture' ? '自动化测试样本' : (report.source_mode || '未提供');
    addMeta('数据来源', sources.map((s) => sourceLabels[s] || s).join('、') || '未提供');
    addMeta('采集模式', modeLabel);
    if (report.collected_at) addMeta('采集时间', formatDateTime(report.collected_at));
    if (report.cache_reused === true) addMeta('数据复用', '已复用 30 天内采集缓存');
    if (report.generated_at) addMeta('分析时间', formatDateTime(report.generated_at));
    if (report.review_period && (report.review_period.start || report.review_period.end)) {
      addMeta('评论时间范围', (report.review_period.start ? formatDate(report.review_period.start) : '未知')
        + ' 至 ' + (report.review_period.end ? formatDate(report.review_period.end) : '未知'));
    }
    addMeta('分析引擎', report.versions.pipeline + ' · ' + report.versions.model);
    const sampleParts = [
      '收到 ' + (report.counts.received ?? 0),
      '去重 ' + (report.counts.unique ?? 0),
      '保留 ' + (report.counts.retained ?? 0),
    ];
    if ((report.score.missing_dates ?? 0) > 0) sampleParts.push('无日期 ' + report.score.missing_dates);
    if ((report.score.invalid_ratings ?? 0) > 0) sampleParts.push('无效评分 ' + report.score.invalid_ratings);
    addMeta('样本汇总', sampleParts.join(' · '));
    hero.append(meta);
    reportBody.append(hero);

    // 2. Methodology & Limitations
    const limitations = el('section', null, 'report-card limitations-card');
    limitations.append(
      el('h2', '方法说明与局限'),
      el('p', '评分采用贝叶斯收缩（样本量平滑）与时间衰减加权（半衰期 180 天）。样本较少或缺少有效日期时，分数会更接近先验基准分。'),
      el('p', '筛查规则与模型只用于识别高置信的刷评、广告或存疑内容，不能保证识别全部虚假评论，且只覆盖所选来源当前可见的样本。'),
      el('p', '本报告仅供用餐决策参考，不构成对商家的官方认定或食品安全保证。'),
    );
    reportBody.append(limitations);

    // 3. Aspects Table + Visual Ratio Bars
    const aspectsSec = el('section', null, 'report-card');
    aspectsSec.append(el('h2', '各方面观点'));
    const wrap = el('div', null, 'table-wrap');
    const table = el('table');
    const thead = el('thead');
    const hrow = el('tr');
    for (const h of ['方面', '正负比例', '正面', '负面', '褒贬并存', '中性', '未确定']) {
      hrow.append(el('th', h));
    }
    thead.append(hrow);
    table.append(thead);
    const tbody = el('tbody');
    for (const a of report.aspects || []) {
      const tr = el('tr');
      tr.append(el('td', aspectLabels[a.aspect] || a.aspect));
      const barTd = el('td');
      const totalPN = (a.positive || 0) + (a.negative || 0);
      const bar = el('div', null, 'aspect-bar');
      if (totalPN > 0) {
        const pos = el('div', null, 'aspect-bar-pos');
        pos.style.width = ((a.positive / totalPN) * 100).toFixed(1) + '%';
        const neg = el('div', null, 'aspect-bar-neg');
        neg.style.width = ((a.negative / totalPN) * 100).toFixed(1) + '%';
        bar.append(pos, neg);
      }
      barTd.append(bar);
      tr.append(barTd);
      for (const v of [a.positive, a.negative, a.mixed, a.neutral, a.unknown]) {
        tr.append(el('td', String(v)));
      }
      tbody.append(tr);
    }
    table.append(tbody);
    wrap.append(table);
    aspectsSec.append(wrap);
    reportBody.append(aspectsSec);

    // 4. Evidence Quotes
    const quotesSec = el('section', null, 'report-card');
    quotesSec.append(
      el('h2', '评论原文依据'),
      el('p', '“不认同”标记仅对本次页面展示生效，刷新、重开或分享页仍显示系统原标签，不会修改已保存的报告或评分。', 'drawer-note'),
    );
    const grid = el('div', null, 'evidence-grid');
    if (!(report.summary || []).length) {
      grid.append(el('p', '暂无可用的原文摘要。', 'drawer-note'));
    }
    for (const item of report.summary || []) {
      const card = el('article', null, 'evidence-card');
      card.append(
        el('h3', (aspectLabels[item.aspect] || item.aspect) + ' · ' + (polarityLabels[item.polarity] || item.polarity)),
        el('blockquote', item.quote ?? '这条原文证据已到期，完整原文已按保留策略清理。'),
        el('small', '评论标识 ' + item.review_id, 'evidence-id'),
      );
      if (item.quote !== null && item.full_text && item.full_text !== item.quote) {
        const details = el('details', null, 'evidence-full');
        details.append(el('summary', '查看完整评论原文'), el('p', item.full_text));
        card.append(details);
      }
      const actions = el('div', null, 'evidence-actions');
      const href = safeHttpUrl(item.url);
      if (href) {
        const link = el('a', '查看原评论');
        link.href = href;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        actions.append(link);
      }
      let pressed = false;
      const disagree = el('button', '不认同此条', 'disagree-btn');
      disagree.type = 'button';
      disagree.setAttribute('aria-pressed', 'false');
      disagree.addEventListener('click', () => {
        pressed = !pressed;
        disagree.setAttribute('aria-pressed', pressed ? 'true' : 'false');
        disagree.textContent = pressed ? '已标记不认同（仅本次页面）' : '不认同此条';
      });
      actions.append(disagree);
      card.append(actions);
      grid.append(card);
    }
    quotesSec.append(grid);
    reportBody.append(quotesSec);

    // 5. Screening Records (collapsible)
    if (report.screening && Array.isArray(report.screening.assessments)) {
      const screenSec = el('section', null, 'report-card');
      screenSec.append(el('h2', '筛查记录'));
      const details = el('details', null, 'evidence-full');
      details.append(el('summary', '展开查看全部 ' + report.screening.assessments.length + ' 条筛查明细（仅所有者可见）'));
      const list = el('div');
      list.style.marginTop = '10px';
      for (const item of report.screening.assessments) {
        list.append(el('p', item.review_id + ' · ' + (decisionLabels[item.decision] || item.decision)
          + (item.reasons && item.reasons.length ? ' · ' + item.reasons.map((r) => reasonLabels[r] || r).join('，') : '')));
      }
      details.append(list);
      screenSec.append(details);
      reportBody.append(screenSec);
    }
  }

  // ---------- Share Management inside Full-Screen Report ----------
  async function loadShares(reportId) {
    const data = await api.request('/reports/' + encodeURIComponent(reportId) + '/shares');
    shareListEl.replaceChildren();
    for (const share of data.items || []) {
      const row = el('div', null, 'share-row');
      row.append(el('span', '到期时间 ' + formatDateTime(share.expires_at) + (share.revoked_at ? ' · 已撤销' : '')));
      if (!share.revoked_at) {
        const revokeBtn = el('button', '撤销分享', 'btn-secondary');
        revokeBtn.type = 'button';
        revokeBtn.addEventListener('click', async () => {
          revokeBtn.disabled = true;
          try {
            await api.request('/shares/' + encodeURIComponent(share.share_id), { method: 'DELETE' });
            await loadShares(reportId);
          } catch (err) {
            reportStatus.textContent = err.message;
          }
        });
        row.append(revokeBtn);
      }
      shareListEl.append(row);
    }
  }

  createShareBtn.addEventListener('click', async () => {
    if (!activeReportId) return;
    createShareBtn.disabled = true;
    try {
      const data = await api.request('/reports/' + encodeURIComponent(activeReportId) + '/shares', { method: 'POST' });
      const shareHref = new URL(data.share_url, location.href).href;
      const box = el('div', null, 'share-link-box');
      const link = el('a', shareHref);
      link.href = shareHref;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      const copyBtn = el('button', '复制链接', 'btn-secondary');
      copyBtn.type = 'button';
      copyBtn.addEventListener('click', async () => {
        try {
          await navigator.clipboard.writeText(shareHref);
          copyBtn.textContent = '已复制';
          setTimeout(() => { copyBtn.textContent = '复制链接'; }, 1600);
        } catch {
          copyBtn.textContent = '请手动复制';
        }
      });
      box.append(link, copyBtn);
      shareResult.replaceChildren(box);
      await loadShares(activeReportId);
    } catch (err) {
      reportStatus.textContent = err.message;
    } finally {
      createShareBtn.disabled = false;
    }
  });

  // ---------- Boot ----------
  updateBrowserNotifyUi();
  checkBackend();
  setInterval(() => { if (!document.hidden) checkBackend(); }, 30000);
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) {
      checkBackend();
      loadNotifications(true);
    }
  });

  // Load notifications badge in background; if URL hash asks for a report directly, jump straight there
  loadNotifications(true);
  setInterval(() => { if (!document.hidden) loadNotifications(true); }, 10000);

  const hashParams = new URLSearchParams(location.hash.slice(1));
  const initialReport = hashParams.get('report');
  if (initialReport) {
    finishVortex();
    openReportWithPullAnimation(initialReport);
  } else {
    startVortex();
  }
})();
