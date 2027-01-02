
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
const project = { id:'p1', work_root:'/fixture', name:'LamTools' }
const session = { id:'s1', title:'交互式消息流 UI 设计', project_id:'p1', metadata:{work_root:'/fixture'} }
const table = ['| 项目 | 完成情况 | 测试数据 | 备注 | 后续计划 |','| --- | --- | --- | --- | --- |', ...Array.from({length:22},(_,i)=>'| 模块 '+(i+1)+' | 通过 | 双端回归及边界验证 | 自动化测试已通过且保留原始记录 | 性能分析与实机验收 |')].join('\\n')
const items = {}, turns = {}, item_order = []
for (let i=0;i<5;i++) {
  const t='t'+i, u='u'+i, a='a'+i
  turns[t]={turn_id:t,status:'completed',items:[u,a]}
  items[u]={item_id:u,turn_id:t,kind:'message',status:'completed',payload:{type:'userMessage',content:[{type:'text',text:'检查表格、标题和消息布局'}]}}
  items[a]={item_id:a,turn_id:t,kind:'message',status:'completed',payload:{type:'agentMessage',content:'## 测试结果\\n\\n以下是当前详细测试记录。\\n\\n'+table+'\\n\\n所有项目验证完毕。'}}
  item_order.push(u,a)
}
const state={thread_id:'s1',snapshot_seq:20,status:'completed',seen_event_ids:[],turns,items,item_order,queue:[],requests:{},artifacts:{}}
const snapshot={...state,core:{...state}}
const transport = {
  connect: async () => {}, close: () => {}, send: () => {},
  subscribe: () => () => {}, onState: () => () => {}, getState: () => 'connected',
  request: async (req) => {
    if (req.kind === 'rpc') return ['thread/read','thread/resume'].includes(req.method) ? {snapshot} : {}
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
runtime.requestRpc = async (method) => ['thread/read','thread/resume'].includes(method) ? {snapshot} : method === 'config.models.list'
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
    executablePath: '/tmp/sunday-chromium-qa/root/usr/lib/chromium/chromium',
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
  const context = await isolatedContext(582)
  const page = await context.newPage()
  page.on('pageerror', e=>console.error('pageerror:',String(e)))
  await page.setViewportSize({width:582,height:720})
  await page.goto(origin+'__narrow_fixture',{timeout:60000})
  await page.locator(toggle).waitFor({timeout:30000})
  await page.locator(toggle).click()
  await page.locator('[data-project-entry="p1"]').waitFor({timeout:15000})
  if (!(await page.locator('[data-session-select="s1"]').isVisible())) await page.locator('[data-project-entry="p1"]').click()
  await page.locator('[data-session-select="s1"]').click()
  await page.locator('.markdown-table-viewport').first().waitFor({timeout:20000})
  await page.waitForTimeout(1000)
  if(await page.locator(toggle).getAttribute('aria-expanded')==='true') await page.locator(toggle).click()
  await page.waitForTimeout(500)
  const thread=page.locator('.thread:has(.thread-bottom-sentinel)').first()
  await thread.evaluate(e=>e.scrollTop=0)
  await page.waitForTimeout(1000)
  console.log('geometry',await page.evaluate(()=> {
    const r=s=> { const e=document.querySelector(s); if(!e)return null; const b=e.getBoundingClientRect(), c=getComputedStyle(e); return {x:b.x,y:b.y,w:b.width,h:b.height,top:b.top,bottom:b.bottom,left:b.left,right:b.right,scrollWidth:e.scrollWidth,clientWidth:e.clientWidth,background:c.backgroundColor,mask:c.maskImage} }
    return {thread:r('.thread:has(.thread-bottom-sentinel)'),title:r('[data-session-header]'),heading:r('.core-project-heading'),titleText:r('[data-session-title-display]'),window:r('[data-window-controls]'),left:r('[data-project-sidebar-toggle]'),right:r('[data-workspace-more]'),composer:r('.floating-composer'),jump:r('.thread-jump-latest'),table:r('.markdown-table-viewport'),bubble:r('.message-bubble--user .message-surface__body'),pageWidth:document.documentElement.scrollWidth}
  }))
  const table=page.locator('.markdown-table-viewport').first()
  await table.scrollIntoViewIfNeeded()
  const pre=await table.evaluate(e=>({width:e.clientWidth,scrollW:e.scrollWidth,scrollH:e.scrollHeight,h:e.clientHeight,head:e.querySelector('thead').getBoundingClientRect().top,top:e.getBoundingClientRect().top}))
  await table.evaluate(e=>{e.scrollLeft=150;e.scrollTop=150})
  const post=await table.evaluate(e=>({left:e.scrollLeft,scrollTop:e.scrollTop,head:e.querySelector('thead').getBoundingClientRect().top,top:e.getBoundingClientRect().top}))
  assert.ok(pre.scrollW>pre.width&&pre.scrollH>pre.h,JSON.stringify(pre))
  assert.ok(post.left>0&&post.scrollTop>0&&Math.abs(post.head-post.top)<2,JSON.stringify(post))
  console.log('table before/after',pre,post)
  await page.screenshot({path:'/tmp/sunday-ui12-narrow.png'})
  await page.setViewportSize({width:1280,height:800})
  await page.waitForTimeout(800)
  await page.screenshot({path:'/tmp/sunday-ui12-wide.png'})
  console.log('PASS: real application fixture, native table scroll, sticky header')
} finally { await browser?.close(); await server?.close() }
