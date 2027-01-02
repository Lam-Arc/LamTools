import type { CoreQuestionAnswers } from '@/composables/useCoreApprovalController.ts'
import { hydrateSnapshot as defaultHydrateSnapshot } from '@/appServer/snapshot.ts'
import { compareCoreQueueOrder, coreQueueOrderKey } from '@/appServer/selectors.ts'
import type {
  CoreAppCommandCatalogItem,
  CoreAppEvent,
  CoreAppInputItem,
  CoreAppInteraction,
  CoreAppQueueItem,
  CoreAppRequestState,
  CoreAppSnapshot,
  CoreAppTurn,
  CoreRuntimeItem,
  CoreRuntimeSnapshot,
  CoreAppThreadStatus,
} from '@/appServer/protocol.ts'
import { showToast } from '@/composables/useCoreToast.ts'
import { TransportRpcError } from '@/transport/index.ts'
import type { CoreSyncChangeNotification, CoreThreadGapNotification } from '@/appServer/client.ts'
import { CoreHistoryEditConflictError, CoreRequestAcceptanceUnknownError } from '@/appServer/client.ts'
import {
  PENDING_WRITE_TTL_MS,
  pendingKey,
  pendingWritesFor,
  readWriteReceipt,
  rememberPendingWrite,
  settlePendingWrite,
  writeReceiptResponse,
  type PendingWriteMethod,
} from '@/appServer/pendingWrites.ts'
import { TransportRequestTimeoutError } from '@/transport/index.ts'
import {
  CoreSessionStateStore,
  isStaleSnapshot,
  snapshotRevision as sessionSnapshotRevision,
  snapshotSequence,
} from '@/appServer/sessionState.ts'

/** 后端可靠消息队列的压力报告。 */
export interface CoreBackpressureNotification {
  thread_id?: string
  reason?: string
  control_queue_depth?: number
  control_queue_limit?: number
}

export interface CoreAppServerRuntimeClient {
  capabilities?: Record<string, unknown>
  connect(params?: { threadId?: string; lastSeenSeq?: number }): Promise<void>
  request(method: string, params?: Record<string, unknown>, timeoutMs?: number): Promise<Record<string, unknown>>
  respondServerRequest(requestId: string, result: Record<string, unknown>): boolean
  close(): void
}

export interface CoreAppServerThreadSwitchOptions {
  lastSeenSeq?: number
  includeSnapshot?: boolean
  preserveState?: boolean
  /**
   * Render the persisted transcript from `thread/read` first and run the live
   * attach (`thread/resume`) in the background. A session whose turn is
   * legitimately non-terminal (the main agent holding the turn open for
   * background members) must not gate first paint on the resume signal: without
   * this the client waited on the resume response until its 60s timeout and the
   * thread stayed blank for that whole minute.
   */
  attachInBackground?: boolean
}

/**
 * Result of a steer (`turn/steer`) attempt. The runtime answers a refusal with a
 * success response carrying `applied: false` and a reason, not an error, so the
 * caller decides what to do with the message. `queued` means the runtime itself
 * already filed it for the next turn (`native_turn_cannot_steer_live`), so it
 * must not be queued a second time.
 */
export interface CoreSteerOutcome {
  serverOwnsRecovery?: boolean
  applied: boolean
  /** The runtime itself filed the text for the next turn, so it must not be queued twice. */
  queued: boolean
  /**
   * The text already became a real user message in a new turn (the steer hit the
   * turn's end boundary). Nothing is left to queue or retry: the new turn's user
   * message arrives through the normal event stream.
   */
  submitted: boolean
  /** Turn the submitted message opened (empty unless `submitted`). */
  turnId: string
  reason: string
  /** Human-readable failure text (empty when applied). */
  message: string
}

function durableGuidanceReceipt(response: Record<string, unknown>): { serverOwnsRecovery?: true } {
  // user:“全做”+(只有看到持久引导回执时，前端才把恢复职责交给服务端)。
  const durable = Array.isArray(response.events) && response.events.some(event => (
    isRecord(event) && event.method === 'turn/steered' && isRecord(event.payload)
    && typeof event.payload.guidance_id === 'string' && Boolean(event.payload.guidance_id)
  ))
  return durable ? { serverOwnsRecovery: true } : {}
}

export interface CoreAppServerRuntimeState<
  Snapshot extends CoreAppSnapshot = CoreAppSnapshot,
  Client extends CoreAppServerRuntimeClient = CoreAppServerRuntimeClient,
> {
  state: Snapshot | null
  connectionState: 'connecting' | 'open' | 'closed' | 'error'
  client: Client | null
  lastError: string
  activeThreadId: string
  reconnectAttempt: number
  reconnectTimer: ReturnType<typeof setTimeout> | null
  connectionGeneration: number
}

export interface CoreAppServerRuntimeControllerOptions<
  Snapshot extends CoreAppSnapshot = CoreAppSnapshot,
  Client extends CoreAppServerRuntimeClient = CoreAppServerRuntimeClient,
> {
  createClient(params: {
    onEvent: (event: CoreAppEvent) => void
    onSnapshot: (snapshot: Snapshot) => void
    onSyncChange?: (change: CoreSyncChangeNotification) => void
    onConnectionState: (state: CoreAppServerRuntimeState<Snapshot, Client>['connectionState']) => void
  }): Promise<Client> | Client
  hydrateSnapshot?: (snapshot: Snapshot) => Snapshot
  reconnectBaseMs?: number
  reconnectMaxMs?: number
  scheduleFrame?: (callback: () => void) => unknown
  recoverSequenceGaps?: () => boolean
  onSessionCreated?: () => void
  onSessionUpdated?: (session: { title?: string }) => void
  /** user:“做吧”+(命令响应里的回执也须确认对应提交，包括已切走的聊天)。 */
  onResponseEvent?: (event: CoreAppEvent) => void
}

export function createCoreAppServerRuntimeState<
  Snapshot extends CoreAppSnapshot = CoreAppSnapshot,
  Client extends CoreAppServerRuntimeClient = CoreAppServerRuntimeClient,
>(): CoreAppServerRuntimeState<Snapshot, Client> {
  return {
    state: null,
    connectionState: 'closed',
    client: null,
    lastError: '',
    activeThreadId: '',
    reconnectAttempt: 0,
    reconnectTimer: null,
    connectionGeneration: 0,
  }
}

export function createCoreAppServerRuntimeController<
  Snapshot extends CoreAppSnapshot = CoreAppSnapshot,
  InputItem extends CoreAppInputItem = CoreAppInputItem,
  CommandItem extends CoreAppCommandCatalogItem = CoreAppCommandCatalogItem,
  Client extends CoreAppServerRuntimeClient = CoreAppServerRuntimeClient,
