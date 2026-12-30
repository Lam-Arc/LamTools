import { describe, expect, it, vi } from 'vitest'
import { effectScope, nextTick, ref } from 'vue'
import { flushPromises } from '@vue/test-utils'
import { useSundayDelegations, delegationDisplayStatus, type SundayDelegation, type SundayOutcome } from '@/composables/useSundayDelegations'
import type { CoreSyncChangeNotification } from '@/appServer/client'
import type { CoreAppEvent } from '@/appServer/protocol'

const item = (id: string, status = 'running'): SundayDelegation => ({
  id, thread_id: id, title: id, summary: id, status, mode: 'started', turn_id: id, queue_item_id: '',
})

describe('Sunday delegation ledger refresh', () => {
  it('keeps loaded history and updates its status on lifecycle events', async () => {
    const scope = effectScope()
    const lastEvent = ref<CoreAppEvent>()
    let old = item('old')
    const rpc = vi.fn(async (_method: string, params: Record<string, unknown>) =>
      params.before ? { tasks: [old], next_before: null } : { tasks: [item('recent','completed')], next_before: 4 })
    const ledger = scope.run(() => useSundayDelegations({
      sessionId: ref('sunday:protagonist:abc'), connection: ref('open'), lastEvent, requestRpc: rpc,
    }))!
    try {
      await flushPromises()
      await ledger.more()
      expect(ledger.tasks.value?.map(x => x.id)).toEqual(['recent', 'old'])
      old = item('old','completed')
      lastEvent.value = { method: 'session/updated', thread_id: 'old' } as CoreAppEvent
      await nextTick(); await flushPromises()
      expect(ledger.tasks.value?.map(x => [x.id,x.status])).toEqual([['recent','completed'],['old','completed']])
    } finally { scope.stop() }
  })
  it('keeps the oldest opened row when new work is inserted before it', async () => {
    const scope = effectScope()
    let inserted = false
    const rpc = vi.fn(async (_method: string, params: Record<string, unknown>) => {
      if (params.before === 4) return { tasks: [item('old')], next_before: null }
      if (params.before === 5) return { tasks: [item('recent')], next_before: 4 }
      return inserted ? { tasks: [item('new')], next_before: 5 } : { tasks: [item('recent')], next_before: 4 }
    })
    const ledger = scope.run(() => useSundayDelegations({
      sessionId: ref('sunday:protagonist:abc'), connection: ref('open'), lastEvent: ref(), requestRpc: rpc,
    }))!
    try {
      await flushPromises()
      await ledger.more()
      inserted = true
      await ledger.refresh()
      expect(ledger.tasks.value?.map(x => x.id)).toEqual(['new', 'recent', 'old'])
    } finally { scope.stop() }
  })
  it('keeps older active tasks visible without loading their history page and refreshes their completion', async () => {
    const scope = effectScope()
    const lastEvent = ref<CoreAppEvent>()
    let old = item('old')
    const rpc = vi.fn(async (_method: string, params: Record<string, unknown>) =>
      params.before ? { tasks: [old], next_before: null } : {
        tasks: [item('recent','completed')], next_before: 4,
        active_tasks: old.status === 'completed' ? [] : [old],
      })
    const ledger = scope.run(() => useSundayDelegations({
      sessionId: ref('sunday:protagonist:abc'), connection: ref('open'), lastEvent, requestRpc: rpc,
    }))!
    try {
      await flushPromises()
      expect(ledger.tasks.value?.map(x => x.id)).toEqual(['recent'])
      expect(ledger.activeTasks.value?.map(x => x.id)).toEqual(['old'])
      expect(rpc).toHaveBeenCalledTimes(1)
      old = item('old','completed')
      lastEvent.value = { method: 'session/updated', thread_id: 'old' } as CoreAppEvent
      await nextTick(); await flushPromises()
      expect(ledger.activeTasks.value).toEqual([])
      expect(rpc).toHaveBeenCalledTimes(2)
      await ledger.more()
      expect(ledger.tasks.value?.map(x => x.id)).toEqual(['recent', 'old'])
      expect(ledger.activeTasks.value).toEqual([])
    } finally { scope.stop() }
  })
  it('honors load more requested during an in-flight refresh', async () => {
    const scope = effectScope()
    let unblock: (() => void) | undefined
    let paused = false
    const rpc = vi.fn(async (_method: string, params: Record<string, unknown>) => {
      if (params.before) return { tasks: [item('old')], next_before: null }
      if (paused) await new Promise<void>(resolve => { unblock = resolve })
      return { tasks: [item('recent')], next_before: 4 }
    })
    const ledger = scope.run(() => useSundayDelegations({
      sessionId: ref('sunday:protagonist:abc'), connection: ref('open'), lastEvent: ref(), requestRpc: rpc,
    }))!
    try {
      await flushPromises()
      paused = true
      const refreshing = ledger.refresh()
      await ledger.more()
      paused = false
      unblock!()
      await refreshing; await flushPromises()
      expect(ledger.tasks.value?.map(x => x.id)).toEqual(['recent', 'old'])
    } finally { scope.stop() }
  })
})

