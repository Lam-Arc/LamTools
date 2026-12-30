import { onMounted, onBeforeUnmount, watch } from 'vue'
import { invoke } from '@tauri-apps/api/core'
import { listen } from '@tauri-apps/api/event'
import { isBusySessionStatus } from '@/sessions/completion'
import type { SessionItem } from '@/types'
import { TRAY_REQUEST, type TrayRequest } from './bridge'
import { emptyTrayData, type TrayAction, type TrayData, type TrayReply, type TrayRealtime, type TrayTheme } from './model'

type Rpc = (method: string, params: Record<string, unknown>) => Promise<unknown>
type Plain = Record<string, unknown>
function record(value: unknown): Plain {
  return value && typeof value === 'object' && !Array.isArray(value) ? value as Plain : {}
}
function text(value: unknown): string { return typeof value === 'string' ? value : '' }

export function trayDownloads(value: unknown): TrayData['downloads'] {
  if (!Array.isArray(value)) return null
  return value.flatMap(entry => {
    const row = record(entry)
    const gid = text(row.gid)
    const status = text(row.status)
    if (!gid || !['active', 'waiting', 'paused'].includes(status)) return []
    const total = Number(row.totalLength)
    const loaded = Number(row.completedLength)
    const percent = total > 0 && Number.isFinite(loaded) ? Math.round(Math.max(0, Math.min(100, loaded / total * 100))) : null
    return [{ gid, name: text(row.filename) || '文件下载', percent, status }]
  })
}

export function trayProxy(running: boolean, value?: unknown): NonNullable<TrayData['proxy']> {
  const payload = record(value)
  const nodes = record(payload.proxies)
  const entries = Object.entries(nodes).map(([name, item]) => [name, record(item)] as const)
  const selectors = entries.filter(([, item]) => item.type === 'Selector' && Array.isArray(item.all))
  const chosen = payload.mode === 'global' ? selectors.find(([name]) => name === 'GLOBAL')
    : selectors.find(([name]) => name !== 'GLOBAL')
  const group = chosen?.[0] || ''
  const selected = text(chosen?.[1].now)
  function leaf(name: string, seen = new Set<string>()): string {
    if (!name || seen.has(name)) return name
    seen.add(name)
    const item = record(nodes[name])
    return Array.isArray(item.all) && text(item.now) ? leaf(text(item.now), seen) : name
  }
  const all = Array.isArray(chosen?.[1].all) ? chosen[1].all as unknown[] : []
  return { running, group, node: leaf(selected), nodes: all.flatMap(entry => {
    const name = text(entry)
    if (!name) return []
    const history = record(nodes[leaf(name)]).history
    const delay = Array.isArray(history) ? Number(record(history.at(-1)).delay) : NaN
    return [{ name, selected: name === selected, delay: Number.isFinite(delay) && delay > 0 ? delay : null }]
  }) }
}

export async function applyTrayNetworkAction(rpc: Rpc, action: TrayAction) {
  if (action.type === 'proxy') {
    await rpc(action.enabled ? 'easynet.proxy.start' : 'easynet.proxy.stop', {})
    return true
  }
  if (action.type === 'node') {
    await rpc('easynet.proxy.select', { group: action.group, name: action.name })
  } else if (action.type === 'download') {
    await rpc('easynet.transfer.action', { gid: action.gid, action: action.action })
  }
  return false
}

export function useTrayMainSource(source: {
  enabled: boolean
  sessions(): SessionItem[]
  theme(): TrayTheme
  realtime(): TrayRealtime
  toggleRealtime(): Promise<boolean>
  rpc: Rpc
  navigate(action: TrayAction): Promise<void>
}) {
  if (!source.enabled || typeof window === 'undefined' || !('__TAURI_INTERNALS__' in window)) return
  let disposed = false
  let unlisten: (() => void) | undefined
  let summary: Promise<Plain> | undefined
  let summaryAt = 0
  function network(force: boolean) {
    const now = performance.now()
    if (force || !summary || now - summaryAt > 750) {
      summaryAt = now
      const request = source.rpc('easynet.status', {}).then(record)
      summary = request
      void request.catch(() => { if (summary === request) summary = undefined })
    }
    return summary
  }
  async function run(request: TrayRequest): Promise<TrayReply> {
    const action = request.action
    let reveal = false
    if (action) {
      if (action.type === 'realtime') reveal = await source.toggleRealtime()
      else if (action.type === 'proxy' || action.type === 'node' || action.type === 'download') {
        if (await applyTrayNetworkAction(source.rpc, action)) {
          window.dispatchEvent(new CustomEvent('sunday:easynet-network-changed'))
        }
      } else { await source.navigate(action); reveal = true }
    }
    const data: TrayData = {
      ...emptyTrayData, theme: source.theme(), realtime: source.realtime(),
      sessions: source.sessions().filter(s => isBusySessionStatus(s.status))
        .map(({ id, title }) => ({ id, title: title || '未命名会话' })),
    }
    // Navigation and realtime do not depend on starting EasyNet or an unrelated RPC.
    if (reveal || action?.type === 'realtime') return { data, reveal }
    try {
      const status = await network(Boolean(action))
      const proxy = record(status.proxy)
      if (typeof proxy.running === 'boolean') {
        let details: unknown
        if (request.section === 'proxy' && proxy.running) {
          details = await source.rpc('easynet.proxy.inspect', {}).catch(() => null)
        }
        data.proxy = trayProxy(proxy.running, details)
        data.proxy.node ||= text(proxy.selected_node)
      }
      data.downloads = trayDownloads(status.downloads)
    } catch {
      // unavailable is different from zero or disconnected; the next refresh can recover
    }
    return { data, reveal }
  }

  const publishTheme = () => { void invoke('tray_panel_theme', { theme: source.theme() }).catch(() => undefined) }
  watch(source.theme, publishTheme)
  onMounted(() => {
    publishTheme()
    void listen<TrayRequest>(TRAY_REQUEST, async ({ payload }) => {
      if (disposed) return
      const result = await run(payload).then(result => ({ id: payload.id, result }), () => ({ id: payload.id, failed: true }))
      if (!disposed) await invoke('tray_panel_reply', { payload: result }).catch(() => undefined)
    }).then(stop => { if (disposed) stop(); else unlisten = stop }).catch(() => undefined)
  })
  onBeforeUnmount(() => { disposed = true; unlisten?.() })
}
