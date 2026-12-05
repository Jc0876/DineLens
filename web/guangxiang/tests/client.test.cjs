const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function clientWith(fetch, session = true) {
  const context = vm.createContext({ fetch, AbortController, setTimeout, clearTimeout,
    location: { pathname: '/web/guangxiang/analysis.html' } });
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../recovery-client.js'), 'utf8'), context);
  const client = vm.runInContext('new RecoveryClient()', context);
  if (session) client.sessionPromise = Promise.resolve('csrf-test');
  return client;
}

const json = (body, status = 200) => new Response(JSON.stringify(body), { status });

test('proxy and HTML failures become readable messages while preserving status', async t => {
  const cases = [
    [503, { error: 'backend_offline', detail: 'SECRET upstream host' }, '无法连接分析服务'],
    [500, { error: 'backend_not_configured', detail: 'BACKEND_URL secret' }, '配置后端地址'],
    [422, { detail: [{ loc: ['q'], msg: 'too short' }] }, '核对餐厅'],
    [429, { detail: 'internal rate limit' }, '过于频繁'],
    [403, { detail: 'Invalid CSRF token' }, '访问来源'],
    [502, null, '暂时不可用']
  ];
  for (const [status, body, message] of cases) {
    await t.test(String(status), async () => {
      const client = clientWith(async () => body === null
        ? new Response('<html>SECRET gateway</html>', { status }) : json(body, status));
      await assert.rejects(client.request('/branches'), error => {
        assert.equal(error.status, status);
        assert.ok(error.message.includes(message));
        assert.ok(!/SECRET|Invalid CSRF|\{/.test(error.message));
        return true;
      });
    });
  }
});

test('network failure and malformed success keep uncertain write outcomes identifiable', async () => {
  const network = clientWith(async () => { throw new TypeError('Failed to fetch'); });
  await assert.rejects(network.request('/jobs', { method: 'POST', body: {} }), error =>
    error.code === 'network_error' && error.requestSent && /检查网络/.test(error.message));
  const malformed = clientWith(async () => new Response('<html>wrong origin</html>'));
  await assert.rejects(malformed.request('/jobs', { method: 'POST' }), error =>
    error.code === 'invalid_response' && error.requestSent);
});

test('timeout releases the caller with a readable error', async () => {
  const client = clientWith((url, options) => new Promise((resolve, reject) => {
    options.signal.addEventListener('abort', () => reject(new Error('aborted')), { once: true });
  }));
  await assert.rejects(client.request('/jobs', { timeout: 10 }), error => error.code === 'timeout');
});

test('session failure is retryable and never sends the business POST', async () => {
  const urls = [];
  let offline = true;
  const client = clientWith(async (url, options = {}) => {
    urls.push(url);
    if (offline) throw new TypeError('offline');
    return json(url === '/owner-session' ? { csrf_token: 'new-token' } : { id: 'job' });
  }, false);
  await assert.rejects(client.request('/jobs', { method: 'POST' }), error => error.requestSent === false);
  assert.deepEqual(urls, ['/owner-session']);
  offline = false;
  assert.equal((await client.request('/jobs', { method: 'POST' })).id, 'job');
});

test('session creation is shared, and writes retain CSRF and idempotency headers', async () => {
  const calls = [];
  let sessions = 0;
  const client = clientWith(async (url, options = {}) => {
    calls.push({ url, options });
    if (url === '/owner-session') {
      sessions++;
      return options.method === 'POST' ? json({ csrf_token: 'csrf-created' }, 201) : json({}, 401);
    }
    return json({ id: 'job' });
  }, false);
  await Promise.all([client.request('/history'), client.request('/jobs', {
    method: 'POST', headers: { 'Idempotency-Key': 'same-attempt' }, body: { store: 'Test' }
  })]);
  assert.equal(sessions, 2); // One GET and one POST for both concurrent callers.
  const write = calls.find(call => call.url === '/jobs').options;
  assert.equal(write.credentials, 'include');
  assert.equal(write.headers['X-CSRF-Token'], 'csrf-created');
  assert.equal(write.headers['Idempotency-Key'], 'same-attempt');
  assert.equal(JSON.parse(write.body).store, 'Test');
});

test('401 refresh retries a write with the original idempotency key', async () => {
  const keys = [];
  const client = clientWith(async (url, options = {}) => {
    if (url === '/owner-session') return json({ csrf_token: 'refreshed' });
    keys.push(options.headers['Idempotency-Key']);
    return keys.length === 1 ? json({}, 401) : json({ id: 'original-job' });
  });
  assert.equal((await client.request('/jobs', { method: 'POST', headers: { 'Idempotency-Key': 'original' } })).id, 'original-job');
  assert.deepEqual(keys, ['original', 'original']);
});

test('204 needs no JSON body, and business validation stays understandable', async () => {
  assert.equal(await clientWith(async () => new Response(null, { status: 204 })).request('/notifications/read', { method: 'POST' }), null);
  await assert.rejects(clientWith(async () => json({ detail: '请确认目标分店。' }, 422)).request('/jobs'),
    error => error.message === '请确认目标分店。');
});
