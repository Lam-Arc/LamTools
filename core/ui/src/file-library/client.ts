/** File & Library uses explicit owner selection; paths are meaningful only there. */
export type FileOwner = { kind: 'local' } | { kind: 'paired'; peer: string }
export interface ProjectFileRef {
  owner: FileOwner
  projectId: string
  path: string
}
export type TransferFileRef = ProjectFileRef | {
  owner: Extract<FileOwner, { kind: 'paired' }>
  path: string
  source: 'host'
}
export type FileHostInvoke = (command: string, args?: Record<string, unknown>) => Promise<unknown>
export interface FileProject { id: string; name: string; work_root?: string }
export interface ReceiptInput {
  receipt_id: string
  from_peer: string
  name: string
  size: number
  relative?: string
  staging_key?: string
}
export interface LibraryReceipt {
  artifact_id: string
  project_id: string
  state: 'imported' | 'removed'
}
export interface ProjectFileEntry { name: string; type: 'directory' | 'file'; size: number }
export interface ProjectText { content: string; path: string; revision: string }
export interface ProjectRename { from: string; path: string; name: string; warning?: string }
export interface ProjectActionResult { ok: number; failed: number; skipped?: number; items?: unknown }

// Copy is not idempotent (the Core uses conflict: rename). Only an exact source
// receipt proves success; a failed write can still have left a visible target.
export function projectCopyReceipts(paths: string[], root: string | undefined, directory: string,
  result: ProjectActionResult | undefined, listing?: ProjectFileEntry[]) {
  const confirmed: string[] = [], retry: string[] = [], uncertain: string[] = []
  const windows = typeof root === 'string' && /^(?:[a-z]:[\\/]|\\\\)/i.test(root)
  const normalize = (path: string) => windows ? path.replace(/\\/g, '/').toLowerCase() : path
  const absoluteRoot = root && (windows || root.startsWith('/')) ? normalize(root).replace(/\/+$/, '') : undefined
  const destination = absoluteRoot === undefined ? undefined : absoluteRoot + (directory ? '/' + normalize(directory) : '')
  const rows = Array.isArray(result?.items) ? result.items : []
  const names = listing && new Set(listing.map(item => normalize(item.name)))
  const expectedPaths = paths.map(path => absoluteRoot === undefined ? undefined : absoluteRoot + '/' + normalize(path))
  for (const path of paths) {
    const expected = absoluteRoot === undefined ? undefined : absoluteRoot + '/' + normalize(path)
    const matching = expected === undefined ? [] : rows.filter(row => row && typeof row.path === 'string' && normalize(row.path) === expected)
    const receipt = matching.length === 1 && expectedPaths.filter(item => item === expected).length === 1 ? matching[0] : undefined
    const target = typeof receipt?.target === 'string' && destination !== undefined && normalize(receipt.target).startsWith(destination + '/')
      ? normalize(receipt.target).slice(destination.length + 1) : ''
    const exactTarget = !!target && !target.includes('/') && target !== '.' && target !== '..'
    if (receipt?.status === 'ok' && exactTarget) confirmed.push(path)
    else if (receipt?.status === 'skipped' || (receipt?.status === 'failed' &&
      (receipt.target === undefined || (exactTarget && names && !names.has(target))))) retry.push(path)
    else uncertain.push(path)
  }
  return { confirmed, retry, uncertain }
}

const REVISION = /^sha256:[0-9a-f]{64}$/

function failure(status: number, payload: unknown): never {
  const detail = payload && typeof payload === 'object' && 'detail' in payload
    ? (payload as { detail?: unknown }).detail : payload
  throw new Error(typeof detail === 'string' ? detail : (status === 409 ? '文件或回执已变化' : '文件操作失败（HTTP ' + status + '）'))
}

function decode(text: string): unknown {
  try { return JSON.parse(text) } catch { return text }
}

