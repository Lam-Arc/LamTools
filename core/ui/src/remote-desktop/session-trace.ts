import { invoke } from '@tauri-apps/api/core'

const KINDS = [
  'session-open', 'session-close', 'stream-open', 'stream-close', 'first-frame-decoded', 'first-frame-drawn',
  'draw-ack', 'pressure', 'adapt-request', 'adapt-result', 'refresh-request', 'refresh-result', 'stale-frame-drop',
  'refresh-keyframe-drawn', 'recovery-wait', 'recovery-state', 'input-gate', 'notice', 'decode-error',
  'transport-error', 'metrics', 'buffer-loss', 'frame-batch', 'native-recv-batch', 'native-clock', 'clock-sync', 'media-route', 'render-size',
] as const
const knownKinds: ReadonlySet<string> = new Set(KINDS)
export type TraceKind = typeof KINDS[number]
export type TraceBuild = { name?: string; code?: number }
export type TraceWindow = {
  sequence: number; windowMs: number; received: number; decoded: number; drawn: number; bytes: number
  arrivalLagP95Ms?: number; decodeP95Ms?: number; drawP95Ms?: number; frameLagP95Ms?: number; roundTripMs?: number
}
export type TraceFrameRow = [number, number|null, number|null, number|null, number|null, number|null, number]
export type NativeFrameRow = [number, number, number]
export type TraceClock = [number, number, number, number]
export type TraceData = { stream?: number; code?: number; ms?: number; value?: number; aux?: number; window?: TraceWindow;
  flowTag?: string; rows?: TraceFrameRow[]; nativeRows?: NativeFrameRow[]; clock?: TraceClock }
export type TraceEvent = TraceData & { seq: number; tMs: number; stream: number; kind: TraceKind }
export type TraceBatch = {
  version: 1; traceId: string; clientBuild?: TraceBuild; events: TraceEvent[]; lostBefore?: number
  final?: true; resume?: true
}
export type TraceSender = (batch: TraceBatch) => Promise<number | null>

type Queue = { id: string; started: number; changed: number; next: number; ack: number; events: TraceEvent[]; closed: boolean; build?: TraceBuild }
type ScopeQueue = { key: string; changed: number; traces: Queue[]; droppedEvents: number; droppedRuns: number }
interface TraceStore { read(key: string): Promise<unknown>; write(scope: ScopeQueue): Promise<void> }
interface TraceOptions {
  peerScope: string; clientBuild?: TraceBuild
  now?: () => number; wallNow?: () => number; traceId?: string
  store?: TraceStore; scopeKey?: (peerScope: string) => Promise<string | undefined>
  maxEvents?: number
}

const TTL_MS = 24 * 60 * 60 * 1000
const MAX_BURST = 4 // shared 5s checkpoint; at most 128 records before yielding to the next checkpoint
const MAX_BATCH_RECORDS = 32
const MAX_BATCH_BYTES = 3900 // existing video command bridge accepts 4096 bytes, including the enclosing diagnostics RPC
const MAX_EVENTS = 4096
const MAX_SCOPE_EVENTS = 16_384
const MAX_TRACES_PER_SCOPE = 5
const MAX_SCOPES = 6
const MAX_SEQUENCE = 1_000_000
const RESUME_RETRY_MS = 30_000
const WALL_MAX = 9_000_000_000_000
const HEX_ID = /^[a-f0-9]{32}$/
const SCOPE_KEY = /^[a-f0-9]{64}$/
const BUILD_NAME = /^\d{1,4}\.\d{1,4}\.\d{1,4}(?:[-+.][0-9A-Za-z.-]{1,24})?$/
const SALT_KEY = 'sunday:remote-trace-salt:v1'

const bounded = (value: unknown, min: number, max: number): number | undefined =>
  typeof value === 'number' && Number.isSafeInteger(value) && value >= min && value <= max ? value : undefined
const record = (value: unknown): Record<string, unknown> | undefined =>
  value !== null && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : undefined
const asHex = (bytes: Uint8Array) => Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('')
function newId() { return asHex(globalThis.crypto.getRandomValues(new Uint8Array(16))) }

