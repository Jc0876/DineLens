/* Standalone analysis page. Existing team pages and backend remain unchanged. */
const client = new RecoveryClient();
const byId = id => document.getElementById(id);
const labels = { queued: '排队中', collecting: '采集中', analysing: '分析中', done: '已完成',
  failed: '失败', cancelled: '已取消', needs_operator: '需要人工处理' };
const activeStates = ['queued', 'collecting', 'analysing'];
let activeJob = null;
let pendingSubmission = null;
let timer = null;
let searching = false;
let submitting = false;
let polling = false;
let cancelling = false;
let taskRunning = false;
let cancelRequested = false;

function notify(text, error = false) {
  byId('message').textContent = text;
  byId('message').className = error ? 'error' : '';
}

function updateActions() {
  const busy = submitting || taskRunning || pendingSubmission !== null;
  byId('search-button').disabled = searching || busy;
  for (const button of document.querySelectorAll('#candidates button')) button.disabled = busy;
  byId('retry-start').hidden = pendingSubmission === null;
  byId('retry-start').disabled = submitting;
  byId('resume').disabled = polling || cancelling;
  byId('cancel').disabled = polling || cancelling || cancelRequested;
}

function taskNotice(text, error = false) {
  byId('task-message').textContent = text;
  byId('task-message').className = error ? 'error' : '';
}

function renderJob(job) {
  const known = Object.hasOwn(labels, job.state);
  taskRunning = !known || activeStates.includes(job.state);
  cancelRequested = Boolean(job.cancel_requested);
  byId('task-state').textContent = known ? labels[job.state] : '任务状态暂无法识别';
  const hints = {
    queued: '任务正在排队，请等待。', collecting: '正在获取评论，请等待。', analysing: '正在分析评论，请等待。',
    done: '分析已完成，可打开报告。', cancelled: '任务已取消，可重新选择分店开始分析。',
    failed: '分析未完成，请联系操作人员检查任务原因；处理后可重新发起分析。',
    needs_operator: '任务需要人工处理。请联系操作人员检查评论来源的登录状态或平台验证，并按后台流程处理。'
  };
  taskNotice(known ? hints[job.state] : '请稍后恢复查询，确认原任务状态后再操作。',
    !known || ['failed', 'needs_operator'].includes(job.state));
  byId('cancel').hidden = !known || !taskRunning;
  byId('cancel').textContent = cancelRequested ? '等待任务安全停止' : '取消任务';
  byId('resume').hidden = known;
  byId('report-link').hidden = job.state !== 'done' || !job.report_id;
  if (job.state === 'done' && job.report_id) {
    byId('report-link').href = '../report.html#report=' + encodeURIComponent(job.report_id);
  }
  updateActions();
}

async function poll() {
  if (!activeJob || polling || cancelling) return;
  clearTimeout(timer);
  polling = true;
  updateActions();
  try {
    const job = await client.request('/jobs/' + encodeURIComponent(activeJob));
    if (job?.id !== activeJob || typeof job.state !== 'string') {
      throw new Error('服务返回的任务信息不完整，请稍后恢复查询。');
    }
    renderJob(job);
    if (activeStates.includes(job.state)) timer = setTimeout(poll, 2000);
  } catch (error) {
    taskNotice('进度查询已暂停。' + error.message + ' 点击“恢复查询进度”继续查看原任务，不会创建新任务。', true);
    byId('resume').hidden = false;
    // Until a fresh read succeeds, keep new submissions locked and avoid cancelling stale state.
    byId('cancel').hidden = true;
  } finally {
    polling = false;
    updateActions();
  }
}

async function submitPending() {
  if (submitting || !pendingSubmission) return;
  submitting = true;
  updateActions();
  notify('正在确认分析任务，请勿重复提交。');
  const submission = pendingSubmission;
  try {
    const job = await client.request('/jobs', { method: 'POST',
      headers: { 'Idempotency-Key': submission.key }, body: submission.body });
    if (typeof job?.id !== 'string' || !job.id) {
      throw new DineLensError('服务返回的任务信息不完整。', { code: 'invalid_response' });
    }
    activeJob = job.id;
    pendingSubmission = null;
    taskRunning = true;
    byId('task').hidden = false;
    byId('task-state').textContent = '正在查询任务状态';
    byId('report-link').hidden = true;
    notify('分析任务已确认，请等待处理。');
    await poll();
  } catch (error) {
    const uncertain = error.requestSent !== false
      && (!error.status || error.status >= 500 || error.code === 'invalid_response');
    if (uncertain) {
      notify(error.message + ' 提交结果尚未确认，请保留此页面并点击“确认原提交结果”，避免重复创建任务。', true);
    } else {
      pendingSubmission = null;
      notify(error.message + ' 可检查后重新操作。', true);
    }
  } finally {
    submitting = false;
    updateActions();
  }
}

async function start(branch) {
  if (submitting || taskRunning || pendingSubmission) return;
  pendingSubmission = { key: crypto.randomUUID(), body: {
    store: branch.name || 'Restaurant', branch_id: branch.branch_id, branch_confirmed: true
  } };
  await submitPending();
}

byId('search-form').addEventListener('submit', async event => {
  event.preventDefault();
  if (searching || submitting || taskRunning || pendingSubmission) return;
  searching = true;
  updateActions();
  byId('candidates').replaceChildren();
  notify('正在搜索分店，来源响应可能需要一些时间。');
  const params = new URLSearchParams({ q: byId('restaurant').value.trim(),
    city: byId('city').value.trim(), source: byId('source').value });
  if (byId('city-code').value.trim()) params.set('city_code', byId('city-code').value.trim());
  try {
    const data = await client.request('/branches?' + params);
    if (!Array.isArray(data?.items) || data.items.some(branch => !branch
      || typeof branch.branch_id !== 'string' || !branch.branch_id.trim()
      || branch.branch_id.length > 128)) {
      throw new Error('服务返回的分店信息不完整，请稍后重新搜索。');
    }
    notify(data.items.length ? '请核对地址，确认要分析的分店。' : '未找到分店，请调整名称或城市。');
    for (const branch of data.items) {
      const article = document.createElement('article');
      const name = document.createElement('h3');
      name.textContent = branch.name || '餐厅';
      const address = document.createElement('p');
      address.textContent = [branch.city, branch.address].filter(Boolean).join(' · ');
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = '确认此分店并分析';
      button.addEventListener('click', () => start(branch));
      article.append(name, address, button);
      byId('candidates').append(article);
    }
  } catch (error) { notify(error.message, true); }
  finally { searching = false; updateActions(); }
});

byId('retry-start').addEventListener('click', submitPending);
byId('resume').addEventListener('click', poll);
byId('cancel').addEventListener('click', async () => {
  if (!activeJob || cancelling || polling || cancelRequested) return;
  cancelling = true;
  clearTimeout(timer);
  updateActions();
  try {
    await client.request('/jobs/' + encodeURIComponent(activeJob) + '/cancel', { method: 'POST' });
  } catch (error) {
    taskNotice('取消结果未确认。' + error.message + ' 请恢复查询原任务状态后再操作。', true);
    byId('resume').hidden = false;
    byId('cancel').hidden = true;
    return;
  } finally { cancelling = false; updateActions(); }
  await poll();
});
