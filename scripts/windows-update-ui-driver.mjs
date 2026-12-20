/** Drive the release app UI, not a mock renderer or update RPC. Node >=22. */
import { mainWebViewTarget } from './windows-update-ui-target.mjs'
const [port, phase, oldVersion, version, fixtureId] = process.argv.slice(2)
if (!/^\d{2,5}$/.test(port) || !['update', 'shell'].includes(phase)
  || !/^\d+\.\d+\.\d+$/.test(oldVersion) || !/^\d+\.\d+\.\d+$/.test(version) || !/^[a-f0-9]{32}$/.test(fixtureId)) throw Error('Bad UI gate arguments')
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))
const poll = async (fn, label, timeout = 45000) => {
  const deadline = Date.now() + timeout
  while (Date.now() < deadline) {
    const result = await fn()
    if (result) return result
    await sleep(160)
  }
  throw Error('Timed out: ' + label)
}
const cdp = await poll(async () => {
  try {
    const res = await fetch('http://127.0.0.1:' + port + '/json/list', { signal: AbortSignal.timeout(1500) })
    const rows = await res.json()
    const target = mainWebViewTarget(rows)
    if (!target) return null
    console.log('Selected packaged main WebView: ' + new URL(target.url).pathname)
    return target.webSocketDebuggerUrl
  } catch { return null }
}, 'packaged Sunday main WebView (not subtitle, playback, tray, or Ping)')
const wsUrl = new URL(cdp)
if (wsUrl.protocol !== 'ws:' || !['127.0.0.1', 'localhost'].includes(wsUrl.hostname) || wsUrl.port !== port) {
  throw Error('Refusing a non-fixture WebView')
}
const ws = new WebSocket(wsUrl)
const tasks = new Map()
let serial = 0
ws.addEventListener('message', ({ data }) => {
  const { id, result, error } = JSON.parse(data)
  const task = tasks.get(id)
  if (!task) return
  tasks.delete(id)
  clearTimeout(task.timer)
  if (error) task.reject(Error(error.message))
  else task.resolve(result)
})
await new Promise((resolve, reject) => {
  const timeout = setTimeout(() => reject(Error('CDP connect timeout')), 5000)
  ws.addEventListener('open', () => { clearTimeout(timeout); resolve() }, { once: true })
  ws.addEventListener('error', () => { clearTimeout(timeout); reject(Error('CDP connection refused')) }, { once: true })
})
const call = (method, params = {}) => new Promise((resolve, reject) => {
  const id = ++serial
  const timer = setTimeout(() => { tasks.delete(id); reject(Error('CDP command timeout: ' + method)) }, 7500)
  tasks.set(id, { resolve, reject, timer })
  ws.send(JSON.stringify({ id, method, params }))
})
const evaluate = async (expression) => {
  const v = await call('Runtime.evaluate', { expression, returnByValue: true })
  if (v.exceptionDetails) throw Error(v.exceptionDetails.text)
  return v.result.value
}
try {
  await poll(() => evaluate('Boolean(document.body && document.querySelector("#app"))'), 'app root')
} catch (error) {
  console.error('Windows update fixture main WebView:', await evaluate(
    '({path:location.pathname, state:document.readyState, title:document.title, root:Boolean(document.querySelector("#app"))})'
  ).catch(() => 'no longer reachable'))
  ws.close()
  throw error
}
const bounds = (selector) => evaluate('(()=>{ const el=document.querySelector(' + JSON.stringify(selector)
  + '); if(!el || el.disabled)return null; const b=el.getBoundingClientRect(), x=b.x+b.width/2, y=b.y+b.height/2;'
  + ' return b.width>0 && b.height>0 && el.contains(document.elementFromPoint(x,y)) ? {x,y} : null })()')
