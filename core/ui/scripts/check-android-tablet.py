"""Exercise the production Sunday M entry in Chromium with a local, read-only native fixture.

Build with vite.config.android-app.ts, then:
  python scripts/check-android-tablet.py path/to/android-dist [--screens path/to/screenshots]
Requires Python Playwright/Chromium. Never connects to a real user's backend or device.
"""
from argparse import ArgumentParser
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from playwright.sync_api import sync_playwright, expect


# user:“pad 的 sunday M 是不是 UI 不正常，该修修该适配适配”+(经过真实启动、导航、会话和旋转路径；只替代 native/后端边界)。
NATIVE = """
localStorage.setItem('lamtools.core.first-run.v1', JSON.stringify({ version: 1, completed: true }));
const project = { id: 'p1', name: '平板适配', work_root: '/work/pad' };
const session = { id: 's1', title: '输入与布局', project_id: project.id, metadata: {work_root: project.work_root}, status: 'idle' };
const callbacks = new Map(), events = new Map(); let next = 1;
const insets = { top: 28, bottom: 24, keyboard: 0 };
window.publishInsets = (keyboard) => {
  insets.keyboard = keyboard;
  for (const cb of events.get('insets') ?? []) callbacks.get(cb)?.({payload: {...insets}});
};
window.__TAURI_EVENT_PLUGIN_INTERNALS__ = {unregisterListener(){}};
window.__TAURI_INTERNALS__ = {
  metadata: {currentWindow: {label:'main'}, currentWebview: {label:'main'}},
  transformCallback(f) { const id = next++; callbacks.set(id, f); return id },
  unregisterCallback(id) { callbacks.delete(id) }, convertFileSrc(s){return s},
  async invoke(cmd, args={}) {
    if (cmd === 'plugin:event|listen') {
      const handlers = events.get(args.event) ?? []; handlers.push(args.handler); events.set(args.event, handlers); return next++;
    }
    if (cmd === 'window_insets') return {...insets};
    if (cmd === 'p2p_scan') {
      window.quickFlowScanCount = (window.quickFlowScanCount || 0) + 1;
      return {ticket: window.quickFlowScanTicket || null};
    }
    if (cmd === 'p2p_connect') {
      window.quickFlowDialCount = (window.quickFlowDialCount || 0) + 1;
      if (window.quickFlowDialState === 'pending') throw new Error('[pairing_pending] 等待电脑确认');
      throw new Error('deadline has elapsed');
    }

    if (cmd === 'core_rpc') return {sessions:[session], messages:[], models:[], groups:[], providers:[], plugins:[], items:[], records:[]};
    if (cmd === 'core_http') {
      const p = args.path.split('?')[0];
      const body = p === '/projects' ? {projects:[project]} : p === '/sessions' ? [session]
        : p === '/projects/p1' ? project : p === '/sessions/s1' ? session
        : p.endsWith('/sessions') ? {sessions:[session]} : {messages:[], items:[], entries:[], models:[], plugins:[], groups:[]};
      return {status:200, content_type:'application/json', body:JSON.stringify(body)};
    }
    return null;
  }
};
"""


