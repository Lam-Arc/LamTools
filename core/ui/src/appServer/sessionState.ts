import type { CoreAppEvent, CoreAppSnapshot, CoreAppThreadStatus } from '@/appServer/protocol.ts'

export interface CoreSessionState {
  threadId: string
  snapshot: CoreAppSnapshot
  revision: number
  snapshotSeq: number
  status: CoreAppThreadStatus
}

function numberValue(value: unknown): number {
  const parsed = Number(value)
  return Number.isFinite(parsed) ? Math.max(0, parsed) : 0
}

export function snapshotRevision(snapshot: CoreAppSnapshot | null | undefined): number {
  if (!snapshot) return 0
  return Math.max(
    numberValue(snapshot.revision),
    numberValue(snapshot.core?.revision),
  )
}

export function snapshotSequence(snapshot: CoreAppSnapshot | null | undefined): number {
  if (!snapshot) return 0
  return Math.max(
    numberValue(snapshot.snapshot_seq),
    numberValue(snapshot.core?.snapshot_seq),
  )
}

export function snapshotStatus(snapshot: CoreAppSnapshot): CoreAppThreadStatus {
  const coreStatus = snapshot.core?.status
  const value = coreStatus && coreStatus !== 'idle' ? coreStatus : snapshot.status || coreStatus
  if (value === 'running' || value === 'waiting' || value === 'completed'
    || value === 'failed' || value === 'cancelled') return value
  return 'idle'
}

function isTerminalStatus(value: unknown): boolean {
  return value === 'completed' || value === 'failed' || value === 'cancelled'
}

function isActiveStatus(value: unknown): boolean {
  return value === 'running' || value === 'waiting' || value === 'interrupting'
}

export function compareSnapshotVersion(
  left: Pick<CoreSessionState, 'revision' | 'snapshotSeq'>,
  right: Pick<CoreSessionState, 'revision' | 'snapshotSeq'>,
): number {
  if (left.revision !== right.revision) return left.revision - right.revision
  return left.snapshotSeq - right.snapshotSeq
}

/**
 * Whether an incoming snapshot is stale relative to the tracked one and must be
 * dropped.
 *
 * The CAS `revision` is not a pure content cursor: `advanceRevision` moves it
 * forward out of band from `sync/change` notifications without touching content,
 * so the tracked revision can legitimately sit above the revision a later
 * projection push carries. Comparing the revision first would then discard a
 * genuinely newer snapshot (for example the corrected push after a queue
 * delete), leaving local state behind. A snapshot whose content cursor
 * (`snapshot_seq`) is strictly newer is therefore never stale; otherwise the
 * version comparison decides (a delayed older push is still dropped).
 */
export function isStaleSnapshot(
  incoming: Pick<CoreSessionState, 'revision' | 'snapshotSeq'>,
  current: Pick<CoreSessionState, 'revision' | 'snapshotSeq'>,
): boolean {
  if (incoming.snapshotSeq > current.snapshotSeq) return false
  return compareSnapshotVersion(incoming, current) < 0
}

export interface SessionStateEventResult {
  applied: boolean
  state: CoreSessionState | null
}

/**
 * The session state store is deliberately independent from transport state.
 * WebSocket reconnects may replace the transport, but they must never replace
 * a newer session snapshot with an older cache or delayed event.
 */
export class CoreSessionStateStore {
  private readonly states = new Map<string, CoreSessionState>()

  get(threadId: string): CoreSessionState | null {
    return this.states.get(threadId) || null
  }

  getStatus(threadId: string): CoreAppThreadStatus | undefined {
    return this.states.get(threadId)?.status
  }

  clear(threadId?: string): void {
    if (threadId) this.states.delete(threadId)
    else this.states.clear()
  }

  /**
   * Memory bound: evict every cached thread except `threadId`. Huge threads
   * carry multi-megabyte snapshots, so keeping one entry per visited thread
   * made every session switch leak the previous one. An evicted thread always
   * rehydrates from the server on its next resume (`switchThreadNow`
   * re-requests a full snapshot); the caller passes the thread it is opening,
   * which also drops stale-arrival entries other threads may have re-added
   * after an earlier eviction.
   */
  retainOnly(threadId: string): void {
    for (const id of [...this.states.keys()]) {
      if (id !== threadId) this.states.delete(id)
    }
  }

  applySnapshot(snapshot: CoreAppSnapshot): boolean {
    const threadId = String(snapshot.thread_id || '')
    if (!threadId) return false
    const incoming = this.fromSnapshot(snapshot)
    const current = this.states.get(threadId)
    if (current && isStaleSnapshot(incoming, current)) return false
    this.states.set(threadId, incoming)
    return true
  }

