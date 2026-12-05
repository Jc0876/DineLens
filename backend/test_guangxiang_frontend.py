"""Opt-in standalone frontend tests with an isolated real API and fixed test input.

DINELENS_BROWSER_TESTS=1 python -m pytest backend/test_guangxiang_frontend.py -q
"""
import os
from pathlib import Path
import socket
import threading
import time

import pytest
import uvicorn

from .app import create_app
from .test_analysis import BRANCH
from .test_integration import FixedCollector

pytestmark = pytest.mark.skipif(os.getenv('DINELENS_BROWSER_TESTS') != '1', reason='Opt-in browser integration test')


@pytest.fixture
def frontend(tmp_path):
    from playwright.sync_api import sync_playwright
    release = threading.Event()

    class WaitingCollector(FixedCollector):
        def __call__(self, job, check):
            while not release.wait(0.05):
                check()
            return super().__call__(job, check)

    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    origin = f'http://127.0.0.1:{port}'
    app = create_app(database_path=tmp_path / 'frontend.db', collector=WaitingCollector(),
                     searcher=lambda *args, **kwargs: [BRANCH], origins=[origin])
    server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=port, log_level='error'))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.05)
    assert server.started
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel=os.getenv('DINELENS_BROWSER_CHANNEL', 'msedge'), headless=True)
            context = browser.new_context()
            page = context.new_page()
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(origin + '/web/guangxiang/analysis.html')
            page.locator('#restaurant').fill('测试餐厅')
            page.locator('#city').fill('杭州')
            try:
                yield page, app, release, origin
                assert errors == []
            finally:
                release.set()
                context.close()
                browser.close()
    finally:
        release.set()
        server.should_exit = True
        thread.join(10)


def search(page):
    page.locator('#search-button').click()
    page.get_by_role('button', name='确认此分店并分析').wait_for()


@pytest.mark.parametrize(('status', 'body', 'text'), [
    (503, '{"error":"backend_offline","detail":"SECRET tunnel"}', '无法连接分析服务'),
    (500, '{"error":"backend_not_configured","detail":"SECRET configuration"}', '配置后端地址'),
    (502, '<html>SECRET gateway error</html>', '服务暂时不可用'),
    (422, '{"detail":[{"loc":["query","q"],"msg":"invalid"}]}', '核对餐厅'),
])
def test_search_error_preserves_input_and_can_recover(frontend, status, body, text):
    from playwright.sync_api import expect
    page, _, _, _ = frontend
    page.route('**/branches?*', lambda route: route.fulfill(status=status, body=body))
    page.locator('#search-button').click()
    expect(page.locator('#message')).to_contain_text(text)
    expect(page.locator('#message')).not_to_contain_text('SECRET')
    expect(page.locator('#restaurant')).to_have_value('测试餐厅')
    expect(page.locator('#city')).to_have_value('杭州')
    expect(page.locator('#search-button')).to_be_enabled()
    page.unroute('**/branches?*')
    search(page)


def test_network_error_and_empty_search(frontend):
    from playwright.sync_api import expect
    page, _, _, _ = frontend
    page.route('**/branches?*', lambda route: route.abort('internetdisconnected'))
    page.locator('#search-button').click()
    expect(page.locator('#message')).to_contain_text('检查网络')
    expect(page.locator('#search-button')).to_be_enabled()
    page.unroute('**/branches?*')
    page.route('**/branches?*', lambda route: route.fulfill(json={'items': []}))
    page.locator('#search-button').click()
    expect(page.locator('#message')).to_contain_text('未找到分店')
    expect(page.locator('#restaurant')).to_have_value('测试餐厅')


@pytest.mark.parametrize('items', [
    [None],
    [{'name': '异常分店'}],
    [{'branch_id': '', 'name': '异常分店'}],
    [{'branch_id': ' ', 'name': '异常分店'}],
    [{'branch_id': 'x' * 129, 'name': '异常分店'}],
    [{'branch_id': 42, 'name': '异常分店'}],
    [{'branch_id': 'candidate', 'name': '正常分店'}, None],
])
def test_incomplete_candidates_cannot_create_jobs(frontend, items):
    from playwright.sync_api import expect
    page, app, _, _ = frontend
    page.route('**/branches?*', lambda route: route.fulfill(json={'items': items}))
    page.locator('#search-button').click()
    expect(page.locator('#message')).to_contain_text('分店信息不完整')
    expect(page.locator('#candidates button')).to_have_count(0)
    expect(page.locator('#search-button')).to_be_enabled()
    expect(page.locator('#restaurant')).to_have_value('测试餐厅')
    assert app.state.manager.list_jobs() == []
    page.unroute('**/branches?*')
    search(page)


@pytest.mark.parametrize('state', ['future_state', 'constructor', '__proto__'])
def test_unknown_task_state_keeps_submission_locked(frontend, state):
    from playwright.sync_api import expect
    page, app, _, _ = frontend
    reads = []

    def unknown_state(route):
        reads.append(route.request.url)
        route.fulfill(json={'id': route.request.url.rsplit('/', 1)[-1], 'state': state})

    page.route('**/jobs/*', unknown_state)
    search(page)
    page.get_by_role('button', name='确认此分店并分析').click()
    expect(page.locator('#task-state')).to_have_text('任务状态暂无法识别')
    expect(page.locator('#task-message')).to_contain_text('请稍后恢复查询')
    expect(page.locator('#search-button')).to_be_disabled()
    expect(page.locator('#candidates button')).to_be_disabled()
    expect(page.locator('#cancel')).to_be_hidden()
    expect(page.locator('#resume')).to_be_visible()
    page.clock.install()
    page.clock.fast_forward(3000)
    assert len(reads) == 1
    assert len(app.state.manager.list_jobs()) == 1
    page.unroute('**/jobs/*')
    page.locator('#resume').click()
    expect(page.locator('#task-state')).to_have_text('采集中')
    assert len(app.state.manager.list_jobs()) == 1


