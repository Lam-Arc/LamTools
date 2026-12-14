/** Before the first native submission there may be no session grant to own a report.
 * Keep only a fixed stage name and relative time. The existing authenticated
 * device client supplies both the destination and a live-connection guard.
 * This module never opens a connection and cannot submit input or stop a session. */
const phases = [
  'device-open-start', 'device-link-unavailable', 'device-link-timeout', 'device-link-aborted',
  'native-bridge-unavailable', 'request-start', 'request-response', 'request-failed',
  'native-open-start', 'native-open-return', 'native-open-failed', 'first-frame-timeout',
  'native-ended', 'viewer-closed',
] as const
export type RemoteAttemptPhase = typeof phases[number]
export type RemoteAttempt = Readonly<{ stream: string }>
type Row = { kind: 'phase'; stage: RemoteAttemptPhase; ms: number }
export type RemoteAttemptDiagnosticBody = {
  crossDeskAttemptDiagnostics: { version: 1; stream: string; firstSeq: 1; rows: Row[] }
}
type Sender = (body: RemoteAttemptDiagnosticBody) => Promise<unknown>
type Store = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>
type JournalEntry = { bucket: string; stream: string; created: number; rows: Row[]; handoffAt?: number }
type Trial = { start: number; entry: JournalEntry; discarded: boolean }
const key = 'sunday.remote.attempts.v1'
const maxAttempts = 32  // Global, not per device. Never enumerate unrelated WebView storage.
const maxRows = 32      // One immutable request per failed attempt, even after a lost ACK.
const ttlMs = 3 * 86_400_000 // Shorter than the receiver's seven-day replay ledger.
const maxMs = 86_400_000
const resumeMs = 30_000
const isPhase = (v: unknown): v is RemoteAttemptPhase =>
  typeof v === 'string' && (phases as readonly string[]).includes(v)
const hex = (b: Uint8Array) => Array.from(b, n => n.toString(16).padStart(2, '0')).join('')

async function bucketOf(peer: string) {
  if (typeof peer !== 'string' || !peer || peer.length > 512 || peer.trim() !== peer) return
  const tagged = new TextEncoder().encode('sunday.remote.attempts.v1:' + peer)
  return hex(new Uint8Array(await crypto.subtle.digest('SHA-256', tagged)))
}

function decode(raw: string | null): JournalEntry[] {
  if (!raw || raw.length > 128 * 1024) return []
  let entries: unknown
  try { entries = JSON.parse(raw) } catch { return [] }
  if (!Array.isArray(entries) || entries.length > maxAttempts) return []
  const out: JournalEntry[] = []
  for (const item of entries) {
    if (!item || typeof item.bucket !== 'string' || !/^[a-f0-9]{64}$/.test(item.bucket) ||
        typeof item.stream !== 'string' || !/^[a-f0-9]{24}$/.test(item.stream) ||
        !Number.isSafeInteger(item.created) || item.created < 0 ||
        !Array.isArray(item.rows) || !item.rows.length || item.rows.length > maxRows) continue
    const rows: Row[] = []
    for (const row of item.rows) {
      if (row?.kind !== 'phase' || !isPhase(row.stage) || !Number.isSafeInteger(row.ms) ||
          row.ms < 0 || row.ms > maxMs || row.ms < (rows.at(-1)?.ms ?? 0)) break
      // Never forward extra fields, even from a corrupted local record.
      rows.push({ kind: 'phase', stage: row.stage, ms: row.ms })
    }
    if (rows.length === item.rows.length && !out.some(e => e.stream === item.stream))
      out.push({ bucket: item.bucket, stream: item.stream, created: item.created, rows,
        handoffAt: Number.isSafeInteger(item.handoffAt) && item.handoffAt >= item.created ? item.handoffAt : undefined })
  }
  return out
}

export class RemoteAttemptDiagnostics {
  private store?: Store
  private queue: JournalEntry[] = []
  private readonly open = new WeakMap<RemoteAttempt, Trial>()
  private readonly active = new WeakSet<JournalEntry>()
  private readonly writes = new Set<Promise<void>>()
  private readonly sending = new Map<string, Promise<boolean>>()

  constructor(store?: Store) {
    try {
      this.store = store ?? globalThis.localStorage
      const raw = this.store?.getItem(key) ?? null
      this.queue = decode(raw)
      if (raw && (JSON.stringify(this.queue) !== raw || this.expired())) this.commit()
    } catch { this.store = undefined } // Storage policy cannot prevent a connection.
  }

  private expired() {
    const now = Date.now()
    return this.queue.some(e => e.created > now || now - e.created >= ttlMs)
  }

  private commit() {
    const now = Date.now()
    this.queue = this.queue.filter(e => e.created <= now && now - e.created < ttlMs).slice(-maxAttempts)
    if (!this.store) return false
    try {
      if (this.queue.length) this.store.setItem(key, JSON.stringify(this.queue))
      else this.store.removeItem(key)
      return true
    } catch { return false } // Quota/security failure: retain the bounded in-memory queue.
  }

  private persist(entry: JournalEntry) {
    if (!entry.bucket || !entry.rows.length) return
    if (!this.queue.includes(entry)) this.queue.push(entry)
    this.commit()
  }

  begin(peer: string): RemoteAttempt | undefined {
    if (typeof peer !== 'string' || !peer || peer.length > 512 || peer.trim() !== peer) return
    try {
      const stream = hex(crypto.getRandomValues(new Uint8Array(12)))
      const handle = Object.freeze({ stream })
      const entry: JournalEntry = { bucket: '', stream, created: Date.now(), rows: [] }
      const trial: Trial = { start: performance.now(), entry, discarded: false }
      this.open.set(handle, trial)
      this.active.add(entry)
      // Start hashing before opening the device. Once ready, later notes are
      // synchronous writes; closing the viewer is NOT required for durability.
      const write = bucketOf(peer).then(bucket => {
        if (!bucket || trial.discarded) return
        entry.bucket = bucket
        this.persist(entry)
      }).catch(() => {}) // Never replace the digest with a plaintext peer identifier.
      this.writes.add(write)
      void write.then(() => { this.writes.delete(write) })
      return handle
    } catch { return undefined }
  }

