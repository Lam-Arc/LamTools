import { setTimeout as delay } from 'node:timers/promises'
import { describe, expect, it, vi } from 'vitest'
import {
  CoreSessionStateStore,
  applyCoreAppEvent,
  createCoreAppServerRuntimeController,
  createCoreAppServerRuntimeState,
  createCoreWorkbenchProjectionCache,
  hydrateSnapshot,
  selectChatMessages,
  selectCoreWorkbenchMessages,
  type CoreAppServerRuntimeClient,
  type CoreAppEvent,
  type CoreAppSnapshot,
  type CoreSyncChangeNotification,
} from '../src/appServer'
import { TransportRpcError } from '../src/transport'
import { mergeCoreNewestSnapshot } from '../src/appServer/store'
import { pendingKey, pendingWritesFor, rememberPendingWrite, settlePendingWrite } from '../src/appServer/pendingWrites'

describe('core appServer runtime store', () => {
  it.each(['userMessage', 'systemMessage'])('does not mistake a repeated %s anchor for a contiguous turn', type => {
    const page = (first: number, last: number, explicitBounds: boolean): CoreAppSnapshot => {
      const entries = Array.from({ length: last - first + 1 }, (_, i) => ({
        item_id: 'part-' + (i + first), seq: i + first, turn_id: 'long',
      }))
      return {
        ...snapshot(1, 'running'),
        items: { u: { item_id: 'u', type, seq: 1, turn_id: 'long' } }, item_order: ['u'],
        core: { ...snapshot(1, 'running').core!, items: Object.fromEntries(entries.map(item => [item.item_id, item])),
          item_order: entries.map(item => item.item_id) },
        history_page: {
          char_limit: 100000, character_count: 96000, item_count: entries.length + 1, total_items: 20,
          has_more: first > 2, next_before_item_id: first > 2 ? entries[0].item_id : null,
          next_before_seq: first > 2 ? first : null,
          ...(explicitBounds ? { page_min_seq: first > 2 ? first : 1, page_max_seq: last } : {}),
        },
      }
    }
    for (const bounds of [false, true]) {
      const newest = page(13, 20, bounds)
      for (const older of [page(2, 5, bounds), page(5, 5, bounds)]) {
        const merged = mergeCoreNewestSnapshot(older, newest)
        expect(merged.history_page).toEqual(newest.history_page)
        expect(merged.item_order).toEqual(['u'])
        expect(merged.core?.item_order).toContain('part-5')
      }
      expect(mergeCoreNewestSnapshot(page(2, 13, bounds), newest).history_page?.has_more).toBe(false)
      expect(mergeCoreNewestSnapshot(page(5, 13, bounds), newest).history_page?.next_before_seq).toBe(5)
    }
  })

  it('keeps the older history cursor when a newest notification overlaps loaded history', () => {
    const page = (first: number, last: number): CoreAppSnapshot => {
      const base = snapshot(1, 'running')
      const items: NonNullable<NonNullable<CoreAppSnapshot['core']>['items']> = {}
      const order = Array.from({ length: last - first + 1 }, (_, index) => `item-${first + index}`)
      for (let index = first; index <= last; index++) {
        items[`item-${index}`] = { item_id: `item-${index}`, seq: index }
      }
      return {
        ...base,
        history_page: { char_limit: 100, character_count: 0, item_count: order.length, total_items: 50,
          has_more: true, next_before_item_id: order[0], next_before_seq: first },
        core: { ...base.core!, items, item_order: order },
      }
    }
    const merged = mergeCoreNewestSnapshot(page(1, 30), page(22, 31))
    expect(merged.history_page?.next_before_seq).toBe(1)
    expect(merged.history_page?.next_before_item_id).toBe('item-1')
    expect(merged.core?.item_order).toHaveLength(31)
    // An old cache with no more history says nothing about a later gap.
    const complete = page(1, 10)
    complete.history_page!.has_more = false
    expect(mergeCoreNewestSnapshot(complete, page(8, 17)).history_page?.has_more).toBe(false)
    const distant = page(41, 50)
    expect(mergeCoreNewestSnapshot(complete, distant).history_page).toEqual(distant.history_page)
    expect(mergeCoreNewestSnapshot(page(5, 10), distant).history_page).toEqual(distant.history_page)
  })

  it.each([
    { firstFrame: true, ids: ['e1', 'e2'], deltas: ['A', 'B'] },
    { firstFrame: false, ids: ['e1', 'e1', 'e2'], deltas: ['A', 'A', 'B'] },
    { firstFrame: false, ids: ['e1', 'e2'], deltas: ['A', 'A'] },
  ])('deduplicates individual stream chunks while preserving distinct ids: $ids', async ({ firstFrame, ids, deltas }) => {
    const runtime = createCoreAppServerRuntimeState()
    const frames: Array<() => void> = []
    let onEvent: ((event: CoreAppEvent) => void) | undefined
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: (callbacks) => {
        onEvent = callbacks.onEvent
        return fakeClient(async (method) => method === 'thread/resume' ? { snapshot: snapshot(1, 'running') } : {})
      },
      scheduleFrame: (callback) => frames.push(callback),
    })
    await controller.connect('thread-1')
    if (firstFrame) {
      onEvent?.(runItemDelta('e1', 'A'))
      frames.shift()!()
    }
    ids.forEach((id, index) => onEvent?.(runItemDelta(id, deltas[index])))
    frames.shift()!()
    expect(runtime.state?.core?.items?.['response-1']?.content).toBe(deltas[1] === 'A' && ids.length === 2 ? 'AA' : 'AB')
  })

  it('keeps a live delta after an older persisted replay in the same frame', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const frames: Array<() => void> = []
    let onEvent: ((event: CoreAppEvent) => void) | undefined
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: callbacks => {
        onEvent = callbacks.onEvent
        return fakeClient(async method => method === 'thread/resume' ? { snapshot: snapshot(1, 'running') } : {})
      },
      scheduleFrame: callback => frames.push(callback),
    })
    await controller.connect('thread-1')
    onEvent?.(runItemEvent('e1', 2, 2, 'A'))
    frames.shift()!()
    onEvent?.(runItemEvent('e3', 3, 3, 'C'))
    frames.shift()!()
    onEvent?.(runItemEvent('e1', 2, 2, 'A'))
    onEvent?.(runItemDelta('e2', 'B'))
    frames.shift()!()
    expect(runtime.state?.core?.items?.['response-1']?.content).toBe('ACB')
  })

  it('preserves a status change between consecutive stream chunks', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const frames: Array<() => void> = []
    let onEvent: ((event: CoreAppEvent) => void) | undefined
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: callbacks => {
        onEvent = callbacks.onEvent
        return fakeClient(async method => method === 'thread/resume' ? { snapshot: snapshot(1, 'running') } : {})
      },
      scheduleFrame: callback => frames.push(callback),
    })
    await controller.connect('thread-1')
    onEvent?.(runItemDelta('e1', 'A'))
    const final = runItemDelta('e2', 'B')
    onEvent?.({ ...final, payload: { ...final.payload, status: 'completed' } })
    frames.shift()!()
    expect(runtime.state?.core?.items?.['response-1']?.content).toBe('AB')
    expect(runtime.state?.core?.items?.['response-1']?.status).toBe('completed')
  })

  it.each([false, true])('updates the submitted question without rebuilding existing messages (paged: %s)', async (paged) => {
    const runtime = createCoreAppServerRuntimeState()
    let pushSnapshot!: (value: CoreAppSnapshot) => void
    const initial = versionedSnapshot(8, 'running', 8)
    const core = initial.core!
    core.items = {
      'old-answer': { item_id: 'old-answer', turn_id: 'old-turn', seq: 2, status: 'completed', payload: { type: 'agentMessage', content: 'Existing answer' } },
      question: { item_id: 'question', turn_id: 'turn-1', seq: 8, status: 'waiting', payload: { type: 'questionGroup', question_group_id: 'group-1', questions: [{ id: 'choice', title: 'Continue?' }] } },
    }
    core.item_order = ['old-answer', 'question']
    core.turns = {
      'old-turn': { turn_id: 'old-turn', status: 'completed', items: ['old-answer'], context_metrics: { total_tokens: 20 } },
      'turn-1': { turn_id: 'turn-1', status: 'waiting', items: ['question'] },
    }
    const updated = structuredClone(initial)
    updated.snapshot_seq = 10
    updated.seen_event_ids = ['answer-accepted']
    if (paged) updated.history_page = {
      char_limit: 4000, character_count: 120, item_count: 2, total_items: 2, has_more: false,
    }
    updated.core!.items!.question.status = 'completed'
    updated.core!.items!.question.payload!.closed_reason = 'user_message'
    updated.core!.turns!['turn-1'].status = 'running'
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: callbacks => {
        pushSnapshot = callbacks.onSnapshot
        return fakeClient(async (method) => {
          if (method === 'thread/resume') return { snapshot: initial }
          if (method === 'turn/steer') pushSnapshot(updated)
          return { applied: true }
        })
      },
    })
    await controller.connect('thread-1')
    const cache = createCoreWorkbenchProjectionCache()
    const before = selectCoreWorkbenchMessages(runtime.state!, { active: true }, cache)

    await controller.steerTurn('thread-1', 'turn-1', 'Continue', 'question-answer')

    const after = selectCoreWorkbenchMessages(runtime.state!, { active: true }, cache)
    expect(after.map(message => message.id)).toEqual(before.map(message => message.id))
    expect(after[0]).toBe(before[0])
    expect(after[1]?.parts).toContainEqual(expect.objectContaining({
      id: 'question', status: 'completed', metadata: expect.objectContaining({ closed_reason: 'user_message' }),
    }))
  })

  it('keeps finalized text from a pushed snapshot when a queued stream fragment arrives', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const frames: Array<() => void> = []
    let receive!: (event: CoreAppEvent) => void
    let pushSnapshot!: (value: CoreAppSnapshot) => void
    const initial = versionedSnapshot(8, 'running', 8)
    const updated = versionedSnapshot(10, 'running', 10)
    updated.core!.turns = { 'turn-1': { turn_id: 'turn-1', status: 'running', items: ['response-1'] } }
    updated.core!.items = {
      'response-1': { item_id: 'response-1', turn_id: 'turn-1', seq: 9, status: 'completed', content: 'Existing answer', payload: { type: 'agentMessage', content: 'Existing answer' } },
    }
    updated.core!.item_order = ['response-1']
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: callbacks => {
        receive = callbacks.onEvent
        pushSnapshot = callbacks.onSnapshot
        return fakeClient(async method => method === 'thread/resume' ? { snapshot: initial } : {})
      },
      scheduleFrame: callback => frames.push(callback),
    })
    await controller.connect('thread-1')
    receive(runItemDelta('queued-stream', 'Existing answer'))
    pushSnapshot(updated)
    frames.shift()?.()

    expect(runtime.state?.core?.items?.['response-1']).toMatchObject({ content: 'Existing answer', status: 'completed' })

    const next = runItemDelta('next-stream', 'Next answer')
    receive({ ...next, item_id: 'response-2', payload: { ...next.payload, item_id: 'response-2' } })
    frames.shift()?.()
    expect(runtime.state?.core?.items?.['response-2']?.content).toBe('Next answer')
  })

  it('backfills missing event 4 before applying event 5 and drains all replay pages', async () => {
    const runtime = createCoreAppServerRuntimeState()
    let receive!: (event: CoreAppEvent) => void
    const frames: Array<() => void> = []
    const four = { ...runItemEvent('event-4', 4, 4, 'four'), transient: false }
    const five = { ...runItemEvent('event-5', 5, 5, 'five'), transient: false }
    const request = vi.fn(async (method: string, params: Record<string, unknown>) => {
      if (method !== 'thread/resume') return {}
      if (params.include_snapshot !== false) return { snapshot: versionedSnapshot(3, 'running', 3) }
      if (params.last_seen_seq === 3) return { events: [four], has_more: true, next_after_seq: 4 }
      return { events: [five], has_more: false, next_after_seq: 5 }
    })
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: callbacks => {
        receive = callbacks.onEvent
        return fakeClient(request)
      },
      scheduleFrame: callback => frames.push(callback),
      recoverSequenceGaps: () => true,
    })
    await controller.connect('thread-1')
    receive(five)
    frames.shift()?.()
    expect(runtime.state?.snapshot_seq).toBe(3)
    await vi.waitFor(() => expect(runtime.state?.snapshot_seq).toBe(5))
    expect(runtime.state?.core?.items?.['response-1']?.content).toBe('fourfive')
    expect(request.mock.calls.filter(([, params]) => params.include_snapshot === false).map(([, params]) => params.last_seen_seq)).toEqual([3, 4])
  })

  it('shows remote streaming, guidance, queue and completion in order without a snapshot', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const frames: Array<() => void> = []
    let onEvent: ((event: CoreAppEvent) => void) | undefined
    let onSyncChange: ((change: CoreSyncChangeNotification) => void) | undefined
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: callbacks => {
        onEvent = callbacks.onEvent
        onSyncChange = callbacks.onSyncChange
        return fakeClient(async method => method === 'thread/resume'
          ? { snapshot: versionedSnapshot(1, 'running', 1) }
          : {})
      },
      scheduleFrame: callback => frames.push(callback),
    })
    await controller.connect('thread-1')

    onEvent?.(runItemDelta('stream-a', 'First '))
    onEvent?.(runItemDelta('stream-b', 'chunk'))
    frames.shift()?.()
    expect(runtime.state?.core?.items?.['response-1']?.content).toBe('First chunk')

    const guideId = 'turn-1:user:guide:fixture'
    const guide = runItemEvent('guidance', 2, 2, '')
    onSyncChange?.({ thread_id: 'thread-1', revision: 2 })
    onEvent?.({
      ...guide,
      item_id: guideId,
      payload: {
        ...guide.payload,
        item_id: guideId,
        status: 'completed',
        payload: { type: 'userMessage', status: 'completed', content: [{ type: 'text', text: 'Guide' }] },
      },
    })
    onSyncChange?.({ thread_id: 'thread-1', revision: 3 })
    onEvent?.({
      ...queueEvent('queue/itemAccepted', 'q1', { input: [{ type: 'text', text: 'Next' }] }, 3),
      revision: 3,
    })
    frames.shift()?.()

    expect(selectChatMessages(runtime.state!).flatMap(message => message.parts))
      .toContainEqual(expect.objectContaining({ item_id: guideId, type: 'guidance', content: 'Guide' }))
    expect(runtime.state?.queue?.map(item => item.queue_item_id)).toEqual(['q1'])
    expect(runtime.state?.snapshot_seq).toBe(3)

    onSyncChange?.({ thread_id: 'thread-1', revision: 4 })
    onEvent?.({ ...runStatusEvent('completed', 'completed'), seq: 4, revision: 4 })
    frames.shift()?.()
    expect(runtime.state?.status).toBe('completed')
    expect(runtime.state?.core?.turns?.['turn-1']?.status).toBe('completed')
    expect(runtime.state?.snapshot_seq).toBe(4)
  })

  it('checks saved writes on reopen without resending them', async () => {
    const threadId = 'thread-1'
    const now = Date.now()
    for (const id of ['old-sent', 'old-unconfirmed']) rememberPendingWrite({
      key: pendingKey(threadId, id), threadId, clientMessageId: id,
      method: 'turn/start', createdAt: now, expiresAt: now + 60_000,
    })
    const received: CoreAppEvent = { event_id: 'receipt', seq: 1, thread_id: threadId,
      method: 'turn/accepted', client_message_id: 'old-sent', created_at: '', payload: {} }
    const request = vi.fn(async (method: string, _params: Record<string, unknown>) => {
      if (method === 'thread/writeReceipts') return { events: [received] }
      if (method === 'thread/resume') return { snapshot: snapshot(2, 'completed') }
      return {}
    })
    const onResponseEvent = vi.fn()
    const runtime = createCoreAppServerRuntimeState()
    const controller = createCoreAppServerRuntimeController(runtime, { onResponseEvent, createClient: () => fakeClient(request) })
    try {
      await controller.connect(threadId)
      await vi.waitFor(() => expect(onResponseEvent).toHaveBeenCalledWith(received))
      expect(request).toHaveBeenCalledWith('thread/writeReceipts', {
        thread_id: threadId, client_message_ids: ['old-sent', 'old-unconfirmed'],
      }, expect.any(Number))
      expect(request.mock.calls.some(([method]) => method === 'turn/start')).toBe(false)
      expect(pendingWritesFor(threadId).map(write => write.clientMessageId)).toEqual(['old-unconfirmed'])
    } finally {
      controller.disconnect()
      for (const id of ['old-sent', 'old-unconfirmed']) settlePendingWrite(pendingKey(threadId, id))
    }
  })

  it('refreshes a stale historical edit without automatically retrying it', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const request = vi.fn(async (method: string, _params: Record<string, unknown>) => {
      if (method === 'thread/resume') return { snapshot: snapshot(2, 'completed') }
      if (method === 'thread/read') return { snapshot: versionedSnapshot(9, 'completed', 9) }
      if (method === 'turn/replace') throw new TransportRpcError(-32600, 'Revision conflict', { code: 'REVISION_CONFLICT' })
      return {}
    })
    const controller = createCoreAppServerRuntimeController(runtime, { createClient: () => fakeClient(request) })
    await controller.connect('thread-1')
    await expect(controller.startTurn('thread-1', 'edited', undefined, {
      replace_turn_id: 'old', expected_revision: 1,
    }, 'conflict-edit')).rejects.toThrow()
    expect(request.mock.calls.filter(([method]) => method === 'turn/replace')).toEqual([
      ['turn/replace', expect.objectContaining({ expected_revision: 1 }), expect.any(Number)],
    ])
    expect(runtime.state?.snapshot_seq).toBe(9)
  })

  // user:“及优化速度/逻辑”+(桌面发送携带闲时派发选项，队列编辑被拒时提示未保存)。
  it('requests desktop queue wake-up and surfaces an edit refused after dispatch', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const request = vi.fn(async (method: string, _params: Record<string, unknown>) => {
      if (method === 'thread/resume') return { snapshot: snapshot(1, 'completed') }
      if (method === 'queue/update') return { applied: false, reason: 'queue_item_unavailable', events: [] }
      return {}
    })
    const controller = createCoreAppServerRuntimeController(runtime, { createClient: () => fakeClient(request) })
    await controller.connect('thread-1')
    await controller.queueInput('thread-1', 'late text', {}, 'queue-request')
    expect(request).toHaveBeenCalledWith('queue/create', expect.objectContaining({ dispatch_if_idle: true }), expect.any(Number))
    await expect(controller.updateQueueInput('thread-1', 'sent-item', 'edited')).rejects.toThrow('修改未保存')
  })

  // user:“全做”+(编辑提交后重载原会话并接受更低的对话游标，迟到的回执不影响当前会话)。
  it('reloads a committed replacement once and never reloads a different selected thread', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const reads: string[] = []
    let onEvent: ((event: CoreAppEvent) => void) | undefined
    const rollback: CoreAppEvent = { event_id: 'rollback-1', thread_id: 'thread-1', seq: 2,
      method: 'session/rollback', created_at: '', payload: { snapshot_required: true } }
    const accepted: CoreAppEvent = { event_id: 'accept-1', thread_id: 'thread-1', seq: 3,
      method: 'turn/accepted', turn_id: 'replacement', created_at: '', payload: { rollback_event_id: 'rollback-1' } }
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: callbacks => {
        onEvent = callbacks.onEvent
        return fakeClient(async (method, params) => {
          if (method === 'turn/replace') return { events: [rollback, accepted] }
          if (method === 'thread/read') {
            reads.push(String(params.thread_id))
            return { snapshot: snapshot(3, 'running') }
          }
          if (method === 'thread/resume') return { snapshot: {
            ...snapshot(reads.length ? 3 : 99, 'running'), thread_id: params.thread_id,
          } }
          return {}
        })
      },
    })
    await controller.connect('thread-1')
    expect(runtime.state?.snapshot_seq).toBe(99)
    await controller.startTurn('thread-1', 'changed', undefined, { replace_turn_id: 'old', expected_revision: 0 }, 'edit-request')
    await vi.waitFor(() => expect(runtime.state?.snapshot_seq).toBe(3))
    onEvent?.(rollback)
    expect(reads).toEqual(['thread-1'])
    await controller.switchThread('thread-2')
    onEvent?.(accepted)
    expect(runtime.state?.thread_id).toBe('thread-2')
    expect(reads).toEqual(['thread-1'])
  })

  it('acknowledges a queue replay without recreating its deleted item', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const accepted: CoreAppEvent = {
      event_id: 'queue-accept', thread_id: 'thread-1', item_id: 'deleted-item', seq: 2,
      method: 'queue/itemAccepted', created_at: '', client_message_id: 'queue-request',
      payload: { queue_item_id: 'deleted-item', input: [{ type: 'text', text: 'old' }] },
    }
    const onResponseEvent = vi.fn()
    const controller = createCoreAppServerRuntimeController(runtime, {
      onResponseEvent,
      createClient: () => fakeClient(async (method) => {
        if (method === 'queue/create') return { queue_item: null, accepted: true, replayed: true, events: [accepted] }
        if (method === 'thread/resume') return { snapshot: snapshot(1, 'completed') }
        return {}
      }),
    })
    await controller.connect('thread-1')
    await controller.queueInput('thread-1', 'old', {}, 'queue-request')
    expect(onResponseEvent).toHaveBeenCalledWith(accepted)
    expect(runtime.state?.queue || []).toEqual([])
  })

  it('recognizes a persisted guidance receipt without changing old guidance outcomes', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: () => fakeClient(async (method, params) => {
        if (method !== 'turn/steer') return {}
        const events = params.client_message_id === 'durable'
          ? [{ method: 'turn/steered', payload: { guidance_id: 'durable' } }]
          : []
        return { applied: true, events }
      }),
    })
    await controller.connect('thread-1')
    expect((await controller.steerTurn('thread-1', 'turn-1', 'first', 'durable')).serverOwnsRecovery).toBe(true)
    expect((await controller.steerTurn('thread-1', 'turn-1', 'second', 'legacy')).serverOwnsRecovery).toBeUndefined()
  })

  it('explicit Resume reopens the same turn while preserving completed items', () => {
    const initial = snapshot(2, 'cancelled')
    initial.turns = { 'turn-1': { turn_id: 'turn-1', status: 'cancelled', items: ['complete'] } }
    initial.core!.turns = { 'turn-1': { turn_id: 'turn-1', status: 'cancelled', items: ['complete'] } }
    initial.core!.items = {
      complete: { item_id: 'complete', type: 'message', status: 'completed', content: 'kept' },
      partial: { item_id: 'partial', type: 'message', status: 'cancelled', content: 'incomplete' },
    }
    const next = applyCoreAppEvent(initial, {
      event_id: 'resume-1', seq: 3, thread_id: 'thread-1', turn_id: 'turn-1',
      method: 'turn/started', created_at: '', payload: { resumed: true, status: 'running', run_id: 'execution-2' },
    })
    expect(Object.keys(next.turns!)).toEqual(['turn-1'])
    expect(next.turns!['turn-1'].status).toBe('running')
    expect(next.core!.turns!['turn-1'].status).toBe('running')
    expect(next.core!.items!.complete.content).toBe('kept')
    expect(next.core!.items!.complete.status).toBe('completed')
    expect(next.core!.items!.partial.status).toBe('cancelled')
  })

  it('preserves custom snapshot fields through hydrate and history-page merge', async () => {
    interface ExtendedSnapshot extends CoreAppSnapshot {
      extension: { owner: string }
    }
    const initial: ExtendedSnapshot = {
      ...snapshot(2, 'completed'),
      extension: { owner: 'mobile' },
      history_page: {
        char_limit: 200_000,
        character_count: 20,
        item_count: 1,
        total_items: 2,
        has_more: true,
        next_before_seq: 2,
      },
    }
    const hydrated = hydrateSnapshot(initial)
    const owner: string = hydrated.extension.owner
    expect(owner).toBe('mobile')

    const runtime = createCoreAppServerRuntimeState<ExtendedSnapshot>()
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: () => fakeClient(async (method) => method === 'thread/resume'
        ? { snapshot: initial }
        : {}),
    })
    await controller.connect('thread-1')
    const olderPage: ExtendedSnapshot = {
      ...initial,
      extension: { owner: 'older-page' },
      core: {
        ...initial.core!,
        items: {
          'older-item': { item_id: 'older-item', seq: 1, type: 'message', content: 'older' },
        },
        item_order: ['older-item'],
      },
      history_page: {
        char_limit: 200_000,
        character_count: 10,
        item_count: 1,
        total_items: 2,
        has_more: false,
        next_before_seq: null,
      },
    }
    expect(controller.mergeSnapshotPage(olderPage)).toBe(true)
    expect(runtime.state?.extension.owner).toBe('mobile')
    expect(runtime.state?.core?.items?.['older-item']?.content).toBe('older')
  })

  it('applies native run-item deltas in order with one render-frame flush', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const frames: Array<() => void> = []
    let onEvent: ((event: CoreAppEvent) => void) | undefined
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: (callbacks) => {
        onEvent = callbacks.onEvent
        return fakeClient(async (method) => method === 'thread/resume'
          ? { snapshot: snapshot(1, 'running') }
          : {})
      },
      scheduleFrame: (callback) => frames.push(callback),
    })
    await controller.connect('thread-1')

    onEvent?.(runItemDelta('delta-1', 'hel'))
    onEvent?.(runItemDelta('delta-2', 'lo'))

    expect(frames).toHaveLength(1)
    expect(runtime.state?.core?.items?.['response-1']).toBeUndefined()
    frames[0]()
    expect(runtime.state?.core?.items?.['response-1']?.content).toBe('hello')
  })

  it('applies a run-item turn terminal state without requiring an item id', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const frames: Array<() => void> = []
    let onEvent: ((event: CoreAppEvent) => void) | undefined
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: (callbacks) => {
        onEvent = callbacks.onEvent
        return fakeClient(async (method) => method === 'thread/resume'
          ? { snapshot: snapshot(1, 'running') }
          : {})
      },
      scheduleFrame: (callback) => frames.push(callback),
    })
    await controller.connect('thread-1')

    onEvent?.(runStatusEvent('done-1', 'completed', undefined, 12_300))
    frames[0]()

    expect(runtime.state?.core?.turns?.['turn-1']?.status).toBe('completed')
    expect(runtime.state?.core?.turns?.['turn-1']?.duration_ms).toBe(12_300)
    expect(runtime.state?.core?.status).toBe('completed')
  })

  it('reports a rejected guide as an outcome instead of pretending it was accepted', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: () => fakeClient(async (method) => {
        if (method === 'thread/resume') return { snapshot: snapshot(1, 'running') }
        if (method === 'turn/steer') return { applied: false, reason: 'run_not_active' }
        return {}
      }),
      scheduleFrame: () => undefined,
    })
    await controller.connect('thread-1')

    // 后端拒绝是"成功响应 + applied:false + reason"，不是错误：调用方据此落队列，
    // 界面不会谎称"引导已发送"。
    const outcome = await controller.steerTurn('thread-1', 'turn-1', '改成蓝色')
    expect(outcome.applied).toBe(false)
    expect(outcome.queued).toBe(false)
    expect(outcome.reason).toBe('run_not_active')
    expect(outcome.message).toBe('这一轮已经结束，引导没有生效')
  })

  it('marks a refused steer the runtime already queued so it is not queued twice', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: () => fakeClient(async (method) => {
        if (method === 'thread/resume') return { snapshot: snapshot(1, 'running') }
        if (method === 'turn/steer') {
          return { applied: false, queued: true, reason: 'native_turn_cannot_steer_live' }
        }
        return {}
      }),
      scheduleFrame: () => undefined,
    })
    await controller.connect('thread-1')

    const outcome = await controller.steerTurn('thread-1', 'turn-1', '改成蓝色')
    expect(outcome.applied).toBe(false)
    expect(outcome.queued).toBe(true)
  })

  it('reports a steer the runtime turned into a new turn instead of faking guidance', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: () => fakeClient(async (method) => {
        if (method === 'thread/resume') return { snapshot: snapshot(1, 'running') }
        if (method === 'turn/steer') {
          return {
            applied: false,
            submitted: true,
            queued: false,
            turn_id: 'turn-2',
            reason: 'run_not_active',
          }
        }
        return {}
      }),
      scheduleFrame: () => undefined,
    })
    await controller.connect('thread-1')

    // user:“引导在结束边界之后被接收：原回合结束，创建一条真实用户消息并开启新回合”
    // +(这段文字已经是新回合里的用户消息：界面既不能报"引导没有生效"，也不能报"已排队")。
    const outcome = await controller.steerTurn('thread-1', 'turn-1', '继续写')
    expect(outcome.applied).toBe(false)
    expect(outcome.submitted).toBe(true)
    expect(outcome.queued).toBe(false)
    expect(outcome.turnId).toBe('turn-2')
    expect(outcome.message).toBe('')
  })

  it('does not let an older snapshot or event roll a terminal turn back to running', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const frames: Array<() => void> = []
    let onEvent: ((event: CoreAppEvent) => void) | undefined
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: (callbacks) => {
        onEvent = callbacks.onEvent
        return fakeClient(async (method) => method === 'thread/resume'
          ? { snapshot: versionedSnapshot(1, 'running', 1) }
          : {})
      },
      scheduleFrame: (callback) => frames.push(callback),
    })
    await controller.connect('thread-1')

    onEvent?.({ ...runStatusEvent('terminal-ordered', 'completed'), revision: 3, seq: 3 })
    onEvent?.({ ...runStatusEvent('stale-running', 'running'), revision: 2, seq: 2 })
    frames[0]()

    expect(runtime.state?.core?.status).toBe('completed')
    expect(runtime.state?.revision).toBe(3)

    controller.hydrate(versionedSnapshot(2, 'running', 2))
    expect(runtime.state?.core?.status).toBe('completed')
    expect(runtime.state?.revision).toBe(3)
  })

  it('applies a terminal event even when its persisted revision is stale', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const frames: Array<() => void> = []
    let onEvent: ((event: CoreAppEvent) => void) | undefined
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: (callbacks) => {
        onEvent = callbacks.onEvent
        return fakeClient(async (method) => method === 'thread/resume'
          ? { snapshot: versionedSnapshot(8, 'running', 13) }
          : {})
      },
      scheduleFrame: (callback) => frames.push(callback),
    })
    await controller.connect('thread-1')

    // A raced live projection can stamp the final event with an older
    // revision than a later stream item. The terminal event still closes the
    // turn and must not be discarded by the CAS guard.
    onEvent?.({ ...runStatusEvent('terminal-stale-revision', 'completed'), seq: 9, revision: 10 })
    frames[0]()

    expect(runtime.state?.core?.status).toBe('completed')
    expect(runtime.state?.core?.turns?.['turn-1']?.status).toBe('completed')
    expect(runtime.state?.revision).toBe(13)
  })

  it('keeps the newer live turn running after switching away and replaying an older terminal event', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const current = versionedSnapshot(20, 'running', 20)
    current.turns = {
      'turn-1': { turn_id: 'turn-1', status: 'completed', items: [] },
      'turn-2': { turn_id: 'turn-2', status: 'running', items: [] },
    }
    current.core!.turns = {
      'turn-1': { turn_id: 'turn-1', status: 'completed', items: [] },
      'turn-2': { turn_id: 'turn-2', status: 'running', items: ['current-text'] },
    }
    current.core!.items = {
      'current-text': {
        item_id: 'current-text', turn_id: 'turn-2', seq: 19,
        kind: 'message', status: 'completed', content: '正在检查',
        payload: { type: 'agentMessage', content: '正在检查', final_response: false, has_tool_calls: true },
      },
    }
    current.core!.item_order = ['current-text']
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: () => fakeClient(async (method, params) => {
        if (method !== 'thread/resume') return {}
        if (params.thread_id === 'thread-2') return { snapshot: { ...snapshot(1, 'idle'), thread_id: 'thread-2' } }
        return {
          snapshot: current,
          events: [{ ...runStatusEvent('old-terminal-replay', 'completed'), seq: 10, revision: 10 }],
        }
      }),
    })

    await controller.connect('thread-1')
    await controller.switchThread('thread-2')
    await controller.switchThread('thread-1')

    expect(runtime.state?.core?.status).toBe('running')
    expect(runtime.state?.core?.turns?.['turn-2']?.status).toBe('running')
    const live = selectCoreWorkbenchMessages(runtime.state!, { active: true }).find(message => message.id === 'assistant:turn-2')
    expect(live?.metadata?.live).toBe(true)
    expect(live?.content).toBe('')
    expect(live?.processParts?.map(part => part.id)).toContain('current-text')
    expect(live?.answerPart).toBeNull()
  })

  it('refreshes and retries turn/start once with the same idempotency key', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const calls: Array<{ method: string; params: Record<string, unknown> }> = []
    let turnAttempts = 0
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: () => fakeClient(async (method, params) => {
        calls.push({ method, params })
        if (method === 'thread/resume') return { snapshot: versionedSnapshot(1, 'completed', 1) }
        if (method === 'thread/read') return { snapshot: versionedSnapshot(2, 'completed', 2) }
        if (method === 'turn/start' && turnAttempts++ === 0) {
          throw new TransportRpcError('REVISION_CONFLICT', 'stale', { code: 'REVISION_CONFLICT' })
        }
        return {}
      }),
    })
    await controller.connect('thread-1')
    await controller.startTurn('thread-1', 'hello')

    const turnCalls = calls.filter((call) => call.method === 'turn/start')
    expect(turnCalls).toHaveLength(2)
    expect(turnCalls.map((call) => call.params.expected_revision)).toEqual([1, 2])
    expect(turnCalls[0].params.client_message_id).toBe(turnCalls[1].params.client_message_id)
  })

  it('advances the tracked revision from sync/change so the next command sends a fresh expected_revision', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const calls: Array<{ method: string; params: Record<string, unknown> }> = []
    const syncChangeSink: { current: ((change: { thread_id?: string; revision?: number }) => void) | null } = {
      current: null,
    }
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: ({ onSyncChange }) => {
        syncChangeSink.current = onSyncChange ?? null
        return fakeClient(async (method, params) => {
          calls.push({ method, params })
          if (method === 'thread/resume') return { snapshot: versionedSnapshot(1, 'completed', 10) }
          return {}
        })
      },
    })
    await controller.connect('thread-1')
    expect(runtime.state?.revision).toBe(10)

    // Persisted run-item notifications carry no revision; the journal
    // sync/change notification is what keeps the CAS token current mid-turn.
    syncChangeSink.current?.({ thread_id: 'thread-1', revision: 42 })
    expect(runtime.state?.revision).toBe(42)

    await controller.executeCommand('thread-1', 'compact')
    const commandCalls = calls.filter((call) => call.method === 'command.execute')
    expect(commandCalls).toHaveLength(1)
    expect(commandCalls[0].params.expected_revision).toBe(42)
  })

  it('refreshes and retries command.execute once after a revision conflict', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const calls: Array<{ method: string; params: Record<string, unknown> }> = []
    let commandAttempts = 0
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: () => fakeClient(async (method, params) => {
        calls.push({ method, params })
        if (method === 'thread/resume') return { snapshot: versionedSnapshot(1, 'completed', 1) }
        if (method === 'thread/read') return { snapshot: versionedSnapshot(2, 'completed', 2) }
        if (method === 'command.execute' && commandAttempts++ === 0) {
          throw new TransportRpcError('REVISION_CONFLICT', 'stale', { code: 'REVISION_CONFLICT' })
        }
        return {}
      }),
    })
    await controller.connect('thread-1')
    await controller.executeCommand('thread-1', 'compact')

    const commandCalls = calls.filter((call) => call.method === 'command.execute')
    expect(commandCalls).toHaveLength(2)
    expect(commandCalls.map((call) => call.params.expected_revision)).toEqual([1, 2])
  })

  it('aggregates multiple usage events of one turn instead of overwriting', async () => {
    // A multi-step tool turn emits one usage event per model call; the last
    // event must not clobber earlier per-call counters, and the turn-level
    // cache hit rate is recomputed from the summed totals.
    const runtime = createCoreAppServerRuntimeState()
    const frames: Array<() => void> = []
    let onEvent: ((event: CoreAppEvent) => void) | undefined
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: (callbacks) => {
        onEvent = callbacks.onEvent
        return fakeClient(async (method) => method === 'thread/resume'
          ? { snapshot: snapshot(1, 'running') }
          : {})
      },
      scheduleFrame: (callback) => frames.push(callback),
    })
    await controller.connect('thread-1')

    onEvent?.(runUsageEvent('usage-1', {
      input_tokens: 1000,
      output_tokens: 50,
      total_tokens: 1050,
      cached_tokens: 800,
      cache_hit_rate: 0.8,
      llm_calls: 1,
    }))
    onEvent?.(runUsageEvent('usage-2', {
      input_tokens: 2000,
      output_tokens: 100,
      total_tokens: 2100,
      cached_tokens: 100,
      cache_hit_rate: 0.05,
      llm_calls: 1,
    }))
    frames[0]()

    expect(runtime.state?.core?.turns?.['turn-1']?.usage).toMatchObject({
      input_tokens: 3000,
      output_tokens: 150,
      total_tokens: 3150,
      cached_tokens: 900,
      llm_calls: 2,
      cache_hit_rate: 0.3,
    })
  })

  it('stores replace-flagged metrics as context without aggregating turn usage', async () => {
    // `runtime.metrics` items (`replace: true`) carry session-cumulative
    // context state (steps_total), not per-call usage deltas — merging them
    // would inflate llm_calls to a quadratic sum and wipe token accumulations.
    const runtime = createCoreAppServerRuntimeState()
    const frames: Array<() => void> = []
    let onEvent: ((event: CoreAppEvent) => void) | undefined
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: (callbacks) => {
        onEvent = callbacks.onEvent
        return fakeClient(async (method) => method === 'thread/resume'
          ? { snapshot: snapshot(1, 'running') }
          : {})
      },
      scheduleFrame: (callback) => frames.push(callback),
    })
    await controller.connect('thread-1')

    onEvent?.(runUsageEvent('usage-1', {
      input_tokens: 1000,
      output_tokens: 50,
      total_tokens: 1050,
      llm_calls: 1,
    }))
    onEvent?.(runMetricsEvent('metrics-1', {
      steps_total: 1,
      context_window_tokens: 128_000,
    }))
    onEvent?.(runUsageEvent('usage-2', {
      input_tokens: 2000,
      output_tokens: 100,
      total_tokens: 2100,
      llm_calls: 1,
    }))
    frames[0]()

    expect(runtime.state?.core?.turns?.['turn-1']?.usage).toMatchObject({
      input_tokens: 3000,
      output_tokens: 150,
      total_tokens: 3150,
      llm_calls: 2,
    })
    expect(runtime.state?.core?.turns?.['turn-1']?.usage).not.toHaveProperty('steps_total')
    expect(runtime.state?.core?.turns?.['turn-1']?.context_metrics).toEqual({
      steps_total: 1,
      context_window_tokens: 128_000,
    })
  })

  it('keeps terminal runtime metrics out of provider usage', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const frames: Array<() => void> = []
    let onEvent: ((event: CoreAppEvent) => void) | undefined
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: (callbacks) => {
        onEvent = callbacks.onEvent
        return fakeClient(async (method) => method === 'thread/resume'
          ? { snapshot: snapshot(1, 'running') }
          : {})
      },
      scheduleFrame: (callback) => frames.push(callback),
    })
    await controller.connect('thread-1')

    onEvent?.(runUsageEvent('usage-1', {
      input_tokens: 100,
      output_tokens: 10,
      total_tokens: 110,
      llm_calls: 1,
      usage_available: true,
    }))
    onEvent?.(runStatusEvent('done-1', 'completed', {
      estimated_prompt_tokens: 6_925,
      context_window_tokens: 50_000,
      steps_total: 1,
    }))
    frames[0]()

    expect(runtime.state?.core?.turns?.['turn-1']?.usage).toMatchObject({
      input_tokens: 100,
      output_tokens: 10,
      total_tokens: 110,
      llm_calls: 1,
    })
    expect(runtime.state?.core?.turns?.['turn-1']?.usage).not.toHaveProperty('estimated_prompt_tokens')
    expect(runtime.state?.core?.turns?.['turn-1']?.context_metrics).toMatchObject({
      estimated_prompt_tokens: 6_925,
      context_window_tokens: 50_000,
    })
  })

  it('uses response snapshots as the authoritative frontend state', () => {
    const runtime = createCoreAppServerRuntimeState()
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: () => fakeClient(),
    })

    controller.applyResponse({ snapshot: snapshot(3, 'idle') })

    expect(runtime.state?.snapshot_seq).toBe(3)
    expect(runtime.state?.status).toBe('idle')
  })

  it('applies response events after hydrating a response snapshot', () => {
    const runtime = createCoreAppServerRuntimeState()
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: () => fakeClient(),
    })

    // The event is newer than the hydrating snapshot (seq 4 > 3): it carries a
    // fact the snapshot cannot contain yet, so it must still be applied.
    controller.applyResponse({
      snapshot: snapshot(3, 'running'),
      events: [{ ...runStatusEvent('terminal-1', 'completed'), seq: 4 }],
    })

    expect(runtime.state?.snapshot_seq).toBe(4)
    expect(runtime.state?.core?.status).toBe('completed')
    expect(runtime.state?.core?.seen_event_ids).toContain('terminal-1')
  })

  it('never re-applies journal catch-up events the resume snapshot already covers', () => {
    const runtime = createCoreAppServerRuntimeState()
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: () => fakeClient(),
    })
    // Resume pages the conversation down to the newest turn (snapshot_seq 100)
    // while last_seen_seq 0 re-delivers the journal from the beginning. The
    // paged-out turn below lives at seq 1-3 — the snapshot already reflects
    // it; re-applying it used to materialize the turn as an orphan assistant
    // card appended to the bottom of the thread on every restart.
    const paged = snapshot(100, 'cancelled')
    const core = paged.core!
    core.turns!['turn-new'] = {
      turn_id: 'turn-new',
      status: 'cancelled',
      items: ['turn-new:terminal'],
    }
    core.items!['turn-new:terminal'] = {
      item_id: 'turn-new:terminal',
      turn_id: 'turn-new',
      kind: 'status',
      status: 'cancelled',
      seq: 100,
      payload: { type: 'turn', status: 'cancelled', raw_end_reason: 'user_interrupt', message: '已中断。' },
    }
    core.item_order = ['turn-new:terminal']

    const catchUpEvent = (eventId: string, seq: number, kind: string, status: string, payload: Record<string, unknown>): CoreAppEvent => ({
      event_id: eventId,
      thread_id: 'thread-1',
      seq,
      method: 'core/runItem',
      created_at: '2026-10-11T00:00:00Z',
      turn_id: 'turn-old',
      payload: {
        event_id: eventId,
        thread_id: 'thread-1',
        turn_id: 'turn-old',
        kind,
        status,
        payload,
      },
    })
    controller.applyResponse({
      snapshot: paged,
      events: [
        catchUpEvent('old-1', 1, 'status', 'running', { type: 'turn', status: 'running' }),
        catchUpEvent('old-2', 2, 'tool_call', 'running', { type: 'dynamicToolCall', tool_name: 'run_command' }),
        catchUpEvent('old-3', 3, 'status', 'cancelled', { type: 'turn', status: 'cancelled', raw_end_reason: 'unexpected_shutdown', message: '已中断。' }),
      ],
    })

    const messages = selectChatMessages(runtime.state!)
    expect(messages.some(message => String(message.id).includes('turn-old'))).toBe(false)
    expect(runtime.state?.core?.turns?.['turn-old']).toBeUndefined()
  })

  it('transports text, structured input items, and command operations', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const calls: Array<{ method: string; params: Record<string, unknown>; timeoutMs?: number }> = []
    runtime.client = fakeClient(async (method, params, timeoutMs) => {
      calls.push({ method, params, timeoutMs })
      if (method === 'command.catalog') return {
        commands: [{ name: 'compact', action: 'run_action', kind: 'action', accepts_args: false }],
      }
      if (method === 'command.execute') return { result: { status: 'compacted' }, snapshot: snapshot(2, 'idle') }
      if (method === 'queue/guide') return { applied: true, reason: '', snapshot: snapshot(3, 'running') }
      return { snapshot: snapshot(1, 'running') }
    })
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: () => fakeClient(),
    })

    await controller.startTurn('thread-1', [
      { type: 'text', text: '请 ' },
      { type: 'skill', name: 'reviewer', source_text: '/reviewer' },
    ])
    const commands = await controller.listCommands('E:\\LamTools')
    const result = await controller.executeCommand('thread-1', 'compact', 'E:\\LamTools', '创建发布计划')
    const guided = await controller.guideQueueInput('thread-1', 'turn-1', 'queue-1', 'updated guidance')

    expect(calls[0].method).toBe('turn/start')
    expect(calls[0].params.input).toEqual([
      { type: 'text', text: '请 ' },
      { type: 'skill', name: 'reviewer', source_text: '/reviewer' },
    ])
    expect(commands).toEqual([{ name: 'compact', action: 'run_action', kind: 'action', accepts_args: false }])
    expect(result).toEqual({ status: 'compacted' })
    expect(calls[2]).toEqual({
      method: 'command.execute',
      timeoutMs: 30 * 60_000,
      params: {
        thread_id: 'thread-1',
        command: 'compact',
        arguments: '创建发布计划',
        work_root: 'E:\\LamTools',
        expected_revision: 0,
      },
    })
    expect(guided).toEqual({ applied: true, reason: '' })
    expect(calls[3]).toMatchObject({
      method: 'queue/guide',
      params: {
        thread_id: 'thread-1',
        turn_id: 'turn-1',
        queue_item_id: 'queue-1',
        client_message_id: 'queue-guide:queue-1',
        text: 'updated guidance',
      },
    })
    expect(runtime.state?.snapshot_seq).toBe(3)
  })

  it('responds through the explicit approval operation with the logical request id', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const calls: Array<{ method: string; params: Record<string, unknown> }> = []
    runtime.client = fakeClient(async (method, params) => {
      calls.push({ method, params })
      return { snapshot: snapshot(4, 'running') }
    })
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: () => fakeClient(),
    })

    await controller.respondApproval('functions.write_file:0', 'approve_once', '')

    expect(calls).toEqual([
      {
        method: 'approval/respond',
        // thread_id is sent explicitly since P0-3 (backend binds approval
        // responses to the subscribed thread).
        params: {
          thread_id: runtime.activeThreadId,
          request_id: 'functions.write_file:0',
          decision: 'approve_once',
          guidance: '',
          expected_revision: 0,
        },
      },
    ])
    expect(runtime.state?.snapshot_seq).toBe(4)
  })

  it('interrupts without requesting a potentially large thread snapshot', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const calls: Array<{ method: string; params: Record<string, unknown> }> = []
    runtime.client = fakeClient(async (method, params) => {
      calls.push({ method, params })
      return { events: [] }
    })
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: () => fakeClient(),
    })

    await controller.interruptTurn('thread-large', 'turn-active')

    expect(calls).toEqual([{
      method: 'turn/interrupt',
      params: {
        thread_id: 'thread-large',
        turn_id: 'turn-active',
        include_snapshot: false,
        expected_revision: 0,
      },
    }])
  })

  it('force-resets a stuck turn with a fresh snapshot applied', async () => {
    // Audit 21 S2: the force-reset escape hatch had zero coverage. It must
    // send turn/force_reset (with include_snapshot) and apply the returned
    // snapshot to the runtime state.
    const runtime = createCoreAppServerRuntimeState()
    const calls: Array<{ method: string; params: Record<string, unknown> }> = []
    runtime.client = fakeClient(async (method, params) => {
      calls.push({ method, params })
      return { snapshot: snapshot(7, 'idle') }
    })
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: () => fakeClient(),
    })

    await controller.forceResetTurn('thread-stuck', 'turn-stuck')

    expect(calls).toEqual([{
      method: 'turn/force_reset',
      params: {
        thread_id: 'thread-stuck',
        turn_id: 'turn-stuck',
        include_snapshot: true,
        expected_revision: 0,
      },
    }])
    expect(runtime.state?.core?.status).toBe('idle')
    expect(runtime.state?.snapshot_seq).toBe(7)
  })

  it('reconnects after socket close and resumes from last snapshot sequence', async () => {
    const runtime = createCoreAppServerRuntimeState<CoreAppSnapshot, ReconnectingClient>()
    ReconnectingClient.instances = []
    ReconnectingClient.requests = []
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: ({ onSnapshot, onConnectionState }) => new ReconnectingClient(onSnapshot, onConnectionState),
      reconnectBaseMs: 25,
      reconnectMaxMs: 2_000,
    })

    await controller.connect('thread-1')
    expect(runtime.state?.snapshot_seq).toBe(8)

    ReconnectingClient.instances[0].close()
    await delay(80)

    expect(ReconnectingClient.instances.length).toBeGreaterThanOrEqual(2)
    const resumes = ReconnectingClient.requests.filter((request) => request.method === 'thread/resume')
    expect(resumes).toHaveLength(2)
    expect(resumes[1].params.last_seen_seq).toBe(8)
    expect(runtime.state?.snapshot_seq).toBe(12)
  })

  it('skips hydrating a snapshot that carries nothing new', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: () => fakeClient(),
    })

    const initial = snapshot(1, 'running')
    initial.seen_event_ids = ['e1']
    controller.hydrate(initial)
    expect(runtime.state?.snapshot_seq).toBe(1)

    // Newer seq, but every event is already seen and no derived state
    // (requests / queue / status / items) differs — the state must NOT be
    // replaced (that would bust projection caches and force a full re-render).
    const redundant = snapshot(5, 'running')
    redundant.seen_event_ids = ['e1']
    controller.hydrate(redundant)
    expect(runtime.state?.snapshot_seq).toBe(1)
  })

  it('advances the revision in place when only the CAS revision is newer', async () => {
    // 内容与已收事件都一样、只有 revision 更新（例如远端改了队列）：必须只推进
    // 版本号，不能把整批 item 换成新对象——item 身份是投影缓存的键
    // （2026-09-25 审计 P2）。
    const runtime = createCoreAppServerRuntimeState()
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: () => fakeClient(),
    })

    const initial = snapshot(1, 'running')
    initial.seen_event_ids = ['e1']
    initial.revision = 3
    controller.hydrate(initial)
    const itemsBefore = runtime.state?.core?.items

    const redundant = snapshot(1, 'running')
    redundant.seen_event_ids = ['e1']
    redundant.revision = 4
    controller.hydrate(redundant)

    expect(runtime.state?.revision).toBe(4)
    expect(runtime.state?.core?.items).toBe(itemsBefore)
  })

  it('hydrates when the snapshot contains events not seen on the wire', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: () => fakeClient(),
    })

    const initial = snapshot(1, 'running')
    initial.seen_event_ids = ['e1']
    controller.hydrate(initial)

    const missed = snapshot(5, 'running')
    missed.seen_event_ids = ['e1', 'e2']
    controller.hydrate(missed)
    expect(runtime.state?.snapshot_seq).toBe(5)
  })

  it('skips a snapshot whose events were all received on the wire mid-session', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const frames: Array<() => void> = []
    let onEvent: ((event: CoreAppEvent) => void) | undefined
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: (callbacks) => {
        onEvent = callbacks.onEvent
        return fakeClient(async (method) => method === 'thread/resume'
          ? { snapshot: snapshot(1, 'running') }
          : {})
      },
      scheduleFrame: (callback) => frames.push(callback),
    })
    await controller.connect('thread-1')

    onEvent?.(runItemDelta('wire-1', 'hel'))

    const redundant = snapshot(5, 'running')
    redundant.seen_event_ids = ['wire-1']
    controller.hydrate(redundant)
    expect(runtime.state?.snapshot_seq).toBe(1)
  })

  it('hydrates when approval request states changed', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: () => fakeClient(),
    })

    const initial = snapshot(1, 'running')
    initial.seen_event_ids = ['e1']
    controller.hydrate(initial)

    const withDecision = snapshot(5, 'running')
    withDecision.seen_event_ids = ['e1']
    withDecision.requests = {
      'functions.write_file:0': {
        request_id: 'functions.write_file:0',
        status: 'resolved',
        decision: 'approve_once',
      },
    }
    controller.hydrate(withDecision)
    expect(runtime.state?.snapshot_seq).toBe(5)
    expect(runtime.state?.requests?.['functions.write_file:0']?.status).toBe('resolved')
  })

  it('merges tool_result artifacts from the runItem top level into chat parts', async () => {
    // RunItemEvent serializes artifacts OUTSIDE payload (run_item.py to_dict);
    // the store must merge value.artifacts so image cards render from the
    // event stream without waiting for the turn-boundary snapshot.
    const runtime = createCoreAppServerRuntimeState()
    const frames: Array<() => void> = []
    let onEvent: ((event: CoreAppEvent) => void) | undefined
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: (callbacks) => {
        onEvent = callbacks.onEvent
        return fakeClient(async (method) => method === 'thread/resume'
          ? { snapshot: snapshot(1, 'running') }
          : {})
      },
      scheduleFrame: (callback) => frames.push(callback),
    })
    await controller.connect('thread-1')

    onEvent?.(runItemToolResult('tr-1', 'img-1'))
    frames[0]()

    // Artifacts merged into the snapshot-level core artifacts map.
    expect(runtime.state?.core?.artifacts?.['art-1']?.uri).toBe('.lam/artifacts/images/x.png')

    // Chat parts carry artifacts (image preview rendering prerequisite).
    const messages = selectChatMessages(runtime.state!)
    // CoreAppItem's index signature types artifacts as unknown; cast to the
    // artifact-array shape for the predicate and the assertions below.
    const part = messages
      .flatMap((message) => message.parts)
      .find((p) => (p.artifacts as Array<Record<string, unknown>> | undefined)?.length) as
      | { artifacts?: Array<Record<string, unknown>> }
      | undefined
    expect(part?.artifacts).toHaveLength(1)
    expect(part?.artifacts?.[0]?.kind).toBe('image')
    expect(part?.artifacts?.[0]?.artifact_id).toBe('art-1')
  })

  it('keeps unregistered final message file references from the live event', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const frames: Array<() => void> = []
    let onEvent: ((event: CoreAppEvent) => void) | undefined
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: (callbacks) => {
        onEvent = callbacks.onEvent
        return fakeClient(async (method) => method === 'thread/resume'
          ? { snapshot: snapshot(1, 'running') }
          : {})
      },
      scheduleFrame: (callback) => frames.push(callback),
    })
    await controller.connect('thread-1')
    const artifact = {
      kind: 'file_change', name: 'report 成果.zip', path: 'C:/exports/report 成果.zip',
      uri: 'C:/exports/report 成果.zip', role: 'reference', availability: 'reference',
    }
    onEvent?.({
      event_id: 'final-file', thread_id: 'thread-1', seq: 2,
      method: 'core/runItem', created_at: '2026-07-15T00:00:01Z',
      turn_id: 'turn-1', item_id: 'turn-1:response-0:text',
      payload: {
        event_id: 'final-file', thread_id: 'thread-1',
        turn_id: 'turn-1', item_id: 'turn-1:response-0:text',
        kind: 'message', status: 'completed',
        payload: { type: 'agentMessage', content: 'File ready: @"C:/exports/report 成果.zip"', final_response: true, has_tool_calls: false },
        artifacts: [artifact],
      },
    } as CoreAppEvent)
    frames[0]()
    const parts = selectChatMessages(runtime.state!).flatMap((message) => message.parts)
    expect(parts.flatMap((part) => part.artifacts ?? [])).toContainEqual(artifact)
  })

  it('keeps a terminal failure explanation and closes the leftovers', async () => {
    // 2026-10-10：内存不足把会话打断在"写终态"这一步，界面就一直停在运行中。
    // 服务端把失败原因放在终态项的 payload 里，实时路径也必须留下它，而且必须
    // 把悬挂的工具项收掉——否则用户看到的永远是"正在创建文件…"。
    const runtime = createCoreAppServerRuntimeState()
    const frames: Array<() => void> = []
    let onEvent: ((event: CoreAppEvent) => void) | undefined
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: (callbacks) => {
        onEvent = callbacks.onEvent
        return fakeClient(async (method) => method === 'thread/resume'
          ? { snapshot: snapshot(1, 'running') }
          : {})
      },
      scheduleFrame: (callback) => frames.push(callback),
    })
    await controller.connect('thread-1')

    // A tool call left mid-flight when the machine ran out of memory.
    onEvent?.({
      event_id: 'tool-running',
      thread_id: 'thread-1',
      seq: 2,
      method: 'core/runItem',
      created_at: '2026-07-15T00:00:01Z',
      turn_id: 'turn-1',
      item_id: 'turn-1:tool:write_file',
      payload: {
        event_id: 'tool-running',
        thread_id: 'thread-1',
        turn_id: 'turn-1',
        item_id: 'turn-1:tool:write_file',
        kind: 'tool_call',
        status: 'running',
        payload: { type: 'dynamicToolCall', tool_name: 'write_file' },
      },
    } as CoreAppEvent)
    frames[0]()

    const explanation = '本机内存不足，本轮已中断。可用内存（物理内存 + 页面文件）大于 4 GB 时 Sunday 会自动继续。'
    onEvent?.({
      event_id: 'oom-terminal',
      thread_id: 'thread-1',
      seq: 3,
      method: 'core/runItem',
      created_at: '2026-07-15T00:00:02Z',
      turn_id: 'turn-1',
      item_id: 'turn-1:terminal',
      payload: {
        event_id: 'oom-terminal',
        thread_id: 'thread-1',
        turn_id: 'turn-1',
        item_id: 'turn-1:terminal',
        kind: 'status',
        status: 'failed',
        payload: {
          type: 'turn',
          status: 'failed',
          raw_end_reason: 'host_memory_exhausted',
          message: explanation,
        },
      },
    } as CoreAppEvent)
    frames[1]()

    // The turn is terminal, the terminal item carries the reason…
    expect(runtime.state?.core?.turns?.['turn-1']?.status).toBe('failed')
    const terminal = runtime.state?.core?.items?.['turn-1:terminal']
    expect(terminal?.status).toBe('failed')
    expect(terminal?.payload?.raw_end_reason).toBe('host_memory_exhausted')
    expect(terminal?.payload?.message).toBe(explanation)
    expect(runtime.state?.core?.turns?.['turn-1']?.items).toContain('turn-1:terminal')
    // …and nothing is left claiming to be running.
    expect(runtime.state?.core?.items?.['turn-1:tool:write_file']?.status).toBe('failed')

    // What the failure banner reads: a status part in error state whose
    // payload keeps the explanation.
    // What MessageView's failure banner reads: the workbench projection turns
    // the terminal item into a status part in error state, and the explanation
    // reaches the part's own text (terminalErrorText reads detail/content).
    const parts = selectCoreWorkbenchMessages(runtime.state!).flatMap((message) => message.parts ?? [])
    const banner = parts.find((part) => part.partType === 'status' && part.status === 'error')
    expect(banner).toBeDefined()
    expect(String(banner?.detail || banner?.content || '')).toContain('内存不足')
    expect(String(banner?.detail || banner?.content || '')).toContain('4 GB')
  })

  it('does not itemize the final reply of a cleanly finished turn as a status row', async () => {
    // A completed turn's terminal event carries the same fields as a failed
    // one (`raw_end_reason`, plus the final reply text as `message`). The
    // server projection only stores the terminal explanation item for
    // failed/cancelled/error endings; the live path must match, or every
    // clean finish grows a stray "status" row holding the whole reply.
    const runtime = createCoreAppServerRuntimeState()
    const frames: Array<() => void> = []
    let onEvent: ((event: CoreAppEvent) => void) | undefined
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: (callbacks) => {
        onEvent = callbacks.onEvent
        return fakeClient(async (method) => method === 'thread/resume'
          ? { snapshot: snapshot(1, 'running') }
          : {})
      },
      scheduleFrame: (callback) => frames.push(callback),
    })
    await controller.connect('thread-1')

    const reply = '收工。这一轮把"跳切"那个问题解决掉了，账目如下。'
    onEvent?.({
      event_id: 'final-message',
      thread_id: 'thread-1',
      seq: 2,
      method: 'core/runItem',
      created_at: '2026-07-15T00:00:01Z',
      turn_id: 'turn-1',
      item_id: 'turn-1:response-1:text',
      payload: {
        event_id: 'final-message',
        thread_id: 'thread-1',
        turn_id: 'turn-1',
        item_id: 'turn-1:response-1:text',
        kind: 'message',
        status: 'completed',
        payload: {
          type: 'agentMessage',
          content: reply,
          final_response: true,
          has_tool_calls: false,
        },
      },
    } as CoreAppEvent)
    frames[0]()

    onEvent?.({
      event_id: 'clean-terminal',
      thread_id: 'thread-1',
      seq: 3,
      method: 'core/runItem',
      created_at: '2026-07-15T00:00:02Z',
      turn_id: 'turn-1',
      item_id: 'turn-1:terminal',
      payload: {
        event_id: 'clean-terminal',
        thread_id: 'thread-1',
        turn_id: 'turn-1',
        item_id: 'turn-1:terminal',
        kind: 'status',
        status: 'completed',
        payload: {
          type: 'turn',
          status: 'completed',
          raw_end_reason: 'completed',
          message: reply,
        },
      },
    } as CoreAppEvent)
    frames[1]()

    expect(runtime.state?.core?.turns?.['turn-1']?.status).toBe('completed')
    expect(runtime.state?.core?.items?.['turn-1:terminal']).toBeUndefined()
    expect(runtime.state?.core?.turns?.['turn-1']?.items).not.toContain('turn-1:terminal')
    // The reply itself stays an ordinary message item.
    expect(runtime.state?.core?.items?.['turn-1:response-1:text']?.content).toBe(reply)
  })

  it('anchors incremental items on the envelope seq for chronological interleaving', async () => {
    // Mid-turn queue guide messages must interleave between runtime items; the
    // store saves the envelope seq (thread-global) — NOT the batch-relative
    // payload seq — so the selector can order them chronologically.
    const runtime = createCoreAppServerRuntimeState()
    const frames: Array<() => void> = []
    let onEvent: ((event: CoreAppEvent) => void) | undefined
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: (callbacks) => {
        onEvent = callbacks.onEvent
        return fakeClient(async (method) => method === 'thread/resume'
          ? { snapshot: snapshot(1, 'running') }
          : {})
      },
      scheduleFrame: (callback) => frames.push(callback),
    })
    await controller.connect('thread-1')

    onEvent?.({
      event_id: 'guide-event-1',
      thread_id: 'thread-1',
      seq: 42,
      method: 'item/started',
      created_at: '2026-07-15T00:00:03Z',
      item_id: 'turn-1:user:guide:q1',
      turn_id: 'turn-1',
      payload: {
        type: 'userMessage',
        content: [{ type: 'text', text: '先做调研' }],
        // Deliberately misleading batch-relative seq — must NOT win.
        seq: 0,
      },
    })
    onEvent?.({
      event_id: 'delta-1',
      thread_id: 'thread-1',
      seq: 43,
      method: 'core/runItem',
      created_at: '2026-07-15T00:00:00Z',
      transient: true,
      item_id: 'response-1',
      turn_id: 'turn-1',
      payload: {
        event_id: 'delta-1',
        thread_id: 'thread-1',
        item_id: 'response-1',
        turn_id: 'turn-1',
        kind: 'message',
        status: 'running',
        payload: {
          type: 'agentMessage',
          delta: 'hel',
          // Deliberately misleading batch-relative seq — must NOT become the
          // item's ordering anchor (snapshot_store overrides it with the
          // envelope seq for the same reason).
          seq: 0,
        },
      },
    })
    frames[0]()

    expect(runtime.state?.items?.['turn-1:user:guide:q1']?.seq).toBe(42)
    expect(runtime.state?.core?.items?.['response-1']?.seq).toBe(43)
    // The batch-relative payload seq stays in the payload; the envelope seq
    // is what the selector's chronological interleaving reads.
    expect(runtime.state?.core?.items?.['response-1']?.payload?.seq).toBe(0)
  })

  it('ignores transient envelope seq=0 so stream deltas never sort above the user message', async () => {
    // Transient stream deltas (default_agent `_persist_core_event_live`) are
    // published with seq=0 (no persisted anchor). A 0 anchor would sort the
    // item BEFORE every outer userMessage (0 < any real seq) — the observed
    // "assistant streaming above my message" bug.
    const runtime = createCoreAppServerRuntimeState()
    const frames: Array<() => void> = []
    let onEvent: ((event: CoreAppEvent) => void) | undefined
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: (callbacks) => {
        onEvent = callbacks.onEvent
        return fakeClient(async (method) => method === 'thread/resume'
          ? { snapshot: snapshot(1, 'running') }
          : {})
      },
      scheduleFrame: (callback) => frames.push(callback),
    })
    await controller.connect('thread-1')

    // 1) First event for a new item is a transient delta (seq=0) — must NOT
    //    anchor the item at 0.
    onEvent?.({
      event_id: 'stream-1', thread_id: 'thread-1', seq: 0, method: 'core/runItem',
      created_at: '2026-07-15T00:00:00Z', transient: true, item_id: 'response-2', turn_id: 'turn-1',
      payload: {
        event_id: 'stream-1', thread_id: 'thread-1', item_id: 'response-2', turn_id: 'turn-1',
        kind: 'message', status: 'running',
        payload: { type: 'agentMessage', delta: 'hi' },
      },
    })
    frames[0]()
    expect(runtime.state?.core?.items?.['response-2']?.seq).toBeUndefined()

    // 2) A later real (persisted) event anchors it with the global seq.
    onEvent?.({
      event_id: 'stream-2', thread_id: 'thread-1', seq: 50, method: 'core/runItem',
      created_at: '2026-07-15T00:00:00Z', item_id: 'response-2', turn_id: 'turn-1',
      payload: {
        event_id: 'stream-2', thread_id: 'thread-1', item_id: 'response-2', turn_id: 'turn-1',
        kind: 'message', status: 'completed',
        payload: { type: 'agentMessage', content: 'hi' },
      },
    })
    frames[0]()
    expect(runtime.state?.core?.items?.['response-2']?.seq).toBe(50)

    // 3) An already-anchored item receiving another transient delta keeps its seq.
    onEvent?.({
      event_id: 'stream-3', thread_id: 'thread-1', seq: 0, method: 'core/runItem',
      created_at: '2026-07-15T00:00:00Z', transient: true, item_id: 'response-2', turn_id: 'turn-1',
      payload: {
        event_id: 'stream-3', thread_id: 'thread-1', item_id: 'response-2', turn_id: 'turn-1',
        kind: 'message', status: 'running',
        payload: { type: 'agentMessage', delta: '!' },
      },
    })
    frames[0]()
    expect(runtime.state?.core?.items?.['response-2']?.seq).toBe(50)
  })

  it('retainOnly keeps the requested thread and evicts every other cached thread', () => {
    const store = new CoreSessionStateStore()
    expect(store.applySnapshot(versionedSnapshot(1, 'idle', 1))).toBe(true)
    expect(store.applySnapshot({ ...versionedSnapshot(2, 'idle', 2), thread_id: 'thread-2' })).toBe(true)
    expect(store.get('thread-1')).not.toBeNull()
    expect(store.get('thread-2')).not.toBeNull()

    store.retainOnly('thread-2')
    expect(store.get('thread-2')).not.toBeNull()
    expect(store.get('thread-1')).toBeNull()

    // Retaining a thread that is not cached legitimately empties the cache —
    // the contract is "keep only this id" — and must not throw.
    store.retainOnly('thread-3')
    expect(store.get('thread-2')).toBeNull()
    expect(store.get('thread-3')).toBeNull()
  })

  it('switching sessions evicts every non-active thread from the session cache', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: () => fakeClient(async (method, params) => {
        if (method !== 'thread/resume') return {}
        const threadId = String(params.thread_id)
        return {
          snapshot: {
            ...versionedSnapshot(1, 'idle', 1),
            thread_id: threadId,
            core: { ...coreState(1, 'idle'), thread_id: threadId },
          },
        }
      }),
    })
    const retainOnly = vi.spyOn(CoreSessionStateStore.prototype, 'retainOnly')
    try {
      await controller.connect('thread-1')
      // First connect opens the only thread; there is nothing to evict.
      expect(retainOnly).not.toHaveBeenCalled()

      await controller.switchThread('thread-2')
      expect(retainOnly).toHaveBeenLastCalledWith('thread-2')

      await controller.switchThread('thread-1')
      expect(retainOnly).toHaveBeenLastCalledWith('thread-1')
    } finally {
      retainOnly.mockRestore()
    }
  })

  it('rehydrates a revisited thread from the newest server snapshot after eviction', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const resumes: string[] = []
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: () => fakeClient(async (method, params) => {
        if (method !== 'thread/resume') return {}
        const threadId = String(params.thread_id)
        resumes.push(threadId)
        const revision = threadId === 'thread-1' && resumes.filter((id) => id === threadId).length > 1 ? 9 : 5
        return {
          snapshot: {
            ...versionedSnapshot(1, 'idle', revision),
            thread_id: threadId,
            core: { ...coreState(1, 'idle'), thread_id: threadId, revision },
          },
        }
      }),
    })

    await controller.connect('thread-1')
    expect(runtime.state?.revision).toBe(5)
    await controller.switchThread('thread-2')
    expect(runtime.state?.thread_id).toBe('thread-2')
    await controller.switchThread('thread-1')
    // The revisit must show the fresh server state, not a blend with the
    // evicted visit's cached snapshot.
    expect(runtime.state?.thread_id).toBe('thread-1')
    expect(runtime.state?.revision).toBe(9)
  })

  it('applies the journal tail that follows the resume snapshot after a switch', async () => {
    // 新后端语义：resume 的日志增量从快照序号之后开始。快照说 running，尾部
    // 事件说 completed——快照先水合、尾部事件随后补上，两段必须都生效。
    const runtime = createCoreAppServerRuntimeState()
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: () => fakeClient(async (method, params) => {
        if (method !== 'thread/resume') return {}
        const threadId = String(params.thread_id)
        const resumed = {
          ...versionedSnapshot(10, 'running', 10),
          thread_id: threadId,
          core: { ...coreState(10, 'running'), thread_id: threadId },
        }
        const events = threadId === 'thread-1'
          ? [{ ...runStatusEvent('tail-done', 'completed'), seq: 11 }]
          : []
        return { snapshot: resumed, events }
      }),
    })

    await controller.switchThread('thread-1')

    expect(runtime.state?.thread_id).toBe('thread-1')
    expect(runtime.state?.core?.status).toBe('completed')
    expect(runtime.state?.snapshot_seq).toBe(11)
    expect(runtime.state?.core?.seen_event_ids).toContain('tail-done')
  })

  it('keeps untouched item identities when a journal tail event lands on the resumed snapshot', () => {
    // 投影缓存按条目对象引用判定是否重建：尾部事件只改动自己那条 item，
    // 其余 item 的引用必须原样保留，未变化的消息才不会整窗重渲。
    const runtime = createCoreAppServerRuntimeState()
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: () => fakeClient(),
    })

    const base = snapshot(10, 'running')
    const core = base.core!
    core.turns!['turn-1'] = { turn_id: 'turn-1', status: 'running', items: ['item-a', 'item-b'] }
    core.items!['item-a'] = {
      item_id: 'item-a', turn_id: 'turn-1', kind: 'message', status: 'running',
      content: 'partial', payload: { type: 'agentMessage' },
    }
    core.items!['item-b'] = {
      item_id: 'item-b', turn_id: 'turn-1', kind: 'tool_call', status: 'completed',
      content: 'done', payload: { type: 'dynamicToolCall', tool_name: 'read_file' },
    }
    core.item_order = ['item-a', 'item-b']
    controller.applyResponse({ snapshot: base })
    const itemsBefore = runtime.state?.core?.items

    controller.applyResponse({
      events: [{
        event_id: 'tail-delta',
        thread_id: 'thread-1',
        seq: 11,
        method: 'core/runItem',
        created_at: '2026-10-11T00:00:00Z',
        item_id: 'item-a',
        turn_id: 'turn-1',
        payload: {
          event_id: 'tail-delta',
          thread_id: 'thread-1',
          item_id: 'item-a',
          turn_id: 'turn-1',
          kind: 'message',
          status: 'running',
          payload: { type: 'agentMessage', delta: ' full' },
        },
      }],
    })

    expect(runtime.state?.core?.items?.['item-a']?.content).toBe('partial full')
    expect(runtime.state?.core?.items?.['item-b']).toBe(itemsBefore?.['item-b'])
  })

  it('applies two rapid switches in order and lands on the last selected thread', async () => {
    // 快速连续切换：两次切换串行执行，最终状态是最后选择的线程，中间线程的
    // 快照不得泄漏成当前状态；竞态到达的旧线程快照推送同样必须被忽略。
    const runtime = createCoreAppServerRuntimeState()
    const resumedThreads: string[] = []
    let pushSnapshot: ((snapshot: CoreAppSnapshot) => void) | undefined
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: ({ onConnectionState, onSnapshot }) => {
        pushSnapshot = onSnapshot
        return {
          async connect() { onConnectionState?.('open') },
          async request(method: string, params: Record<string, unknown> = {}) {
            if (method !== 'thread/resume') return {}
            const threadId = String(params.thread_id)
            resumedThreads.push(threadId)
            return {
              snapshot: {
                ...versionedSnapshot(1, 'idle', 1),
                thread_id: threadId,
                core: { ...coreState(1, 'idle'), thread_id: threadId },
              },
            }
          },
          respondServerRequest: () => false,
          close() {},
        }
      },
    })

    const first = controller.switchThread('thread-2')
    const second = controller.switchThread('thread-1')
    await Promise.all([first, second])

    expect(runtime.activeThreadId).toBe('thread-1')
    expect(runtime.state?.thread_id).toBe('thread-1')
    expect(resumedThreads).toEqual(['thread-2', 'thread-1'])

    // A racing snapshot push for the thread we already left must not take
    // over the visible state.
    pushSnapshot?.({
      ...versionedSnapshot(9, 'running', 9),
      thread_id: 'thread-2',
      core: { ...coreState(9, 'running'), thread_id: 'thread-2', revision: 9 },
    })
    expect(runtime.state?.thread_id).toBe('thread-1')
    expect(runtime.state?.snapshot_seq).toBe(1)
  })

  it('ignores a mutation response snapshot for a thread the user has switched away from', async () => {
    // 执行命令这类长耗时请求的响应带着整包快照回来时，用户可能已经切走。
    // 旧线程的快照不得顶掉当前界面，否则当前会话会整卡显示成旧会话。
    const runtime = createCoreAppServerRuntimeState()
    let resolveCommand!: (value: Record<string, unknown>) => void
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: () => fakeClient(async (method, params) => {
        if (method === 'thread/resume') {
          const threadId = String(params.thread_id)
          return {
            snapshot: {
              ...versionedSnapshot(1, 'idle', 1),
              thread_id: threadId,
              core: { ...coreState(1, 'idle'), thread_id: threadId },
            },
          }
        }
        if (method === 'command.execute') {
          return await new Promise<Record<string, unknown>>((resolve) => { resolveCommand = resolve })
        }
        return {}
      }),
    })

    await controller.connect('thread-1')
    const running = controller.executeCommand('thread-1', 'compact')
    await controller.switchThread('thread-2')
    expect(runtime.state?.thread_id).toBe('thread-2')

    resolveCommand({
      result: {},
      snapshot: {
        ...versionedSnapshot(2, 'idle', 2),
        thread_id: 'thread-1',
        core: { ...coreState(2, 'idle'), thread_id: 'thread-1' },
      },
    })
    await running

    expect(runtime.state?.thread_id).toBe('thread-2')
    expect(runtime.state?.snapshot_seq).toBe(1)
  })

  it('still hydrates snapshot pushes for the active thread', async () => {
    // 过滤不能误伤正常路径：活跃线程自己的快照推送（回合边界）必须照常生效。
    const runtime = createCoreAppServerRuntimeState()
    let pushSnapshot: ((snapshot: CoreAppSnapshot) => void) | undefined
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: ({ onSnapshot }) => {
        pushSnapshot = onSnapshot
        return fakeClient(async (method, params) => {
          if (method !== 'thread/resume') return {}
          const threadId = String(params.thread_id)
          return {
            snapshot: {
              ...versionedSnapshot(1, 'idle', 1),
              thread_id: threadId,
              core: { ...coreState(1, 'idle'), thread_id: threadId },
            },
          }
        })
      },
    })

    await controller.connect('thread-1')
    pushSnapshot?.({ ...versionedSnapshot(5, 'completed', 5), core: { ...coreState(5, 'completed'), revision: 5 } })

    expect(runtime.state?.thread_id).toBe('thread-1')
    expect(runtime.state?.snapshot_seq).toBe(5)
    expect(runtime.state?.core?.status).toBe('completed')
  })

  it('records applied journal tail ids so the next boundary snapshot can be skipped', () => {
    // 切会话补拉事件的标识补录进已收集合后，回合边界快照若只罗列已收事件
    // 且内容一致，就应整体跳过，不再强制一次全量替换（投影缓存得以保留）。
    const runtime = createCoreAppServerRuntimeState()
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: () => fakeClient(),
    })

    const base = snapshot(10, 'running')
    base.core!.turns!['turn-1'] = { turn_id: 'turn-1', status: 'running', items: ['response-1'] }
    base.core!.items!['response-1'] = {
      item_id: 'response-1', turn_id: 'turn-1', kind: 'message', status: 'running',
      content: 'hello', payload: { type: 'agentMessage' },
    }
    base.core!.item_order = ['response-1']
    controller.applyResponse({ snapshot: base })

    controller.applyResponse({
      events: [{ ...runItemDelta('tail-1', ' tail'), seq: 11 }],
    })
    expect(runtime.state?.core?.items?.['response-1']?.content).toBe('hello tail')

    // The boundary snapshot adds nothing the client has not already received
    // and its content matches the event-derived state — skip the hydration.
    const boundary = snapshot(12, 'running')
    boundary.seen_event_ids = ['tail-1']
    boundary.core!.turns!['turn-1'] = { turn_id: 'turn-1', status: 'running', items: ['response-1'] }
    boundary.core!.items!['response-1'] = {
      item_id: 'response-1', turn_id: 'turn-1', kind: 'message', status: 'running',
      content: 'hello tail', seq: 11, payload: { type: 'agentMessage' },
    }
    boundary.core!.item_order = ['response-1']
    const stateBefore = runtime.state
    controller.hydrate(boundary)

    expect(runtime.state).toBe(stateBefore)
    expect(runtime.state?.snapshot_seq).toBe(11)
  })

  it('renders a non-terminal session from the persisted page without waiting for the live attach', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const calls: string[] = []
    let resolveResume: ((value: Record<string, unknown>) => void) | null = null
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: () => fakeClient(async (method) => {
        calls.push(method)
        if (method === 'thread/read') return { snapshot: snapshot(7, 'running') }
        // The live attach never answers within this test: the session's turn is
        // legitimately non-terminal, which used to hold first paint until the
        // 60s request timeout.
        if (method === 'thread/resume') {
          return await new Promise<Record<string, unknown>>((resolve) => { resolveResume = resolve })
        }
        return {}
      }),
    })

    await controller.connect('thread-1', { attachInBackground: true })

    // connect() resolved even though thread/resume is still pending: the
    // transcript came from the persisted page and is readable right away.
    expect(calls).toContain('thread/read')
    expect(calls).toContain('thread/resume')
    expect(resolveResume).not.toBeNull()
    expect(runtime.state?.snapshot_seq).toBe(7)
    expect(runtime.state?.status).toBe('running')

    // When the attach finally answers, it folds in on top of the visible thread.
    resolveResume!({ snapshot: snapshot(9, 'completed') })
    await delay(0)
    expect(runtime.state?.snapshot_seq).toBe(9)
    expect(runtime.state?.status).toBe('completed')
  })

  it('switches to another session from its persisted page with the attach in the background', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const calls: string[] = []
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: () => fakeClient(async (method) => {
        calls.push(method)
        if (method === 'thread/read') return { snapshot: snapshot(7, 'running') }
        return { snapshot: snapshot(3, 'completed') }
      }),
    })

    await controller.connect('thread-1')
    await controller.switchThread('thread-1', { preserveState: false, attachInBackground: true })

    expect(calls.filter(call => call === 'thread/read')).toHaveLength(1)
    expect(runtime.state?.snapshot_seq).toBe(7)
    expect(runtime.state?.status).toBe('running')
  })

  it('reduces queue lifecycle events into the local queue with no snapshot', () => {
    const base: CoreAppSnapshot = { ...snapshot(1, 'running'), queue: [] }
    const accepted = applyCoreAppEvent(base, queueEvent('queue/itemAccepted', 'q1', {
      input: [{ type: 'text', text: 'hi' }],
      mode: 'next_turn',
    }, 10))
    expect(accepted.queue).toEqual([{
      queue_item_id: 'q1',
      input: [{ type: 'text', text: 'hi' }],
      mode: 'next_turn',
      status: 'queued',
      seq: 10,
      last_method: 'queue/itemAccepted',
    }])

    // updated replaces input/mode and keeps the row.
    const updated = applyCoreAppEvent(accepted, queueEvent('queue/itemUpdated', 'q1', {
      input: [{ type: 'text', text: 'edited' }],
      mode: 'steer',
    }, 11))
    expect(updated.queue).toEqual([{
      queue_item_id: 'q1',
      input: [{ type: 'text', text: 'edited' }],
      mode: 'steer',
      status: 'queued',
      seq: 10,
      last_method: 'queue/itemUpdated',
    }])

    // updated without an input keeps the existing one.
    const modeOnly = applyCoreAppEvent(updated, queueEvent('queue/itemUpdated', 'q1', { mode: 'next_turn' }, 12))
    expect(modeOnly.queue?.[0]?.input).toEqual([{ type: 'text', text: 'edited' }])
    expect(modeOnly.queue?.[0]?.seq).toBe(10)

    // deleted and dispatched both remove the row.
    expect(applyCoreAppEvent(modeOnly, queueEvent('queue/itemDeleted', 'q1', { status: 'deleted' }, 13)).queue).toEqual([])
    expect(applyCoreAppEvent(modeOnly, queueEvent('queue/itemDispatched', 'q1', {}, 14)).queue).toEqual([])
  })

  it('drops the row for a queue mutation whose response carries only events', async () => {
    const runtime = createCoreAppServerRuntimeState()
    let nextId = 0
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: () => fakeClient(async (method, params) => {
        if (method === 'thread/read' || method === 'thread/resume') return { snapshot: snapshot(1, 'running') }
        if (method === 'queue/create') {
          const id = `q${nextId += 1}`
          return { events: [queueEvent('queue/itemAccepted', id, {
            input: params.input,
            mode: params.mode || 'next_turn',
          }, 10 + nextId)] }
        }
        if (method === 'queue/update') {
          const id = String(params.queue_item_id)
          return { events: [queueEvent('queue/itemUpdated', id, {
            input: [{ type: 'text', text: String(params.text || '') }],
            mode: params.mode,
          }, 30 + nextId)] }
        }
        if (method === 'queue/delete') {
          const id = String(params.queue_item_id)
          return { events: [queueEvent('queue/itemDeleted', id, { status: 'deleted' }, 50 + nextId)] }
        }
        return {}
      }),
    })
    await controller.connect('thread-1', { attachInBackground: true })

    await controller.queueInput('thread-1', [{ type: 'text', text: 'first' }])
    await controller.queueInput('thread-1', [{ type: 'text', text: 'second' }])
    expect(runtime.state?.queue?.map(item => item.queue_item_id)).toEqual(['q1', 'q2'])
    expect(runtime.state?.snapshot_seq).toBe(12)

    await controller.updateQueueInput('thread-1', 'q1', 'edited')
    // The runtime session store advances the cursor; editing does not move acceptance order.
    expect(runtime.state?.snapshot_seq).toBe(32)
    expect(runtime.state?.queue?.map(item => item.queue_item_id)).toEqual(['q1', 'q2'])
    expect(runtime.state?.queue?.[0]?.seq).toBe(11)
    expect(runtime.state?.queue?.[0]).toMatchObject({
      queue_item_id: 'q1',
      input: [{ type: 'text', text: 'edited' }],
    })

    // The reported bug: the server deleted it, the response carried the event
    // and no snapshot, and the row must disappear locally.
    await controller.deleteQueueInput('thread-1', 'q1')
    expect(runtime.state?.queue?.map(item => item.queue_item_id)).toEqual(['q2'])
  })

  it('applies a newer-content push even when the tracked CAS revision is ahead', async () => {
    const runtime = createCoreAppServerRuntimeState()
    let onSyncChange: ((change: CoreSyncChangeNotification) => void) | undefined
    const withRow: CoreAppSnapshot = {
      ...snapshot(5, 'running'),
      queue: [{ queue_item_id: 'q1', status: 'queued', input: [{ type: 'text', text: 'old' }] }],
    }
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: (callbacks) => {
        onSyncChange = callbacks.onSyncChange
        return fakeClient(async (method) => (
          method === 'thread/read' || method === 'thread/resume' ? { snapshot: withRow } : {}
        ))
      },
    })
    await controller.connect('thread-1', { attachInBackground: true })
    expect(runtime.state?.queue).toHaveLength(1)

    // The CAS revision runs ahead of the projection out of band.
    onSyncChange?.({ thread_id: 'thread-1', revision: 40 })

    // Corrected push: content cursor newer (seq 6), revision tag lower (6).
    controller.hydrate({
      ...snapshot(6, 'running'),
      revision: 6,
      queue: [],
    })
    expect(runtime.state?.snapshot_seq).toBe(6)
    expect(runtime.state?.queue).toEqual([])
  })

  it('advances the tracked revision through a coalesced burst and sends it on the next guarded call', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const frames: Array<() => void> = []
    const sent: Array<{ method: string; params: Record<string, unknown> }> = []
    let onEvent: ((event: CoreAppEvent) => void) | undefined
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: (callbacks) => {
        onEvent = callbacks.onEvent
        return fakeClient(async (method, params) => {
          if (method === 'thread/read' || method === 'thread/resume') return { snapshot: snapshot(1, 'running') }
          sent.push({ method, params })
          return {}
        })
      },
      scheduleFrame: (callback) => frames.push(callback),
    })
    await controller.connect('thread-1', { attachInBackground: true })

    // A burst of deltas for the same item, each with the server's revision.
    // Same-frame deltas coalesce into one event; the merged envelope must keep
    // the last progress, not the first.
    onEvent?.(runItemEvent('e1', 11, 11, 'a'))
    onEvent?.(runItemEvent('e2', 12, 12, 'b'))
    onEvent?.(runItemEvent('e3', 13, 13, 'c'))
    expect(frames).toHaveLength(1)
    frames[0]()

    expect(runtime.state?.revision).toBe(13)
    expect(runtime.state?.snapshot_seq).toBe(13)
    expect(runtime.state?.core?.items?.['response-1']?.content).toBe('abc')

    // The next guarded write must carry the revision the client just tracked.
    await controller.updateQueueInput('thread-1', 'q1', 'edited')
    const call = sent.find(entry => entry.method === 'queue/update')
    expect(call?.params.expected_revision).toBe(13)
  })

  it('advances the tracked revision from a revision carried inside the event payload', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const frames: Array<() => void> = []
    let onEvent: ((event: CoreAppEvent) => void) | undefined
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: (callbacks) => {
        onEvent = callbacks.onEvent
        return fakeClient(async (method) => (
          method === 'thread/read' || method === 'thread/resume' ? { snapshot: snapshot(1, 'running') } : {}
        ))
      },
      scheduleFrame: (callback) => frames.push(callback),
    })
    await controller.connect('thread-1', { attachInBackground: true })

    // No envelope revision: the payload's own value must still count.
    const event = runItemDelta('e-payload-rev', 'x')
    onEvent?.({ ...event, seq: 7, payload: { ...event.payload, revision: 7 } })
    frames[0]()

    expect(runtime.state?.revision).toBe(7)
  })

  it('applies an ordinary pushed snapshot and keeps its revision for the next call', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const sent: Array<{ method: string; params: Record<string, unknown> }> = []
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: () => fakeClient(async (method, params) => {
        if (method === 'thread/read' || method === 'thread/resume') {
          return { snapshot: { ...snapshot(3, 'running'), revision: 3 } }
        }
        sent.push({ method, params })
        return {}
      }),
    })
    await controller.connect('thread-1', { attachInBackground: true })
    expect(runtime.state?.revision).toBe(3)

    // An ordinary push (no out-of-band revision bump) at a newer revision:
    // applied, not silently discarded, and the tracked revision moves with it.
    controller.hydrate({ ...snapshot(9, 'running'), revision: 9 })
    expect(runtime.state?.snapshot_seq).toBe(9)
    expect(runtime.state?.revision).toBe(9)

    await controller.updateQueueInput('thread-1', 'q1', 'edited')
    const call = sent.find(entry => entry.method === 'queue/update')
    expect(call?.params.expected_revision).toBe(9)
  })

  it('brings the tracked revision back in line on a conflict refresh even when it was ahead', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const calls: Array<{ method: string; params: Record<string, unknown> }> = []
    let onSyncChange: ((change: CoreSyncChangeNotification) => void) | undefined
    // The durable authority says 5; the tracked value will be pushed to 40 by an
    // out-of-band sync/change, which the server never confirmed for a write.
    const refreshed: CoreAppSnapshot = { ...snapshot(4, 'running'), revision: 5 }
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: (callbacks) => {
        onSyncChange = callbacks.onSyncChange
        return fakeClient(async (method, params) => {
          calls.push({ method, params })
          if (method === 'thread/read' || method === 'thread/resume') return { snapshot: refreshed }
          if (method === 'turn/start') {
            if (Number(params.expected_revision) !== 5) {
              throw new TransportRpcError('REVISION_CONFLICT', 'stale revision')
            }
            return { events: [] }
          }
          return {}
        })
      },
    })
    await controller.connect('thread-1', { attachInBackground: true })

    onSyncChange?.({ thread_id: 'thread-1', revision: 40 })
    expect(runtime.state?.revision).toBe(40)

    // turn/start conflicts, refreshes, and retries within the one call.
    await controller.startTurn('thread-1', [{ type: 'text', text: 'hi' }])

    const starts = calls.filter(entry => entry.method === 'turn/start')
    expect(starts).toHaveLength(2)
    expect(starts[0]?.params.expected_revision).toBe(40)
    // The refresh clamped the tracker to the durable number, so the retry wins.
    expect(starts[1]?.params.expected_revision).toBe(5)
    expect(runtime.state?.revision).toBe(5)
  })
})

