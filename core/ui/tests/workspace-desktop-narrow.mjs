
import assert from 'node:assert/strict'
import { resolve } from 'node:path'
import { createServer as createTcpServer } from 'node:net'
import { createServer } from 'vite'
import { chromium } from 'playwright'

const entry = `
import { createApp } from 'vue'
import { mockIPC } from '@tauri-apps/api/mocks'
import { LamToolsApp, createLamToolsRuntime } from '@/index.ts'

const platform = new URL(location.href).searchParams.get('platform') || 'desktop'
mockIPC(() => null, { shouldMockEvents: true })
localStorage.setItem('lamtools.core.first-run.v1', JSON.stringify({ setupCompleted: true }))
const project = { id: 'p1', work_root: '/fixture', name: 'Example Project' }
const session = { id: 's1', title: 'Fixture Chat', project_id: 'p1', metadata: { work_root: '/fixture' } }
const transport = {
  connect: async () => {}, close: () => {}, send: () => {},
  subscribe: () => () => {}, onState: () => () => {}, getState: () => 'connected',
  request: async (req) => {
    if (req.kind !== 'http') return {}
    const data = req.path === '/projects' ? { projects: [project] }
      : req.path === '/sessions' ? [session] : {}
    return { status: 200, headers: {}, body: new TextEncoder().encode(JSON.stringify(data)) }
  },
}
const runtime = createLamToolsRuntime({
  transport, platform,
  capabilities: { filePicker: false, notifications: false, desktopWindow: false },
})
runtime.requestRpc = async (method) => method === 'config.models.list'
  ? { models: [{ id: 'fixture-model', model_id: 'fixture-model' }] } : {}
window.narrowFixture = createApp(LamToolsApp, { runtime, showPreviewTitleBar: true }).mount('#app')
`
const html = '<!doctype html><meta charset="utf-8"><div id="app"></div><script type="module" src="/__narrow_entry.js"></script>'
const viewport = width => ({ width, height: 900 })
const root = '[data-ui-id="shell.root"]'
const toggle = '[data-project-sidebar-toggle]'
const sidebar = '[data-workspace-left-drawer]'
const backdrop = '[data-desktop-sidebar-backdrop]'
const handle = '[data-sidebar-resize-handle]'
const sample = page => page.evaluate(({root,toggle,sidebar,backdrop,handle}) => {
  const q = s => document.querySelector(s)
  const rect = e => e ? { left: e.getBoundingClientRect().left, right: e.getBoundingClientRect().right, width: e.getBoundingClientRect().width } : null
  const drawer = q(sidebar), main = q('[data-region="main"]'), control = q(toggle)
  return {
    width: innerWidth, scroll: document.documentElement.scrollWidth,
    main: rect(main), drawer: rect(drawer), toggle: rect(control),
    expanded: control?.getAttribute('aria-expanded'),
    inert: drawer?.hasAttribute('inert'),
    overlay: q(root)?.classList.contains('workspace-shell--left-overlay'),
    hasBackdrop: !!q(backdrop), handle: !!q(handle),
  }
},{root,toggle,sidebar,backdrop,handle})
const settle = page => page.waitForTimeout(900)
const freePort = () => new Promise((resolvePort, reject) => {
  const socket = createTcpServer()
  socket.on('error', reject)
  socket.listen(0, '127.0.0.1', () => {
    const { port } = socket.address()
    socket.close(error => error ? reject(error) : resolvePort(port))
  })
})
let server, browser
try {
  server = await createServer({
    configFile: 'vite.config.ts',
    logLevel: 'error',
    server: { host: '127.0.0.1', port: await freePort(), strictPort: true, hmr: false,
      fs: { allow: [resolve('.'), resolve('../src/lamtools_core/plugins/bundled/workflow/ui'),
        ...(process.env.SUNDAY_TEST_READONLY_DEPS ? [process.env.SUNDAY_TEST_READONLY_DEPS] : [])] } },
    plugins: [{
      name: 'desktop-narrow-fixture',
      resolveId: id => id === '/__narrow_entry.js' ? '\0narrow-entry' : null,
      load: id => id === '\0narrow-entry' ? entry : null,
      configureServer(vite) {
        vite.middlewares.use((req, res, next) => {
          if (!req.url?.startsWith('/__narrow_fixture')) { next(); return }
          res.setHeader('Content-Type', 'text/html')
          res.end(html)
        })
      },
    }],
  })
  await server.listen()
  const origin = server.resolvedUrls.local[0]
  browser = await chromium.launch({
    executablePath: process.env.LAMTOOLS_TEST_BROWSER || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    headless: true,
    args: ['--disable-background-networking'],
  })
  async function isolatedContext(width) {
    const context = await browser.newContext({ viewport: viewport(width), reducedMotion: 'reduce' })
    await context.route('**/*', route => {
      const url = route.request().url()
      if (!url.startsWith(origin)) return route.abort()
      if (new URL(url).pathname.startsWith('/null/api/core/')) return route.fulfill({ json: {} })
      return route.continue()
    })
    return context
  }
  const context = await isolatedContext(1200)
  const page = await context.newPage()
  page.on('pageerror', e => console.error('page error:', String(e)))
  await page.goto(origin + '__narrow_fixture', { timeout: 45000 })
  await page.locator(toggle).waitFor({ timeout: 25000 })
  const wide = await sample(page)
  assert.equal(wide.expanded, 'true', JSON.stringify(wide))
  assert.ok(wide.main.left > 120 && wide.handle, JSON.stringify(wide))
  // A page that temporarily hides the project sidebar must not overwrite its wide choice.
  await page.evaluate(() => window.narrowFixture.openAccount())
  await page.locator(toggle).waitFor({ state: 'detached', timeout: 10000 })
  assert.ok((await sample(page)).inert)
  await page.locator('body').press('Control+b')
  await page.evaluate(() => window.narrowFixture.openAccount())
  await page.locator(toggle).waitFor({ timeout: 10000 })
  assert.equal((await sample(page)).expanded, 'true', 'Ctrl+B on the full-page device screen must not silently collapse the wide Agent sidebar')

  await page.setViewportSize(viewport(790))
  await settle(page)
  const narrow = await sample(page)
  assert.equal(narrow.expanded, 'false', '790px desktop should auto-hide; ' + JSON.stringify(narrow))
  assert.ok(narrow.inert && narrow.main.left < 2 && narrow.scroll <= narrow.width && !narrow.handle, JSON.stringify(narrow))

  await page.locator(toggle).click()
  await settle(page)
  const open = await sample(page)
  assert.equal(open.expanded, 'true', JSON.stringify(open))
  assert.ok(!open.inert && open.hasBackdrop && open.drawer.right > 150 && open.drawer.right < open.width, JSON.stringify(open))
  assert.ok(Math.abs(open.main.width - narrow.main.width) < 1 && Math.abs(open.main.left - narrow.main.left) < 1, 'overlay must not move the conversation: ' + JSON.stringify([open, narrow]))
  assert.ok(open.scroll <= open.width && !open.handle)
  await page.locator(sidebar + ' [data-sidebar-search-entry]').focus()
  await page.keyboard.press('Escape')
  assert.equal((await sample(page)).expanded, 'false')
  assert.equal(await page.locator(toggle).evaluate(button => button === document.activeElement), true)
  await page.locator(toggle).click()
  await page.locator(toggle).click() // The same control stays visible above the overlay.
  assert.equal((await sample(page)).expanded, 'false')
  await page.locator(toggle).click()
  await page.locator(backdrop).click({ position: { x: 495, y: 315 } })
  assert.equal((await sample(page)).expanded, 'false')

  await page.setViewportSize(viewport(1200))
  await settle(page)
  assert.equal((await sample(page)).expanded, 'true', 'return to wide open default')
  await page.locator(toggle).click() // Explicitly collapse only the wide dock.
  await page.setViewportSize(viewport(600))
  await settle(page)
  const small = await sample(page)
  assert.equal(small.expanded, 'false')
  assert.ok(small.scroll <= small.width && small.main.left < 2, JSON.stringify(small))
  await page.locator(toggle).click()
  assert.equal((await sample(page)).expanded, 'true')
  await page.setViewportSize(viewport(1200))
  await settle(page)
  assert.equal((await sample(page)).expanded, 'false', 'overlay opening must not change explicit wide preference')
  await page.setViewportSize(viewport(820))
  await settle(page)
  assert.equal((await sample(page)).expanded, 'false', 'every narrow entry starts collapsed')

  // Check both sides of the actual breakpoint without changing the wide preference.
  await page.setViewportSize(viewport(821))
  await page.waitForFunction(selector => !document.querySelector(selector)?.classList.contains('workspace-shell--left-overlay'), root)
  assert.equal((await sample(page)).expanded, 'false', 'wide manual collapse remains in effect at 821px')
  await page.locator(toggle).click()
  assert.equal((await sample(page)).expanded, 'true')
  await page.setViewportSize(viewport(820))
  await page.waitForFunction(selector => document.querySelector(selector)?.classList.contains('workspace-shell--left-overlay'), root)
  assert.equal((await sample(page)).expanded, 'false', 'only the 820px viewport auto-collapses')
  await page.setViewportSize(viewport(821))
  await page.waitForFunction(selector => !document.querySelector(selector)?.classList.contains('workspace-shell--left-overlay'), root)
  assert.equal((await sample(page)).expanded, 'true', 'widening restores the wide choice at the breakpoint')

  // Narrow initial startup, rather than resizing an already-mounted app.
  const narrowContext = await isolatedContext(790)
  const fresh = await narrowContext.newPage()
  await fresh.goto(origin + '__narrow_fixture')
  await fresh.locator(toggle).waitFor({ timeout: 15000 })
  assert.equal((await sample(fresh)).expanded, 'false')

  // Desktop Settings lives in the Browser workspace, which has no project drawer.
  await fresh.evaluate(() => window.narrowFixture.openSettings())
  await fresh.locator(toggle).waitFor({ state: 'detached', timeout: 10000 })
  assert.ok((await sample(fresh)).inert, 'Browser settings must not reveal the project drawer')
  await narrowContext.close()

  // Same shared shell, distinct mobile runtime; Android keeps its dedicated list.
  const mobileContext = await isolatedContext(600)
  const mobilePage = await mobileContext.newPage()
  await mobilePage.goto(origin + '__narrow_fixture?platform=mobile')
  await mobilePage.locator('[data-mobile-chat-session="s1"]').waitFor({ timeout: 15000 })
  const mobile = await sample(mobilePage)
  assert.equal(mobile.drawer, null)
  assert.equal(mobile.toggle, null)
  assert.ok(!mobile.overlay && !mobile.hasBackdrop)
  console.log(JSON.stringify({ wide, narrow, open, small, mobile }))
  console.log('PASS: Sunday desktop narrow window uses the existing project sidebar overlay, restores wide state, and leaves Android chat unchanged.')
} finally {
  await browser?.close()
  await server?.close()
}
