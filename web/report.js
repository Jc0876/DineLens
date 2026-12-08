const api = new DineLensClient();
const params = new URLSearchParams(location.hash.slice(1));
const reportId = params.get('report');
const shareToken = params.get('share');
const statusElement = document.getElementById('status');
const container = document.getElementById('report');
const aspectLabels = { food: '食物', service: '服务', price: '价格', atmosphere: '环境', hygiene: '卫生', queue: '排队/等待', other: '其他' };
const sourceLabels = { amap: '高德地图', baidu: '百度地图', meituan: '美团外卖' };
const polarityLabels = { positive: '正面', negative: '负面', mixed: '褒贬并存', neutral: '中性', unknown: '未确定' };
const decisionLabels = { retained: '已保留', flagged: '已标记可疑', uncertain: '未判定（已排除）' };
const methodLabels = { mean_v1: '平均分', bayesian_v1: '考虑样本量', bayesian_time_v1: '考虑样本量与评论时间' };
const reasonLabels = { PROMOTIONAL_REVIEW_OFFER: '评论推广或有偿评价邀约', NO_TEXT: '无可分析正文',
  NO_CLEAR_SENTIMENT: '规则无法确定情感', LLM_DISABLED: 'LLM 未启用', LLM_UNAVAILABLE: 'LLM 不可用',
  SUSPICIOUS_PROMOTION: '疑似代写/刷评邀约', MODEL_FLAGGED: '模型判定为可疑',
  SPAM_OR_IRRELEVANT: '垃圾信息或与用餐无关', ORGANIZED_FAKE: '疑似组织化虚假评论',
  NO_USABLE_DATE: '缺少可用评论日期',
  LLM_FALLBACK_RETAINED: '模型未启用或不可用，按降级策略保留了不确定评论。' };
const warningLabels = { LOW_RATING_SAMPLE: '有效评分少于 5 条，分数受样本量限制。', NO_NUMERIC_RATINGS: '没有可用于计算的数字评分。',
  NO_USABLE_TEXT: '没有可用于生成摘要的评论文本。', NO_USABLE_EVIDENCE: '本次数据没有可用的评分或文本证据。',
  EVIDENCE_EXPIRED: '原文证据已到期，引用停止展示。', REJECTED_SOURCE_RECORDS: '部分记录因分店或来源不匹配被排除。',
  UNCERTAIN_REVIEWS_EXCLUDED: '部分评论无法由规则确定，已从报告中排除。',
  LLM_DISABLED: 'LLM 未启用，未判定评论已排除。', LLM_UNAVAILABLE: 'LLM 不可用，未判定评论已排除。',
  HIGH_REMOVAL_RATE: '超过半数评论在筛查中被剔除或排除，结果仅供参考。',
  MISSING_REVIEW_DATES: '部分评论缺少可用日期，未计入综合评分。',
  DATA_INCOMPLETE: '数据不完整，部分评论来源不可用。',
  LLM_FALLBACK_RETAINED: '模型未启用或不可用，按降级策略保留了不确定评论，结果仅供参考。' };

function element(tag, text) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  return node;
}

function formatDateTime(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? String(value || '未提供') : date.toLocaleString();
}

function formatDate(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? String(value || '') : date.toLocaleDateString();
}

function safeHttpUrl(value) {
  try {
    const url = new URL(value);
    return url.protocol === 'http:' || url.protocol === 'https:' ? url.href : null;
  } catch {
    return null;
  }
}