  /**
   * Advance the CAS revision from a `sync/change` notification without
   * touching projection content. Persisted run-item events reach the client
   * through `core/runItem` notifications that carry no revision, so without
   * this the tracked revision stalls behind the server and the next
   * `command.execute` fails CAS with REVISION_CONFLICT. `seq` is a different
   * numbering space (workspace cursor), so snapshot_seq is left alone.
   */
  advanceRevision(threadId: string, revision: number): boolean {
    const current = this.states.get(threadId)
    if (!current || !Number.isFinite(revision) || revision <= current.revision) return false
    // Advance in place, like the redundant-snapshot path in the store: the
    // projection content is unchanged, and replacing the snapshot object
    // would rebuild every item through the projection cache.
    current.revision = revision
    current.snapshot.revision = revision
    return true
  }

  /**
   * Clamp the tracked revision to the value the server has just reported on an
   * authoritative refresh, moving it DOWN when the local value was ahead.
   * `advanceRevision` only ever raises the tracker, so a value the server never
   * confirmed could keep the client ahead of the durable number and every
   * guarded write would carry a value the server can never match. A conflict
   * refresh is the moment the durable number is known, so adopt it. Content is
   * untouched; a lower tracked value never lowers `snapshot_seq`.
   */
  alignRevision(threadId: string, revision: number): boolean {
    const current = this.states.get(threadId)
    if (!current || !Number.isFinite(revision) || revision <= 0) return false
    const coreRevision = current.snapshot.core?.revision
    const alreadyAligned = current.revision === revision
      && current.snapshot.revision === revision
      && coreRevision === revision
    if (alreadyAligned) return false
    current.revision = revision
    current.snapshot.revision = revision
    if (current.snapshot.core) {
      current.snapshot.core = { ...current.snapshot.core, revision }
    }
    return true
  }

  applyEvent(
    event: CoreAppEvent,
    reducer: (snapshot: CoreAppSnapshot, event: CoreAppEvent) => CoreAppSnapshot,
    options: { allowSequenceRegression?: boolean } = {},
  ): SessionStateEventResult {
    const current = this.states.get(event.thread_id)
    if (!current) return { applied: false, state: null }

    const payload = event.payload || {}
    const eventRevision = Math.max(
      numberValue(event.revision),
      numberValue(payload.revision),
    )
    const eventSeq = numberValue(event.seq)
    const eventKind = typeof payload.kind === 'string' ? payload.kind : ''
    const eventStatus = typeof payload.status === 'string'
      ? payload.status
      : isRecord(payload.payload) && typeof payload.payload.status === 'string'
        ? payload.payload.status
        : ''
    // A terminal run-item is the authoritative close of its turn. Older
    // clients can receive it with a stale projection revision when live event
    // persistence raced; dropping it would leave the UI stuck in retry/running
    // forever even though the durable snapshot is completed.
    const terminalEvent = eventKind === 'status' && isTerminalStatus(eventStatus)
    // user:“手机端不显示引导消息，同时可能排队消息也不会显示”+(同步通知可先更新写入版本，会话内容仍按会话序号接收)。
    if (!terminalEvent && eventRevision > 0 && eventRevision < current.revision && eventSeq <= current.snapshotSeq) {
      return { applied: false, state: current }
    }
    if (!terminalEvent && !options.allowSequenceRegression
      && eventRevision === current.revision && eventSeq > 0 && eventSeq < current.snapshotSeq) {
      return { applied: false, state: current }
    }
    if (!terminalEvent && !options.allowSequenceRegression && eventRevision === 0 && eventSeq > 0 && eventSeq < current.snapshotSeq) {
      return { applied: false, state: current }
    }

    const turnId = String(event.turn_id || payload.turn_id || '')
    const currentTurn = turnId
      ? current.snapshot.core?.turns?.[turnId] || current.snapshot.turns?.[turnId]
      : undefined
    const terminalTurn = currentTurn
      ? isTerminalStatus(currentTurn.status)
      : !turnId && isTerminalStatus(current.status)
    if (eventKind === 'status' && isActiveStatus(eventStatus) && terminalTurn) {
      return { applied: false, state: current }
    }

    const reduced = reducer(current.snapshot, event)
    const snapshot: CoreAppSnapshot = {
      ...reduced,
      revision: Math.max(snapshotRevision(reduced), current.revision, eventRevision),
      snapshot_seq: Math.max(snapshotSequence(reduced), current.snapshotSeq, eventSeq),
    }
    const next = this.fromSnapshot(snapshot)
    this.states.set(event.thread_id, next)
    return { applied: true, state: next }
  }

  private fromSnapshot(snapshot: CoreAppSnapshot): CoreSessionState {
    const revision = snapshotRevision(snapshot)
    const snapshotSeq = snapshotSequence(snapshot)
    const normalized: CoreAppSnapshot = {
      ...snapshot,
      revision,
      snapshot_seq: snapshotSeq,
      ...(snapshot.core ? {
        core: {
          ...snapshot.core,
          revision: Math.max(revision, numberValue(snapshot.core.revision)),
          snapshot_seq: Math.max(snapshotSeq, numberValue(snapshot.core.snapshot_seq)),
        },
      } : {}),
    }
    return {
      threadId: String(snapshot.thread_id),
      snapshot: normalized,
      revision,
      snapshotSeq,
      status: snapshotStatus(normalized),
    }
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}