>(
  runtime: CoreAppServerRuntimeState<Snapshot, Client>,
  options: CoreAppServerRuntimeControllerOptions<Snapshot, Client>,
) {
  const reconnectBaseMs = options.reconnectBaseMs ?? 25
  const reconnectMaxMs = options.reconnectMaxMs ?? 2_000
  const hydrateSnapshot = options.hydrateSnapshot ?? ((snapshot: Snapshot) => defaultHydrateSnapshot(snapshot) as Snapshot)
  const scheduleFrame = options.scheduleFrame ?? defaultScheduleFrame
  const pendingEvents: CoreAppEvent[] = []
  const sessionStateStore = new CoreSessionStateStore()
  let eventFrameScheduled = false
  // Event ids the client has received on the wire (non-reactive, kept outside
  // the snapshot state on purpose). The snapshot hydrate guard compares an
  // incoming snapshot's seen_event_ids against this set to detect "missed
  // events" without forcing a full state replacement (and full re-render) for
  // snapshots that carry nothing new.
  const receivedEventIds = new Set<string>()
  // Threads with a gap-driven resume in flight. Non-reactive on purpose: it
  // only guards the reaction, never the rendered state.
  const gapResyncs = new Map<string, {
    through: number
    snapshotRequired: boolean
    client: Client
    connectionGeneration: number
    selectionGeneration: number
  }>()
  const uncertainResumes = new Map<string, string>()
  const pendingNotices = new Map<string, string>()
  let threadSwitchQueue: Promise<void> = Promise.resolve()
  let threadSelectionGeneration = 0

  async function connect(threadId?: string, switchOptions: CoreAppServerThreadSwitchOptions = {}) {
    clearReconnectTimer()
    // A live App Server client is connection-scoped, not thread-scoped. A
    // session switch must only move the server subscription and resume the
    // selected thread; closing the client here cancels every in-flight RPC
    // on the shared tunnel.
    if (threadId && runtime.client && runtime.connectionState === 'open') {
      await switchThread(threadId, switchOptions)
      return
    }
    runtime.activeThreadId = threadId || ''
    runtime.reconnectAttempt = 0
    await openClient(threadId, switchOptions)
  }

  function switchThread(
    threadId: string,
    switchOptions: CoreAppServerThreadSwitchOptions = {},
  ): Promise<void> {
    const task = threadSwitchQueue.then(() => switchThreadNow(threadId, switchOptions))
    // A failed stale switch must not poison the next selection.
    threadSwitchQueue = task.catch(() => undefined)
    return task
  }

  /**
   * One bounded retry for a transcript read that timed out.
   *
   * A timeout is not a failed read: the server answered a moment later, and the
   * retry hits the now-warm pages. Without this, a slow first open of a long
   * thread ended as "load failed" and the transcript stayed blank until the user
   * switched away and back.
   */
  async function requestWithTimeoutRetry(
    client: Client,
    method: string,
    params: Record<string, unknown>,
    timeoutMs: number,
  ): Promise<Record<string, unknown>> {
    try {
      return await client.request(method, params, timeoutMs)
    } catch (error) {
      if (!(error instanceof TransportRequestTimeoutError)) throw error
      return await client.request(method, params, timeoutMs)
    }
  }

  async function switchThreadNow(
    threadId: string,
    switchOptions: CoreAppServerThreadSwitchOptions,
  ): Promise<void> {
    if (!threadId) return
    clearReconnectTimer()
    const generation = ++threadSelectionGeneration
    runtime.activeThreadId = threadId
    if (!switchOptions.preserveState) {
      runtime.state = null
      // A fresh switch rebuilds from the server snapshot; dropping the cached
      // entry also removes the version baseline so a same-thread re-selection
      // keeps accepting the server's (possibly turn-boundary-stale) snapshot
      // instead of stranding a nulled runtime.state behind the guard.
      sessionStateStore.clear(threadId)
    }
    // Memory bound: session snapshots for huge threads can be tens of MB.
    // Keeping one cached snapshot per visited thread leaked the previous
    // thread's snapshot on every session switch (memory grew without bound).
    // An evicted thread rehydrates from the server on its next resume, so
    // only the thread being opened keeps an entry — and with `preserveState`
    // the incoming local-first snapshot survives for the event-only overlay.
    sessionStateStore.retainOnly(threadId)
    pendingEvents.length = 0
    receivedEventIds.clear()

    const client = runtime.client
    if (!client || runtime.connectionState !== 'open') {
      // The physical connection generation is owned by openClient(). This
      // branch only hands the selected thread to that connection lifecycle.
      await connect(threadId, switchOptions)
      return
    }

    const isCurrent = () => threadSelectionGeneration === generation && runtime.client === client
    void reconcilePendingWrites(client, threadId, isCurrent)
    if (switchOptions.attachInBackground) {
      // Persisted content first (fast, bounded), live attach second (may wait
      // on a non-terminal turn). First paint no longer depends on the resume.
      await loadPersistedThread(client, threadId, isCurrent)
      startBackgroundAttach(client, threadId, isCurrent, switchOptions)
      return
    }

    const response = await requestWithTimeoutRetry(
      client,
      'thread/resume',
      {
        thread_id: threadId,
        last_seen_seq: switchOptions.lastSeenSeq ?? 0,
        ...(switchOptions.includeSnapshot === false ? { include_snapshot: false } : {}),
      },
      60_000,
    )
    if (!isCurrent()) return
    applyResponse(response)
  }

  /**
   * Persisted transcript only: the durable snapshot page, without the live
   * journal. It never waits on the turn's liveness, so a non-terminal session
   * paints immediately instead of blocking until the resume signal arrives.
   */
  async function loadPersistedThread(
    client: Client,
    threadId: string,
    isCurrent: () => boolean,
  ): Promise<boolean> {
    try {
      const response = await requestWithTimeoutRetry(
        client, 'thread/read', { thread_id: threadId }, 60_000
      )
      if (!isCurrent()) return false
      applyResponse(response)
      return true
    } catch (error) {
      if (isCurrent()) runtime.lastError = error instanceof Error ? error.message : String(error)
      return false
    }
  }

  /**
   * Live attach in the background: moves the subscription and folds the journal
   * in when the server answers. A slow or withheld resume only delays live
   * updates, never the transcript that is already on screen.
   */
  function startBackgroundAttach(
    client: Client,
    threadId: string,
    isCurrent: () => boolean,
    switchOptions: CoreAppServerThreadSwitchOptions,
  ): void {
    // user:“按需分页传”+(首屏已从本地或持久记录显示时，只附接实时订阅和增量)。
    if (isCurrent() && options.recoverSequenceGaps?.() && runtime.state?.thread_id === threadId) {
      scheduleGapResync({ thread_id: threadId, reason: 'attach' })
      return
    }
    void (async () => {
      try {
        const response = await requestWithTimeoutRetry(client, 'thread/resume', {
          thread_id: threadId,
          last_seen_seq: switchOptions.lastSeenSeq ?? 0,
        }, 60_000)
        if (!isCurrent()) return
        applyResponse(response)
      } catch (error) {
        if (!isCurrent()) return
        runtime.lastError = error instanceof Error ? error.message : String(error)
      }
    })()
  }

  /**
   * Resynchronize after the server reported dropped outbound frames.
   *
   * The reaction mirrors the backend's reference client: resume from the
   * sequence we have actually applied, so the frames the lossy lane dropped are
   * redelivered and the thread converges without waiting for the next full
   * snapshot. Coalesced per thread: the server rate-limits its gap notice, and
   * a burst that lands inside one in-flight resume must not stack duplicates
   * (the running resume already covers everything up to the newest sequence).
   */
  function scheduleGapResync(gap: CoreThreadGapNotification, through = 0): void {
    const threadId = runtime.activeThreadId
    const client = runtime.client
    if (!threadId || !client) return
    const announced = typeof gap?.thread_id === 'string' ? gap.thread_id : ''
    const announcedThrough = Number(gap.through_seq || 0)
    if (Number.isSafeInteger(announcedThrough)) through = Math.max(through, announcedThrough)
    // A gap can only concern the thread we are subscribed to; a report about
    // another thread says nothing about the one on screen. An empty id (the
    // server publishes one when it has no subscription) still means "resume".
    if (announced && announced !== threadId) return
    const selectionGeneration = threadSelectionGeneration
    const connectionGeneration = runtime.connectionGeneration
    const ongoing = gapResyncs.get(threadId)
    if (ongoing?.client === client && ongoing.selectionGeneration === selectionGeneration
      && ongoing.connectionGeneration === connectionGeneration) {
      ongoing.through = Math.max(ongoing.through, through)
      ongoing.snapshotRequired ||= gap.snapshot_required === true
      return
    }
    const isCurrent = () => threadSelectionGeneration === selectionGeneration
      && runtime.connectionGeneration === connectionGeneration && runtime.client === client
    const repair = { through, snapshotRequired: gap.snapshot_required === true, client, selectionGeneration, connectionGeneration }
    gapResyncs.set(threadId, repair)
    void (async () => {
      try {
        if (options.recoverSequenceGaps?.() && runtime.state?.thread_id === threadId) {
          await replayRemoteEvents(client, threadId, isCurrent, repair)
          return
        }
        const response = await client.request('thread/resume', {
          thread_id: threadId,
          last_seen_seq: lastSeenSeq(),
        }, 60_000)
        if (!isCurrent()) return
        applyResponse(response)
      } catch (error) {
        if (!isCurrent()) return
        runtime.lastError = error instanceof Error ? error.message : String(error)
      } finally {
        if (gapResyncs.get(threadId) === repair) gapResyncs.delete(threadId)
      }
    })()
  }

  // user:“手机端进度到 3 了，中间没有收到 4，电脑更新 5，这时候需要把 45 都传过来”+
  // (每页从上次完成的位置补起；日志已过期或单条过大时才用有界快照恢复。)
  async function replayRemoteEvents(client: Client, threadId: string, isCurrent: () => boolean, repair: { through: number; snapshotRequired: boolean }) {
    let cursor = lastSeenSeq()
    while (isCurrent()) {
      const response = await client.request('thread/resume', {
        thread_id: threadId, last_seen_seq: cursor, include_snapshot: false, replay_page_bytes: 256 * 1024,
      }, 60_000)
      if (!isCurrent()) return
      const next = Number(response.next_after_seq ?? cursor)
      if (repair.snapshotRequired || response.snapshot_required === true || (next <= cursor && (response.has_more === true || repair.through > cursor))) {
        repair.snapshotRequired = false
        const snapshot = await client.request('thread/resume', { thread_id: threadId, page_bytes: 256 * 1024 }, 60_000)
        if (!isCurrent()) return
        if (isCoreAppSnapshot(snapshot.snapshot)) {
          hydrate(snapshot.snapshot as Snapshot, { mergePaged: true })
          applyResponse({ ...snapshot, snapshot: undefined })
        }
        const recovered = lastSeenSeq()
        if (recovered <= cursor || repair.through <= recovered) return
        cursor = recovered
        continue
      }
      applyResponse(response)
      if (response.has_more !== true && repair.through <= next) return
      if (!Number.isSafeInteger(next) || next <= cursor) return
      cursor = next
    }
  }

  async function openClient(threadId?: string, switchOptions: CoreAppServerThreadSwitchOptions = {}) {
    const generation = ++runtime.connectionGeneration
    runtime.client?.close()
    const client = await options.createClient({
      onEvent: (event) => enqueueEvent(event),
      onSnapshot: (snapshot) => hydrate(snapshot, { mergePaged: true }),
      onSyncChange: (change) => applySyncChangeRevision(change),
      onConnectionState: (state) => {
        if (runtime.connectionGeneration !== generation) return
        runtime.connectionState = state
        if (state === 'closed' || state === 'error') {
          scheduleReconnect()
        }
      },
    })
    runtime.client = client
    // `runtime` is reactive, so the stored client is a proxy: keep the attached
    // reference for identity checks instead of comparing against the raw one.
    const attached = runtime.client
    await attached.connect({ threadId, lastSeenSeq: lastSeenSeq() })
    if (threadId) {
      const isCurrent = () => runtime.connectionGeneration === generation && runtime.client === attached
        && runtime.activeThreadId === threadId
      void reconcilePendingWrites(attached, threadId, isCurrent)
      if (switchOptions.attachInBackground) {
        await loadPersistedThread(attached, threadId, isCurrent)
        startBackgroundAttach(attached, threadId, isCurrent, switchOptions)
      } else {
        if (options.recoverSequenceGaps?.() && runtime.state?.thread_id === threadId) {
          if (!isCurrent()) return
          // user:“以及手机如果退到后台了再回来理论正不正常？”+(旧会话仍在时重连只补增量，保留屏幕上的内容)。
          scheduleGapResync({ thread_id: threadId, reason: 'reconnect' } as CoreThreadGapNotification)
          runtime.reconnectAttempt = 0
          runtime.lastError = ''
          return
        }
        const response = await attached.request('thread/resume', { thread_id: threadId, last_seen_seq: lastSeenSeq() }, 60_000)
        if (!isCurrent()) return
        applyResponse(response)
      }
    }
    runtime.reconnectAttempt = 0
    runtime.lastError = ''
  }

  function disconnect() {
    clearReconnectTimer()
    runtime.activeThreadId = ''
    runtime.connectionGeneration += 1
    threadSelectionGeneration += 1
    runtime.client?.close()
    runtime.client = null
    runtime.state = null
    sessionStateStore.clear()
    pendingEvents.length = 0
    eventFrameScheduled = false
    runtime.connectionState = 'closed'
  }

  function clearReconnectTimer() {
    if (!runtime.reconnectTimer) return
    clearTimeout(runtime.reconnectTimer)
    runtime.reconnectTimer = null
  }

  function scheduleReconnect() {
    if (!runtime.activeThreadId || runtime.reconnectTimer) return
    const delay = Math.min(reconnectMaxMs, reconnectBaseMs * 2 ** runtime.reconnectAttempt)
    runtime.reconnectAttempt += 1
    runtime.reconnectTimer = setTimeout(() => {
      runtime.reconnectTimer = null
      void reconnectActiveThread()
    }, delay)
  }

  async function reconnectActiveThread() {
    if (!runtime.activeThreadId) return
    try {
      await openClient(runtime.activeThreadId || undefined)
    } catch (error) {
      runtime.lastError = error instanceof Error ? error.message : String(error)
      runtime.connectionState = 'error'
      scheduleReconnect()
    }
  }

  function hydrate(snapshot: Snapshot, options: { mergePaged?: boolean } = {}) {
    const incomingThreadId = typeof (snapshot as { thread_id?: unknown } | null | undefined)?.thread_id === 'string'
      ? (snapshot as unknown as { thread_id: string }).thread_id
      : ''
    // A mutation response (or a racing subscription push) for a thread the
    // user has already switched away from must never replace the visible
    // state — the active thread would flash the stale thread's data until the
    // next switch. Snapshots for other threads are dropped entirely: they
    // would also re-enter the session cache that `retainOnly` keeps bounded
    // to the active thread. Threads are only ignored while a selection is
    // active; hosts that apply responses without selecting a thread
    // (activeThreadId === '') keep today's behavior.
    if (incomingThreadId && runtime.activeThreadId && incomingThreadId !== runtime.activeThreadId) return
    const incoming = hydrateSnapshot(snapshot as Snapshot) as CoreAppSnapshot
    const currentState = sessionStateStore.get(incoming.thread_id)
    const incomingVersion = {
      revision: sessionSnapshotRevision(incoming),
      snapshotSeq: snapshotSequence(incoming),
    }
    // A delayed cache/snapshot must never roll a completed turn back to
    // running, even when it contains different content. The CAS revision is not
    // a pure content cursor (see `isStaleSnapshot`), so a snapshot with a newer
    // content cursor is never treated as stale.
    if (currentState && isStaleSnapshot(incomingVersion, currentState)) {
      // Request resolution is monotonic even when the snapshot is stale. A
      // resolved approval whose event/snapshot lost the revision race used to
      // leave the card visible for the rest of the session (the user clicked
      // it again and got "no pending approval").
      adoptResolvedRequestStates(currentState.snapshot as CoreAppSnapshot, incoming)
      return
    }
    // user:“也不是完全发不出去 反正卡住了好久”+(后端现在只推最近一页的线程快照；
    // 通知里的分页必须并入当前状态，不能像整份快照那样整体替换。RPC 响应不走这里，
    // 以免把服务端已删除的旧条目从本地缓存里带回来。)
    if (options.mergePaged && currentState && (incoming as { history_page?: unknown }).history_page) {
      const merged = mergeCoreNewestSnapshot(currentState.snapshot as CoreAppSnapshot, incoming)
      if (!sessionStateStore.applySnapshot(merged)) return
      for (const id of [
        ...(merged.core?.seen_event_ids ?? []),
        ...(merged.seen_event_ids ?? []),
      ]) {
        receivedEventIds.add(id)
      }
      runtime.state = sessionStateStore.get(merged.thread_id)?.snapshot as Snapshot
      return
    }
    // The guard must see the received set BEFORE this snapshot's ids are
    // recorded, otherwise "unseen event" would always be satisfied (an
    // incoming snapshot's own ids would count as received).
    const current = runtime.state?.thread_id === incoming.thread_id ? runtime.state : null
    const shouldReplace = !current || shouldHydrateSnapshot(current, incoming, receivedEventIds)
    if (!shouldReplace) {
      // A snapshot can be redundant at the content level while still carrying
      // a newer CAS revision (for example after a remote queue mutation).
      // Advance the stored revision *in place*: `applySnapshot` would adopt the
      // incoming items, and every item identity is the projection's cache key,
      // so the whole thread would be rebuilt for a snapshot the content
      // comparison already rejected (2026-09-25 审计 P2).
      if (currentState && incomingVersion.revision > currentState.revision) {
        currentState.revision = incomingVersion.revision
        currentState.snapshotSeq = Math.max(currentState.snapshotSeq, incomingVersion.snapshotSeq)
        // `runtime.state` is this very snapshot object, so the server's
        // revision also becomes the next CAS `expectedRevision`.
        currentState.snapshot.revision = incomingVersion.revision
        currentState.snapshot.snapshot_seq = incomingVersion.snapshotSeq
      }
      adoptResolvedRequestStates(current, incoming)
      return
    }
    // user:“提交询问后会令消息流重复渲染已有消息”+(提交后接收会话快照时，复用内容未变的历史条目及其渲染数据。)
    const reconciled = current ? reuseSnapshotData(current, incoming) : incoming
    if (!sessionStateStore.applySnapshot(reconciled)) return
    for (const id of [
      ...(incoming.core?.seen_event_ids ?? []),
      ...(incoming.seen_event_ids ?? []),
    ]) {
      receivedEventIds.add(id)
    }
    if (receivedEventIds.size > 200_000) {
      receivedEventIds.clear()
    }
    runtime.state = sessionStateStore.get(incoming.thread_id)?.snapshot as Snapshot
  }

  function adoptResolvedRequestStates(
    current: CoreAppSnapshot | null,
    incoming: CoreAppSnapshot,
  ): void {
    if (!current) return
    const merged = mergeResolvedRequestStates(current, incoming)
    if (!merged) return
    if (!sessionStateStore.applySnapshot(merged)) return
    if (runtime.state?.thread_id === merged.thread_id) {
      runtime.state = sessionStateStore.get(merged.thread_id)?.snapshot as Snapshot
    }
  }

  function applyRuntimeEvent(
    event: CoreAppEvent,
    options: { allowSequenceRegression?: boolean } = {},
  ): boolean {
    const current = runtime.state
    if (!current || current.thread_id !== event.thread_id) return false
    // user:“手机端进度到 3 了，中间没有收到 4，电脑更新 5，这时候需要把 45 都传过来”+(实时包不能把位点越过缺失事件)。
    const seq = Number(event.seq || 0)
    if (!options.allowSequenceRegression && recoverRemoteGap(seq, event.thread_id)) return false
    if (!sessionStateStore.get(event.thread_id)) sessionStateStore.applySnapshot(current)
    const result = sessionStateStore.applyEvent(
      event,
      (state, value) => (
        value.method === 'core/runItem'
          ? applyCoreRunItemEvent(state, value)
          : applyAppEvent(state, value)
      ),
      options,
    )
    if (!result.applied || !result.state) return false
    runtime.state = result.state.snapshot as Snapshot
    return true
  }

  function recoverRemoteGap(seq: number, threadId: string): boolean {
    if (!options.recoverSequenceGaps?.() || !Number.isSafeInteger(seq) || seq <= lastSeenSeq() + 1) return false
    scheduleGapResync({ thread_id: threadId, reason: 'sequence_gap' } as CoreThreadGapNotification, seq)
    return true
  }

  /**
   * Persisted events arrive twice: as a `core/runItem` projection notification
   * (no revision) and as a `sync/change` journal notification (revision
   * included). Advancing the CAS revision from the latter keeps the tracked
   * revision in step with the server during a turn; without it the next
   * `command.execute` (for example /compact right after a reply) fails with
   * REVISION_CONFLICT. Content itself still arrives via the runItem path.
   */
  function applySyncChangeRevision(change: CoreSyncChangeNotification) {
    const threadId = typeof change?.thread_id === 'string' ? change.thread_id : ''
    if (!threadId) return
    const revision = Number(change.revision ?? change.snapshot_revision)
    if (!Number.isFinite(revision) || revision <= 0) return
    if (!sessionStateStore.advanceRevision(threadId, revision)) return
    const next = sessionStateStore.get(threadId)
    if (next && runtime.state?.thread_id === threadId) {
      runtime.state = next.snapshot as Snapshot
    }
  }

  function reportBackpressure(report: CoreBackpressureNotification): void {
    // user:“事件通道压力过高：可靠通道 0/64；已丢弃 400 帧可丢进度；正在自动恢复，无需操作”+(旧后端的报告也须确认可靠消息实际积压，只提示会话更新可能延迟)
    if (report.reason !== 'control_queue_pressure') {
      const depth = report.control_queue_depth ?? 0
      const limit = report.control_queue_limit ?? 0
      if (limit <= 0 || depth < Math.max(8, Math.floor(limit / 2))) return
    }
    showToast('notice', '消息较多，会话更新可能延迟。', 8000)
  }

  const seenRollbacks = new Set<string>()
  function reloadRolledBackThread(event: CoreAppEvent): void {
    // user:“全做”+(替换消息的事件序号可能回退，收到提交后从服务端重读该会话，切换后不抢回界面)。
    if (event.thread_id !== runtime.activeThreadId) return
    const rollbackId = event.method === 'session/rollback' && event.payload?.snapshot_required
      ? event.event_id
      : event.method === 'turn/accepted' ? event.payload?.rollback_event_id : undefined
    if (typeof rollbackId !== 'string' || !rollbackId || seenRollbacks.has(rollbackId)) return
    if (seenRollbacks.size >= 100) seenRollbacks.delete(seenRollbacks.values().next().value!)
    seenRollbacks.add(rollbackId)
    void switchThreadNow(event.thread_id, { attachInBackground: true, lastSeenSeq: 0 }).catch(error => {
      seenRollbacks.delete(rollbackId)
      if (runtime.activeThreadId === event.thread_id) runtime.lastError = String(error)
    })
  }

  function enqueueEvent(event: CoreAppEvent) {
    if (event.method === 'settings/changed' || event.method === 'conversation/delegationsChanged') return
    reloadRolledBackThread(event)
    if (['turn/accepted', 'turn/steered', 'queue/itemAccepted'].includes(event.method) && event.client_message_id) {
      settlePendingWrite(pendingKey(event.thread_id, event.client_message_id))
    }
    if (event.method === 'turn/started' && event.client_message_id && event.turn_id) {
      const key = JSON.stringify([event.thread_id, event.turn_id])
      if (uncertainResumes.get(key) === event.client_message_id) uncertainResumes.delete(key)
      // 事件就是业务回执：turn/started 到了，这条写就不用再跨重启提醒。
      settlePendingWrite(pendingKey(event.thread_id || '', event.client_message_id))
    }
    // `thread/gap` is a control signal from the server's reliable lane, not an
    // event: it must never enter the event queue or the projection, it only
    // triggers a resync from our own last applied sequence.
    if (event.method === 'thread/gap') {
      scheduleGapResync(event as unknown as CoreThreadGapNotification)
      return
    }
    // Pressure reports are control notifications, like thread/gap.
    if (event.method === 'core/backpressure') {
      reportBackpressure(event as unknown as CoreBackpressureNotification)
      return
    }
    const eventId = runItemEventId(event)
    if (eventId) receivedEventIds.add(eventId)
    if (event.method === 'session/created') {
      options.onSessionCreated?.()
      return
    }
    if (event.method === 'session/updated') {
      if (runtime.state?.thread_id === event.thread_id && !recoverRemoteGap(Number(event.seq || 0), event.thread_id)) {
        applyRuntimeEvent(event, { allowSequenceRegression: true })
      }
      const session = (event.payload as { session?: { title?: string } } | null)?.session || {}
      options.onSessionUpdated?.(session)
      return
    }
    if (event.method === 'core/runItem') {
      pendingEvents.push(event)
      if (eventFrameScheduled) return
      eventFrameScheduled = true
      scheduleFrame(flushFrame)
      return
    }
    // user:“界面上的引导队列里面，还是有一条”+(队列实时通知必须更新界面，发送后立即移除)。
    if (event.method.startsWith('queue/') || event.method === 'turn/accepted' || event.method === 'turn/started' || event.method === 'item/started') {
      if (!runtime.state) {
        // Same hold-and-replay rule as flushFrame: never drop events that
        // arrived before the first snapshot (audit 16 S2).
        pendingEvents.push(event)
        if (!eventFrameScheduled) {
          eventFrameScheduled = true
          scheduleFrame(flushFrame)
        }
        return
      }
      // user:“手机端不显示引导消息，同时可能排队消息也不会显示”+(先应用已收到的输出与引导，再推进队列或回合的事件序号)。
      flushPendingEvents()
      applyRuntimeEvent(event)
    }
  }

  function flushFrame() {
    eventFrameScheduled = false
    if (!runtime.state) {
      // Snapshot not hydrated yet (first connect / reconnect): hold the
      // pending events and retry next frame instead of dropping them.  Events
      // arriving in this window — transient stream deltas especially — are
      // not part of any snapshot, so dropping them permanently truncated the
      // running turn and the hydrate skip check could not heal it
      // (audit 16 S2).
      // But with nothing left to hold (e.g. after a disconnect cleared the
      // queue) the retry loop must end instead of waking the main thread
      // forever (2026-09-25 审计 P3).
      if (!pendingEvents.length) return
      eventFrameScheduled = true
      scheduleFrame(flushFrame)
      return
    }
    flushPendingEvents()
  }

  function flushPendingEvents() {
    const events = pendingEvents.splice(0)
    // Coalesce same-frame deltas for the same item. On very large threads
    // (thousands of items) each apply() copies the whole items map — doing
    // that once per frame instead of once per incoming chunk keeps the
    // frame budget flat. (A/B: removing it made big-thread streaming worse.)
    for (const pending of coalesceRunItemEvents(events, options.recoverSequenceGaps?.())) {
      applyRuntimeEvent(pending)
    }
  }

  function applyResponse(response: Record<string, unknown>, applyEvents = true) {
    if (Array.isArray(response.events)) {
      for (const event of response.events) {
        if (isRecord(event) && typeof event.method === 'string') options.onResponseEvent?.(event as unknown as CoreAppEvent)
      }
    }
    if (runtime.state && applyEvents && Array.isArray(response.events)) flushPendingEvents()
    const snapshot = response.snapshot
    if (isCoreAppSnapshot(snapshot)) {
      hydrate(snapshot as Snapshot)
    }
    // Local-First switches can ask the server for events only. Apply those
    // events onto the already-hydrated local snapshot without replacing the
    // whole conversation object.
    if (applyEvents && Array.isArray(response.events) && runtime.state) {
      // The hydrated snapshot is the authority for everything up to its
      // snapshot_seq. A fresh resume pages the conversation down to the newest
      // turns while last_seen_seq 0 re-delivers the journal from the beginning;
      // re-applying those old events re-materialized the paged-out turns as
      // orphan assistant cards appended to the bottom of the thread on every
      // restart (2026-10-11). Events the snapshot already covers are never
      // re-applied; transient deltas (no seq) and newer events still are.
      const snapshotSeq = Number(runtime.state.snapshot_seq || runtime.state.core?.snapshot_seq || 0)
      for (const value of response.events) {
        if (!isRecord(value)) continue
        const event = value as unknown as CoreAppEvent
        if (event.thread_id && runtime.activeThreadId && event.thread_id !== runtime.activeThreadId) continue
        // Record the id as received even when the seq filter below skips the
        // event (matching `enqueueEvent`, which records every id on the
        // wire): the next boundary snapshot listing it can then be skipped as
        // redundant instead of forcing a full re-hydration.
        const eventId = runItemEventId(event)
        if (eventId) receivedEventIds.add(eventId)
        const seq = Number(event.seq || 0)
        if (snapshotSeq > 0 && seq > 0 && seq <= snapshotSeq) continue
        applyRuntimeEvent(event, { allowSequenceRegression: true })
      }
      if (receivedEventIds.size > 200_000) receivedEventIds.clear()
    }
  }

  function mergeSnapshotPage(snapshotPage: Snapshot, options: { preserveHistoryCursor?: boolean } = {}): boolean {
    if (!runtime.state || runtime.state.thread_id !== snapshotPage.thread_id) return false
    const incoming = hydrateSnapshot(snapshotPage)
    const current = runtime.state
    const merged = mergeCoreHistorySnapshot(current, incoming)
    // user:“优化现有的，但是不加新功能”+(搜索跳转只补入目标页，继续从原窗口向前翻页。)
    if (options.preserveHistoryCursor) merged.history_page = current.history_page
    if (!sessionStateStore.applySnapshot(merged)) return false
    runtime.state = merged
    return true
  }

  async function startThread(threadId: string) {
    await ensureClient()
    const response = await requestMutation('thread/start', { thread_id: threadId }, threadId)
    applyResponse(response)
  }

  async function startTurn(
    threadId: string,
    input: string | InputItem[],
    workRoot?: string,
    turnOptions: Record<string, unknown> = {},
    clientMessageId?: string,
  ) {
    await ensureClient()
    const inputItems = typeof input === 'string' ? [{ type: 'text' as const, text: input }] : input
    // The message id is the server-side idempotency key. It stays unchanged
    // if the first CAS check races with a terminal event and we retry once.
    // A caller may supply it so a send and its queue fallback share one
    // identity: the runtime dedupes both write paths on it.
    const messageId = clientMessageId || crypto.randomUUID()
    const method = turnOptions.replace_turn_id ? 'turn/replace' : 'turn/start'
    if (method === 'turn/replace' && !Number.isInteger(turnOptions.expected_revision)) {
      throw new CoreHistoryEditConflictError()
    }
    const response = await requestTrackedMutation(method, {
      work_root: workRoot,
      // The turn/accepted + item/started events already carry everything the
      // UI needs; the response snapshot is a 56MB JSON.parse on huge threads
      // (~1s main-thread stall at send time). Skip it — callers can override.
      include_snapshot: false,
      ...turnOptions,
      // user:“全修”+(参数组不能覆盖已固定的会话、正文或回执编号)。
      thread_id: threadId,
      client_message_id: messageId,
      input: inputItems,
    }, threadId, 60_000, method === 'turn/start')
    if (method === 'turn/replace' && Array.isArray(response.events)) {
      for (const event of response.events) {
        if (isRecord(event)) reloadRolledBackThread(event as unknown as CoreAppEvent)
      }
    }
    applyResponse(response)
  }

  async function queueInput(
    threadId: string,
    input: string | InputItem[],
    turnOptions: Record<string, unknown> = {},
    clientMessageId?: string,
  ) {
    await ensureClient()
    const inputItems = typeof input === 'string' ? [{ type: 'text' as const, text: input }] : input
    const response = await requestTrackedMutation('queue/create', {
      // user:“及优化速度/逻辑”+(桌面的下一轮消息在当前回合已经结束时主动触发派发)。
      dispatch_if_idle: true,
      // 事件已携带全部状态变化与修订号；响应里的整包会话快照在大线程上是
      // 纯延迟（48MB 级解析），一律不要。
      include_snapshot: false,
      ...turnOptions,
      thread_id: threadId,
      // Keep the identity and contents captured by the submission, including on busy fallback.
      client_message_id: clientMessageId || crypto.randomUUID(),
      input: inputItems,
    }, threadId)
    // user:“全做”+(重试回来的旧接收事件只确认身份，禁止覆盖已编辑或删除的队列条目)。
    applyResponse(response, response.replayed !== true)
  }

  async function updateQueueInput(threadId: string, queueItemId: string, text: string) {
    await ensureClient()
    const response = await requestMutation('queue/update', {
      thread_id: threadId,
      queue_item_id: queueItemId,
      text,
      include_snapshot: false,
    }, threadId)
    applyResponse(response)
    // user:“及优化速度/逻辑”+(条目在编辑期间已出队时明确反馈，不能当成保存成功)。
    if (response.applied === false) throw new Error('这条排队消息已发出或被移除，修改未保存')
  }

  async function deleteQueueInput(threadId: string, queueItemId: string) {
    await ensureClient()
    const response = await requestMutation('queue/delete', {
      thread_id: threadId,
      queue_item_id: queueItemId,
      include_snapshot: false,
    }, threadId)
    applyResponse(response)
  }

  async function guideQueueInput(threadId: string, turnId: string, queueItemId: string, text?: string) {
    await ensureClient()
    const response = await requestMutation('queue/guide', {
      thread_id: threadId,
      turn_id: turnId,
      queue_item_id: queueItemId,
      client_message_id: `queue-guide:${queueItemId}`,
      include_snapshot: false,
      ...(text?.trim() ? { text: text.trim() } : {}),
    }, threadId)
    applyResponse(response)
    // A rejected guide is an exceptional state-reconciliation path. Fetch a
    // fresh snapshot only when this thread is still being viewed, and never
    // apply late state to another session. No repeated writes.
    const reason = String(response.reason || '')
    if (response.applied !== true && !response.snapshot
        && ['run_not_active', 'turn_ending', 'active_turn_mismatch', 'queue_item_unavailable'].includes(reason)
        && runtime.activeThreadId === threadId) {
      const client = runtime.client
      void (async () => {
        try {
          const refreshed = await client?.request('thread/read', { thread_id: threadId }, 15_000)
          if (runtime.client === client && runtime.activeThreadId === threadId && isCoreAppSnapshot(refreshed?.snapshot)) {
            flushPendingEvents()
            hydrate(refreshed.snapshot as Snapshot, { mergePaged: true })
          }
        } catch { /* Preserve the original queue rejection for the UI. */ }
      })()
    }

    return {
      applied: response.applied === true,
      reason: String(response.reason || ''),
      ...durableGuidanceReceipt(response),
    }
  }

  // user:“排队项可拖拽上下移动重新排序”+(拖拽后的完整顺序交给 queue/reorder：
  //   服务端写成 queue/itemReordered 事件，响应里的事件会立刻应用到本地快照，
  //   托盘和本轮结束后的分发顺序都跟着走)。
  async function reorderQueueInputs(threadId: string, order: string[], clientMessageId?: string) {
    await ensureClient()
    if (!order.length) return
    const response = await requestMutation('queue/reorder', {
      thread_id: threadId,
      // 拖拽有重试语义：同一份新顺序复用同一身份，重试不会追加第二条重排事件。
      client_message_id: clientMessageId || crypto.randomUUID(),
      order,
      include_snapshot: false,
    }, threadId)
    applyResponse(response)
    return {
      applied: response.applied === true,
      reason: String(response.reason || ''),
    }
  }

  async function listCommands(workRoot?: string): Promise<CommandItem[]> {
    await ensureClient()
    const response = await runtime.client!.request('command.catalog', {
      ...(workRoot ? { work_root: workRoot } : {}),
    })
    return Array.isArray(response.commands) ? response.commands as CommandItem[] : []
  }

  async function executeCommand(
    threadId: string,
    command: string,
    workRoot?: string,
    argumentsText = '',
  ): Promise<Record<string, unknown>> {
    await ensureClient()
    const response = await requestMutation('command.execute', {
      thread_id: threadId,
      command,
      arguments: argumentsText,
      ...(workRoot ? { work_root: workRoot } : {}),
    }, threadId, 30 * 60_000, true)
    applyResponse(response)
    return response.result && typeof response.result === 'object'
      ? response.result as Record<string, unknown>
      : {}
  }

  async function steerTurn(
    threadId: string,
    turnId: string,
    input: string | InputItem[],
    clientMessageId?: string,
    questionAnswers?: CoreQuestionAnswers,
  ): Promise<CoreSteerOutcome> {
    await ensureClient()
    const inputItems = typeof input === 'string' ? [{ type: 'text' as const, text: input }] : input
    const response = await requestTrackedMutation('turn/steer', {
      thread_id: threadId,
      turn_id: turnId,
      // user:“做吧”+(引导发送重试沿用提交身份)。
      client_message_id: clientMessageId || crypto.randomUUID(),
      input: inputItems,
      ...(questionAnswers ? { question_answers: questionAnswers } : {}),
      // 引导是否生效由事件与 applied 字段回答；整包快照在大线程上是纯延迟。
      include_snapshot: false,
    }, threadId)
    applyResponse(response)
    // 后端拒绝时返回的是成功响应 + applied:false + reason，不是错误。调用方据此
    // 决定是否显示"已发送引导"，并把无处可引导的这条落到队列（不丢文本、不报错）。
    if (response.applied === true) {
      return { applied: true, queued: false, submitted: false, turnId, reason: '', message: '',
        ...durableGuidanceReceipt(response) }
    }
    const reason = String(response.reason || '')
    // user:“引导遇上结束阶段：当前回合正常结束，引导转为一条新的用户消息，自动开启
    // 新回合”+(结束边界之后的引导已经是新回合里的一条真实用户消息：前端既不能再
    // 排一次队，也不能报"引导已发送"或"已排队"，否则界面与实际执行对不上)。
    if (response.submitted === true) {
      return {
        applied: false,
        queued: false,
        submitted: true,
        turnId: String(response.turn_id || ''),
        reason,
        message: '',
      }
    }
    // 本机（手机原生宿主）不支持运行中引导：它把这条降级成"本轮结束后发送"。
    // 内容已经在队列里，调用方不能再写一份。
    if (response.queued === true || reason === 'native_turn_cannot_steer_live') {
      return {
        applied: false,
        queued: true,
        submitted: false,
        turnId: '',
        reason,
        message: '本机不支持运行中引导，已改为这一轮结束后发送',
      }
    }
    const message = reason === 'run_not_active'
      ? '这一轮已经结束，引导没有生效'
      : reason === 'active_turn_mismatch'
        ? '当前轮次已经变化，引导没有生效'
        : '引导没有生效'
    return { applied: false, queued: false, submitted: false, turnId: '', reason, message }
  }

  /** Pause the session's live turn. Single click on the stop button. */
  async function pauseTurn(threadId: string, turnId?: string, reason = 'user_pause') {
    await ensureClient()
    const response = await requestMutation('turn/pause', {
      thread_id: threadId,
      ...(turnId ? { turn_id: turnId } : {}),
      reason,
      include_snapshot: false,
    }, threadId)
    applyResponse(response)
  }

  /** Terminate for good: the long-press confirm on the same button. */
  async function terminateTurn(threadId: string, turnId?: string) {
    await ensureClient()
    const response = await requestMutation('turn/terminate', {
      thread_id: threadId,
      ...(turnId ? { turn_id: turnId } : {}),
      include_snapshot: true,
    }, threadId)
    applyResponse(response)
  }

  async function interruptTurn(threadId: string, turnId?: string) {
    await ensureClient()
    const response = await requestMutation('turn/interrupt', {
      thread_id: threadId,
      ...(turnId ? { turn_id: turnId } : {}),
      include_snapshot: false,
    }, threadId)
    applyResponse(response)
  }

  async function resumeTurn(
    threadId: string, turnId: string, input?: CoreAppInputItem[], clientMessageId?: string,
    options?: { skipQuestions?: boolean; skipQuestionGroupId?: string; questionAnswers?: Record<string, Record<string, string>> },
  ) {
    await ensureClient()
    const key = JSON.stringify([threadId, turnId])
    // user:“做吧”+(恢复补充输入以提交为单位重试，不能借用另一条补充输入的身份)。
    const clientId = clientMessageId || uncertainResumes.get(key) || crypto.randomUUID()
    try {
      const response = await requestTrackedMutation('turn/resume', {
        thread_id: threadId, turn_id: turnId, include_snapshot: false,
        client_message_id: clientId,
        // user:“跳过等于 done”+(跳过不落用户消息：恢复请求带一个显式标记，后端在
        // 同一次动作里把提问组关成 done，closed_reason=skipped。)
        ...(options?.skipQuestions ? { skip_questions: true, ...(options.skipQuestionGroupId ? { skip_question_group_id: options.skipQuestionGroupId } : {}) } : {}),
        ...(options?.questionAnswers ? { question_answers: options.questionAnswers } : {}),
        // Text typed while the turn was paused rides the same continue press as
        // a supplementary input for the same turn.
        ...(input && input.length > 0 ? { input } : {}),
      }, threadId)
      uncertainResumes.delete(key)
      applyResponse(response)
    } catch (error) {
      if (error instanceof CoreRequestAcceptanceUnknownError) {
        uncertainResumes.set(key, clientId)
      } else {
        uncertainResumes.delete(key)
      }
      throw error
    }
  }

  async function forceResetTurn(threadId: string, turnId?: string) {
    await ensureClient()
    const response = await requestMutation('turn/force_reset', {
      thread_id: threadId,
      ...(turnId ? { turn_id: turnId } : {}),
      include_snapshot: true,
    }, threadId)
    applyResponse(response)
  }

  async function respondApproval(requestId: string, decision: string, guidance?: string) {
    await ensureClient()
    // The backend binds an approval response to the subscribed thread, so the
    // responding thread must be explicit (audit 03 S1: untrusted pages could
    // otherwise answer approvals for other threads).
    const threadId = runtime.activeThreadId || runtime.state?.thread_id || ''
    const response = await requestMutation('approval/respond', {
      request_id: requestId,
      thread_id: threadId,
      decision,
      guidance,
    }, threadId)
    applyResponse(response)
  }

  /**
   * Add the current snapshot revision to every state-changing request. An
   * explicit snake_case or camelCase value is always respected so callers can
   * intentionally opt out or target a known revision.
   */
  async function requestMutation(
    method: string,
    params: Record<string, unknown>,
    threadId: string,
    timeoutMs = 30_000,
    retryOnRevisionConflict = false,
  ): Promise<Record<string, unknown>> {
    await ensureClient()
    const requestParams = withExpectedRevision(
      params,
      runtime.state?.thread_id === threadId ? sessionSnapshotRevision(runtime.state) : 0,
    )
    try {
      return await runtime.client!.request(method, requestParams, timeoutMs)
    } catch (error) {
      if (isRevisionConflict(error)) {
        // Refresh the canonical state first. turn/start is safe to retry once
        // because client_message_id makes acceptance idempotent; other
        // mutations preserve the explicit-retry behavior.
        await refreshAfterRevisionConflict(threadId)
        if (retryOnRevisionConflict && runtime.state?.thread_id === threadId) {
          const retryParams = withExpectedRevision(params, sessionSnapshotRevision(runtime.state))
          return await runtime.client!.request(method, retryParams, timeoutMs)
        }
        if (method === 'turn/replace') throw new CoreHistoryEditConflictError()
      }
      throw error
    }
  }

  async function requestTrackedMutation(
    method: PendingWriteMethod, params: Record<string, unknown>, threadId: string,
    timeoutMs?: number, retryOnRevisionConflict = false,
  ): Promise<Record<string, unknown>> {
    const messageId = String(params.client_message_id)
    const key = pendingKey(threadId, messageId)
    if (pendingWritesFor(threadId).some(write => write.key === key)) {
      // user:“全修”+(手动重试未确认消息时先查原凭据，只有查询成功且尚无回执才按原编号提交)。
      let response: Record<string, unknown>
      try {
        response = await runtime.client!.request('thread/writeReceipts', {
          thread_id: threadId, client_message_ids: [messageId],
        }, 5_000)
        if (!Array.isArray(response.events)) throw new Error('回执查询没有确认结果。')
      } catch (error) {
        throw new CoreRequestAcceptanceUnknownError(messageId, error)
      }
      const receipt = readWriteReceipt(response, method, threadId, messageId)
      if (receipt) {
        settlePendingWrite(key)
        return writeReceiptResponse(method, receipt)
      }
    }
    const now = Date.now()
    rememberPendingWrite({ key, threadId, clientMessageId: messageId, method, createdAt: now,
      expiresAt: now + PENDING_WRITE_TTL_MS })
    try {
      const response = await requestMutation(method, params, threadId, timeoutMs, retryOnRevisionConflict)
      settlePendingWrite(key)
      return response
    } catch (error) {
      if (!(error instanceof CoreRequestAcceptanceUnknownError)) settlePendingWrite(key)
      throw error
    }
  }

  async function reconcilePendingWrites(client: Client, threadId: string, isCurrent: () => boolean): Promise<void> {
    // user:“全修”+(重连和重启打开会话时，只核对本地留下的请求编号，匹配后清账)。
    const writes = pendingWritesFor(threadId)
    let confirmed = 0
    for (let offset = 0; offset < writes.length && isCurrent(); offset += 100) {
      const batch = writes.slice(offset, offset + 100)
      try {
        const result = await client.request('thread/writeReceipts', {
          thread_id: threadId, client_message_ids: batch.map(write => write.clientMessageId),
        }, 5_000)
        if (!isCurrent()) return
        for (const write of batch) {
          const receipt = readWriteReceipt(result, write.method, threadId, write.clientMessageId)
          if (!receipt) continue
          settlePendingWrite(write.key)
          if (receipt.turn_id && write.method === 'turn/resume') {
            const key = JSON.stringify([threadId, receipt.turn_id])
            if (uncertainResumes.get(key) === write.clientMessageId) uncertainResumes.delete(key)
          }
          options.onResponseEvent?.(receipt)
          confirmed += 1
        }
      } catch {
        break
      }
    }
    if (!isCurrent() || !writes.length) return
    const unresolved = pendingWritesFor(threadId)
    const signature = unresolved.map(write => write.clientMessageId).join(',')
    if (signature && pendingNotices.get(threadId) !== signature) {
      pendingNotices.set(threadId, signature)
      showToast('notice', `这条会话中还有 ${unresolved.length} 条消息暂未确认送达。`)
    } else if (!signature) {
      pendingNotices.delete(threadId)
      if (confirmed) showToast('notice', `已核对 ${confirmed} 条先前提交的消息。`)
    }
  }

  async function refreshAfterRevisionConflict(threadId: string): Promise<void> {
    if (!threadId || !runtime.client) return
    try {
      const response = await runtime.client.request('thread/read', { thread_id: threadId }, 60_000)
      applyResponse(response)
      // The refreshed snapshot is the durable authority for this thread's
      // revision. Adopt its number even when the locally tracked value was
      // higher: a value the server never confirmed can never satisfy the
      // expected-revision check, so a retry built on it loses again. Content
      // was already applied above; this only realigns the tracker.
      const refreshed = response.snapshot
      if (isCoreAppSnapshot(refreshed)) {
        const revision = sessionSnapshotRevision(hydrateSnapshot(refreshed as Snapshot) as CoreAppSnapshot)
        if (sessionStateStore.alignRevision(threadId, revision)) {
          const next = sessionStateStore.get(threadId)
          if (next && runtime.state?.thread_id === threadId) runtime.state = next.snapshot as Snapshot
        }
      }
    } catch {
      // Preserve the original structured conflict for the UI. A secondary
      // refresh failure must not hide the actionable error that caused it.
    }
  }

  async function ensureClient() {
    if (!runtime.client) {
      throw new Error('Core App Server client is not connected')
    }
  }

  function lastSeenSeq(): number {
    return runtime.state?.snapshot_seq ?? 0
  }

  return {
    applyResponse,
    clearReconnectTimer,
    connect,
    deleteQueueInput,
    disconnect,
    executeCommand,
    forceResetTurn,
    guideQueueInput,
    hydrate,
    interruptTurn,
    pauseTurn,
    terminateTurn,
    resumeTurn,
    lastSeenSeq,
    listCommands,
    mergeSnapshotPage,
    openClient,
    queueInput,
    reconnectActiveThread,
    reorderQueueInputs,
    respondApproval,
    scheduleReconnect,
    switchThread,
    startThread,
    startTurn,
    steerTurn,
    updateQueueInput,
  }
}

