import { mount, setLanguage } from './page.mjs?plugin-version=0.3.2'

// user:“浏览器直接渲染”+(独立文档保留原有 EasyNet 页面及受控的操作、主题和显隐状态)。
const root = document.querySelector('#app')
const layoutStyle = document.querySelector('link[rel="stylesheet"]')
const challenge = new URLSearchParams(location.hash.slice(1)).get('sunday')
const lifecycle = new AbortController()
const subscribers = new Set()
const pending = new Map()
let port
let sequence = 0
let visible = true
let layoutObserver
let layoutFrame = 0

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
    setLanguage(data.language)
    if ('downloadFocus' in data) window.dispatchEvent(new CustomEvent('sunday:download-focus', { detail: data.downloadFocus }))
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
  visible = event.data.visible !== false
  setLanguage(event.data.language)
  const contentLayout = event.data.pageId === 'transfer' && event.data.layout === 'content-height'
  document.documentElement.classList.toggle('download-document', contentLayout)
  if (contentLayout) {
    let lastHeight = 0
    layoutObserver = new ResizeObserver(() => {
      cancelAnimationFrame(layoutFrame)
      layoutFrame = requestAnimationFrame(() => {
        const height = Math.max(160, Math.ceil(root.getBoundingClientRect().height))
        if (height <= 40000 && height !== lastHeight) {
          lastHeight = height
          port?.postMessage({ type: 'sunday:document-height', height })
        }
      })
    })
    layoutObserver.observe(root)
  }
  root.replaceChildren()
  try {
    mount(root, {
      ...event.data.scope,
      pageId: event.data.pageId,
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
      openPage: id => { void rpc('page.open', { id }).catch(console.error) },
      pickDirectory: () => rpc('directory.pick'),
      openFile: path => { void rpc('file.open', { path }).catch(console.error) },
    })
  } catch (error) {
    root.textContent = error instanceof Error ? error.message : String(error)
  }
}
window.addEventListener('message', connect)
// user:“包括内置的easy net插件页面”+(设备连接入口和浏览器出口状态跨文档交给原有宿主逻辑)。
window.addEventListener('sunday:open-app-page', event => {
  if (event.detail?.view === 'account') void rpc('easynet.ui.openDevices').catch(console.error)
}, { signal: lifecycle.signal })
window.addEventListener('sunday:easynet-network-changed', () => {
  void rpc('easynet.ui.networkChanged').catch(console.error)
}, { signal: lifecycle.signal })
window.addEventListener('pagehide', () => {
  lifecycle.abort()
  layoutObserver?.disconnect()
  cancelAnimationFrame(layoutFrame)
  port?.close()
  for (const { reject } of pending.values()) reject(new Error('EasyNet 已关闭'))
  pending.clear()
}, { once: true })
if (challenge && parent !== window) parent.postMessage({ type: 'sunday:connect', challenge }, '*')