function scrubBuild(input: unknown): TraceBuild | undefined {
  const b = record(input)
  if (!b) return
  const name = typeof b.name === 'string' && BUILD_NAME.test(b.name) ? b.name : undefined
  const code = bounded(b.code, 1, 2_147_483_647)
  return name !== undefined || code !== undefined ? { name, code } : undefined
}
export async function readRemoteTraceBuild(): Promise<TraceBuild | undefined> {
  // Android returns PackageManager metadata of the actually running package, not a JS build guess.
  if (!(globalThis as unknown as { __TAURI_INTERNALS__?: unknown }).__TAURI_INTERNALS__) return undefined
  try { return scrubBuild(await invoke<unknown>('mobile_remote_trace_build')) } catch { return undefined }
}

function safeWindow(input: unknown): TraceWindow | undefined {
  const w = record(input)
  if (!w) return
  const sequence = bounded(w.sequence, 1, 100_000)
  const windowMs = bounded(w.windowMs, 1, 60_000)
  const received = bounded(w.received, 0, 6000); const decoded = bounded(w.decoded, 0, 6000)
  const drawn = bounded(w.drawn, 0, 6000); const bytes = bounded(w.bytes, 0, 1_000_000_000)
  if ([sequence, windowMs, received, decoded, drawn, bytes].some(value => value === undefined)) return
  return {
    sequence: sequence!, windowMs: windowMs!, received: received!, decoded: decoded!, drawn: drawn!, bytes: bytes!,
    arrivalLagP95Ms: bounded(w.arrivalLagP95Ms, 0, 60_000), decodeP95Ms: bounded(w.decodeP95Ms, 0, 60_000),
    drawP95Ms: bounded(w.drawP95Ms, 0, 60_000), frameLagP95Ms: bounded(w.frameLagP95Ms, 0, 60_000),
    roundTripMs: bounded(w.roundTripMs, 0, 60_000),
  }
}
const FLOW_TAG = /^[a-f0-9]{24}$/
const MAX_FRAME_WIRE_BYTES = 2 * 1024 * 1024
const MAX_UNIT_SEQ = Number.MAX_SAFE_INTEGER
function safePhaseRows(kind: TraceKind, e: Record<string, unknown>) {
  const flag = (v: unknown) => bounded(v, 0, 127)
  const time = (v: unknown) => v === null || bounded(v, 0, MAX_UNIT_SEQ) !== undefined
  const count = (v: unknown) => bounded(v, 0, MAX_FRAME_WIRE_BYTES)
  const flowTag = typeof e.flowTag === 'string' && FLOW_TAG.test(e.flowTag) ? e.flowTag : undefined
  const rows = kind === 'frame-batch' && Array.isArray(e.rows) && e.rows.length > 0 && e.rows.length <= 16
    && e.rows.every(x => Array.isArray(x) && x.length === 7 && bounded(x[0],0,MAX_UNIT_SEQ) !== undefined
        && x.slice(1,5).every(time) && (x[5]===null || count(x[5])!==undefined) && flag(x[6])!==undefined)
    ? e.rows.map(x => [...x] as TraceFrameRow) : undefined
  const nativeRows = kind === 'native-recv-batch' && Array.isArray(e.nativeRows) && e.nativeRows.length > 0 && e.nativeRows.length <= 16
    && e.nativeRows.every(x => Array.isArray(x) && x.length===3 && bounded(x[0],0,MAX_UNIT_SEQ)!==undefined
      && bounded(x[1],0,MAX_UNIT_SEQ)!==undefined && count(x[2])!==undefined)
    ? e.nativeRows.map(x => [...x] as NativeFrameRow) : undefined
  const isClock = kind === 'clock-sync' || kind === 'native-clock'
  const clock = isClock && Array.isArray(e.clock) && e.clock.length===4
    && e.clock.every(x=>bounded(x,0,MAX_UNIT_SEQ)!==undefined) && e.clock[0]<=e.clock[3] && e.clock[1]<=e.clock[2]
    ? [...e.clock] as TraceClock : undefined
  if ((kind === 'frame-batch' && (!rows || !flowTag)) || (kind === 'native-recv-batch' && (!nativeRows || !flowTag))
      || (kind === 'native-clock' && !flowTag) || (kind === 'media-route' && (!flowTag || bounded(e.code,0,3)===undefined))
      || (isClock && !clock)) return
  return { flowTag, rows, nativeRows, clock }
}
function safeEvent(source: unknown): TraceEvent | undefined {
  const e = record(source)
  if (!e || typeof e.kind !== 'string' || !knownKinds.has(e.kind)) return
  const seq = bounded(e.seq, 1, MAX_SEQUENCE); const tMs = bounded(e.tMs, 0, 86_400_000)
  const stream = bounded(e.stream, 0, MAX_SEQUENCE)
  if (seq === undefined || tMs === undefined || stream === undefined) return
  const phase = safePhaseRows(e.kind as TraceKind, e)
  if (!phase) return
  const window = e.kind === 'metrics' ? safeWindow(e.window) : undefined
  if (e.kind === 'metrics' && !window) return
  return {
    seq, tMs, stream, kind: e.kind as TraceKind, code: bounded(e.code, 0, 999), ms: bounded(e.ms, 0, 60_000),
    value: bounded(e.value, 0, 1_000_000_000), aux: bounded(e.aux, 0, 1_000_000_000), window, ...phase,
  }
}
function safeRun(input: unknown, now: number): Queue | undefined {
  const r = record(input)
  if (!r || typeof r.id !== 'string' || !HEX_ID.test(r.id) || !Array.isArray(r.events)) return
  const started = bounded(r.started, 0, WALL_MAX); const changed = bounded(r.changed, 0, WALL_MAX)
  const next = bounded(r.next, 1, MAX_SEQUENCE + 1); const ack = bounded(r.ack, 0, MAX_SEQUENCE)
  if (started === undefined || changed === undefined || next === undefined || ack === undefined || ack >= next || started > now + 60_000) return
  const events: TraceEvent[] = []
  let prev = ack
  let previousTime = -1
  for (const item of r.events.slice(-MAX_EVENTS)) {
    const event = safeEvent(item)
    if (!event || event.seq <= ack) continue
    if (event.seq >= next || event.seq <= prev || event.tMs < previousTime) break
    if (events.length && event.seq !== prev + 1) break
    events.push(event)
    prev = event.seq
    previousTime = event.tMs
  }
  // A malformed local record must not be silently converted into a false stream before transmission.
  if (!events.length || events[events.length - 1].seq !== next - 1) return
  if (r.closed !== true && next <= MAX_SEQUENCE) {
    const last = events[events.length - 1]
    // A stored live run interrupted by reload or process exit has no ordinary close callback.
    // Retire it explicitly, distinguishing uncertainty from a user-ended session.
    events.push({ seq: next, tMs: last.tMs, stream: last.stream, kind: 'session-close', code: 13 })
    return { id: r.id, started, changed, next: next + 1, ack, events, closed: true, build: scrubBuild(r.build) }
  }
  return { id: r.id, started, changed, next, ack, events, closed: true, build: scrubBuild(r.build) }
}