function defaultScheduleFrame(callback: () => void) {
  if (typeof requestAnimationFrame !== 'function') {
    queueMicrotask(callback)
    return
  }
  // rAF is the primary beat: deltas land right before paint so the DOM
  // reflects at most one batch per frame. But rAF never fires while the
  // main thread is saturated (or the window occluded), which would stall
  // state updates indefinitely — a setTimeout fallback keeps the coalescing
  // window bounded so a late render still shows the final state.
  let fired = false
  let timer: ReturnType<typeof setTimeout> | null = null
  const run = () => {
    if (fired) return
    fired = true
    if (timer !== null) clearTimeout(timer)
    callback()
  }
  timer = setTimeout(run, 50)
  requestAnimationFrame(run)
}

// ── In-frame delta coalescing ──
// The backend emits one core/runItem per model chunk (unthrottled). Within a
// single rAF batch, consecutive delta events for the same item are merged into
// one event so the frame applies O(items) instead of O(chunks × items).
// Non-delta events (content snapshots, status, usage) break the merge chain,
// preserving their replace/override semantics. Coalesced event ids are kept on
// the event payload (never inside item payload) so dedup semantics are
// unchanged and nothing leaks into message metadata.
function runItemEventId(event: CoreAppEvent): string {
  const value = isRecord(event.payload) ? event.payload : {}
  return typeof value.event_id === 'string'
    ? value.event_id
    : typeof event.event_id === 'string'
      ? event.event_id
      : ''
}