# A synthetic desktop in the signed-in renderer transport. No live Windows desktop or
# private content is captured. The fixture keeps Layout/Platform/Viewer code native.
VIEWER_NATIVE = NATIVE.replace("    if (cmd === 'window_insets')", """
    if (cmd === 'p2p_status') return { view: 'connected', connected: true, peer: 'fixture-pc' };
    if (cmd === 'p2p_probe') return true;
    if (cmd === 'p2p_call') {
      if (args.method !== 'core_http') return this.invoke('core_rpc',args);
      const params = args.params;
      if (params.path.endsWith('/native-remote-desktop/frame')) {
        const c=document.createElement('canvas'); c.width=900; c.height=500;
        const ctx=c.getContext('2d'); ctx.fillStyle='#eef1f3'; ctx.fillRect(0,0,900,500);
        ctx.fillStyle='#1d252e'; ctx.fillRect(0,0,900,36);
        ctx.font='15px sans-serif'; ctx.fillStyle='#ffffff'; ctx.fillText('Sunday · Test desktop',18,23);
        ctx.fillStyle='#ffffff'; ctx.fillRect(172,118,556,247);
        ctx.fillStyle='#303743'; ctx.font='27px sans-serif'; ctx.fillText('Remote workspace',208,176);
        ctx.font='15px sans-serif'; ctx.fillText('Synthetic preview  /  no live Windows session',208,214);
        ctx.strokeStyle='#8a94a0'; ctx.strokeRect(208,243,455,45);
        ctx.fillStyle='#f4f5f6'; ctx.fillRect(209,244,453,43);
        ctx.fillStyle='#303743'; ctx.fillText('Keyboard test field',226,272);
        return {status:200,headers:{},body_b64:c.toDataURL('image/jpeg',.83).split(',')[1]};
      }
      if (params.path.includes('/native-remote-desktop/')) {
        return {status:200,headers:{},body_b64:btoa(JSON.stringify({state:'active',engine:'sunday-native',controlsVersion:3}))};
      }
      const reply = await this.invoke('core_http',params);
      const body_b64 = btoa(Array.from(new TextEncoder().encode(reply.body),b=>String.fromCharCode(b)).join(''));
      return {status:reply.status,headers:{},body_b64};
    }
    if (cmd === 'window_insets')""")


def check_viewer(browser, url, width, height, screenshots):
    with browser.new_context(viewport={"width": width, "height": height}, is_mobile=True,
                             has_touch=True, device_scale_factor=1, reduced_motion="reduce") as context:
        context.add_init_script(VIEWER_NATIVE)
        page = context.new_page()
        page.goto(url)
        expect(page.locator('#boot-screen')).to_have_count(0)
        page.locator('.android-remote-devices-entry').click()
        row = page.locator('.device-hub__row')
        expect(row).to_have_count(1)
        expect(row).to_contain_text('进入桌面')
        if screenshots: page.screenshot(path=str(screenshots / f'{width}x{height}-quick-devices.png'))
        row.click()
        frame = page.locator('[data-remote-desktop-frame]')
        expect(frame).to_be_visible()
        page.wait_for_function("document.querySelector('[data-remote-desktop-frame]')?.naturalWidth > 0")
        controls = page.locator('.remote-controls')
        expect(controls.get_by_role('button')).to_have_count(2)
        expect(controls.get_by_role('button', name='键盘')).to_be_visible()
        expect(controls.get_by_role('button', name='操作')).to_be_visible()
        b, bar = frame.bounding_box(), controls.bounding_box()
        assert b["width"] <= width and b["height"] > 100 and b["y"] + b["height"] <= bar["y"] + 1, (b, bar)
        if screenshots: page.screenshot(path=str(screenshots / f'{width}x{height}-quick-viewer.png'))
        controls.get_by_role('button', name='键盘').click()
        edit = page.locator('#remote-keyboard-text')
        expect(edit).to_be_focused()
        strip = page.locator('.remote-keyboard')
        expect(strip.get_by_role('button', name='输入法')).to_have_attribute('aria-pressed','true')
        page.evaluate("window.publishInsets(220)")
        page.wait_for_function("document.querySelector('.remote-keyboard').getBoundingClientRect().bottom <= innerHeight - 218")
        b, strip_box = frame.bounding_box(), strip.bounding_box()
        assert b["height"] > 60 and b["y"] + b["height"] <= strip_box["y"] + 1, (b, strip_box)
        strip.get_by_role('button', name='快捷键').click()
        expect(strip.get_by_role('button',name='Ctrl+A',exact=True)).to_be_visible()
        strip.get_by_role('button', name='电脑键盘').click()
        expect(strip.get_by_role('button',name='回车',exact=True)).to_be_visible()
        strip.get_by_role('button', name='收起键盘').click()
        expect(strip).to_be_hidden()
        page.evaluate("window.publishInsets(0)")
        controls.get_by_role('button', name='操作').click()
        expect(page.get_by_role('button', name='屏幕触控')).to_be_visible()
        expect(page.get_by_role('button', name='鼠标指针模式')).to_be_visible()
        page.locator('.remote-sheet').get_by_role('button', name='更多', exact=False).click()
        expect(page.get_by_role('button', name='所有窗口')).to_be_visible()
        expect(page.get_by_role('button', name='显示桌面')).to_be_visible()
        if screenshots: page.screenshot(path=str(screenshots / f'{width}x{height}-quick-viewer-more.png'))