export function fileLibraryClient(invoke: FileHostInvoke, host: 'desktop' | 'mobile') {
  async function request(owner: FileOwner, method: 'GET' | 'POST' | 'PUT', path: string, input?: unknown): Promise<unknown> {
    const body = input === undefined ? undefined : JSON.stringify(input)
    if (owner.kind === 'paired') {
      if (!owner.peer) throw new Error('请选择明确的配对设备')
      const bytes = body === undefined ? [] : new TextEncoder().encode(body)
      let binary = ''
      for (const byte of bytes) binary += String.fromCharCode(byte)
      const reply = await invoke('p2p_call', {
        method: 'core_http', expectedPeer: owner.peer,
        params: { method, path, body_b64: btoa(binary), headers: { 'Content-Type': 'application/json' } },
      }) as { status: number; body_b64?: string }
      const payload = decode(new TextDecoder().decode(Uint8Array.from(atob(reply.body_b64 || ''), char => char.charCodeAt(0))))
      if (reply.status < 200 || reply.status >= 300) return failure(reply.status, payload)
      return payload
    }
    if (host === 'mobile') {
      // Always target the *phone's* guest, even when the chat targets the PC.
      const reply = await invoke('core_http', { method, path, body }) as { status: number; body?: string }
      const payload = decode(reply.body || '')
      if (reply.status < 200 || reply.status >= 300) return failure(reply.status, payload)
      return payload
    }
    const base = new URL(String(await invoke('get_api_base')))
    if (base.protocol !== 'http:' || !['127.0.0.1', 'localhost'].includes(base.hostname))
      throw new Error('本机 Core 地址无效')
    const reply = await fetch(new URL('/api/core' + path, base), {
      method, body, headers: { 'Content-Type': 'application/json' },
      signal: AbortSignal.timeout(120_000),
    })
    const payload = decode(await reply.text())
    if (!reply.ok) return failure(reply.status, payload)
    return payload
  }

  function refPath(ref: ProjectFileRef, action: 'files' | 'files/content'): string {
    if (!ref.projectId) throw new Error('请选择原件所在的项目')
    return '/projects/' + encodeURIComponent(ref.projectId) + '/' + action + '?path=' + encodeURIComponent(ref.path)
  }

  return {
    async projects(owner: FileOwner): Promise<FileProject[]> {
      const reply = await request(owner, 'GET', '/projects') as { projects?: unknown }
      if (!Array.isArray(reply?.projects)) throw new Error('未收到项目目录')
      return reply.projects.filter((row): row is FileProject => row && typeof row.id === 'string' && typeof row.name === 'string')
    },
    async list(ref: ProjectFileRef): Promise<ProjectFileEntry[]> {
      const reply = await request(ref.owner, 'GET', refPath(ref, 'files')) as { entries?: unknown }
      if (!Array.isArray(reply?.entries)) throw new Error('未收到文件目录')
      return reply.entries.filter((row): row is ProjectFileEntry => row && typeof row.name === 'string'
        && (row.type === 'directory' || row.type === 'file') && typeof row.size === 'number')
    },
    async read(ref: ProjectFileRef): Promise<ProjectText> {
      const value = await request(ref.owner, 'GET', refPath(ref, 'files/content')) as ProjectText
      if (!value || typeof value.content !== 'string' || !REVISION.test(value.revision))
        throw new Error('这个设备未返回可编辑的文件版本')
      return value
    },
    async write(ref: ProjectFileRef, content: string, revision: string): Promise<ProjectText> {
      if (!REVISION.test(revision)) throw new Error('请先读取文件版本；未保存')
      const value = await request(ref.owner, 'PUT', refPath(ref, 'files/content'), { content, expected_revision: revision }) as ProjectText
      if (!value || typeof value.content !== 'string' || !REVISION.test(value.revision))
        throw new Error('未确认保存结果，请先重新读取原件')
      return value
    },
    async renameVersion(ref: ProjectFileRef): Promise<string | undefined> {
      const value = await request(ref.owner, 'GET',
        '/file-library/projects/' + encodeURIComponent(ref.projectId) + '/rename-capability?path='
        + encodeURIComponent(ref.path)) as { supported?: boolean; path?: string; version?: string }
      return value?.supported === true && value.path === ref.path
        && typeof value.version === 'string' && /^[0-9a-f]{64}$/.test(value.version) ? value.version : undefined
    },
    async rename(ref: ProjectFileRef, name: string, version: string): Promise<ProjectRename> {
      const value = await request(ref.owner, 'POST', '/file-library/projects/' + encodeURIComponent(ref.projectId) + '/action', {
        action: 'rename', paths: [ref.path], new_name: name, expected_version: version,
      }) as ProjectRename
      const expected = ref.path.slice(0, ref.path.lastIndexOf('/') + 1) + name
      if (!value || value.from !== ref.path || value.name !== name || value.path !== expected)
        throw new Error('未能确认新的原件路径，请刷新目录')
      return value
    },
    async action(owner: FileOwner, projectId: string, options: {
      action: 'favorite' | 'tag' | 'delete' | 'copy'; paths: string[]; tag?: string; directory?: string; confirm?: boolean
    }): Promise<ProjectActionResult> {
      const value = await request(owner, 'POST', '/file-library/projects/' + encodeURIComponent(projectId) + '/action', options) as ProjectActionResult
      if (!value || typeof value.ok !== 'number' || typeof value.failed !== 'number') throw new Error('未确认文件操作结果')
      return value
    },
    async share(ref: TransferFileRef, peer: string, id: string, signal?: AbortSignal): Promise<void> {
      signal?.throwIfAborted()
      if (host !== 'mobile' || !peer) throw new Error('请先连接已配对的电脑')
      if (ref.owner.kind === 'local' && 'projectId' in ref) {
        const result = await invoke('p2p_send_local_project_file', { id, expectedPeer: peer, projectId: ref.projectId, path: ref.path }) as { id?: string; completed?: boolean; cancelled?: boolean }
        if (result?.id !== id) throw new Error('未确认本次发送结果，请查看传输记录')
        if (!result.completed) throw new Error(result?.cancelled ? '已取消分享' : '未确认发送结果')
        return
      }
      if (ref.owner.kind !== 'paired' || ref.owner.peer !== peer) throw new Error('原件设备已切换，未发送')
      // Subscribe before requesting the transfer; a small file may arrive
      // before the RPC reply. Use the host's existing snapshot, not polling.
      const { listen } = await import('@tauri-apps/api/event')
      let finish: (error?: Error) => void = () => undefined
      let timer: ReturnType<typeof setTimeout> | undefined
      let progress = -1
      let settled = false
      let requested = false
      const done = new Promise<void>((resolve, reject) => {
        finish = error => {
          if (settled) return
          settled = true
          if (error) reject(error)
          else resolve()
        }
      })
      // The RPC may not have replied when a native event first settles this.
      void done.catch(() => undefined)
      const idle = () => {
        if (settled) return
        if (timer !== undefined) clearTimeout(timer)
        timer = setTimeout(() => finish(new Error('未确认送达。请先查看传输记录；重试仍使用同一编号。')), 60_000)
      }
      type TransferSnapshot = { transfers?: Array<Record<string, unknown>> }
      const find = (snapshot?: TransferSnapshot) =>
        snapshot?.transfers?.find(row => row.id === id && row.expectedPeer === peer && row.direction === 'receive')
      const abort = () => finish(new DOMException('已离开本次文件操作', 'AbortError'))
      const unlisten = await listen<TransferSnapshot>('p2p-state', event => {
        const item = find(event.payload)
        if (!item || settled) return
        if (item.state === 'completed') finish()
        else if (requested && (item.state === 'cancelled' || item.state === 'failed')) finish(new Error(String(item.message || '传输未完成')))
        else if (typeof item.transferred === 'number' && item.transferred !== progress) { progress = item.transferred; idle() }
      })
      try {
        signal?.throwIfAborted()
        signal?.addEventListener('abort', abort, { once: true })
        idle()
        // A receipt (or an abort/idle deadline) can settle before *either*
        // native call returns. Do not dispatch a second transfer after that.
        const request = async () => {
          if (settled) return done
          const current = await invoke('p2p_status') as TransferSnapshot
          if (settled) return done
          if (find(current)?.state === 'completed') { finish(); return done }
          requested = true
          const reply = await invoke('p2p_call', {
            method: 'source' in ref ? 'file-library/send-host-file' : 'file-library/send-project-file',
            expectedPeer: peer, timeoutMs: 30_000,
            params: 'source' in ref ? { id, path: ref.path } : { id, project_id: ref.projectId, path: ref.path },
          }) as { requested?: boolean; id?: string }
          if (settled) return done
          if (!reply?.requested || reply.id !== id) throw new Error('电脑未确认发送请求')
          return done
        }
        // The correlated receiver receipt is stronger evidence than whether
        // the sender's RPC acknowledgement arrived. Losing the race does not
        // cancel a native transfer; it only stops waiting in this view.
        await Promise.race([done, request()])
      } finally {
        settled = true
        if (timer !== undefined) clearTimeout(timer)
        signal?.removeEventListener('abort', abort)
        unlisten()
      }
    },
    async importReceived(projectId: string, receipt: ReceiptInput): Promise<LibraryReceipt> {
      const reply = await request({ kind: 'local' }, 'POST',
        '/file-library/projects/' + encodeURIComponent(projectId) + '/received', receipt) as LibraryReceipt
      if (!reply || reply.project_id !== projectId || !reply.artifact_id || !['imported', 'removed'].includes(reply.state))
        throw new Error('未确认入库；可重试同一条收件')
      return reply
    },
  }
}
