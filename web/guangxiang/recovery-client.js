/* Same-origin client for both Cloudflare Pages and the local /web mount. */
class DineLensError extends Error {
  constructor(message, { status = 0, code = 'request_failed', requestSent = true } = {}) {
    super(message);
    this.name = 'DineLensError';
    this.status = status;
    this.code = code;
    this.requestSent = requestSent;
  }
}

class RecoveryClient {
  constructor(base = location.pathname.startsWith('/web/') ? '' : '/api') {
    this.base = base.replace(/\/+$/, '');
    this.sessionPromise = null;
  }

  error(response, data) {
    const status = response.status;
    const code = typeof data?.error === 'string' ? data.error : 'request_failed';
    const messages = {
      backend_not_configured: '服务尚未配置完成，请联系操作人员配置后端地址后再试。',
      backend_offline: '暂时无法连接分析服务，请稍后重试；持续失败时请联系操作人员检查后端和隧道。'
    };
    const statusMessages = {
      401: '当前会话不可用，请重新打开页面；原有历史需要使用原浏览器凭证访问。',
      403: '当前操作未获允许，请联系操作人员检查访问来源和会话配置。',
      404: '请求的内容不存在或当前会话无权访问，请检查任务或报告是否仍然可用。',
      409: '当前状态不允许执行此操作，请先查询最新任务状态。',
      422: '输入信息不完整或来源需要人工处理，请核对餐厅、城市和城市代码。',
      429: '操作过于频繁，请稍后再试。'
    };
    // Only show short business validation messages, never raw JSON/HTML or server exceptions.
    const detail = status === 422 && typeof data?.detail === 'string'
      && /[\u4e00-\u9fff]/.test(data.detail) && data.detail.length <= 200 && !/[<>]/.test(data.detail)
      ? data.detail : null;
    return new DineLensError((Object.hasOwn(messages, code) ? messages[code] : null) || detail || statusMessages[status]
      || (status >= 500 ? '服务暂时不可用，请稍后重试；持续失败时请联系操作人员。' : '请求未能完成，请稍后重试。'),
    { status, code });
  }

  async send(path, options = {}, timeout = 60000) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeout);
    try {
      const response = await fetch(this.base + path, { ...options, signal: controller.signal });
      let data = null;
      if (response.status !== 204) {
        try { data = await response.json(); }
        catch (error) {
          if (controller.signal.aborted) throw error;
          if (response.ok) throw new DineLensError('服务返回的信息无法读取，请重试当前操作。',
            { status: response.status, code: 'invalid_response' });
        }
      }
      return { response, data };
    } catch (error) {
      if (error instanceof DineLensError) throw error;
      throw new DineLensError(controller.signal.aborted
        ? '等待服务响应超时，请检查连接后重试当前操作。'
        : '网络连接失败，请检查网络后重试当前操作。',
      { code: controller.signal.aborted ? 'timeout' : 'network_error' });
    } finally { clearTimeout(timer); }
  }

  async session() {
    if (!this.sessionPromise) {
      this.sessionPromise = (async () => {
        let { response, data } = await this.send('/owner-session', { credentials: 'include', cache: 'no-store' });
        if (response.status === 401) {
          ({ response, data } = await this.send('/owner-session', {
            method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' }, body: '{}'
          }));
        }
        if (!response.ok) throw this.error(response, data);
        if (typeof data?.csrf_token !== 'string' || !data.csrf_token) {
          throw new DineLensError('无法建立网页会话，请联系操作人员检查服务。', { code: 'invalid_response' });
        }
        return data.csrf_token;
      })().catch(error => {
        this.sessionPromise = null;
        error.requestSent = false; // The caller's business request has not been sent yet.
        throw error;
      });
    }
    return this.sessionPromise;
  }

  async request(path, { method = 'GET', body, headers = {}, timeout = 60000 } = {}, retry = true) {
    const csrf = await this.session();
    const options = { method, credentials: 'include', cache: 'no-store', headers: { ...headers } };
    if (method !== 'GET') options.headers['X-CSRF-Token'] = csrf;
    if (body !== undefined) {
      options.headers['Content-Type'] = 'application/json';
      options.body = JSON.stringify(body);
    }
    const { response, data } = await this.send(path, options, timeout);
    if (response.status === 401 && retry) {
      this.sessionPromise = null;
      return this.request(path, { method, body, headers, timeout }, false);
    }
    if (!response.ok) throw this.error(response, data);
    return data;
  }
}
