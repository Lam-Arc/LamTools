import { mount } from './page.mjs'

// 说明：(独立文档保留原有 EasyNet 页面及受控的操作、主题和显隐状态)。
const root = document.querySelector('#app')
const layoutStyle = document.querySelector('link[rel="stylesheet"]')
const challenge = new URLSearchParams(location.hash.slice(1)).get('sunday')
const lifecycle = new AbortController()
const subscribers = new Set()
const pending = new Map()
let port
let sequence = 0
let visible = true

const timer = setTimeout(() => {
  if (!port) root.textContent = '未能连接 EasyNet，请关闭标签后重新打开。'
}, 5000)

function rpc(method, params = {}) {
  return new Promise((resolve, reject) => {
    if (!port || lifecycle.signal.aborted) { reject(new Error('EasyNet 已断开')); return }
    const id = ++sequence
    pending.set(id, { resolve, reject })
    port.postMessage({ type: 'sunday:request', id, method, params })
  })
}

function receive({ data }) {
  if (data.type === 'sunday:state') {
    for (const [key, value] of Object.entries(data.theme)) document.documentElement.style.setProperty(key, value)
    document.documentElement.lang = data.language
    if (visible !== data.visible) {
      visible = data.visible
      for (const listener of subscribers) listener(visible)
    }
  } else if (data.type === 'sunday:navigate') {
    window.dispatchEvent(new CustomEvent('sunday:network-plugin-page', { detail: { page: data.page } }))
  } else {
    const request = pending.get(data.id)
    if (!request) return
    pending.delete(data.id)
    if (data.error) request.reject(new Error(data.error))
    else request.resolve(data.result)
  }
}

function connect(event) {
  if (event.source !== parent || event.data?.type !== 'sunday:connected' || event.data.challenge !== challenge || !event.ports[0]) return
  window.removeEventListener('message', connect)
  clearTimeout(timer)
  port = event.ports[0]
  port.onmessage = receive
  root.replaceChildren()
  try {
    mount(root, {
      ...event.data.scope,
      signal: lifecycle.signal,
      get visible() { return visible },
      rpc,
      addStyle(css) {
        const style = document.createElement('style')
        style.textContent = css
        document.head.insertBefore(style, layoutStyle)
        return () => style.remove()
      },
      onVisibilityChange(listener) { subscribers.add(listener); return () => subscribers.delete(listener) },
      pickDirectory: () => rpc('directory.pick'),
      openFile: path => { void rpc('file.open', { path }).catch(console.error) },
    })
  } catch (error) {
    root.textContent = error instanceof Error ? error.message : String(error)
  }
}
window.addEventListener('message', connect)
// 说明：(设备连接入口和浏览器出口状态跨文档交给原有宿主逻辑)。
window.addEventListener('sunday:open-app-page', event => {
  if (event.detail?.view === 'account') void rpc('easynet.ui.openDevices').catch(console.error)
}, { signal: lifecycle.signal })
window.addEventListener('sunday:easynet-network-changed', () => {
  void rpc('easynet.ui.networkChanged').catch(console.error)
}, { signal: lifecycle.signal })
window.addEventListener('pagehide', () => {
  lifecycle.abort()
  port?.close()
  for (const { reject } of pending.values()) reject(new Error('EasyNet 已关闭'))
  pending.clear()
}, { once: true })
if (challenge && parent !== window) parent.postMessage({ type: 'sunday:connect', challenge }, '*')