function coalesceRunItemEvents(events: CoreAppEvent[], preserveSequences = false): CoreAppEvent[] {
  const result: CoreAppEvent[] = []
  const owned = new WeakSet<CoreAppEvent>()
  for (const event of events) {
    const value = isRecord(event.payload) ? event.payload : {}
    const inner = isRecord(value.payload) ? value.payload : {}
    const itemId = typeof value.item_id === 'string' ? value.item_id : event.item_id || ''
    const kind = typeof value.kind === 'string' ? value.kind : ''
    const delta = typeof inner.delta === 'string' ? inner.delta : undefined
    const eventId = runItemEventId(event)

    const last = result[result.length - 1]
    const lastValue = last && isRecord(last.payload) ? last.payload : null
    const lastInner = lastValue && isRecord(lastValue.payload) ? lastValue.payload : null
    const mergeable = last?.method === 'core/runItem' && event.method === 'core/runItem'
      && last.thread_id === event.thread_id && last.turn_id === event.turn_id
      && lastValue !== null
      && lastInner !== null
      && lastValue.status === value.status && lastValue.turn_id === value.turn_id
      && lastValue.parent_item_id === value.parent_item_id && lastInner.type === inner.type
      && typeof lastInner.content !== 'string' && typeof inner.content !== 'string'
      && Boolean(event.seq) === Boolean(last.seq)
      && (!preserveSequences || (!event.seq && !last.seq))
      && (typeof lastValue.item_id === 'string' ? lastValue.item_id : last.item_id || '') === itemId
      && (typeof lastValue.kind === 'string' ? lastValue.kind : '') === kind
      && typeof lastInner.delta === 'string'

    if (delta !== undefined && eventId && mergeable && lastValue && lastInner && runItemEventId(last)) {
      // user:“优化现有的，但是不加新功能”+(合并渲染时保留每个片段的事件编号，重放片段可单独去重。)
      // Copy the envelopes before modifying them. The transport may retain or
      // replay the original events, which must remain unchanged.
      const isOwned = owned.has(last)
      const mergedValue = isOwned ? lastValue : { ...lastValue }
      const mergedInner = isOwned ? lastInner : { ...lastInner }
      const chunks = isOwned && Array.isArray(mergedValue._coalesced_deltas)
        ? mergedValue._coalesced_deltas
        : [{ id: runItemEventId(last), delta: lastInner.delta }]
      mergedInner.delta = `${lastInner.delta}${delta}`
      chunks.push({ id: eventId, delta })
      mergedValue._coalesced_deltas = chunks
      mergedValue.payload = mergedInner
      const merged = isOwned ? last : { ...last, payload: mergedValue }
      owned.add(merged)
      result[result.length - 1] = merged
      // Progress must survive the merge. The tracked CAS revision and the
      // content cursor are read off the event envelopes, so keeping the first
      // envelope's numbers left the client's revision behind the server's while
      // a turn streamed (every later write then failed as REVISION_CONFLICT).
      const nextRevision = Number(event.revision)
      if (Number.isFinite(nextRevision) && nextRevision > Number(last.revision ?? 0)) {
        merged.revision = nextRevision
      }
      const nextSeq = Number(event.seq)
      if (Number.isFinite(nextSeq) && nextSeq > Number(last.seq ?? 0)) {
        merged.seq = nextSeq
      }
      const innerRevision = Number(value.revision)
      if (Number.isFinite(innerRevision) && innerRevision > Number(lastValue.revision ?? 0)) {
        mergedValue.revision = innerRevision
      }
      continue
    }
    result.push(event)
  }
  return result
}