const click = async (selector, timeout) => {
  const { x, y } = await poll(() => bounds(selector), selector, timeout)
  await call('Input.dispatchMouseEvent', { type: 'mousePressed', x, y, button: 'left', clickCount: 1 })
  await call('Input.dispatchMouseEvent', { type: 'mouseReleased', x, y, button: 'left', clickCount: 1 })
}
const attr = (selector, name) => evaluate('document.querySelector(' + JSON.stringify(selector) + ')?.getAttribute(' + JSON.stringify(name) + ')')
const update = '[data-rail-update]'
const confirm = '[data-update-confirm]'
try {
  const onboarding = '[data-onboarding-direct], [data-onboarding-quick-start], [data-onboarding-skip]'
  // The fixture has no provider secret. Use the actual skip control if the
  // packaged app shows first-run onboarding rather than injecting app state.
  const destination = phase === 'update' ? update : '[data-ws2-root-anchor] [data-workspace-more]'
  const firstAction = await poll(async () => (await bounds(onboarding)) ? 'skip' :
    (await bounds(destination)) ? 'continue' : null, 'first actionable app control', 90000)
  if (firstAction === 'skip') await click(onboarding)
  if (phase === 'update') {
    await click(update, 90000)
    await poll(() => evaluate(
      '(()=>{const values=[...document.querySelectorAll("[data-update-versions] span")]'
      + '.map(s=>s.innerText.trim().replace(/^v/,"")); const note=document.querySelector("[data-update-notes]")?.innerText.trim(); return values.includes('
      + JSON.stringify(oldVersion) + ') && values.includes(' + JSON.stringify(version)
      + ') && note === ' + JSON.stringify('Sunday release fixture ' + fixtureId) + '})()'
    ), 'prior and exact offered versions from the isolated feed')
    // One user-facing click begins the normal download + verify + install flow.
    // The launcher can close the socket after this final click; success is only
    // established by the external process/hash/state checks, not by CDP alone.
    await click(confirm)
    console.log(JSON.stringify({ phase, oldVersion, version, confirmedInUi: true }))
    // Read only visible state of the real update dialog. Never invoke an RPC
    // or retry the click: the old app itself must download and hand off.
    const started = Date.now()
    let previous = ''
    do {
      if (ws.readyState !== WebSocket.OPEN) break
      let dialog
      try {
        dialog = await evaluate(`(() => {
          const card=document.querySelector('[data-update-card]')
          if (!card) return { visible:false }
          const text=(s)=>card.querySelector(s)?.innerText.trim().slice(0,800) || ''
          return {visible:true, action:text('[data-update-confirm]'),
            status:text('[data-update-card-status]'),
            percentage:text('[data-update-percent]'), error:text('[data-update-card-error]')}
        })()`)
      } catch (error) {
        console.log(JSON.stringify({ observedAfterMs: Date.now()-started, cdpEnded: String(error).slice(0,200) }))
        break
      }
      const state = JSON.stringify(dialog)
      if (state !== previous) console.log(JSON.stringify({ observedAfterMs: Date.now()-started, ...dialog }))
      previous = state
      if (dialog.error) {
        process.exitCode = 2
        break
      }
      await sleep(3000)
    } while (Date.now()-started < 255000)
  } else {
    const left = '[data-ws2-root-anchor] [data-workspace-more]'
    const right = '[data-window-controls] [data-project-sidebar-placement="titlebar-right"]'
    const before = await poll(() => attr(right, 'aria-expanded'), 'right sidebar switch')
    const l = await poll(() => bounds(left), 'left more button')
    const r = await poll(() => bounds(right), 'right sidebar button')
    const width = await evaluate('innerWidth')
    if (!(l.x < 100 && r.x > width - 280)) throw Error('Workspace chrome is on the wrong side')
    await click(right)
    const after = await poll(async () => {
      const now = await attr(right, 'aria-expanded')
      return now && now !== before ? now : null
    }, 'right opens/closes the left sidebar')
    await click(left)
    await poll(async () => (await attr(left, 'aria-expanded')) === 'true'
      && (await evaluate('Boolean(document.querySelector("[role=menu] [role=menuitem], [role=menuitemcheckbox], [role=menuitemradio]"))')),
      'left opens a populated More menu')
    if ((await attr(right, 'aria-expanded')) !== after) throw Error('More also toggled sidebar')
    console.log(JSON.stringify({ phase, sidebarBefore: before, sidebarAfter: after, independentMoreMenu: true }))
  }
} finally { ws.close() }
