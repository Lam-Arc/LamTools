// user:“接管时把 Cookie 和 User-Agent 传给 aria2；接管失败要能退回浏览器直接下载”
// user:“下载进度不镜像本身就是反直觉且不原生，改掉”
// +(交给 EasyNet 的任务要和浏览器原生下载一样：有进度、有速度、能暂停继续取消、完成能打开)。
import type { UnlistenFn } from '@tauri-apps/api/event'
import {
  browserDownloadHeaders,
  browserDownloadRetry,
  browserDownloadTakeover,
  hasSplitNative,
  subscribeBrowserDownloadHeaders,
  subscribeBrowserDownloadRequests,
} from '@/split/native'

type RequestRpc = (method: string, params?: Record<string, unknown>) => Promise<unknown>
type Toast = (kind: 'notice' | 'error', text: string, duration?: number) => void

interface Headers {
  cookie: string
  userAgent: string
}

interface Tracked {
  tab: string
  filename: string
  directory: string
}

interface ProgressRow {
  gid: string
  tab: string
  filename: string
  status: string
  completed: number
  total: number
  speed: number
  errorText: string
  directory: string
}

const HEADER_WAIT_MS = 2500
const TICK_MS = 1500
const ACTIVE_STATES = new Set(['waiting', 'active', 'paused', 'recoverable'])

function message(error: unknown): string {
  if (error instanceof Error && error.message) return error.message
  if (typeof error === 'string' && error) return error
  return '未知错误'
}