/** Whether an item belongs to a delegated member's timeline (server parity). */
function isSubAgentChildItem(item: CoreRuntimeItem): boolean {
  if (item.parent_item_id) return true
  const payload = isRecord(item.payload) ? item.payload : {}
  return isRecord(payload.sub_agent)
}

/**
 * user:“暂停再回复会导致消息重复显示”+(暂停把没写完的回答整段丢掉——内核停下时不落半截
 * 答案，继续时向模型重新要这一步。只有瞬时直播帧（服务端不分配 seq、也不会回放）会把那
 * 半截正文留在客户端；继续后新回答又从头流一遍，两段拼在同一段回复里，同一段话就显示
 * 了两遍。这里把“还没被任何持久事件锚定”的条目认成直播条目，暂停/继续时撤掉；只要真实
 * 事件（有 seq）落过库，这个标记就会清掉，已提交的工具和正文永远不动。)
 */
function liveItemIdsOfTurn(
  core: CoreRuntimeSnapshot | undefined,
  turnId: string,
  keepRunId = '',
): Set<string> {
  const ids = new Set<string>()
  const items = core?.items ?? {}
  for (const itemId of core?.turns?.[turnId]?.items ?? []) {
    if (items[itemId]?.transient !== true) continue
    // “继续”时新执行可能已经先流了几帧：它们属于这次执行，不能连带撤掉。
    if (keepRunId && itemId.startsWith(`${keepRunId}:`)) continue
    ids.add(itemId)
  }
  return ids
}

/** Remove the named live-only items from a runtime snapshot projection. */
function withoutLiveItems(
  core: CoreRuntimeSnapshot,
  dropped: Set<string>,
): CoreRuntimeSnapshot {
  if (dropped.size === 0) return core
  const items = { ...(core.items ?? {}) }
  for (const itemId of dropped) delete items[itemId]
  const turns = { ...(core.turns ?? {}) }
  for (const [turnId, turn] of Object.entries(turns)) {
    const turnItems = turn?.items ?? []
    if (turnItems.some(itemId => dropped.has(itemId))) {
      turns[turnId] = { ...turn, items: turnItems.filter(itemId => !dropped.has(itemId)) }
    }
  }
  return {
    ...core,
    items,
    turns,
    item_order: (core.item_order ?? []).filter(itemId => !dropped.has(itemId)),
  }
}

/** Request facts a restated/ending event may not erase with an empty value. */
const DECISION_FACT_KEYS = new Set([
  'options',
  'message',
  'title',
  'kind',
  'tool_name',
  'tool_call_id',
  'request_id',
  'requestId',
  'context',
  'metadata',
  'sub_agent',
])

function hasContent(value: unknown): boolean {
  if (Array.isArray(value)) return value.length > 0
  if (typeof value === 'string') return value.length > 0
  if (value && typeof value === 'object') return Object.keys(value as object).length > 0
  return value !== undefined && value !== null
}