def test_lost_create_response_reuses_key_and_prevents_duplicate_jobs(frontend):
    from playwright.sync_api import expect
    page, app, release, _ = frontend
    keys = []

    def lose_first_response(route):
        if route.request.method != 'POST':
            route.continue_()
            return
        keys.append(route.request.headers['idempotency-key'])
        response = route.fetch()
        assert response.status == 201, response.text()
        if len(keys) == 1:
            route.abort('failed')  # The real backend already accepted the POST.
        else:
            route.fulfill(response=response)

    page.route('**/jobs', lose_first_response)
    search(page)
    page.get_by_role('button', name='确认此分店并分析').evaluate('(button) => { button.click(); button.click(); }')
    expect(page.locator('#retry-start')).to_be_visible()
    expect(page.locator('#retry-start')).to_be_enabled()
    expect(page.locator('#message')).to_contain_text('提交结果尚未确认')
    expect(page.locator('#search-button')).to_be_disabled()
    assert len(app.state.manager.list_jobs()) == 1
    page.locator('#retry-start').click()
    expect(page.locator('#task-state')).to_have_text('采集中')
    assert len(keys) == 2 and keys[0] == keys[1]
    assert len(app.state.manager.list_jobs()) == 1
    expect(page.locator('#retry-start')).to_be_hidden()
    expect(page.locator('#candidates button')).to_be_disabled()
    release.set()
    expect(page.locator('#report-link')).to_be_visible(timeout=10000)
    expect(page.locator('#search-button')).to_be_enabled()


def test_progress_recovery_reads_same_job_then_opens_existing_report(frontend):
    from playwright.sync_api import expect
    page, app, release, origin = frontend
    reads = []

    def interrupt_first_read(route):
        reads.append(route.request.url)
        if len(reads) == 1:
            route.abort('internetdisconnected')
        else:
            route.continue_()

    page.route('**/jobs/*', interrupt_first_read)
    search(page)
    page.get_by_role('button', name='确认此分店并分析').click()
    expect(page.locator('#resume')).to_be_visible()
    expect(page.locator('#task-message')).to_contain_text('不会创建新任务')
    expect(page.locator('#candidates button')).to_be_disabled()
    job_id = app.state.manager.list_jobs()[0]['id']
    screenshot = os.getenv('DINELENS_RECOVERY_SCREENSHOT_PATH')
    if screenshot:
        Path(screenshot).parent.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=screenshot, full_page=True)
    page.locator('#resume').click()
    expect(page.locator('#task-state')).to_have_text('采集中')
    assert reads[0] == reads[1] == origin + '/jobs/' + job_id
    assert len(app.state.manager.list_jobs()) == 1
    release.set()
    expect(page.locator('#report-link')).to_be_visible(timeout=10000)
    expect(page.locator('#resume')).to_be_hidden()
    page.locator('#report-link').click()
    expect(page.get_by_role('heading', name='评论原文依据')).to_be_visible()


@pytest.mark.parametrize(('state', 'hint'), [
    ('needs_operator', '请联系操作人员'), ('failed', '分析未完成'), ('cancelled', '任务已取消')
])
def test_terminal_state_has_next_step_without_polling_again(frontend, state, hint):
    from playwright.sync_api import expect
    page, _, _, _ = frontend
    reads = []

    def terminal(route):
        reads.append(route.request.url)
        route.fulfill(json={'id': route.request.url.rsplit('/', 1)[-1], 'state': state,
                            'error': 'SECRET internal error', 'report_id': None, 'cancel_requested': False})

    page.route('**/jobs/*', terminal)
    search(page)
    page.get_by_role('button', name='确认此分店并分析').click()
    expect(page.locator('#task-message')).to_contain_text(hint)
    expect(page.locator('#task-message')).not_to_contain_text('SECRET')
    expect(page.locator('#search-button')).to_be_enabled()
    expect(page.locator('#cancel')).to_be_hidden()
    expect(page.locator('#resume')).to_be_hidden()
    # Advance past the polling interval without sleeping in the test runner.
    page.clock.install()
    page.clock.fast_forward(3000)
    assert len(reads) == 1


def test_cancel_failure_requires_fresh_progress_before_retry(frontend):
    from playwright.sync_api import expect
    page, _, _, _ = frontend
    search(page)
    page.get_by_role('button', name='确认此分店并分析').click()
    expect(page.locator('#task-state')).to_have_text('采集中')
    page.route('**/jobs/*/cancel', lambda route: route.abort('internetdisconnected'))
    page.locator('#cancel').click()
    expect(page.locator('#task-message')).to_contain_text('取消结果未确认')
    expect(page.locator('#cancel')).to_be_hidden()
    page.unroute('**/jobs/*/cancel')
    page.locator('#resume').click()
    expect(page.locator('#cancel')).to_be_visible()
    page.locator('#cancel').click()
    expect(page.locator('#task-state')).to_have_text('已取消', timeout=10000)
    expect(page.locator('#search-button')).to_be_enabled()