function fakeClient(
  request: (
    method: string,
    params: Record<string, unknown>,
    timeoutMs?: number,
  ) => Promise<Record<string, unknown>> = async () => ({}),
): CoreAppServerRuntimeClient {
  return {
    async connect() {},
    request,
    respondServerRequest() { return false },
    close() {},
  }
}

class ReconnectingClient implements CoreAppServerRuntimeClient {
  static instances: ReconnectingClient[] = []
  static requests: Array<{ method: string; params: Record<string, unknown> }> = []

  constructor(
    private readonly onSnapshot: (snapshot: CoreAppSnapshot) => void,
    private readonly onConnectionState: (state: 'connecting' | 'open' | 'closed' | 'error') => void,
  ) {
    ReconnectingClient.instances.push(this)
  }

  async connect() {
    this.onConnectionState('open')
  }

  async request(method: string, params: Record<string, unknown> = {}) {
    ReconnectingClient.requests.push({ method, params })
    if (method === 'thread/resume') {
      const first = ReconnectingClient.requests.filter((item) => item.method === 'thread/resume').length === 1
      const seq = first ? 8 : 12
      const resumed = snapshot(seq, 'running')
      // The second resume snapshot carries an event the client has not seen
      // (it happened while disconnected), so it must be hydrated.
      resumed.seen_event_ids = first ? ['s1'] : ['s1', 's2']
      return { snapshot: resumed }
    }
    return { ok: true }
  }