function applyCoreRunItemEvent(snapshot: CoreAppSnapshot, event: CoreAppEvent): CoreAppSnapshot {
  const value = event.payload
  const itemId = typeof value.item_id === 'string' ? value.item_id : event.item_id || ''
  const kind = typeof value.kind === 'string' ? value.kind : ''
  if (!kind) return snapshot
  const eventId = typeof value.event_id === 'string' ? value.event_id : event.event_id
  const chunks = Array.isArray(value._coalesced_deltas)
    ? value._coalesced_deltas.filter((chunk): chunk is { id: string; delta: string } => (
      isRecord(chunk) && typeof chunk.id === 'string' && typeof chunk.delta === 'string'
    ))
    : undefined
  const coalescedEventIds = chunks ? chunks.map(chunk => chunk.id) : Array.isArray(value._coalesced_event_ids)
    ? value._coalesced_event_ids.filter((id): id is string => typeof id === 'string')
    : eventId
      ? [eventId]
      : []
  const currentCoreBefore = snapshot.core ?? emptyCoreSnapshot(snapshot.thread_id)
  const seenEventSet = new Set(currentCoreBefore.seen_event_ids ?? [])
  const unseenDeltas: string[] = []
  // Filter the coalesced batch by id instead of dropping it wholesale when any
  // id is already seen: a replayed persisted event and a live transient delta
  // can share one coalesced batch, and "all or nothing" killed the unseen
  // delta (audit 16 S3).
  const unseenEventIds = coalescedEventIds.filter((id, index) => {
    if (seenEventSet.has(id)) return false
    seenEventSet.add(id)
    if (chunks) unseenDeltas.push(chunks[index].delta)
    return true
  })
  if (unseenEventIds.length === 0) return snapshot
  const runPayload: Record<string, unknown> = isRecord(value.payload)
    ? { ...value.payload, ...(chunks ? { delta: unseenDeltas.join('') } : {}) }
    : {}
  const turnId = typeof value.turn_id === 'string' ? value.turn_id : event.turn_id || ''
  const seen = [...(currentCoreBefore.seen_event_ids ?? []), ...unseenEventIds].slice(-2000)
  if (kind === 'interaction_update') {
    // Appearing/processing is a decision-pool upsert only. It must never
    // touch turn status: the card's lifecycle and the turn's lifecycle are
    // separate facts.
    return applyDecisionLifecycle(snapshot, runPayload, seen)
  }
  let currentCore = currentCoreBefore
  let lifecycleSnapshot = snapshot
  if (kind === 'approval_response') {
    lifecycleSnapshot = applyDecisionLifecycle(snapshot, runPayload, seen)
    snapshot = lifecycleSnapshot
    currentCore = lifecycleSnapshot.core ?? currentCoreBefore
  }
  if (kind === 'status') {
    const rawStatus = typeof runPayload.status === 'string'
      ? runPayload.status
      : typeof value.status === 'string'
        ? value.status
        : currentCore.status
    const status = isCoreAppThreadStatus(rawStatus) ? rawStatus : currentCore.status
    const turns = { ...(currentCore.turns ?? {}) }
    // A turn the runtime already closed stays closed: a late `waiting` (the
    // parked question arriving after Stop) must not revive it. Same lock as the
    // server projection (`snapshot/__init__.py`, `existing_status in
    // TERMINAL_STATUSES`).
    const existingTurnStatus = turnId
      ? String(turns[turnId]?.status ?? (snapshot.turns ?? {})[turnId]?.status ?? '')
      : ''
    const revivesClosedTurn = isTerminalThreadStatus(existingTurnStatus)
      && status !== existingTurnStatus
    // Resume hydrates the current snapshot before replaying old journal
    // events. Closing a previous turn must not close a different active turn.
    const hasOtherActiveTurn = turnId && Object.entries({
      ...(snapshot.turns ?? {}),
      ...(currentCore.turns ?? {}),
    }).some(([id, turn]) => id !== turnId && (turn.status === 'running' || turn.status === 'waiting' || turn.status === 'interrupting'))
    const threadStatus = revivesClosedTurn
      || (hasOtherActiveTurn && (status === 'completed' || status === 'failed' || status === 'cancelled'))
      ? currentCore.status
      : status
    if (turnId && !revivesClosedTurn) {
      const turn = turns[turnId] ?? { turn_id: turnId, status: status || 'running', items: [] }
      const runtimeMetrics = isRecord(runPayload.runtime_metrics)
        ? runPayload.runtime_metrics
        : isRecord(value.usage) && isContextMetrics(value.usage)
          ? value.usage
          : undefined
      const durationMs = numericField(runPayload.duration_ms)
      turns[turnId] = {
        ...turn,
        status: status || turn.status,
        ...(durationMs !== undefined ? { duration_ms: Math.max(0, Math.round(durationMs)) } : {}),
        ...(runtimeMetrics ? {
          context_metrics: { ...(turn.context_metrics ?? {}), ...runtimeMetrics },
        } : {}),
      }
    }
    // A terminal turn owns its items: close whichever it left non-terminal.
    // The server snapshot projection does the same (`snapshot/__init__.py`
    // `_close_turn_items`); a live client that skipped it kept a request item
    // (approval / question) at `waiting` forever, so after Stop the composer
    // stayed taken over by a question the runtime no longer held — every option
    // click died on "no pending approval" and the input area stayed unusable
    // until the next full snapshot (2026-10-10).
    let items = currentCore.items
    let itemOrder: string[] | null = null
    if (turnId && isTerminalThreadStatus(status)) {
      let closedItems: Record<string, CoreRuntimeItem> | null = null
      for (const itemId of turns[turnId]?.items ?? []) {
        const item = items?.[itemId]
        if (!item || isTerminalItemStatus(item.status)) continue
        // A member's timeline outlives the parent turn that started it. The
        // server projection keeps those rows alone (`_close_turn_items` skips
        // `_is_sub_agent_child_item`), and the live client must agree: closing a
        // child's still-waiting question here marked it answered, so the card
        // vanished the moment the main agent finished and the user could never
        // answer it.
        if (isSubAgentChildItem(item)) continue
        if (!closedItems) closedItems = { ...(items ?? {}) }
        closedItems[itemId] = { ...item, status }
      }
      // A turn that ends badly has to say why. The server stores this terminal
      // status item with its payload — that is where a named failure such as
      // low memory keeps the explanation — while this live path used to flip
      // the status and drop the item, so the reason only appeared after a
      // reload (and never when the record itself could not be written, which
      // left the session looking alive with a half-finished tool row). Mirror
      // the server's item here so live and reloaded views agree — including
      // its guard: the server only itemizes failed/cancelled/error endings
      // (`snapshot/__init__.py`). A clean finish carries the same fields
      // (`raw_end_reason` plus the final reply as `message`), so an
      // unrestricted check appended a stray "status" row holding the whole
      // reply to every completed turn (2026-10-11).
      const endsBadly = status === 'failed' || status === 'cancelled'
      const hasExplanation = typeof runPayload.message === 'string' || typeof runPayload.raw_end_reason === 'string'
      if (itemId && endsBadly && hasExplanation) {
        const terminalSeq = typeof event.seq === 'number' && event.seq > 0 ? event.seq : undefined
        if (!closedItems) closedItems = { ...(items ?? {}) }
        const existingTerminal = closedItems[itemId]
        closedItems[itemId] = {
          ...(existingTerminal ?? { item_id: itemId, content: '', deltas: [] }),
          item_id: itemId,
          turn_id: turnId,
          kind: 'status',
          last_kind: 'status',
          status,
          seq: terminalSeq ?? existingTerminal?.seq,
          payload: { ...(existingTerminal?.payload ?? {}), ...runPayload },
        }
        const turnItems = turns[turnId]?.items ?? []
        if (turns[turnId] && !turnItems.includes(itemId)) {
          turns[turnId] = { ...turns[turnId], items: [...turnItems, itemId] }
        }
        const currentOrder = currentCore.item_order ?? []
        if (!currentOrder.includes(itemId)) itemOrder = [...currentOrder, itemId]
      }
      if (closedItems) items = closedItems
    }
    if (turnId && status === 'paused') {
      // user:“暂停再回复会导致消息重复显示”+(暂停后这半截回答在新执行里会重新生成：
      // 只撤掉直播条目，已提交的工具/正文原样保留。)
      const liveIds = liveItemIdsOfTurn(currentCore, turnId)
      if (liveIds.size > 0) {
        const nextItems = { ...(items ?? {}) }
        for (const liveId of liveIds) delete nextItems[liveId]
        items = nextItems
        itemOrder = (itemOrder ?? currentCore.item_order ?? []).filter(id => !liveIds.has(id))
        const pausedTurn = turns[turnId]
        if (pausedTurn) {
          turns[turnId] = { ...pausedTurn, items: (pausedTurn.items ?? []).filter(id => !liveIds.has(id)) }
        }
      }
    }
    return {
      ...snapshot,
      // The flattened status follows the runtime, exactly like the server's
      // `sync_status_from_core`: the composer, the sidebar and the session list
      // read the top-level value, and a paused turn must not keep reading as
      // running there (2026-10-14).
      status: threadStatus,
      // The outer turn map follows the runtime map for the same reason the
      // server's `_sync_turns_from_core` does: the composer and the session row
      // read the outer one, and it must not disagree with the runtime.
      turns: { ...(snapshot.turns ?? {}), ...(turns as Record<string, CoreAppTurn>) },
      core: {
        ...currentCore,
        seen_event_ids: seen,
        turns,
        status: threadStatus,
        ...(items !== currentCore.items ? { items } : {}),
        ...(itemOrder ? { item_order: itemOrder } : {}),
      },
    }
  }
  if (kind === 'model_phase') {
    // user:“消息发送成功到请求构造并发送成功时，使用动画样式 1，请求发送成功到
    // 收到首字，使用样式 2”+(阶段是现有回合的实时属性，不生成聊天条目；
    // 界面的等待指示器据此切换两段动画)。
    const phase = typeof runPayload.phase === 'string' ? runPayload.phase.trim() : ''
    const turn = turnId ? currentCore.turns?.[turnId] : undefined
    // Only an existing turn can own a phase. Inventing one here would leave a
    // phantom turn nothing ever closes (same rule as approval/member facts).
    if (!phase || !turn) return snapshot
    const atMs = numericField(runPayload.at_ms)
    const elapsedMs = numericField(runPayload.elapsed_ms)
    const ttftMs = numericField(runPayload.ttft_ms)
    const turns = { ...(currentCore.turns ?? {}) }
    turns[turnId] = {
      ...turn,
      model_phase: phase,
      ...(atMs !== undefined ? { model_phase_at_ms: atMs } : {}),
      ...(elapsedMs !== undefined ? { model_phase_elapsed_ms: elapsedMs } : {}),
      ...(ttftMs !== undefined ? { model_phase_ttft_ms: ttftMs } : {}),
    }
    return { ...snapshot, core: { ...currentCore, seen_event_ids: seen, turns } }
  }
  if (kind === 'usage') {
    const turns = { ...(currentCore.turns ?? {}) }
    if (turnId) {
      const turn = turns[turnId] ?? { turn_id: turnId, status: 'running', items: [] }
      const usage = isRecord(value.usage) ? value.usage : {}
      if (runPayload.replace === true) {
        // `runtime.metrics` is a replace-style context snapshot, not a
        // per-call provider usage delta. Keep it visible, but out of usage.
        turns[turnId] = value.parent_item_id
          ? { ...turn, child_context_metrics: { ...turn.child_context_metrics, [String(value.parent_item_id)]: { ...usage } } }
          : { ...turn, context_metrics: { ...usage } }
      } else {
        const id = String(value.item_id || value.event_id)
        const calls = [...(turn.usage_calls ?? [])]
        const call = { id, seq: Number(value.seq ?? 0), parent_item_id: typeof value.parent_item_id === 'string' ? value.parent_item_id : null, usage }
        const index = calls.findIndex(row => row.id === id)
        if (index < 0) calls.push(call)
        else calls[index] = { ...call, seq: calls[index].seq }
        turns[turnId] = { ...turn, usage_calls: calls, usage: calls.filter(row => !row.parent_item_id).reduce<Record<string, unknown>>((sum, row) => mergeUsageMetrics(sum, row.usage), {}) }
      }
    }
    return { ...snapshot, core: { ...currentCore, seen_event_ids: seen, turns } }
  }
  if (!itemId) return snapshot

  const items = { ...(currentCore.items ?? {}) }
  const existing = items[itemId] ?? { item_id: itemId, content: '', deltas: [] }
  // An item that lands on an already-terminal turn is born terminal. A Stop
  // that races the question event left the late request item `waiting`, which
  // re-took over the composer for a decision nobody could answer (2026-10-10).
  // The server projection applies the same rule before the item is even stored
  // (`snapshot/__init__.py`, `terminal_turn_status`).
  const existingTurn = turnId
    ? (currentCore.turns ?? {})[turnId] ?? (snapshot.turns ?? {})[turnId]
    : undefined
  const terminalTurnStatus = existingTurn && isTerminalThreadStatus(existingTurn.status)
    ? existingTurn.status
    : ''
  // user:“优化现有的，但是不加新功能”+(同帧中已显示或重复到达的片段不再追加，编号不同的相同文字仍保留。)
  const delta = typeof runPayload.delta === 'string' ? runPayload.delta : undefined
  const content = typeof runPayload.content === 'string' ? runPayload.content : undefined
  // Transient stream deltas (default_agent `_persist_core_event_live`) are not
  // persisted, so their envelope seq is 0 — a fake anchor that would sort the
  // item BEFORE every outer user message (0 < any real seq). Treat 0 as "no
  // anchor": keep the item's existing seq, or leave it unset (sorts last
  // within the turn) until a real completion event lands.
  const realSeq = typeof event.seq === 'number' && event.seq > 0 ? event.seq : undefined
  // user:“提交询问后会令消息流重复渲染已有消息”+(已落库的最终正文可能先于排队的流式片段到达，迟到片段不能再次追加。)
  if (realSeq === undefined && delta !== undefined && existing.seq && isTerminalItemStatus(existing.status)) {
    return snapshot
  }
  // Identity and presentation facts are write-once for a live request: a
  // restated or ending event with `options: []` (or an empty title/message)
  // must not erase what the card originally carried. This mirrors the server
  // snapshot reducer.
  const preservedPayload: Record<string, unknown> = { ...(existing.payload ?? {}) }
  const preserveRequestFacts = kind === 'approval_request'
    || kind === 'approval_response'
    || kind === 'interaction_update'
  for (const [key, value] of Object.entries(runPayload)) {
    if (preserveRequestFacts && DECISION_FACT_KEYS.has(key) && !hasContent(value) && preservedPayload[key]) {
      continue
    }
    preservedPayload[key] = value
  }
  const item: CoreRuntimeItem = {
    ...existing,
    item_id: itemId,
    // Anchor on the envelope seq: the payload seq is batch-relative (0/1) and
    // would corrupt cross-item ordering (see snapshot_store payload override).
    seq: realSeq ?? existing.seq,
    turn_id: turnId || existing.turn_id,
    parent_item_id: typeof value.parent_item_id === 'string' ? value.parent_item_id : existing.parent_item_id,
    kind: kind === 'tool_result' ? 'tool_result' : existing.kind || kind,
    last_kind: kind,
    // user:“连纯文本都没有”+(渲染白名单与分片类型都读条目顶层的 type，但构造时从未
    // 写入它——于是任何新分片都退化成普通正文，甚至被白名单整条丢弃。)
    type: typeof runPayload.type === 'string' && runPayload.type
      ? runPayload.type
      : (existing as { type?: string }).type,
    status: terminalTurnStatus || (typeof value.status === 'string' ? value.status : existing.status),
    payload: preservedPayload,
  }
  if (delta !== undefined) {
    item.deltas = [...(existing.deltas ?? []), delta]
    item.content = `${existing.content ?? ''}${delta}`
  } else if (content !== undefined) {
    item.content = content
  }
  // user:“暂停再回复会导致消息重复显示”+(瞬时直播帧没有持久 seq：它产生的条目服务端不可
  // 回放，暂停/继续时要能识别并撤掉；真实事件（有 seq）落库后清掉这个标记。)
  if (realSeq === undefined) item.transient = true
  else delete item.transient
  items[itemId] = item

  // Tool results carry artifacts on the runItem event TOP level (RunItemEvent
  // serializes artifacts outside payload — see run_item.py to_dict); merge them
  // into the snapshot-level artifacts map so file/change/image cards render
  // from the event stream instead of waiting for the next full snapshot
  // (snapshots are now only pushed at turn boundaries).
  let artifacts = currentCore.artifacts
  const eventArtifacts = Array.isArray(value.artifacts)
    ? value.artifacts
    : Array.isArray(runPayload.artifacts)
      ? runPayload.artifacts
      : undefined
  // Final messages may reference existing files without a registered artifact ID.
  // Preserve item-local references from live events just like snapshot hydration.
  if (eventArtifacts?.length) {
    const attached = eventArtifacts.filter(isRecord)
    if (attached.length) item.artifacts = attached
  }
  if (kind === 'tool_result' && eventArtifacts && eventArtifacts.length > 0) {
    let merged: Record<string, Record<string, unknown>> | null = null
    for (const artifact of eventArtifacts) {
      if (!isRecord(artifact)) continue
      const artifactId = typeof artifact.artifact_id === 'string' ? artifact.artifact_id : ''
      if (!artifactId) continue
      if (!merged) merged = { ...(artifacts ?? {}) }
      merged[artifactId] = artifact
    }
    if (merged) artifacts = merged
  }

  const itemOrder = [...(currentCore.item_order ?? [])]
  if (!itemOrder.includes(itemId)) itemOrder.push(itemId)
  const turns = { ...(currentCore.turns ?? {}) }
  // A late event must not revive a turn the runtime already closed: only a
  // non-terminal turn can be `waiting`.
  const promotesWaiting = item.status === 'waiting' && !terminalTurnStatus
  // Resolving a server request resumes the turn that rendered the card; it does
  // not complete it. The server projector applies the same rule, so an answer
  // keeps the client and the stored snapshot in agreement.
  const answersExistingTurn = kind === 'approval_response' && turnId
    ? turns[turnId]
    : undefined
  // A paused turn is not revived by an answer: its run has ended, and reviving
  // it left the session reading running with nothing running (2026-10-14).
  const resumesTurn = answersExistingTurn !== undefined
    && !['failed', 'cancelled', 'skipped', 'paused'].includes(String(answersExistingTurn.status ?? ''))
  if (turnId) {
    const existingTurn = turns[turnId]
    // Only an existing turn may be resumed by an answer, and a member's row may
    // only join a turn that exists. Inventing one here (default status
    // `running`) left a phantom turn nothing ever closes, so the session read as
    // running long after its work had finished (2026-10-14). The server
    // projector applies the same two rules.
    const inventsTurn = !existingTurn && (kind === 'approval_response' || isSubAgentChildItem(item))
    if (inventsTurn) {
      return {
        ...snapshot,
        core: { ...currentCore, seen_event_ids: seen, items, item_order: itemOrder },
      }
    }
    const turn = existingTurn ?? { turn_id: turnId, status: 'running', items: [] }
    const turnItems = [...(turn.items ?? [])]
    if (!turnItems.includes(itemId)) turnItems.push(itemId)
    turns[turnId] = {
      ...turn,
      items: turnItems,
      ...(promotesWaiting ? { status: 'waiting' } : resumesTurn ? { status: 'running' } : {}),
    }
  }
  return {
    ...snapshot,
    core: {
      ...currentCore,
      seen_event_ids: seen,
      turns,
      items,
      item_order: itemOrder,
      ...(artifacts !== currentCore.artifacts ? { artifacts } : {}),
      ...(promotesWaiting ? { status: 'waiting' } : resumesTurn ? { status: 'running' } : {}),
    },
  }
}

/** Apply one persisted or transient event to a thread snapshot. Shared by
 * the desktop runtime and the mobile Local-First repository. */
export function applyCoreAppEvent(snapshot: CoreAppSnapshot, event: CoreAppEvent): CoreAppSnapshot {
  return event.method === 'core/runItem'
    ? applyCoreRunItemEvent(snapshot, event)
    : applyAppEvent(snapshot, event)
}

/**
 * Apply one decision-pool lifecycle transition.
 *
 * `appearing` and `processing` upsert an ordered pool row; `ending` removes it
 * and resolves the request. Updates keep the original `sequence`, so a card
 * never jumps position. This is the single client-side transition function;
 * no caller may hide a card by any other rule.
 */
function applyDecisionLifecycle(
  snapshot: CoreAppSnapshot,
  payload: Record<string, unknown>,
  seen: string[],
): CoreAppSnapshot {
  const core = snapshot.core ?? emptyCoreSnapshot(snapshot.thread_id)
  const requestId = String(payload.request_id || payload.interaction_id || '')
  const interactionId = String(payload.interaction_id || requestId)
  if (!requestId && !interactionId) return snapshot
  const lifecycle = String(payload.state || payload.lifecycle || 'ending')
  const terminal = lifecycle === 'ending'
  const status = terminal ? 'resolved' : lifecycle === 'processing' ? 'processing' : 'open'
  const toolCallId = String(payload.tool_call_id || '')
  const matches = (item: CoreAppInteraction): boolean => {
    const ids = [
      String(item.interaction_id || ''),
      String(item.request_id || ''),
      String(item.tool_call_id || ''),
    ]
    return ids.includes(interactionId) || ids.includes(requestId)
      || (Boolean(toolCallId) && ids.includes(toolCallId))
  }
  const isTerminalRequest = (value: unknown): boolean => {
    const state = String(value || '')
    return state === 'resolved' || state === 'cancelled' || state === 'expired'
  }
  const updateRequests = (
    source: Record<string, CoreAppRequestState> | undefined,
  ): Record<string, CoreAppRequestState> => {
    const map = { ...(source ?? {}) }
    for (const key of new Set([requestId, toolCallId].filter(Boolean))) {
      const existing = map[key]
      // Ending always wins; appearing/processing may not reopen a terminal row.
      if (terminal || !existing || !isTerminalRequest(existing.status)) {
        map[key] = {
          ...(existing ?? {}),
          ...payload,
          request_id: key,
          status,
        }
      }
    }
    return map
  }
  const coreRequests = updateRequests(core.requests)
  const topRequests = updateRequests(snapshot.requests)
  const pool: CoreAppInteraction[] = [...(core.interactions ?? core.decisions ?? [])]
  const index = pool.findIndex(matches)
  if (terminal) {
    if (index >= 0) pool.splice(index, 1)
  } else {
    const item = {
      interaction_id: interactionId,
      request_id: requestId || interactionId,
      kind: String(payload.kind || (index >= 0 ? pool[index].kind : 'approval') || 'approval'),
      status,
      lifecycle,
      decision_id: String(payload.decision_id || ''),
      sequence: Number(payload.sequence || 0),
      tool_call_id: toolCallId,
      turn_id: String(payload.turn_id || ''),
      title: String(payload.title || ''),
      options: Array.isArray(payload.options) ? payload.options : [],
      scope: String(payload.scope || 'main'),
      agent_name: String(payload.agent_name || ''),
      agent_session_id: String(payload.agent_session_id || ''),
      delivered_by: String(payload.delivered_by || 'main'),
      project_id: String(payload.project_id || ''),
    } as unknown as CoreAppInteraction
    if (index >= 0) pool[index] = { ...pool[index], ...item }
    else pool.push(item)
  }
  return {
    ...snapshot,
    requests: topRequests,
    interactions: pool,
    decisions: pool,
    core: {
      ...core,
      seen_event_ids: seen,
      requests: coreRequests,
      interactions: pool,
      decisions: pool,
    },
  }
}