async function saltedScope(peerScope: string): Promise<string | undefined> {
  // Scope never travels on the wire or into exported logs. Without secure hash support, keep this run in memory only.
  if (!peerScope || peerScope.length > 512 || !globalThis.crypto.subtle) return
  try {
    let salt = localStorage.getItem(SALT_KEY)
    if (!salt || !HEX_ID.test(salt)) { salt = newId(); localStorage.setItem(SALT_KEY, salt) }
    const supplied = new TextEncoder().encode(`${salt}\0${peerScope}`)
    return asHex(new Uint8Array(await globalThis.crypto.subtle.digest('SHA-256', supplied)))
  } catch { return undefined }
}

const memory = new Map<string, ScopeQueue>()
let opening: Promise<IDBDatabase> | undefined
function openStore(): Promise<IDBDatabase> {
  if (opening) return opening
  opening = new Promise((resolve, reject) => {
    const request = indexedDB.open('sunday-remote-diagnostics-v1', 1)
    request.onerror = () => reject(request.error)
    request.onblocked = () => reject(new Error('trace-store-blocked'))
    request.onupgradeneeded = () => {
      const table = request.result.createObjectStore('queue', { keyPath: 'key' })
      table.createIndex('changed', 'changed')
    }
    request.onsuccess = () => resolve(request.result)
  })
  return opening
}
function fromIdb<T>(rq: IDBRequest<T>) {
  return new Promise<T>((yes, no) => {
    rq.onsuccess = () => yes(rq.result)
    rq.onerror = () => no(rq.error)
  })
}
function remember(value: ScopeQueue) {
  memory.delete(value.key)
  memory.set(value.key, value)
  while (memory.size > MAX_SCOPES) {
    const least = memory.keys().next()
    if (least.done) break
    memory.delete(least.value)
  }
}
const browserStore: TraceStore = {
  async read(key) {
    try {
      const db = await openStore()
      const saved = await fromIdb(db.transaction('queue').objectStore('queue').get(key))
      return saved ?? memory.get(key)
    } catch { return memory.get(key) }
  },
  async write(scope) {
    remember(scope)
    try {
      const db = await openStore()
      await new Promise<void>((resolve, reject) => {
        const txn = db.transaction('queue', 'readwrite')
        txn.oncomplete = () => resolve()
        txn.onabort = txn.onerror = () => reject(txn.error)
        const table = txn.objectStore('queue')
        table.put(scope)
        const list = table.index('changed').openKeyCursor(null, 'prev')
        let retained = 0
        list.onsuccess = () => {
          const cursor = list.result
          if (!cursor) return
          if (retained++ >= MAX_SCOPES && cursor.primaryKey !== scope.key) table.delete(cursor.primaryKey)
          cursor.continue()
        }
      })
    } catch { /* Memory fallback retains this diagnostic run; playback never depends on disk. */ }
  },
}