  respondServerRequest() { return false }

  close() {
    this.onConnectionState('closed')
  }
}

function snapshot(seq: number, status: CoreAppSnapshot['status']): CoreAppSnapshot {
  return {
    thread_id: 'thread-1',
    snapshot_seq: seq,
    status,
    seen_event_ids: [],
    turns: {},
    items: {},
    item_order: [],
    queue: [],
    requests: {},
    artifacts: {},
    core: coreState(seq, status),
  }
}

function versionedSnapshot(
  seq: number,
  status: CoreAppSnapshot['status'],
  revision: number,
): CoreAppSnapshot {
  const value = snapshot(seq, status)
  value.revision = revision
  if (value.core) value.core.revision = revision
  return value
}

function coreState(seq: number, status: CoreAppSnapshot['status']): NonNullable<CoreAppSnapshot['core']> {
  return {
    thread_id: 'thread-1',
    snapshot_seq: seq,
    seen_event_ids: [],
    turns: {},
    items: {},
    item_order: [],
    requests: {},
    artifacts: {},
    status,
  }
}

function runItemDelta(eventId: string, delta: string): CoreAppEvent {
  return {
    event_id: eventId,
    thread_id: 'thread-1',
    seq: 0,
    method: 'core/runItem',
    created_at: '2026-07-15T00:00:00Z',
    transient: true,
    item_id: 'response-1',
    turn_id: 'turn-1',
    payload: {
      event_id: eventId,
      thread_id: 'thread-1',
      item_id: 'response-1',
      turn_id: 'turn-1',
      kind: 'message',
      status: 'running',
      payload: { type: 'agentMessage', delta },
    },
  }
}