export function mergeCoreHistorySnapshot<T extends CoreAppSnapshot>(current: T, page: T): T {
  const mergeItems = <T>(older: Record<string, T> | undefined, newer: Record<string, T> | undefined) => ({
    ...(older || {}),
    ...(newer || {}),
  })
  const mergedCoreItems = mergeItems(page.core?.items, current.core?.items)
  const mergedTopItems = mergeItems(page.items, current.items)
  const orderBySeq = <T extends { seq?: number; last_seq?: number }>(items: Record<string, T>, ids: string[]) => (
    [...new Set(ids)].filter(id => items[id]).sort((left, right) => {
      const leftItem = items[left]
      const rightItem = items[right]
      return Number(leftItem?.seq || leftItem?.last_seq || 0) - Number(rightItem?.seq || rightItem?.last_seq || 0)
        || left.localeCompare(right)
    })
  )
  const mergeTurns = <T extends { items?: string[] }>(
    older: Record<string, T> | undefined,
    newer: Record<string, T> | undefined,
  ): Record<string, T> => {
    const result = { ...(older || {}), ...(newer || {}) }
    for (const id of Object.keys(result)) {
      const oldTurn = older?.[id]
      const newTurn = newer?.[id]
      if (!oldTurn || !newTurn) continue
      result[id] = {
        ...oldTurn,
        ...newTurn,
        items: [...new Set([...(oldTurn.items || []), ...(newTurn.items || [])])],
      }
    }
    return result
  }
  return {
    ...current,
    history_page: page.history_page,
    items: mergedTopItems,
    item_order: orderBySeq(mergedTopItems, [...(page.item_order || []), ...(current.item_order || [])]),
    turns: mergeTurns(page.turns, current.turns),
    core: current.core ? {
      ...current.core,
      items: mergedCoreItems,
      item_order: orderBySeq(mergedCoreItems, [...(page.core?.item_order || []), ...(current.core.item_order || [])]),
      turns: mergeTurns(page.core?.turns, current.core.turns),
    } : page.core,
  }
}

/**
 * Merge an unsolicited, paged snapshot notification into the projection.
 *
 * user:“也不是完全发不出去 反正卡住了好久”+(长会话的整份快照有 64MB，后端现在只
 * 推最近一页；通知里的页必须并入当前状态，否则替换会把这一页之前的历史整段丢掉。)
 * The page carries the newest scalars (status/revision/snapshot_seq), so they win;
 * items and turns are the union of the current state and the page.
 */
export function mergeCoreNewestSnapshot<T extends CoreAppSnapshot>(current: T, page: T): T {
  // user:“提交询问后会令消息流重复渲染已有消息”+(最新一页更新同一张提问卡，并复用未改变的历史数据。)
  const newest = reuseSnapshotData(current, page)
  const merged = mergeCoreHistorySnapshot(newest, current)
  // user:“优化现有的，但是不加新功能”+(最新页通知不能把已加载历史的翻页位置推回较新处。)
  const currentHistory = current.history_page
  const pageHistory = page.history_page
  // user:“优化现有的，但是不加新功能”+(超长回合会重复带上用户或系统的开场消息，不能据此跳过中间几页。)
  const lowerBound = Number(pageHistory?.page_min_seq ?? pageHistory?.next_before_seq)
  const inPage = (item?: { seq?: number; last_seq?: number }) =>
    !!item && (!(lowerBound > 0) || Number(item.seq || item.last_seq) >= lowerBound)
  const overlaps = page.core?.item_order?.some(id => current.core?.items?.[id] && inPage(page.core?.items?.[id]))
    || page.item_order?.some(id => current.items?.[id] && inPage(page.items?.[id]))
  const keepHistoryCursor = overlaps && pageHistory?.has_more && currentHistory
    && (!currentHistory.has_more || (Number(currentHistory.next_before_seq) > 0
      && Number(currentHistory.next_before_seq) <= Number(pageHistory.next_before_seq)))
  return {
    ...newest,
    history_page: keepHistoryCursor && currentHistory ? {
      ...currentHistory,
      ...pageHistory,
      page_min_seq: currentHistory.page_min_seq ?? currentHistory.next_before_seq,
      has_more: currentHistory.has_more,
      next_before_item_id: currentHistory.next_before_item_id,
      next_before_seq: currentHistory.next_before_seq,
    } : pageHistory,
    items: merged.items,
    item_order: merged.item_order,
    turns: merged.turns,
    core: newest.core ? {
      ...newest.core,
      items: merged.core?.items ?? newest.core.items,
      item_order: merged.core?.item_order ?? newest.core.item_order,
      turns: merged.core?.turns ?? newest.core.turns,
    } : merged.core,
  }
}

// Snapshot data is JSON. The incoming value defines which fields and rows exist.
function reuseSnapshotData<T>(current: unknown, incoming: T): T {
  if (Object.is(current, incoming)) return incoming
  if (Array.isArray(current) && Array.isArray(incoming)) {
    let updated: unknown[] | undefined
    let unchanged = current.length === incoming.length
    for (let index = 0; index < incoming.length; index++) {
      const value = reuseSnapshotData(current[index], incoming[index])
      unchanged &&= Object.is(value, current[index])
      if (!Object.is(value, incoming[index])) {
        updated ??= incoming.slice()
        updated[index] = value
      }
    }
    return (unchanged ? current : updated ?? incoming) as T
  }
  if (!isRecord(current) || !isRecord(incoming)) return incoming
  const keys = Object.keys(incoming)
  let unchanged = Object.keys(current).length === keys.length
  let updated: Record<string, unknown> | undefined
  for (const key of keys) {
    const existed = Object.hasOwn(current, key)
    const previous = existed ? current[key] : undefined
    const value = reuseSnapshotData(previous, incoming[key])
    unchanged &&= existed && Object.is(value, previous)
    if (!Object.is(value, incoming[key])) {
      updated ??= { ...incoming }
      updated[key] = value
    }
  }
  return (unchanged ? current : updated ?? incoming) as T
}

function applyAppEvent(snapshot: CoreAppSnapshot, event: CoreAppEvent): CoreAppSnapshot {
  const payload = event.payload || {}
  const turnId = event.turn_id || (typeof payload.turn_id === 'string' ? payload.turn_id : '') || ''
  const itemId = event.item_id || (typeof payload.item_id === 'string' ? payload.item_id : '') || ''

  if (event.method === 'turn/accepted' || event.method === 'turn/started') {
    if (!turnId) return snapshot
    const turns = { ...(snapshot.turns ?? {}) }
    const turn = turns[turnId] ?? { turn_id: turnId, items: [] }
    const input = payload.input
    turns[turnId] = {
      ...turn,
      turn_id: turnId,
      status: typeof payload.status === 'string' ? payload.status : 'running',
      created_at: typeof event.created_at === 'string' ? event.created_at : turn.created_at,
      input: input ?? turn.input,
      work_root: payload.work_root || payload.workRoot || turn.work_root || '',
      // The runtime's own turns carry the origin marker; the snapshot exposes it
      // and the live path must too.
      ...(typeof payload.origin === 'string' ? { origin: payload.origin } : {}),
      ...(isRecord(payload.runtime_snapshot)
        ? { runtime_snapshot: payload.runtime_snapshot }
        : {}),
    }
    let core = snapshot.core && event.method === 'turn/started' && payload.resumed === true
      ? {
          ...snapshot.core,
          status: 'running' as const,
          last_error: undefined,
          turns: { ...snapshot.core.turns, [turnId]: {
            ...snapshot.core.turns?.[turnId], turn_id: turnId, status: 'running' as const,
            run_id: String(payload.run_id || ''), last_seq: event.seq,
          } },
        }
      : snapshot.core
    // user:“暂停再回复会导致消息重复显示”+(继续会重跑被打断的那一步：即使暂停事件丢了，
    // 也要把上一个执行留下的半截直播正文撤掉，并且不能误伤这次执行已经流出的帧。)
    if (core && event.method === 'turn/started' && payload.resumed === true) {
      core = withoutLiveItems(core, liveItemIdsOfTurn(core, turnId, String(payload.run_id || '')))
    }
    return { ...snapshot, core, turns, status: 'running' }
  }

  if (event.method === 'item/started') {
    if (!itemId) return snapshot
    const items = { ...(snapshot.items ?? {}) }
    const item = items[itemId] ?? { item_id: itemId }
    items[itemId] = {
      ...item,
      item_id: itemId,
      seq: event.seq ?? item.seq,
      turn_id: turnId || item.turn_id || null,
      parent_item_id: event.parent_item_id ?? item.parent_item_id ?? null,
      type: typeof payload.type === 'string' ? payload.type : item.type ?? 'item',
      status: typeof payload.status === 'string' ? payload.status : item.status ?? 'running',
      content: payload.content ?? item.content ?? '',
      // The snapshot carries the whole item payload; the live path used to copy
      // only a fixed set, so a machine-authored row (role/origin) was only
      // recognisable after the next snapshot arrived.
      ...(typeof payload.role === 'string' ? { role: payload.role } : {}),
      ...(typeof payload.origin === 'string' ? { origin: payload.origin } : {}),
    }
    const itemOrder = [...(snapshot.item_order ?? [])]
    if (!itemOrder.includes(itemId)) itemOrder.push(itemId)
    const turns = { ...(snapshot.turns ?? {}) }
    if (turnId) {
      const turn = turns[turnId] ?? { turn_id: turnId, items: [], status: 'running' }
      const turnItems = [...(turn.items ?? [])]
      if (!turnItems.includes(itemId)) turnItems.push(itemId)
      turns[turnId] = { ...turn, items: turnItems }
    }
    return { ...snapshot, items, item_order: itemOrder, turns }
  }

  // Queue lifecycle events. Queue mutations are sent with `include_snapshot`
  // false, so the response carries events only: without reducing them here the
  // client depends entirely on a pushed snapshot, and a delete whose push is
  // dropped (or delayed) leaves a phantom row that looks like a failed delete.
  // Semantics mirror the server projector (`snapshot_store._apply_queue_item`
  // and `_delete_queue_item`).
  if (event.method === 'queue/itemAccepted') return applyQueueItemEvent(snapshot, event, 'queued')
  if (event.method === 'queue/itemUpdated') return applyQueueItemEvent(snapshot, event, null)
  if (event.method === 'queue/itemDispatched') return applyQueueItemEvent(snapshot, event, 'dispatched')
  if (event.method === 'queue/itemDeleted') return removeQueueItem(snapshot, event)
  if (event.method === 'queue/itemReordered') return applyQueueReorderEvent(snapshot, event)

  return snapshot
}

/** Queue entries the server projector removes instead of keeping. */
const QUEUE_TERMINAL_STATUSES = new Set(['cancelled', 'deleted', 'dispatched', 'sent'])

function queueItemIdFromEvent(event: CoreAppEvent, payload: Record<string, unknown>): string {
  return String(event.item_id || payload.queue_item_id || payload.queueItemId || '').trim()
}

function applyQueueItemEvent(
  snapshot: CoreAppSnapshot,
  event: CoreAppEvent,
  forcedStatus: string | null,
): CoreAppSnapshot {
  const payload = isRecord(event.payload) ? event.payload : {}
  const queueItemId = queueItemIdFromEvent(event, payload)
  if (!queueItemId) return snapshot
  const queue = [...(snapshot.queue ?? [])]
  const index = queue.findIndex(item => isRecord(item) && item.queue_item_id === queueItemId)
  const current: Record<string, unknown> = {
    ...(index >= 0 ? queue[index] : { queue_item_id: queueItemId }),
  }
  const acceptedSeq = event.method === 'queue/itemUpdated' ? current.seq : undefined
  Object.assign(current, payload)
  current.queue_item_id = queueItemId
  current.status = forcedStatus || String(payload.status || current.status || 'queued')
  current.mode = String(payload.mode || current.mode || 'next_turn')
  if (Object.prototype.hasOwnProperty.call(payload, 'input')) current.input = payload.input
  current.seq = acceptedSeq ?? event.seq
  current.last_method = event.method
  if (QUEUE_TERMINAL_STATUSES.has(String(current.status))) {
    return { ...snapshot, queue: queue.filter(item => !isRecord(item) || item.queue_item_id !== queueItemId) }
  }
  if (index >= 0) queue[index] = current as CoreAppQueueItem
  else queue.push(current as CoreAppQueueItem)
  return { ...snapshot, queue }
}

function removeQueueItem(snapshot: CoreAppSnapshot, event: CoreAppEvent): CoreAppSnapshot {
  const payload = isRecord(event.payload) ? event.payload : {}
  const queueItemId = queueItemIdFromEvent(event, payload)
  if (!queueItemId) return snapshot
  const queue = snapshot.queue ?? []
  const next = queue.filter(item => !isRecord(item) || item.queue_item_id !== queueItemId)
  return next.length === queue.length ? snapshot : { ...snapshot, queue: next }
}

// user:“排队项可拖拽上下移动重新排序”+(与服务器投影 `_apply_queue_reordered` 同一
//   语义：给点名的条目写 position，没被点名的（并发新排队）清掉旧 position 后按
//   seq 垫底，列表用 selectors 里唯一的排序键重排)。
function applyQueueReorderEvent(snapshot: CoreAppSnapshot, event: CoreAppEvent): CoreAppSnapshot {
  const payload = isRecord(event.payload) ? event.payload : {}
  const order = Array.isArray(payload.order) ? payload.order : []
  if (!order.length) return snapshot
  const queue = [...(snapshot.queue ?? [])]
  const positionById = new Map<string, number>()
  let next = 0
  for (const entry of order) {
    const queueItemId = String(entry || '').trim()
    if (queueItemId && !positionById.has(queueItemId)) positionById.set(queueItemId, next++)
  }
  if (!positionById.size) return snapshot
  const reordered = queue.map((item) => {
    if (!isRecord(item)) return item
    const nextItem = { ...item }
    delete nextItem.position
    const position = positionById.get(String(item.queue_item_id || ''))
    return position === undefined ? nextItem : { ...nextItem, position }
  }) as CoreAppQueueItem[]
  reordered.sort((a, b) => compareCoreQueueOrder(coreQueueOrderKey(a), coreQueueOrderKey(b)))
  return { ...snapshot, queue: reordered }
}

