import { mount } from '@vue/test-utils'
import { nextTick, ref } from 'vue'
import { afterEach, describe, expect, it } from 'vitest'
import SessionSidebar from '../src/components/SessionSidebar.vue'
import MobileChatList from '../android/components/MobileChatList.vue'
import { projectGroupsInSharedOrder, useSidebarOrderSync, type SidebarOrder } from '../src/composables/useSidebarOrderSync.ts'

const groups = [
  { id: 'p1', name: 'One', sessions: [
    { id: 's1', title: 'First', createdAt: '2026-01-01T00:00:00Z' },
    { id: 's2', title: 'Second', createdAt: '2026-01-02T00:00:00Z' },
    { id: 's3', title: 'New', createdAt: '2026-01-03T00:00:00Z' },
  ] },
  { id: 'p2', name: 'Two', sessions: [{ id: 't1', title: 'Fourth' }] },
]
const saved: SidebarOrder = { projectIds: ['p2', 'p1'], sessionOrders: { p1: ['s1', 's2', 'deleted'] } }
afterEach(() => localStorage.clear())

describe('single sidebar order across clients', () => {
  it('desktop and phone render the same order, including new sessions', async () => {
    const desktop = mount(SessionSidebar, { props: { projectGroups: [], sharedOrder: saved } })
    await desktop.setProps({ projectGroups: groups })
    const phone = mount(MobileChatList, { props: { groups: projectGroupsInSharedOrder(groups, saved), preserveOrder: true } })
    const desktopProjects = desktop.findAll('.project-block').map(node => node.text())
    expect(desktopProjects[0]).toContain('Two')
    expect(desktopProjects[1]).toContain('One')
    const mobileProjects = phone.findAll('[data-mobile-chat-group]').map(node => node.attributes('data-mobile-chat-group'))
    expect(mobileProjects).toEqual(['p2', 'p1'])
    expect(desktop.findAll('[data-session-row]').map(node => node.attributes('data-session-row'))).toEqual(['t1', 's3', 's1', 's2'])
    expect(phone.findAll('[data-mobile-chat-session]').map(node => node.attributes('data-mobile-chat-session'))).toEqual(['t1', 's3', 's1', 's2'])
    // Changing active selection/history is not another reorder.
    await desktop.setProps({ activeSessionId: 's2' })
    expect(desktop.findAll('[data-session-row]').map(node => node.attributes('data-session-row'))).toEqual(['t1', 's3', 's1', 's2'])
    desktop.unmount(); phone.unmount()
  })
  it('reads authoritative order each access and does not send stale legacy state', async () => {
    localStorage.setItem('lamtools-core.sidebar.pinned-projects.order.projects', JSON.stringify(['p1', 'p2']))
    let value: SidebarOrder = saved
    let writes = 0
    const request = async (name: string, params: Record<string, unknown>) => {
      if (name === 'settings.update') {
        writes++
        value = { ...value, ...(params.value as SidebarOrder) }
      }
      return { value }
    }
    const desktop = useSidebarOrderSync(request, ref(groups), true)
    const phone = useSidebarOrderSync(request, ref(groups), false)
    await desktop.refresh()
    await phone.refresh()
    expect(writes).toBe(0)
    expect(phone.order.value).toEqual(desktop.order.value)
    await desktop.save({ projectIds: ['p1', 'p2'] })
    expect(writes).toBe(1)
    await phone.refresh()
    expect(phone.order.value?.projectIds).toEqual(['p1', 'p2'])
  })
  it('ignores a delayed old read after a newer write', async () => {
    let oldRead!: (value: Record<string, unknown>) => void
    const request = (name: string, params: Record<string, unknown>) => name === 'settings.get'
      ? new Promise<Record<string, unknown>>(resolve => { oldRead = resolve })
      : Promise.resolve({ value: params.value })
    const sync = useSidebarOrderSync(request, ref(groups), false)
    const reading = sync.refresh()
    await sync.save({ projectIds: ['p1', 'p2'] })
    oldRead({ value: saved })
    await reading; await nextTick()
    expect(sync.order.value?.projectIds).toEqual(['p1', 'p2'])
  })
  it('discards old write replies when a different host is selected', async () => {
    let finishWrite!: (value: Record<string, unknown>) => void
    const other = { projectIds: ['other'] }
    const sync = useSidebarOrderSync(async (method) => method === 'settings.update'
      ? new Promise<Record<string, unknown>>(resolve => { finishWrite = resolve })
      : { value: other }, ref(groups), false)
    const writing = sync.save({ projectIds: ['p1'] })
    sync.reset()
    await sync.refresh()
    finishWrite({ value: saved })
    expect(await writing).toBe(false)
    expect(sync.order.value).toEqual(other)
  })
  it('refreshes from new host without replaying the prior host state', async () => {
    let value: SidebarOrder = saved
    const sync = useSidebarOrderSync(async () => ({ value }), ref(groups), false)
    await sync.refresh()
    sync.reset()
    value = { projectIds: ['other'] }
    await sync.refresh()
    expect(sync.order.value).toEqual(value)
  })
})