/** A persisted run-item delta carrying the server envelope's revision and seq. */
function runItemEvent(eventId: string, revision: number, seq: number, delta: string): CoreAppEvent {
  const event = runItemDelta(eventId, delta)
  return {
    ...event,
    seq,
    revision,
    payload: { ...event.payload, revision },
  }
}

function queueEvent(
  method: string,
  queueItemId: string,
  payload: Record<string, unknown> = {},
  seq = 10,
): CoreAppEvent {
  return {
    event_id: `${method}:${queueItemId}:${seq}`,
    thread_id: 'thread-1',
    seq,
    method,
    created_at: '2026-10-12T00:00:00Z',
    item_id: queueItemId,
    payload: { queue_item_id: queueItemId, ...payload },
  }
}

function runStatusEvent(
  eventId: string,
  status: string,
  runtimeMetrics?: Record<string, unknown>,
  durationMs?: number,
): CoreAppEvent {
  return {
    event_id: eventId,
    thread_id: 'thread-1',
    seq: 2,
    method: 'core/runItem',
    created_at: '2026-07-15T00:00:01Z',
    turn_id: 'turn-1',
    payload: {
      event_id: eventId,
      thread_id: 'thread-1',
      turn_id: 'turn-1',
      kind: 'status',
      status,
      payload: {
        type: 'turn',
        status,
        ...(runtimeMetrics ? { runtime_metrics: runtimeMetrics } : {}),
        ...(durationMs !== undefined ? { duration_ms: durationMs } : {}),
      },
    },
  }
}