function emptyCoreSnapshot(threadId: string): CoreRuntimeSnapshot {
  return {
    thread_id: threadId,
    snapshot_seq: 0,
    seen_event_ids: [],
    turns: {},
    items: {},
    item_order: [],
    requests: {},
    artifacts: {},
    status: 'idle',
  }
}

// ── Snapshot hydrate guard ──
// The backend pushes full snapshots at turn boundaries and on state events.
// While streaming, the client already applied every event incrementally
// (core/runItem deltas + turn/accepted + item/started), so a snapshot whose
// events are all already seen carries no new information for the
// event-derived state. Hydrating anyway would REPLACE the whole state with
// fresh JSON.parse objects, busting every object-reference cache in the
// projection layer (projection cache, v-memo) and forcing a full-thread
// re-render — the ~240ms microtask stall observed on 56MB threads. We only
// hydrate when the snapshot contains something the event stream cannot
// derive: unseen events, changed approval requests / queue / user items, or a
// different thread-level status.
function shouldHydrateSnapshot(
  current: CoreAppSnapshot,
  incoming: CoreAppSnapshot,
  receivedEventIds: Set<string>,
): boolean {
  if (incoming.thread_id !== current.thread_id) return true
  const incomingSeen = [
    ...(incoming.core?.seen_event_ids ?? []),
    ...(incoming.seen_event_ids ?? []),
  ]
  if (incomingSeen.some((id) => !receivedEventIds.has(id))) return true
  if (snapshotRequestsChanged(current, incoming)) return true
  if (snapshotQueueChanged(current, incoming)) return true
  if (String(current.status ?? '') !== String(incoming.status ?? '')) return true
  if (String(current.core?.status ?? '') !== String(incoming.core?.status ?? '')) return true
  if (snapshotItemsChanged(current, incoming)) return true
  // The event-derived core.items can diverge from the canonical snapshot
  // (dropped/reordered events, pre-snapshot windows).  Compare item content
  // fingerprints so a divergence forces a hydrate instead of being skipped
  // forever (audit 16 S2 — the missing comparison kept truncated turns
  // un-healable).
  if (snapshotCoreItemsChanged(current, incoming)) return true
  return false
}

/**
 * Adopt resolved request states from a snapshot the version guard rejected.
 *
 * Approval resolution is monotonic: an open card never becomes open again.
 * The version guard exists to stop content rollback, not to preserve a stale
 * "open" card after the runtime already answered it. Keeping this merge
 * narrow means a stale snapshot can clear a card without replacing the rest
 * of the thread.
 */
export function mergeResolvedRequestStates(
  current: CoreAppSnapshot,
  incoming: CoreAppSnapshot,
): CoreAppSnapshot | null {
  const incomingRequests = {
    ...(incoming.core?.requests ?? {}),
    ...(incoming.requests ?? {}),
  }
  if (Object.keys(incomingRequests).length === 0) return null
  const currentCore = current.core ?? emptyCoreSnapshot(current.thread_id)
  const coreRequests = { ...(currentCore.requests ?? {}) }
  const topRequests = { ...(current.requests ?? {}) }
  const resolvedIds = new Set<string>()
  let changed = false
  for (const [requestId, request] of Object.entries(incomingRequests)) {
    const existing = coreRequests[requestId] ?? topRequests[requestId]
    // Never invent a request from a stale snapshot, and never reopen one.
    if (!existing) continue
    if (!isResolvedRequestStatus(request.status)) continue
    // user:“修”+(旧快照确认结束时同步移除池中卡片，包括已合并结束状态的残留。)
    const resolved = isResolvedRequestStatus(existing.status) ? existing : { ...existing, ...request }
    for (const id of [requestId, resolved.request_id, resolved.interaction_id, resolved.tool_call_id]) {
      if (typeof id === 'string' && id) resolvedIds.add(id)
    }
    if (isResolvedRequestStatus(existing.status)) continue
    const merged = { ...existing, ...request }
    if (coreRequests[requestId]) coreRequests[requestId] = merged
    if (topRequests[requestId]) topRequests[requestId] = merged
    changed = true
  }
  const prunePool = (pool: CoreAppInteraction[] | undefined): CoreAppInteraction[] | undefined => {
    if (!pool) return pool
    const remaining = pool.filter(card => ![card.interaction_id, card.request_id, card.tool_call_id]
      .some(id => Boolean(id) && resolvedIds.has(String(id))))
    if (remaining.length === pool.length) return pool
    changed = true
    return remaining
  }
  const interactions = prunePool(current.interactions)
  const decisions = prunePool(current.decisions)
  const coreInteractions = prunePool(currentCore.interactions)
  const coreDecisions = prunePool(currentCore.decisions)
  if (!changed) return null
  return {
    ...current,
    requests: topRequests,
    ...(interactions !== undefined ? { interactions } : {}),
    ...(decisions !== undefined ? { decisions } : {}),
    core: {
      ...currentCore,
      requests: coreRequests,
      ...(coreInteractions !== undefined ? { interactions: coreInteractions } : {}),
      ...(coreDecisions !== undefined ? { decisions: coreDecisions } : {}),
    },
  }
}

function isResolvedRequestStatus(status: unknown): boolean {
  const value = String(status ?? '')
  return Boolean(value) && !['open', 'pending', 'waiting', 'processing', 'deferred'].includes(value)
}

// Approval request states (status/decision/guidance) are derived during
// projection and have no event path — the request cards depend on them.
function snapshotRequestsChanged(current: CoreAppSnapshot, incoming: CoreAppSnapshot): boolean {
  const merged = (snapshot: CoreAppSnapshot): Map<string, { status: string; decision: string; guidance: string }> => {
    const map = new Map<string, { status: string; decision: string; guidance: string }>()
    const collect = (src: Record<string, CoreAppRequestState> | undefined) => {
      for (const request of Object.values(src ?? {})) {
        if (!request || typeof request.request_id !== 'string') continue
        map.set(request.request_id, {
          status: String(request.status ?? ''),
          decision: String(request.decision ?? ''),
          guidance: String(request.guidance ?? ''),
        })
      }
    }
    collect(snapshot.core?.requests)
    collect(snapshot.requests)
    return map
  }
  const a = merged(current)
  const b = merged(incoming)
  if (a.size !== b.size) return true
  for (const [id, fields] of a) {
    const other = b.get(id)
    if (!other || other.status !== fields.status || other.decision !== fields.decision || other.guidance !== fields.guidance) {
      return true
    }
  }
  return false
}

// Snapshots reconcile the queue after reconnects or missed notifications.
function snapshotQueueChanged(current: CoreAppSnapshot, incoming: CoreAppSnapshot): boolean {
  const a = current.queue ?? []
  const b = incoming.queue ?? []
  if (a.length !== b.length) return true
  for (let index = 0; index < a.length; index += 1) {
    const x = a[index]
    const y = b[index]
    if (!x || !y) return true
    if (x.queue_item_id !== y.queue_item_id) return true
    if (String(x.status ?? '') !== String(y.status ?? '')) return true
    if (String(x.mode ?? '') !== String(y.mode ?? '')) return true
    if (JSON.stringify(x.input ?? null) !== JSON.stringify(y.input ?? null)) return true
  }
  return false
}

// Top-level items (user messages created via item/started + snapshots).
function snapshotItemsChanged(current: CoreAppSnapshot, incoming: CoreAppSnapshot): boolean {
  const a = current.items ?? {}
  const b = incoming.items ?? {}
  const aIds = Object.keys(a)
  const bIds = Object.keys(b)
  if (aIds.length !== bIds.length) return true
  for (const id of aIds) {
    const x = a[id]
    const y = b[id]
    if (!x || !y) return true
    if (String(x.status ?? '') !== String(y.status ?? '')) return true
    if (String(x.content ?? '') !== String(y.content ?? '')) return true
  }
  return false
}

// Content fingerprint of the runtime core.items.  The event-derived state
// applies deltas incrementally while snapshots carry canonical full content;
// if the two diverge (e.g. events were dropped before the first snapshot),
// the divergence must force a hydrate — the old check only compared the
// top-level ``items``, never ``core.items`` (audit 16 S2).
function snapshotCoreItemsChanged(current: CoreAppSnapshot, incoming: CoreAppSnapshot): boolean {
  const a = current.core?.items ?? {}
  const b = incoming.core?.items ?? {}
  const aIds = Object.keys(a)
  const bIds = Object.keys(b)
  if (aIds.length !== bIds.length) return true
  for (const id of aIds) {
    const x = a[id] as { content?: unknown; status?: unknown; turn_id?: unknown } | undefined
    const y = b[id] as { content?: unknown; status?: unknown; turn_id?: unknown } | undefined
    if (!x || !y) return true
    if (String(x.content ?? '') !== String(y.content ?? '')) return true
    if (String(x.status ?? '') !== String(y.status ?? '')) return true
    if (String(x.turn_id ?? '') !== String(y.turn_id ?? '')) return true
  }
  return false
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value && typeof value === 'object' && !Array.isArray(value))
}

function withExpectedRevision(
  params: Record<string, unknown>,
  revision: number,
): Record<string, unknown> {
  if (Object.prototype.hasOwnProperty.call(params, 'expected_revision')
    || Object.prototype.hasOwnProperty.call(params, 'expectedRevision')) {
    return params
  }
  return {
    ...params,
    expected_revision: revision,
  }
}

function isRevisionConflict(error: unknown): boolean {
  if (error instanceof TransportRpcError) {
    if (error.code === 'REVISION_CONFLICT') return true
    // IPC hosts may preserve the server message without its structured data.
    return (isRecord(error.data) && error.data.code === 'REVISION_CONFLICT')
      || error.message.includes('Revision conflict; refresh the session')
  }
  if (!isRecord(error)) return false
  if (error.code === 'REVISION_CONFLICT') return true
  const data = isRecord(error.data) ? error.data : undefined
  return data?.code === 'REVISION_CONFLICT'
}

const SUM_USAGE_FIELDS = [
  'input_tokens',
  'output_tokens',
  'total_tokens',
  'cached_tokens',
  'cache_creation_tokens',
  'llm_calls',
] as const

const CONTEXT_METRIC_FIELDS = new Set([
  // user:“右侧的那个卡片实时显示的应该是 context window 的数值”+(后端同时给出数值与来源)。
  'context_measurement_source',
  'estimated_prompt_tokens',
  'estimatedPromptTokens',
  // The provider's own count for the last request it received; carried next to
  // the estimate so the resource panel can say which one it is showing.
  'context_usage_prompt_tokens',
  'contextUsagePromptTokens',
  'context_tokens',
  'contextTokens',
  'context_window_tokens',
  'contextWindowTokens',
  'context_compaction_trigger_tokens',
  'contextCompactionTriggerTokens',
  'trigger_tokens',
  'triggerTokens',
  'context_compacted',
  'contextCompacted',
  'context_compaction_status',
  'context_tokens_before_compaction',
  'context_tokens_after_compaction',
  'context_messages_before_compaction',
  'context_messages_after_compaction',
  'steps_total',
  'model_id',
])

function isContextMetrics(value: Record<string, unknown>): boolean {
  return [...CONTEXT_METRIC_FIELDS].some((key) => key in value)
}

function numericField(value: unknown): number | undefined {
  if (typeof value === 'number' && Number.isFinite(value)) return value
  if (typeof value === 'string' && value.trim() !== '') {
    const parsed = Number(value)
    if (Number.isFinite(parsed)) return parsed
  }
  return undefined
}

// A turn emits one usage event per model call (multi-step tool turns emit
// several).  Sum the per-call counters instead of letting the last event
// overwrite earlier ones, and recompute the turn-level cache hit rate.
function mergeUsageMetrics(
  prev: Record<string, unknown> | undefined,
  next: Record<string, unknown>,
): Record<string, unknown> {
  if (!prev) return { ...next }
  const merged: Record<string, unknown> = { ...prev, ...next }
  let cachedTokens: number | undefined
  for (const field of SUM_USAGE_FIELDS) {
    const a = numericField(prev[field])
    const b = numericField(next[field])
    if (a === undefined && b === undefined) continue
    const sum = (a ?? 0) + (b ?? 0)
    merged[field] = sum
    if (field === 'cached_tokens') cachedTokens = sum
  }
  const cacheInput = (numericField(prev.cache_reported_input_tokens) ?? (numericField(prev.cached_tokens) !== undefined ? numericField(prev.input_tokens) ?? 0 : 0))
    + (numericField(next.cached_tokens) !== undefined ? numericField(next.input_tokens) ?? 0 : 0)
  if (cacheInput > 0 && cachedTokens !== undefined) {
    merged.cache_reported_input_tokens = cacheInput
    merged.cache_hit_rate = Math.min(1, cachedTokens / cacheInput)
  } else {
    delete merged.cache_hit_rate
  }
  const durationA = numericField(prev.duration_ms)
  const durationB = numericField(next.duration_ms)
  if (durationA !== undefined || durationB !== undefined) {
    merged.duration_ms = Math.max(durationA ?? 0, durationB ?? 0)
  }
  const reported = prev.usage_available === true || next.usage_available === true
  merged.usage_available = reported
  merged.usage_status = reported ? 'reported' : 'missing'
  merged.usage_source = String(next.usage_source || prev.usage_source || 'provider')
  return merged
}

function isCoreAppThreadStatus(value: unknown): value is CoreAppThreadStatus {
  return value === 'idle'
    || value === 'running'
    || value === 'waiting'
    // A paused turn is a status of its own. Without it here the live pause
    // event fell back to the previous status, the composer kept believing the
    // turn was running, and its 3 s stop-grace timer force-reset the turn the
    // user had just paused (2026-10-14).
    || value === 'paused'
    || value === 'completed'
    || value === 'failed'
    || value === 'cancelled'
}

/** Turn statuses that mean "this turn is over"; mirrored from the server's
 * `snapshot/__init__.py` TERMINAL_STATUSES. */
function isTerminalThreadStatus(value: unknown): value is CoreAppThreadStatus {
  return value === 'completed' || value === 'failed' || value === 'cancelled'
}

function isTerminalItemStatus(status: unknown): boolean {
  return status === 'completed' || status === 'failed' || status === 'cancelled' || status === 'skipped'
}

function isCoreAppSnapshot(value: unknown): value is CoreAppSnapshot {
  return Boolean(value)
    && typeof value === 'object'
    && typeof (value as { thread_id?: unknown }).thread_id === 'string'
    && typeof (value as { snapshot_seq?: unknown }).snapshot_seq === 'number'
}