export class RemoteSessionTrace {
  private readonly run: Queue
  private readonly start: number
  private readonly now: () => number
  private readonly wallNow: () => number
  private readonly maxEvents: number
  private readonly store: TraceStore
  private readonly key: Promise<string | undefined>
  private readonly restored: Promise<void>
  private readonly retryAfter = new Map<string, number>()
  private old: Queue[] = []
  private sender: TraceSender | null = null
  private sending?: Promise<void>
  private persistence: Promise<void> = Promise.resolve()
  private droppedEvents = 0
  private droppedRuns = 0
  private changes = 0
  private persisted = -1
  private localBufferStart = 0

  constructor(options: TraceOptions) {
    this.now = options.now ?? (() => performance.now())
    this.wallNow = options.wallNow ?? (() => Date.now())
    this.maxEvents = Math.max(1, Math.min(MAX_EVENTS, options.maxEvents ?? MAX_EVENTS))
    this.start = this.now()
    const id = typeof options.traceId === 'string' && HEX_ID.test(options.traceId) ? options.traceId : newId()
    const wall = this.wallNow()
    this.run = { id, started: wall, changed: wall, next: 1, ack: 0, events: [], closed: false, build: scrubBuild(options.clientBuild) }
    this.store = options.store ?? browserStore
    this.key = (options.scopeKey ?? saltedScope)(options.peerScope).then(k => k && SCOPE_KEY.test(k) ? k : undefined).catch(() => undefined)
    this.restored = this.restore().catch(() => {})
  }

  setBuild(build: TraceBuild) {
    const value = scrubBuild(build)
    if (value && !this.run.closed) { this.run.build = { ...this.run.build, ...value }; this.changes++ }
  }
  setSender(sender: TraceSender | null) { this.sender = sender }

  note(kind: TraceKind, data: TraceData = {}) {
    if (this.run.closed || this.run.next > MAX_SEQUENCE) return
    // Do not copy unknown keys or arbitrary strings from event sources; keep synchronous frame-path work bounded.
    const at = Math.min(86_400_000, Math.max(0, Math.round(this.now() - this.start)))
    const event = safeEvent({ seq: this.run.next, tMs: at, stream: data.stream ?? 0, kind,
      code: data.code, ms: typeof data.ms === 'number' && Number.isFinite(data.ms)
        ? Math.min(60_000, Math.max(0, Math.round(data.ms))) : undefined, value: data.value, aux: data.aux, window: data.window, flowTag: data.flowTag,
      rows: data.rows, nativeRows: data.nativeRows, clock: data.clock })
    if (!event) return
    this.run.events.push(event)
    this.run.next++
    this.changes++
    // A head index avoids splicing the buffer on every new event under pressure.
    if (this.run.events.length - this.localBufferStart > this.maxEvents) this.localBufferStart++
    if (this.localBufferStart >= 64) this.compact()
  }

  close() {
    if (this.run.closed) return
    if (this.run.events[this.run.events.length - 1]?.kind !== 'session-close') this.note('session-close')
    this.run.closed = true
    this.changes++
    // If an end is not authorized for upload, preserve it locally rather than delaying stop/revocation.
    this.saveLocal()
  }

  saveLocal() { void this.restored.then(() => this.persist()).catch(() => {}) }

  flush(): Promise<void> {
    if (this.sending) return this.sending
    const pending = this.drain().catch(() => {})
    this.sending = pending
    void pending.finally(() => { if (this.sending === pending) this.sending = undefined })
    return pending
  }

  private compact() {
    if (!this.localBufferStart) return
    this.run.events = this.run.events.slice(this.localBufferStart)
    this.localBufferStart = 0
  }