function runUsageEvent(eventId: string, usage: Record<string, unknown>): CoreAppEvent {
  return {
    event_id: eventId,
    thread_id: 'thread-1',
    seq: 2,
    method: 'core/runItem',
    created_at: '2026-07-15T00:00:01Z',
    turn_id: 'turn-1',
    payload: {
      event_id: eventId,
      thread_id: 'thread-1',
      turn_id: 'turn-1',
      kind: 'usage',
      status: 'running',
      usage,
      payload: { type: 'turn', runtime_metrics: usage },
    },
  }
}

function runMetricsEvent(eventId: string, usage: Record<string, unknown>): CoreAppEvent {
  return {
    event_id: eventId,
    thread_id: 'thread-1',
    seq: 2,
    method: 'core/runItem',
    created_at: '2026-07-15T00:00:01Z',
    turn_id: 'turn-1',
    payload: {
      event_id: eventId,
      thread_id: 'thread-1',
      turn_id: 'turn-1',
      kind: 'usage',
      status: 'running',
      usage,
      payload: { type: 'turn', runtime_metrics: usage, replace: true },
    },
  }
}

function runItemToolResult(eventId: string, itemId: string): CoreAppEvent {
  return {
    event_id: eventId,
    thread_id: 'thread-1',
    seq: 3,
    method: 'core/runItem',
    created_at: '2026-07-15T00:00:02Z',
    transient: true,
    item_id: itemId,
    turn_id: 'turn-1',
    payload: {
      event_id: eventId,
      thread_id: 'thread-1',
      item_id: itemId,
      turn_id: 'turn-1',
      kind: 'tool_result',
      status: 'completed',
      payload: {
        type: 'dynamicToolCall',
        tool_name: 'generate_image',
        tool_result: '[generate_image] 已生成 1 张图片',
        status: 'ok',
      },
      artifacts: [{
        artifact_id: 'art-1',
        item_id: itemId,
        kind: 'image',
        name: 'x.png',
        uri: '.lam/artifacts/images/x.png',
      }],
    },
  }
}

  it('holds events arriving before the first snapshot and replays them after hydrate (audit 16 S2)', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const frames: Array<() => void> = []
    let onEvent: ((event: CoreAppEvent) => void) | undefined
    let resolveResume!: (value: Record<string, unknown>) => void
    const resumePromise = new Promise<Record<string, unknown>>((resolve) => { resolveResume = resolve })
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: (callbacks) => {
        onEvent = callbacks.onEvent
        return fakeClient(async (method) => (method === 'thread/resume' ? await resumePromise : {}))
      },
      scheduleFrame: (callback) => frames.push(callback),
    })

    const connecting = controller.connect('thread-1')
    // A transient delta arrives while the resume snapshot is still in flight.
    onEvent?.(runItemDelta('delta-1', 'hel'))

    // First flush: no state yet — events must be held, not dropped.
    expect(frames).toHaveLength(1)
    frames[0]()
    expect(frames).toHaveLength(2) // re-scheduled, not dropped
    expect(runtime.state?.core?.items?.['response-1']).toBeUndefined()

    resolveResume({ snapshot: snapshot(1, 'running') })
    await connecting
    frames[1]()
    expect(runtime.state?.core?.items?.['response-1']?.content).toBe('hel')
  })

  it('filters coalesced batches by id instead of dropping unseen events (audit 16 S3)', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const frames: Array<() => void> = []
    let onEvent: ((event: CoreAppEvent) => void) | undefined
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: (callbacks) => {
        onEvent = callbacks.onEvent
        return fakeClient(async (method) => method === 'thread/resume'
          ? { snapshot: { ...snapshot(1, 'running'), core: { ...coreState(1, 'running'), seen_event_ids: ['seen-1'] } } }
          : {})
      },
      scheduleFrame: (callback) => frames.push(callback),
    })
    await controller.connect('thread-1')

    // One coalesced batch mixing an already-seen id and a fresh delta.
    onEvent?.({
      ...runItemDelta('new-1', 'tail'),
      payload: {
        ...runItemDelta('new-1', 'tail').payload,
        _coalesced_event_ids: ['seen-1', 'new-1'],
      },
    })
    frames[0]()
    expect(runtime.state?.core?.items?.['response-1']?.content).toBe('tail')
  })

  it('hydrates when core.items content diverges from the event-derived state (audit 16 S2)', async () => {
    const runtime = createCoreAppServerRuntimeState()
    const frames: Array<() => void> = []
    let onEvent: ((event: CoreAppEvent) => void) | undefined
    const controller = createCoreAppServerRuntimeController(runtime, {
      createClient: (callbacks) => {
        onEvent = callbacks.onEvent
        return fakeClient(async (method) => method === 'thread/resume'
          ? { snapshot: snapshot(1, 'running') }
          : {})
      },
      scheduleFrame: (callback) => frames.push(callback),
    })
    await controller.connect('thread-1')

    // Event-derived state with a truncated content.
    onEvent?.(runItemDelta('delta-1', 'part'))
    frames[0]()
    expect(runtime.state?.core?.items?.['response-1']?.content).toBe('part')

    // A boundary snapshot with canonical full content and only seen ids:
    // only the new core.items fingerprint comparison can force the hydrate.
    const fullSnapshot: CoreAppSnapshot = {
      ...snapshot(2, 'completed'),
      core: {
        ...coreState(2, 'completed'),
        seen_event_ids: ['delta-1'],
        item_order: ['response-1'],
        turns: { 'turn-1': { turn_id: 'turn-1', status: 'completed', items: ['response-1'] } },
        items: {
          'response-1': {
            item_id: 'response-1',
            turn_id: 'turn-1',
            kind: 'message',
            type: 'agentMessage',
            status: 'completed',
            content: 'part full canonical content',
            payload: { type: 'agentMessage' },
          },
        },
      },
    }
    controller.hydrate(fullSnapshot)
    expect(runtime.state?.core?.items?.['response-1']?.content).toBe('part full canonical content')
    expect(runtime.state?.core?.status).toBe('completed')
  })