  note(handle: RemoteAttempt | undefined, stage: RemoteAttemptPhase) {
    const trial = handle && this.open.get(handle)
    if (!trial || !isPhase(stage)) return
    const { rows } = trial.entry
    const elapsed = Math.round(performance.now() - trial.start)
    const ms = Math.min(maxMs, Math.max(rows.at(-1)?.ms ?? 0, elapsed))
    // Bound abnormal event storms without losing the final failure reason.
    rows[Math.min(rows.length, maxRows - 1)] = { kind: 'phase', stage, ms }
    this.persist(trial.entry)
  }

  /** A deliberate workbench reload is not a failed connection. The caller
   * carries only this opaque stream in the existing same-tab handoff. */
  async handoff(handle: RemoteAttempt | undefined): Promise<string | undefined> {
    if (!handle) return
    await Promise.all(this.writes)
    const trial = this.open.get(handle)
    if (!trial || !this.queue.includes(trial.entry)) return
    const entry = trial.entry
    entry.handoffAt = Date.now()
    if (!this.commit() || !this.queue.includes(entry)) {
      delete entry.handoffAt
      return
    }
    // The old page must neither append a late close nor publish the transfer.
    this.open.delete(handle)
    return entry.stream
  }

  async resume(peer: string, stream: string): Promise<RemoteAttempt | undefined> {
    if (typeof stream !== 'string' || !/^[a-f0-9]{24}$/.test(stream)) return
    const bucket = await bucketOf(peer).catch(() => undefined)
    if (!bucket) return
    const entry = this.queue.find(e => e.stream === stream && e.bucket === bucket)
    const now = Date.now()
    if (!entry || entry.handoffAt === undefined || this.active.has(entry) || entry.handoffAt > now ||
        now - entry.handoffAt > resumeMs || now - entry.created >= ttlMs) return
    const marker = entry.handoffAt
    delete entry.handoffAt
    if (!this.commit()) {
      entry.handoffAt = marker
      return
    }
    const elapsed = Math.max(now - entry.created, entry.rows.at(-1)!.ms)
    const handle = Object.freeze({ stream })
    this.open.set(handle, { entry, start: performance.now() - elapsed, discarded: false })
    this.active.add(entry)
    return handle
  }

  /** First native frame submission: normal lease-bound reporting takes over.
   * This does not prove optical display. Before submission, freeze failures.
   * After process death all persisted
   * entries are eligible, even if the process never got to call finish(). */
  finish(handle: RemoteAttempt | undefined, success = false) {
    if (!handle) return
    const trial = this.open.get(handle)
    if (!trial) return
    this.open.delete(handle)
    this.active.delete(trial.entry)
    if (success) {
      trial.discarded = true
      this.queue = this.queue.filter(e => e !== trial.entry)
      this.commit()
    }
  }

  discard(handle: RemoteAttempt | undefined) { this.finish(handle, true) }

  /** A hint to skip the native status request when there is nothing to deliver.
   * Never identifies a destination or grants permission to send. */
  hasQueued(): boolean {
    return this.writes.size > 0 || this.queue.some(e => !this.active.has(e))
  }

  /** Only called by an existing authenticated device connection. Re-evaluate its
   * identity/epoch at dispatch and ACK, including after waiting for a prior send. */
  async flush(peer: string, send: Sender, isCurrent: () => boolean): Promise<boolean> {
    try {
      if (!isCurrent()) return false
      const bucket = await bucketOf(peer)
      if (!bucket) return false
      await Promise.all(this.writes)
      const previous = this.sending.get(bucket) ?? Promise.resolve(true)
      const task = previous.then(() => this.drain(bucket, send, isCurrent)).catch(() => false)
      this.sending.set(bucket, task)
      try { return await task }
      finally { if (this.sending.get(bucket) === task) this.sending.delete(bucket) }
    } catch { return false }
  }

  private async drain(bucket: string, send: Sender, isCurrent: () => boolean) {
    if (!isCurrent()) return false
    if (this.expired()) this.commit()
    const pending = this.queue.filter(e => e.bucket === bucket && !this.active.has(e))
    for (const entry of pending) {
      if (!isCurrent()) return false
      if (!this.queue.includes(entry) || this.active.has(entry)) continue
      // A failed or stale handoff becomes immutable before dispatch. A later
      // reload must not append to an already-published stream after a lost ACK.
      if (entry.handoffAt !== undefined) {
        const marker = entry.handoffAt
        delete entry.handoffAt
        if (!this.commit()) {
          entry.handoffAt = marker
          return false
        }
        if (!this.queue.includes(entry)) continue
      }
      const { stream, rows } = entry
      const body: RemoteAttemptDiagnosticBody = {
        crossDeskAttemptDiagnostics: { version: 1, stream, firstSeq: 1, rows: rows.map(r => ({ ...r })) },
      }
      const ack = await send(body) as { crossDeskAttemptDiagnosticsVersion?: unknown; ackedThrough?: unknown } | null
      if (!isCurrent() || ack?.crossDeskAttemptDiagnosticsVersion !== 1 || ack.ackedThrough !== rows.length)
        return false
      this.queue = this.queue.filter(e => e !== entry)
      this.commit()
    }
    return true
  }
}

export const remoteAttemptDiagnostics = new RemoteAttemptDiagnostics()
