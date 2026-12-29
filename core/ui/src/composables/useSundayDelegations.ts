import { ref, watch, type Ref } from 'vue'
import type { CoreSyncChangeNotification } from '@/appServer/client'
import type { CoreAppEvent } from '@/appServer/protocol'
import { isProtagonistSession } from '@/projects/sessionArchitecture'

export interface SundayOutcome { target_available?: boolean; id: string; delegation_id: string; thread_id: string; title: string; kind: "stage_completed" | "completed"; summary: string; stage: string; created_at: string }
export interface SundayDelegation { target_available?: boolean; outcome_status?: string; outcomes?: SundayOutcome[]; id: string; thread_id: string; title: string; summary: string; status: string; mode: string; turn_id: string; queue_item_id: string; created_at?: string }
export function useSundayDelegations(options: {
  sessionId: Ref<string | null | undefined>
  connection: Ref<string>
  lastEvent: Ref<CoreAppEvent | null | undefined>
  lastThreadDeletion?: Ref<CoreSyncChangeNotification | null | undefined>
  requestRpc: (method: string, params: Record<string, unknown>) => Promise<Record<string, unknown>>
}) {
  const tasks = ref<SundayDelegation[]>()
  const activeTasks = ref<SundayDelegation[]>()
  const recentOutcomes = ref<SundayOutcome[]>([])
  const error = ref(false)
  const nextBefore = ref<number | null>(null)
  let revision = 0
  let pending = false
  let dirty = false
  let morePending = false
  let loadedMore = false
  async function refresh(more = false) {
    const source = options.sessionId.value
    if (!source || !isProtagonistSession(source) || options.connection.value !== 'open') return
    if (more && !nextBefore.value) return
    if (pending) { if (more) morePending = true; else dirty = true; return }
    pending = true
    const current = revision
    try {
      // A live update must not collapse a ledger the user has expanded.
      // Preserve the previously loaded history window, including its oldest
      // row when new tasks are inserted ahead of it. Fetch only opened pages.
      const previous = tasks.value || []
      const oldest = !more && loadedMore ? previous.at(-1)?.id : undefined
      const rows = more ? [...previous] : []
      const seen = new Set(rows.map(row => row.id))
      let cursor = more ? nextBefore.value : null
      let currentActive = activeTasks.value
      do {
        const result = await options.requestRpc('thread/delegations', { thread_id: source, ...(cursor ? { before: cursor } : {}) })
        if (revision !== current) return
        if (!cursor) { currentActive = Array.isArray(result.active_tasks) ? result.active_tasks as SundayDelegation[] : undefined; recentOutcomes.value = Array.isArray(result.recent_outcomes) ? result.recent_outcomes as SundayOutcome[] : [] }
        const page = result.tasks as SundayDelegation[]
        if (!Array.isArray(page)) throw new Error('Invalid delegation response')
        for (const row of page) if (!seen.has(row.id)) { rows.push(row); seen.add(row.id) }
        const next = typeof result.next_before === 'number' ? result.next_before : null
        if (next && cursor && next >= cursor) throw new Error('Invalid delegation cursor')
        cursor = next
      } while (oldest && !seen.has(oldest) && cursor && rows.length < previous.length + 50)
      tasks.value = rows
      activeTasks.value = currentActive
      nextBefore.value = cursor
      if (more) loadedMore = true
      error.value = false
    } catch {
      if (revision === current) error.value = true
    } finally {
      pending = false
      if (dirty) { dirty = false; void refresh() }
      else if (morePending) { morePending = false; void refresh(true) }
    }
  }
  watch([options.sessionId, options.connection], () => {
    revision++
    dirty = false
    morePending = false
    loadedMore = false
    recentOutcomes.value = []
    tasks.value = undefined
    activeTasks.value = undefined
    nextBefore.value = null
    error.value = false
    void refresh()
  }, { immediate: true })
  watch(options.lastEvent, event => {
    if (!event) return
    const source = options.sessionId.value
    if (['conversation/delegationRequested', 'conversation/delegationOutcome'].includes(event.method) && event.thread_id === source) void refresh()
    if (event.method === 'conversation/delegationsChanged' || event.method === 'session/updated') {
      if (event.thread_id === source || tasks.value?.some(row => row.thread_id === event.thread_id) || activeTasks.value?.some(row => row.thread_id === event.thread_id)) void refresh()
    }
  }, { flush: 'sync' })
  if (options.lastThreadDeletion) watch(options.lastThreadDeletion, change => {
    if (!change) return
    const target = change.thread_id || change.entity_id
    if (!target) return
    if (pending || tasks.value?.some(row => row.thread_id === target) || activeTasks.value?.some(row => row.thread_id === target) || recentOutcomes.value.some(row => row.thread_id === target)) void refresh()
  }, { flush: 'sync' })
  return { tasks, activeTasks, recentOutcomes, error, nextBefore, refresh, more: () => refresh(true) }
}

export function delegationDisplayStatus(task: SundayDelegation): string {
  if (task.outcome_status === 'confirmed') return 'completed'
  if (['failed', 'cancelled', 'skipped'].includes(task.status)) return task.status
  if (task.status === 'completed' && task.outcome_status) return 'outcome_pending'
  if (task.outcome_status === 'stage_completed') return 'stage_completed'
  return task.status
}