function render(report) {
  container.replaceChildren();
  const branch = report.branch || {};
  const overview = element('section');
  overview.append(element('h2', branch.name || '餐厅'));
  overview.append(element('p', [branch.city, branch.address].filter(Boolean).join(' · ')));
  overview.append(element('p', report.score.value === null ? '综合分暂无数据' : report.score.value.toFixed(1) + ' / 5'));
  overview.lastChild.className = 'score';
  overview.append(element('p', '有效评分 ' + report.score.valid_count + ' 条 · 保留评论 ' + report.counts.retained + ' 条 · 标记可疑 ' + report.counts.flagged + ' 条'
    + (report.counts.uncertain ? ' · 未判定排除 ' + report.counts.uncertain + ' 条' : '')));
  overview.append(element('small', '评分方法 ' + (methodLabels[report.score.method] || report.score.method) + ' · 分析时间 ' + formatDateTime(report.generated_at)));
  overview.append(element('p', '评分分布 ' + (Object.entries(report.rating_distribution || {}).map(([score, count]) => score + ' 分 ' + count + ' 条').join('，') || '暂无数字评分')));
  if (report.score.raw_mean !== null && report.score.raw_mean !== undefined) {
    overview.append(element('p', '原始平均分 ' + report.score.raw_mean.toFixed(1) + '。综合分考虑样本量' + (report.score.method === 'bayesian_time_v1' ? '和评论时间。' : '。')));
  }
  if (report.source_mode === 'fixture') {
    const fixture = element('p', '本报告使用自动化测试样本。');
    fixture.className = 'warning';
    overview.append(fixture);
  }
  for (const warning of report.warnings || []) {
    let text = warningLabels[warning] || warning;
    if (warning === 'DATA_INCOMPLETE' && Array.isArray(report.failed_sources) && report.failed_sources.length) {
      const missing = [...new Set(report.failed_sources.map(item => sourceLabels[item.source] || item.source))];
      const used = [...new Set((report.sources || []).map(source => sourceLabels[source] || source))];
      text = '数据不完整（缺少来源：' + missing.join('、') + '）'
        + (used.length ? '，本次结果来自替代来源：' + used.join('、') + '。' : '。');
    }
    const message = element('p', text);
    message.className = 'warning';
    overview.append(message);
  }
  const interval = report.negative_rate_interval;
  if (interval) overview.append(element('p', '已分类正负面评论中的负面比例 95% Wilson 区间 ' + (interval.lower * 100).toFixed(1) + '%–' + (interval.upper * 100).toFixed(1) + '%'));
  overview.append(element('p', '分析版本 ' + report.versions.pipeline + ' · 模型或规则 ' + report.versions.model
    + (report.versions.screening ? ' · 筛查 ' + report.versions.screening : '')));

  const sources = (Array.isArray(report.sources) && report.sources.length ? report.sources : [branch.source]).filter(Boolean);
  const mode = report.source_mode === 'live' ? '实时采集' : report.source_mode === 'fixture' ? '自动化测试样本' : (report.source_mode || '未提供');
  const meta = element('dl');
  meta.className = 'meta-list';
  const addMeta = (label, value) => {
    const row = element('div');
    row.append(element('dt', label), element('dd', value));
    meta.append(row);
  };
  addMeta('数据来源', sources.map(source => sourceLabels[source] || source).join('、') || '未提供');
  addMeta('采集模式', mode);
  if (report.collected_at) addMeta('采集时间', formatDateTime(report.collected_at));
  if (report.cache_reused === true) addMeta('数据复用', '已复用 30 天内采集缓存');
  if (report.generated_at) addMeta('分析时间', formatDateTime(report.generated_at));
  if (report.review_period && (report.review_period.start || report.review_period.end)) {
    addMeta('评论时间范围', (report.review_period.start ? formatDate(report.review_period.start) : '未知')
      + ' 至 ' + (report.review_period.end ? formatDate(report.review_period.end) : '未知'));
  }
  overview.append(meta);

  const sample = ['收到 ' + (report.counts.received ?? 0) + ' 条', '去重后 ' + (report.counts.unique ?? 0) + ' 条',
    '保留 ' + (report.counts.retained ?? 0) + ' 条', '有效评分 ' + (report.score.valid_count ?? 0) + ' 条',
    '标记可疑 ' + (report.counts.flagged ?? 0) + ' 条'];
  if (report.counts.uncertain) sample.push('未判定排除 ' + report.counts.uncertain + ' 条');
  if ((report.score.missing_dates ?? 0) > 0) sample.push('无可用日期 ' + report.score.missing_dates + ' 条');
  if ((report.score.invalid_ratings ?? 0) > 0) sample.push('无效评分 ' + report.score.invalid_ratings + ' 条');
  overview.append(element('p', '样本汇总：' + sample.join(' · ')));
  container.append(overview);

  const limitations = element('section');
  limitations.className = 'limitations';
  limitations.append(element('h2', '方法说明与局限'));
  limitations.append(element('p', '评分采用贝叶斯收缩（样本量平滑）与时间衰减加权（半衰期 180 天）。样本较少或缺少有效日期时，分数会更接近先验基准分。'));
  limitations.append(element('p', '筛查规则与模型只用于识别高置信的刷评、广告或存疑内容，不能保证识别全部虚假评论，且只覆盖所选来源当前可见的样本。'));
  limitations.append(element('p', '本报告仅供用餐决策参考，不构成对商家的官方认定或食品安全保证。'));
  container.append(limitations);

  const aspects = element('section');
  aspects.append(element('h2', '各方面观点'));
  const wrap = element('div');
  wrap.className = 'table-wrap';
  const table = element('table');
  const headings = element('tr');
  for (const value of ['方面', '正面', '负面', '褒贬并存', '中性', '未确定']) headings.append(element('th', value));
  table.append(headings);
  for (const aspect of report.aspects) {
    const row = element('tr');
    for (const value of [aspectLabels[aspect.aspect] || aspect.aspect, aspect.positive, aspect.negative, aspect.mixed, aspect.neutral, aspect.unknown]) row.append(element('td', String(value)));
    table.append(row);
  }
  wrap.append(table);
  aspects.append(wrap);
  container.append(aspects);

  const quotes = element('section');
  quotes.append(element('h2', '评论原文依据'));
  quotes.append(element('p', '“不认同”标记仅对本次页面展示生效，刷新、重开或分享页仍显示系统原标签，不会修改已保存的报告或评分。'));
  if (!report.summary.length) quotes.append(element('p', '暂无可用的原文摘要。'));
  for (const item of report.summary) {
    const article = element('article');
    article.className = 'evidence-item';
    article.append(element('h3', (aspectLabels[item.aspect] || item.aspect) + ' · ' + polarityLabels[item.polarity]));
    article.append(element('blockquote', item.quote ?? '这条原文证据已到期，完整原文已按保留策略清理。'));
    const idNote = element('small', '评论标识 ' + item.review_id);
    idNote.className = 'evidence-id';
    article.append(idNote);
    if (item.quote !== null && item.full_text && item.full_text !== item.quote) {
      const details = element('details');
      details.className = 'evidence-full';
      details.append(element('summary', '查看完整评论原文'), element('p', item.full_text));
      article.append(details);
    }
    const actions = element('div');
    actions.className = 'actions evidence-actions';
    const href = safeHttpUrl(item.url);
    if (href) {
      const link = element('a', '查看原评论');
      link.href = href;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      actions.append(link);
    }
    let pressed = false;
    const disagree = element('button', '不认同此条');
    disagree.type = 'button';
    disagree.className = 'disagree-btn';
    disagree.setAttribute('aria-pressed', pressed ? 'true' : 'false');
    disagree.addEventListener('click', () => {
      pressed = !pressed;
      disagree.setAttribute('aria-pressed', pressed ? 'true' : 'false');
      disagree.textContent = pressed ? '已标记不认同（仅本次页面）' : '不认同此条';
    });
    actions.append(disagree);
    article.append(actions);
    quotes.append(article);
  }
  container.append(quotes);
  if (report.screening) {
    const screening = element('section');
    screening.append(element('h2', '筛查记录'));
    for (const item of report.screening.assessments) {
      screening.append(element('p', item.review_id + ' · ' + (decisionLabels[item.decision] || item.decision) +
        (item.reasons.length ? ' · ' + item.reasons.map(r => reasonLabels[r] || r).join('，') : '')));
    }
    container.append(screening);
  }
}