  private async restore() {
    const key = await this.key
    if (!key) return
    const saved = record(await this.store.read(key))
    if (!saved || saved.key !== key || !Array.isArray(saved.traces)) return
    const at = this.wallNow()
    this.droppedEvents = bounded(saved.droppedEvents, 0, 1_000_000_000) ?? 0
    this.droppedRuns = bounded(saved.droppedRuns, 0, 1_000_000_000) ?? 0
    const seen = new Set<string>()
    for (const obj of saved.traces.slice(-MAX_TRACES_PER_SCOPE)) {
      const previous = safeRun(obj, at)
      if (!previous || previous.id === this.run.id || seen.has(previous.id)) continue
      seen.add(previous.id)
      if (at - previous.changed > TTL_MS) this.drop(previous)
      else this.old.push(previous)
    }
    this.limitOld()
    this.recordRetentionLoss()
  }

  private drop(run: Queue) {
    this.droppedEvents = Math.min(1_000_000_000, this.droppedEvents + Math.max(0, run.next - run.ack - 1))
    this.droppedRuns++
    this.changes++
  }
  private limitOld() {
    this.old.sort((a, b) => a.started - b.started)
    let unsent = this.old.reduce((total, t) => total + t.events.length, 0) + this.run.events.length - this.localBufferStart
    while (this.old.length >= MAX_TRACES_PER_SCOPE || (this.old.length && unsent > MAX_SCOPE_EVENTS)) {
      const oldest = this.old.shift()!
      unsent -= oldest.events.length
      this.drop(oldest)
    }
  }
  private recordRetentionLoss() {
    if (!this.droppedEvents || this.run.closed) return
    const events = this.droppedEvents; const runs = this.droppedRuns
    // Queue-loss reporting is itself sequenced and acknowledged like any other diagnostic event.
    this.note('buffer-loss', { value: events, aux: Math.min(1_000_000_000, runs) })
    this.droppedEvents = this.droppedRuns = 0
  }

  private async persist() {
    const key = await this.key
    if (!key || this.persisted === this.changes) return
    this.compact()
    this.limitOld()
    this.recordRetentionLoss()
    this.persisted = this.changes
    const now = this.wallNow()
    const traces = [...this.old, this.run].filter(t => t.events.length).map(t => ({ ...t, changed: t === this.run ? now : t.changed, events: [...t.events] }))
    const value = { key, changed: now, traces, droppedEvents: this.droppedEvents, droppedRuns: this.droppedRuns }
    const saving = this.persistence.then(() => this.store.write(value)).catch(() => {})
    this.persistence = saving
    await saving
  }
  private batch(run: Queue, resume: boolean): TraceBatch | undefined {
    const events = run.events.slice(0, MAX_BATCH_RECORDS)
    if (!events.length) return
    const head = events[0].seq
    const packet: TraceBatch = { version: 1, traceId: run.id, clientBuild: run.build, events,
      lostBefore: head > run.ack + 1 ? head : undefined, resume: resume || undefined }
    do {
      packet.final = run.closed && events[events.length - 1].seq === run.next - 1 ? true : undefined
      if (JSON.stringify(packet).length <= MAX_BATCH_BYTES) return packet
      events.pop()
    } while (events.length)
  }
  private async drain() {
    await this.restored
    await this.persist() // loss survives a pause, app close, or a response dropped after receipt
    for (let n = 0; n < MAX_BURST; n++) {
      // Sender belongs to one current, authorized proof context and rechecks it immediately before each call.
      const send = this.sender
      if (!send) break
      const now = this.now()
      const queue = this.run.events.length ? this.run : this.old.find(t => t.events.length && now >= (this.retryAfter.get(t.id) ?? 0))
      if (!queue) break
      const resumed = queue !== this.run
      const packet = this.batch(queue, resumed)
      if (!packet) break
      let reply: number | null = null
      try { reply = await send(packet) } catch { /* retry only from a later authorized checkpoint */ }
      const ack = bounded(reply, queue.ack + 1, queue.next - 1)
      if (ack === undefined || ack < packet.events[0].seq) {
        if (!resumed) break
        this.retryAfter.set(queue.id, now + RESUME_RETRY_MS)
        continue
      }
      if (queue === this.run) this.compact()
      queue.ack = ack
      queue.events = queue.events.filter(e => e.seq > ack)
      this.changes++
      if (resumed && !queue.events.length) {
        this.old = this.old.filter(t => t !== queue)
        this.retryAfter.delete(queue.id)
      }
    }
    await this.persist()
  }
}