def box(page, selector):
    el = page.locator(selector).first
    expect(el).to_be_visible()
    bounds = el.bounding_box()
    assert bounds is not None, selector
    return bounds


def check(browser, url, width, height, screenshots):
    with browser.new_context(viewport={"width": width, "height": height}, is_mobile=True, has_touch=True,
                             device_scale_factor=1, reduced_motion="reduce") as context:
        context.add_init_script(NATIVE)
        page = context.new_page()
        page.goto(url)
        expect(page.locator('[data-mobile-chat-session="s1"]')).to_be_visible()
        expect(page.locator('#boot-screen')).to_have_count(0)
        def shot(state):
            if screenshots:
                page.screenshot(path=str(screenshots / f'{width}x{height}-{state}.png'))
        def centered(b, w):
            assert abs(b["x"] * 2 + b["width"] - w) < 2, (b, w)
        def inside_page():
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        def above_nav(selector):
            nav = box(page, '[data-mobile-bottom-nav]')
            rect = box(page, selector)
            assert rect['y'] + rect['height'] <= nav['y'] + 1, (selector, rect, nav)
        def common(w):
            frame = box(page, '.workspace-main')
            assert abs(frame['x']) < 1 and abs(frame['width'] - w) < 1 and abs(frame['y']) < 1, frame
            inside_page()
        def stable():
            # CSS transitions on nav change/Composer positioning are part of the real UI.
            page.evaluate("Promise.all(document.getAnimations().filter(a => a.effect?.getTiming?.().iterations !== Infinity).map(a => a.finished.catch(() => {})))")

        # Real Sunday M entry and responsive Vue pages; mock only native scanner/dial.
        page.locator('[data-mobile-remote-desktop]').click()
        remote = page.locator('.android-remote-connect')
        expect(remote).to_be_visible()
        assert box(page, '.android-remote-connect')['width'] == width
        assert page.evaluate('!window.quickFlowDialCount && !window.quickFlowScanCount')
        expect(remote.get_by_role('button', name='扫描电脑二维码')).to_be_visible()
        expect(remote.get_by_role('button', name='粘贴配对码')).to_be_visible()
        shot('quick-pair')
        remote.get_by_role('button', name='扫描电脑二维码').click()
        page.wait_for_function('window.quickFlowScanCount === 1')
        expect(remote.get_by_role('button', name='扫描电脑二维码')).to_be_visible()
        remote.get_by_role('button', name='粘贴配对码').click()
        remote.locator('textarea').fill('sunday3:offline')
        page.evaluate('window.publishInsets(200)')
        page.wait_for_function("document.querySelector('.android-remote-connect').getBoundingClientRect().width <= innerWidth")
        remote.get_by_role('button', name='连接电脑').click()
        expect(remote.get_by_role('alert')).to_contain_text('没连上电脑')
        page.evaluate('window.publishInsets(0)')
        page.evaluate('window.quickFlowDialState = "pending"')
        remote.locator('textarea').fill('sunday3:requires-confirmation')
        remote.get_by_role('button', name='连接电脑').click()
        expect(remote.get_by_role('status')).to_contain_text('在电脑的「远程连接」里确认')
        shot('quick-pair-pending')
        page.evaluate("window.dispatchEvent(new Event('sunday:back', {cancelable: true}))")
        expect(remote).to_have_count(0)
        assert page.evaluate('window.quickFlowDialCount === 2')

        common(width); above_nav('[data-mobile-chat-list]')
        group = box(page, '[data-mobile-chat-group="p1"]')
        centered(group, width)
        assert group['width'] <= 920, group
        shot('chat')
        search = page.locator('[data-mobile-chat-search]')
        search.fill('输入'); expect(page.locator('[data-mobile-chat-session="s1"]')).to_be_visible()
        page.evaluate('window.publishInsets(240)')
        page.wait_for_function("document.querySelector('[data-mobile-chat-list]').getBoundingClientRect().bottom <= innerHeight - 239")
        page.evaluate('window.publishInsets(0)')
        search.fill('')
        page.locator('[data-mobile-chat-environment]').click()
        sheet = box(page, '.mobile-context__sheet'); centered(sheet, width); assert sheet['width'] <= 600, sheet
        shot('environment')
        page.locator('.mobile-context__close').click()

        for nav in ['workspace', 'task', 'settings']:
            page.locator(f'[data-mobile-nav="{nav}"]').click()
            expect(page.locator(f'[data-mobile-nav="{nav}"]')).to_have_attribute('aria-current', 'page')
            stable(); common(width); above_nav('.full-area-view')
            panel = box(page, '.full-area-view')
            assert 27 <= panel['y'] <= 65, (nav, panel)
            shot(nav)
        page.locator('[data-mobile-nav="chat"]').click()
        page.locator('[data-mobile-chat-session="s1"]').click(); stable()
        expect(page.locator('[data-mobile-bottom-nav]')).to_have_count(0)
        header = box(page, '[data-mobile-chat-header]')
        assert abs(header['y']) < 1, header
        assert box(page,'[data-mobile-chat-back]')['y'] >= 27
        shot('session')
        composer = page.locator('.floating-composer .cm-content[contenteditable=true]').first
        composer.fill('平板输入保留'); page.evaluate('window.publishInsets(260)'); stable()
        page.wait_for_function("getComputedStyle(document.documentElement).getPropertyValue('--native-keyboard-inset').trim() === '260px'")
        page.wait_for_function("document.querySelector('.floating-composer').getBoundingClientRect().bottom <= innerHeight - 259")
        shot('ime')
        page.evaluate('window.publishInsets(0)')
        page.set_viewport_size({'width':height,'height':width}); stable()
        common(height); expect(composer).to_have_text('平板输入保留')
        page.locator('[data-mobile-chat-back]').click(); stable()
        above_nav('[data-mobile-chat-list]'); expect(page.locator('[data-mobile-chat-session="s1"]')).to_be_visible()


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('dist', type=Path); parser.add_argument('--screens', type=Path)
    args=parser.parse_args()
    entry=next((f for f in ['index-android.html','index.html'] if (args.dist/f).is_file()),None)
    if not entry: parser.error('Android build directory does not contain the entry HTML')
    if args.screens: args.screens.mkdir(parents=True,exist_ok=True)
    class QuietHandler(SimpleHTTPRequestHandler):
        def log_message(self,*args): pass
    with ThreadingHTTPServer(('127.0.0.1',0),partial(QuietHandler,directory=str(args.dist))) as server:
        Thread(target=server.serve_forever,daemon=True).start()
        try:
            with sync_playwright() as pw:
                with pw.chromium.launch() as browser:
                    for width,height in [(1280,800),(800,1280),(650,900),(390,844)]:
                        check(browser,f'http://127.0.0.1:{server.server_port}/{entry}',width,height,args.screens)
                        check_viewer(browser,f'http://127.0.0.1:{server.server_port}/{entry}',width,height,args.screens)
                        print(f'PASS {width}x{height}: chat, environment, workspace, tasks, settings, session, IME, rotation, quick pairing and viewer')
        finally: server.shutdown()


if __name__ == '__main__': main()