export function useBrowserDownloadHandoff(options: { requestRpc: RequestRpc; toast: Toast }) {
  const pending = new Map<string, { resolve: (value: Headers | null) => void; timer: ReturnType<typeof setTimeout> }>()
  const stops: UnlistenFn[] = []
  const tracked = new Map<string, Tracked>()
  let ticker: ReturnType<typeof setInterval> | null = null
  let started = false
  let lifetime = 0
  let progressRequest: object | null = null
  let progressAgain = false

  const isCurrent = (owner: number) => started && owner === lifetime
  const key = (tab: string, url: string) => `${tab}\u0000${url}`

  function settle(tab: string, url: string, headers: Headers | null) {
    const entry = pending.get(key(tab, url))
    if (!entry) return
    clearTimeout(entry.timer)
    pending.delete(key(tab, url))
    entry.resolve(headers)
  }

  function waitHeaders(tab: string, url: string): Promise<Headers | null> {
    return new Promise((resolve) => {
      const timer = setTimeout(() => {
        pending.delete(key(tab, url))
        resolve(null)
      }, HEADER_WAIT_MS)
      pending.set(key(tab, url), { resolve, timer })
    })
  }

  /** EasyNet 是否真的可用：不可用就关掉接管，浏览器完全退回原生下载。 */
  async function syncTakeover(): Promise<boolean> {
    if (!hasSplitNative()) return false
    let ready = false
    try {
      // user:“同时将easy net从插件变成正式功能”+(下载接管直接检查内置服务，不依赖插件列表)。
      const status = (await options.requestRpc('easynet.status', {})) as { downloads?: unknown } | undefined
      ready = Array.isArray(status?.downloads)
    } catch {
      ready = false
    }
    try {
      return await browserDownloadTakeover(ready)
    } catch {
      return false
    }
  }

  // ── 进度：只在有任务在跑的时候轮询，全部结束就停 ──────────────────
  async function pushProgress(refreshAfterCurrent = false): Promise<void> {
    if (!started || !tracked.size) {
      stopTicker()
      return
    }
    if (progressRequest) {
      // A new handoff or action deserves a fresh snapshot, but ticks must not
      // enqueue extra work while the same RPC is still outstanding.
      if (refreshAfterCurrent) progressAgain = true
      return
    }
    const request = {}
    progressRequest = request
    try {
      const status = (await options.requestRpc('easynet.status', {})) as { downloads?: Array<Record<string, unknown>> } | undefined
      // A stopped lifetime or a snapshot requested before a new task/action
      // cannot remove that task or stop the ticker that now belongs to it.
      if (progressRequest !== request || progressAgain || !Array.isArray(status?.downloads)) return
      const tasks = status.downloads
      const rows: ProgressRow[] = []
      for (const [gid, meta] of tracked) {
        const task = tasks.find((row) => row?.gid === gid)
        if (!task) {
          rows.push({ gid, tab: meta.tab, filename: meta.filename, status: 'gone', completed: 0, total: 0, speed: 0, errorText: '', directory: meta.directory })
          continue
        }
        rows.push({
          gid,
          tab: meta.tab,
          filename: String(task.filename || meta.filename),
          status: String(task.status || ''),
          completed: Number(task.completedLength || 0),
          total: Number(task.totalLength || 0),
          speed: Number(task.downloadSpeed || 0),
          errorText: String(task.errorText || ''),
          directory: String(task.directory || meta.directory),
        })
        if (task.filename) meta.filename = String(task.filename)
        if (task.directory) meta.directory = String(task.directory)
      }
      window.dispatchEvent(new CustomEvent('sunday:easynet-download-progress', { detail: { tasks: rows } }))
      if (progressRequest === request && !progressAgain && !rows.some(row => ACTIVE_STATES.has(row.status))) stopTicker()
    } catch {
      // Leave the timer running after a transient RPC failure or timeout.
    } finally {
      if (progressRequest === request) {
        progressRequest = null
        if (progressAgain) {
          progressAgain = false
          void pushProgress()
        }
      }
    }
  }

  function startTicker() {
    if (!started || !tracked.size) return
    if (!ticker) ticker = setInterval(() => { void pushProgress() }, TICK_MS)
    void pushProgress(true)
  }

  function stopTicker() {
    if (!ticker) return
    clearInterval(ticker)
    ticker = null
  }

  async function handoff(tab: string, url: string) {
    const owner = lifetime
    // 先挂等待，再发命令：命令的结果走事件回来，命令本身不阻塞。
    const waiting = waitHeaders(tab, url)
    try {
      await browserDownloadHeaders(tab, url)
    } catch {
      if (isCurrent(owner)) settle(tab, url, null)
    }
    const headers = await waiting
    if (!isCurrent(owner)) return
    const payload: Record<string, string> = {}
    if (headers?.cookie) payload.Cookie = headers.cookie
    if (headers?.userAgent) payload['User-Agent'] = headers.userAgent
    try {
      const result = (await options.requestRpc('easynet.transfer.add', {
        url,
        source: 'browser',
        headers: payload,
      })) as { gid?: string; filename?: string; directory?: string } | undefined
      if (!isCurrent(owner)) return
      const gid = String(result?.gid || '')
      if (gid) {
        tracked.set(gid, {
          tab,
          filename: String(result?.filename || url),
          directory: String(result?.directory || ''),
        })
        startTicker()
      }
      options.toast('notice', `已交给 EasyNet 下载：${result?.filename || url}`)
      window.dispatchEvent(
        new CustomEvent('sunday:easynet-download-added', {
          detail: { gid, filename: result?.filename || '', tab, url },
        }),
      )
    } catch (error) {
      if (!isCurrent(owner)) return
      // 接管没成功就让原生下载走一遍：用户至少还能拿到文件，并知道为什么换了通道。
      const reason = message(error)
      try {
        await browserDownloadRetry(tab, url)
        options.toast('error', `EasyNet 没接住这次下载，已改用浏览器直接下载：${reason}`)
      } catch {
        options.toast('error', `下载失败：${reason}`)
      }
    }
  }

  async function onAction(event: Event) {
    const detail = (event as CustomEvent<{ gid?: string; action?: string }>).detail
    const gid = String(detail?.gid || '')
    const action = String(detail?.action || '')
    if (!started || !gid || !action) return
    const owner = lifetime
    try {
      await options.requestRpc('easynet.transfer.action', { gid, action })
    } catch (error) {
      if (isCurrent(owner)) options.toast('error', `操作没生效：${message(error)}`)
    }
    if (isCurrent(owner)) startTicker()
  }

  async function start(): Promise<void> {
    if (started || !hasSplitNative()) return
    started = true
    const owner = ++lifetime
    const offRequests = await subscribeBrowserDownloadRequests(({ tab, url }) => {
      if (isCurrent(owner)) void handoff(tab, url)
    })
    if (!isCurrent(owner)) { offRequests(); return }
    stops.push(offRequests)
    const offHeaders = await subscribeBrowserDownloadHeaders(({ tab, url, cookie, userAgent }) => {
      if (isCurrent(owner)) settle(tab, url, { cookie, userAgent })
    })
    if (!isCurrent(owner)) { offHeaders(); return }
    stops.push(offHeaders)
    window.addEventListener('sunday:easynet-download-action', onAction)
    await syncTakeover()
  }

  function stop(): void {
    started = false
    window.removeEventListener('sunday:easynet-download-action', onAction)
    for (const entry of pending.values()) {
      clearTimeout(entry.timer)
      entry.resolve(null)
    }
    pending.clear()
    progressAgain = false
    progressRequest = null
    stopTicker()
    for (const off of stops.splice(0)) off()
  }

  return { start, stop, syncTakeover }
}
