import type { TransportHttpRequest, TransportHttpResponse } from '@lamtools/ui/transport'
import type { ConnectionPath } from '../connection/ConnectionState'
import type { RemoteDiagnosticEvent } from '../connection/TunnelTransport'
import { classifyError, MOBILE_DIAGNOSTIC_RETENTION_LIMIT, type MobileDiagnosticEntry } from './MobileDiagnostics'

const STORAGE_PREFIX = 'lamtools.mobile.connection-diagnostics.'
const BATCH_SIZE = 50
const CONNECTION_EVENTS = new Set(['state', 'socket_error', 'socket_closed', 'frame_receive_failed', 'wire_message_failed'])

interface ConnectionEntry extends Pick<MobileDiagnosticEntry, 'at' | 'event' | 'state' | 'close_code' | 'close_was_clean' | 'error_kind'> {
  id: number
  route?: Exclude<ConnectionPath, null>
}

interface Journal {
  stream: string
  nextId: number
  entries: ConnectionEntry[]
}

type JournalStorage = Pick<Storage, 'getItem' | 'setItem'> & Partial<Pick<Storage, 'length' | 'key'>>
type Send = (request: TransportHttpRequest) => Promise<TransportHttpResponse>

// user:“让连接上自动在电脑端更新手机端日志，能做到吗？方便排查”+(断线时按目标保留脱敏记录，连回后按电脑确认的位置补传)。
export class MobileDiagnosticsSync {
  private readonly journals = new Map<string, Journal>()
  private readonly syncing = new Map<string, Promise<void>>()

  constructor(private readonly storage = browserStorage()) {}

  record(target: string, route: ConnectionPath, event: RemoteDiagnosticEvent): void {
    if (!CONNECTION_EVENTS.has(event.event)) return
    const journal = this.journal(STORAGE_PREFIX + target)
    const entry: ConnectionEntry = { id: journal.nextId++, event: event.event, at: new Date().toISOString() }
    if (route) entry.route = route
    if (event.state) entry.state = event.state
    if (typeof event.close_code === 'number' && Number.isInteger(event.close_code) && event.close_code >= 0 && event.close_code <= 65535) {
      entry.close_code = event.close_code
    }
    if (typeof event.close_was_clean === 'boolean') entry.close_was_clean = event.close_was_clean
    const kind = classifyError(event.error)
    if (kind) entry.error_kind = kind
    journal.entries.push(entry)
    if (journal.entries.length > MOBILE_DIAGNOSTIC_RETENTION_LIMIT) journal.entries.shift()
    this.save(STORAGE_PREFIX + target, journal)
  }

  async sync(target: string, send: Send): Promise<void> {
    const previous = this.syncing.get(target) ?? Promise.resolve()
    const current = previous.then(() => this.upload(target, send))
    this.syncing.set(target, current)
    try {
      await current
    } finally {
      if (this.syncing.get(target) === current) this.syncing.delete(target)
    }
  }

  private async upload(target: string, send: Send): Promise<void> {
    try {
      const journal = this.journal(STORAGE_PREFIX + target)
      const retained = journal.entries
      if (retained.length === 0) return
      const entries = retained.slice()
      const cursor = await this.send(send, journal.stream, [])
      const pending = entries.filter(entry => entry.id > cursor)
      for (let index = 0; index < pending.length; index += BATCH_SIZE) {
        if (journal.entries !== retained) return
        const batch = pending.slice(index, index + BATCH_SIZE)
        if (await this.send(send, journal.stream, batch) < batch[batch.length - 1].id) return
      }
    } catch {
      // An old desktop or interrupted transfer leaves the journal available for the next connection.
    }
  }

  clear(): void {
    const keys = new Set(this.journals.keys())
    try {
      for (let index = 0; index < (this.storage?.length ?? 0); index += 1) {
        const key = this.storage?.key?.(index)
        if (key?.startsWith(STORAGE_PREFIX)) keys.add(key)
      }
    } catch {
      // Storage may be unavailable in this WebView.
    }
    for (const key of keys) {
      const journal = this.journal(key)
      journal.entries = []
      this.save(key, journal)
    }
  }

  private async send(send: Send, stream: string, entries: ConnectionEntry[]): Promise<number> {
    const response = await send({
      kind: 'http', method: 'POST', path: '/diagnostics/mobile-connection', timeoutMs: 5_000,
      headers: { 'Content-Type': 'application/json' },
      body: new TextEncoder().encode(JSON.stringify({ stream, entries })),
    })
    if (response.status !== 200) throw new Error('Connection diagnostics sync unavailable')
    const { cursor } = JSON.parse(new TextDecoder().decode(response.body))
    if (!Number.isSafeInteger(cursor) || cursor < 0) throw new Error('Invalid diagnostics cursor')
    return cursor
  }

  private journal(key: string): Journal {
    const current = this.journals.get(key)
    if (current) return current
    let journal: Journal | undefined
    try {
      const raw = this.storage?.getItem(key)
      if (raw) {
        const saved = JSON.parse(raw) as Journal
        if (/^[a-f0-9]{32}$/.test(saved.stream) && Number.isSafeInteger(saved.nextId) && saved.nextId > 0
            && Array.isArray(saved.entries) && saved.entries.length <= MOBILE_DIAGNOSTIC_RETENTION_LIMIT) journal = saved
      }
    } catch {
      // Start a new journal if local storage is unavailable or damaged.
    }
    if (!journal) {
      const bytes = globalThis.crypto.getRandomValues(new Uint8Array(16))
      const stream = Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('')
      journal = { stream, nextId: 1, entries: [] }
    }
    this.journals.set(key, journal)
    return journal
  }

  private save(key: string, journal: Journal): void {
    try {
      this.storage?.setItem(key, JSON.stringify(journal))
    } catch {
      // The in-memory journal remains available until this run ends.
    }
  }
}

function browserStorage(): JournalStorage | undefined {
  try { return globalThis.localStorage } catch { return undefined }
}
