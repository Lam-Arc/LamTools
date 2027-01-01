import { shallowRef, type Ref } from 'vue'
import type { ProjectGroup } from '@/types.ts'

export const SIDEBAR_ORDER_NAMESPACE = 'core.sidebarOrder'
export interface SidebarOrder {
  projectIds?: string[]
  sessionOrders?: Record<string, string[]>
  pinnedProjects?: string[]
  pinnedSessions?: string[]
}
type Request = (method: string, params: Record<string, unknown>) => Promise<Record<string, unknown>>

function ids(value: unknown): string[] | undefined {
  if (!Array.isArray(value)) return undefined
  return [...new Set(value.filter((id): id is string => typeof id === 'string' && id.length > 0))]
}
export function normalizeSidebarOrder(value: unknown): SidebarOrder {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return {}
  const raw = value as Record<string, unknown>
  const result: SidebarOrder = {}
  for (const key of ['projectIds', 'pinnedProjects', 'pinnedSessions'] as const) {
    const order = ids(raw[key])
    if (order) result[key] = order
  }
  if (raw.sessionOrders && typeof raw.sessionOrders === 'object' && !Array.isArray(raw.sessionOrders)) {
    result.sessionOrders = Object.fromEntries(Object.entries(raw.sessionOrders).flatMap(([key, value]) => {
      const order = ids(value)
      return order ? [[key, order]] : []
    }))
  }
  return result
}
function combine(base: SidebarOrder, patch: SidebarOrder): SidebarOrder {
  return { ...base, ...patch, ...(patch.sessionOrders ? { sessionOrders: { ...base.sessionOrders, ...patch.sessionOrders } } : {}) }
}
function rank<T extends { id: string }>(items: readonly T[], order: readonly string[], unlistedFirst = false): T[] {
  const byId = new Map(items.map(item => [item.id, item]))
  const ordered = order.flatMap(id => {
    const item = byId.get(id)
    byId.delete(id)
    return item ? [item] : []
  })
  return unlistedFirst ? [...byId.values(), ...ordered] : [...ordered, ...byId.values()]
}
export function projectGroupsInSharedOrder<T extends ProjectGroup>(groups: readonly T[], order: SidebarOrder): T[] {
  return rank(groups, order.projectIds || []).map(group => ({
    ...group,
    sessions: rank([...group.sessions].sort((a, b) => {
      const time = (value: string | undefined) => Date.parse(value || '') || 0
      return time(b.createdAt) - time(a.createdAt)
    }), order.sessionOrders?.[group.id] || [], true),
  }))
}
function readLegacy(groups: readonly ProjectGroup[], desktop: boolean): SidebarOrder {
  const prefix = 'lamtools-core.sidebar.pinned-projects'
  const read = (suffix: string): unknown => {
    try { return JSON.parse(localStorage.getItem(prefix + suffix) || 'null') } catch { return null }
  }
  const projects = new Set(groups.map(group => group.id))
  const sessions = new Set(groups.flatMap(group => group.sessions.map(item => item.id)))
  const result = normalizeSidebarOrder({
    ...(desktop ? { projectIds: read('.order.projects'), sessionOrders: read('.order.sessions'), pinnedProjects: read('') } : {}),
    pinnedSessions: read('.sessions'),
  })
  if (result.projectIds) result.projectIds = result.projectIds.filter(id => projects.has(id))
  if (result.pinnedProjects) result.pinnedProjects = result.pinnedProjects.filter(id => projects.has(id))
  if (result.pinnedSessions) result.pinnedSessions = result.pinnedSessions.filter(id => sessions.has(id))
  if (result.sessionOrders) result.sessionOrders = Object.fromEntries(groups.flatMap(group => {
    const order = result.sessionOrders?.[group.id]
    const available = new Set(group.sessions.map(item => item.id))
    const filtered = order?.filter(id => available.has(id))
    return filtered?.length ? [[group.id, filtered]] : []
  }))
  return Object.fromEntries(Object.entries(result).filter(([, value]) => Array.isArray(value) ? value.length > 0 : Object.keys(value).length > 0))
}
export function useSidebarOrderSync(request: Request, groups: Readonly<Ref<readonly ProjectGroup[]>>, desktop: boolean) {
  const order = shallowRef<SidebarOrder | null>(null)
  let generation = 0
  let hostGeneration = 0
  let writing = 0
  let dirty = false
  let readAfterWrite = false
  let migrated = false
  async function refresh(): Promise<void> {
    if (writing) { readAfterWrite = true; return }
    const token = ++generation
    try {
      let response = await request('settings.get', { namespace: SIDEBAR_ORDER_NAMESPACE })
      if (token !== generation) return
      const current = normalizeSidebarOrder(response.value)
      // Only seed real, visible legacy IDs; never replay local ordering over a
      // newer Core value. A device with no old ordering leaves migration open.
      if (!migrated && groups.value.length) {
        const legacy = readLegacy(groups.value, desktop)
        const seed = { ...legacy }
        for (const key of ['projectIds', 'pinnedProjects', 'pinnedSessions'] as const) {
          if (current[key] !== undefined) delete seed[key]
        }
        if (seed.sessionOrders) {
          seed.sessionOrders = Object.fromEntries(Object.entries(seed.sessionOrders).filter(([id]) => !(id in (current.sessionOrders || {}))))
          if (!Object.keys(seed.sessionOrders).length) delete seed.sessionOrders
        }
        if (Object.keys(seed).length) {
          response = await request('settings.update', { namespace: SIDEBAR_ORDER_NAMESPACE, value: { ...seed, initialize: true } })
          if (token !== generation) return
        }
        migrated = true
      }
      order.value = normalizeSidebarOrder(response.value)
      dirty = false
    } catch { /* Retain the last verified result during a transient disconnect. */ }
  }
  async function save(patch: SidebarOrder): Promise<boolean> {
    const host = hostGeneration
    ++generation
    if (writing) readAfterWrite = true
    writing++
    order.value = combine(order.value || {}, patch)
    const optimistic = order.value
    try {
      const response = await request('settings.update', { namespace: SIDEBAR_ORDER_NAMESPACE, value: patch })
      if (host !== hostGeneration) return false
      if (order.value === optimistic) order.value = normalizeSidebarOrder(response.value)
      return true
    } catch {
      if (host === hostGeneration) dirty = true
      return false
    }
    finally {
      if (host === hostGeneration) writing--
      if (host === hostGeneration && !writing && (readAfterWrite || dirty)) {
        readAfterWrite = false
        void refresh()
      }
    }
  }
  function reset(): void {
    ++generation
    ++hostGeneration
    writing = 0
    order.value = null
    migrated = false
    dirty = false
    readAfterWrite = false
  }
  return { order, refresh, save, reset }
}