async function shareList() {
  const list = document.getElementById('share-list');
  const data = await api.request('/reports/' + encodeURIComponent(reportId) + '/shares');
  list.replaceChildren();
  for (const share of data.items) {
    const row = element('article');
    row.append(element('p', '到期时间 ' + new Date(share.expires_at).toLocaleString() + (share.revoked_at ? ' · 已撤销' : '')));
    if (!share.revoked_at) {
      const button = element('button', '撤销分享');
      button.className = 'secondary';
      button.addEventListener('click', async () => {
        try { await api.request('/shares/' + share.share_id, { method: 'DELETE' }); await shareList(); }
        catch (error) { statusElement.textContent = error.message; }
      });
      row.append(button);
    }
    list.append(row);
  }
}

document.getElementById('create-share').addEventListener('click', async () => {
  const button = document.getElementById('create-share');
  button.disabled = true;
  try {
    const data = await api.request('/reports/' + encodeURIComponent(reportId) + '/shares', { method: 'POST' });
    const link = element('a', new URL(data.share_url, location.href).href);
    link.href = link.textContent;
    document.getElementById('share-result').replaceChildren(link);
    await shareList();
  } catch (error) { statusElement.textContent = error.message; }
  finally { button.disabled = false; }
});

(async () => {
  try {
    let data;
    if (shareToken) {
      const response = await fetch(api.base + '/shared-report', { headers: { Authorization: 'Bearer ' + shareToken }, cache: 'no-store' });
      if (!response.ok) throw new Error('分享链接无效、已撤销、已过期或报告已删除。');
      data = await response.json();
    } else if (reportId) {
      data = await api.request('/reports/' + encodeURIComponent(reportId));
      document.getElementById('sharing').hidden = false;
      await shareList();
    } else throw new Error('缺少报告标识或分享凭证。');
    render(data);
    statusElement.textContent = shareToken ? '只读分享报告' : '我的报告';
  } catch (error) {
    statusElement.textContent = error.message;
    statusElement.className = 'error';
  }
})();