describe('Sunday verified outcomes', () => {
  it('distinguishes execution from user-goal completion', () => {
    expect(delegationDisplayStatus({...item('a','completed'),outcome_status:'pending'})).toBe('outcome_pending')
    expect(delegationDisplayStatus({...item('a'),outcome_status:'stage_completed'})).toBe('stage_completed')
    expect(delegationDisplayStatus({...item('a','completed'),outcome_status:'confirmed'})).toBe('completed')
    expect(delegationDisplayStatus({...item('a','failed'),outcome_status:'stage_completed'})).toBe('failed')
  })
  it('refreshes recent receipts independently of the original task page and clears them on disconnect', async () => {
    const scope = effectScope()
    const events = ref<CoreAppEvent>()
    const connection = ref('open')
    const receipt: SundayOutcome = {id:'receipt',delegation_id:'old',thread_id:'old',title:'Old task',kind:'completed',summary:'Verified',stage:'',created_at:'2026-12-28T00:00:00Z'}
    let outcomes: SundayOutcome[] = []
    const rpc = vi.fn(async () => ({tasks:[item('new')],active_tasks:[item('new')],recent_outcomes:outcomes,next_before:4}))
    const ledger = scope.run(() => useSundayDelegations({sessionId:ref('sunday:protagonist:abc'),connection,lastEvent:events,requestRpc:rpc}))!
    try {
      await flushPromises()
      expect(ledger.recentOutcomes.value).toEqual([])
      outcomes = [receipt]
      events.value = {method:'conversation/delegationOutcome',thread_id:'sunday:protagonist:abc'} as CoreAppEvent
      await flushPromises()
      expect(ledger.recentOutcomes.value).toEqual([receipt])
      expect(ledger.tasks.value?.map(t=>t.id)).toEqual(['new'])
      connection.value = 'closed'; await flushPromises()
      expect(ledger.recentOutcomes.value).toEqual([])
    } finally { scope.stop() }
  })
})

it('refreshes a deleted destination without discarding verified history or polling unrelated projects', async () => {
  const scope = effectScope()
  const lastThreadDeletion = ref<CoreSyncChangeNotification>()
  let available = true
  const receipt: SundayOutcome = { id:'receipt', delegation_id:'old', thread_id:'old', title:'Old task', kind:'completed', summary:'Verified', stage:'', created_at:'2026-12-28T00:00:00Z' }
  const rpc = vi.fn(async () => ({
    tasks:[item('new')], active_tasks: available ? [item('old')] : [],
    recent_outcomes:[{...receipt,target_available:available}], next_before:4
  }))
  const ledger = scope.run(() => useSundayDelegations({sessionId:ref('sunday:protagonist:abc'),connection:ref('open'),lastEvent:ref(),lastThreadDeletion,requestRpc:rpc}))!
  try {
    await flushPromises()
    lastThreadDeletion.value = {entity_type:'thread', operation:'delete', thread_id:'unrelated'}
    await flushPromises()
    expect(rpc).toHaveBeenCalledTimes(1)
    available = false
    lastThreadDeletion.value = {entity_type:'thread', operation:'delete', entity_id:'old'}
    await flushPromises()
    expect(rpc).toHaveBeenCalledTimes(2)
    expect(ledger.activeTasks.value).toEqual([])
    expect(ledger.recentOutcomes.value).toEqual([{...receipt,target_available:false}])
  } finally { scope.stop() }
})
