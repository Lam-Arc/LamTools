import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import SundayHistoryPanel from '@/components/SundayHistoryPanel.vue'
import MessageView from '@/components/MessageView.vue'
import ChatThread from '@/components/ChatThread.vue'
import { createFakeTransport } from './fake-transport'
import { applyCoreAppEvent } from '@/appServer/store.ts'
import { selectCoreWorkbenchMessages } from '@/appServer/workbenchProjection.ts'
import { hydrateSnapshot } from '@/appServer/snapshot.ts'
import type { CoreAppEvent, CoreAppSnapshot } from '@/appServer/protocol.ts'
import type { SundayOutcome } from '@/composables/useSundayDelegations'

const thread = 'sunday:protagonist:archive-test'
const transport = createFakeTransport()
const archive = { id: 'record', created_at: '2026-12-30T05:00:00', item_count: 2 }
function archivedSnapshot() {
  let snapshot = { thread_id: thread, snapshot_seq: 0, revision: 0, status: 'idle', items: {}, item_order: [], turns: {} } as CoreAppSnapshot
  snapshot = applyCoreAppEvent(snapshot, {
    event_id: 'accepted', thread_id: thread, seq: 1, method: 'turn/accepted',
    created_at: archive.created_at, turn_id: 'old-turn', payload: { type: 'turn', input: [{ type: 'text', text: 'archived old user text' }] },
  })
  snapshot = applyCoreAppEvent(snapshot, {
    event_id: 'user', thread_id: thread, seq: 2, method: 'item/started',
    created_at: archive.created_at, turn_id: 'old-turn', item_id: 'old-user',
    payload: { type: 'userMessage', status: 'completed', content: [{ type: 'text', text: 'archived old user text' }] },
  })
  snapshot = applyCoreAppEvent(snapshot, {
    event_id: 'assistant', thread_id: thread, seq: 3, method: 'core/runItem', created_at: archive.created_at,
    payload: { kind: 'message', thread_id: thread, turn_id: 'old-turn', item_id: 'old-assistant',
      event_id: 'assistant', seq: 3, status: 'completed', payload: { type: 'agentMessage', role: 'assistant', content: 'archived old assistant answer' }, created_at_ms: 1798606800000 },
  } as CoreAppEvent)
  return snapshot
}

describe('Sunday history menu dialog', () => {
  it('archives with a stable request id on retry and reports success only after the backend completes', async () => {
    const requestRpc = vi.fn().mockRejectedValueOnce(new Error('lost response')).mockResolvedValueOnce({ archive, reset: true })
    const wrapper = mount(SundayHistoryPanel, {
      props: { mode: 'reset', threadId: thread, requestRpc, transport },
      global: { stubs: { Teleport: true } },
    })
    await flushPromises()
    await wrapper.get('.core-confirm__submit').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('lost response')
    expect(wrapper.emitted('reset')).toBeUndefined()
    await wrapper.get('.core-confirm__submit').trigger('click')
    await flushPromises()
    expect(requestRpc.mock.calls[1]).toEqual(requestRpc.mock.calls[0])
    expect(wrapper.emitted('reset')).toEqual([[thread]])
    expect(wrapper.emitted('close')).toHaveLength(1)
    wrapper.unmount()
  })
  it('opens a retrieved archive and renders both old messages read-only', async () => {
    const requestRpc = vi.fn(async (name: string) => name === 'session.sunday.archives'
      ? { archives: [archive], next_offset: null }
      : name === 'session.sunday.archive.summary' ? { summary: '> Summary of archived conversation' } : { snapshot: archivedSnapshot() })
    const wrapper = mount(SundayHistoryPanel, {
      props: { mode: 'archives', threadId: thread, requestRpc, transport },
      global: { stubs: { Teleport: true } },
    })
    await flushPromises()
    expect(wrapper.find('.sunday-app-dialog__ledger-close').exists()).toBe(false)
    expect(wrapper.find('.archive-back').exists()).toBe(false)
    expect(wrapper.find('[data-sunday-dialog-confirm]').exists()).toBe(true)
    await wrapper.get('[data-sunday-archive-id="record"]').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Summary of archived conversation')
    await wrapper.get('.archive-original').trigger('click')
    await flushPromises()
    expect(requestRpc).toHaveBeenCalledWith('session.sunday.archive.read', { thread_id: thread, archive_id: 'record' })
    expect(wrapper.text()).toContain('archived old user text')
    expect(wrapper.text()).toContain('archived old assistant answer')
    const views = wrapper.findAllComponents(MessageView)
    expect(views.map(view => view.props('msg').role)).toEqual(['user', 'assistant'])
    expect(views.every(v => v.props('decisionsDisabled') && !v.props('messageActions'))).toBe(true)
    expect(views.every(v => v.props('lockedMessageIds').has(v.props('msg').id))).toBe(true)
    expect(wrapper.findAll('[data-message-edit]')).toHaveLength(0)
    await wrapper.get('.archive-back').trigger('click')
    expect(wrapper.find('[data-sunday-archive-id="record"]').exists()).toBe(true)
    await wrapper.get('[data-sunday-dialog-confirm]').trigger('click')
    expect(wrapper.emitted('close')).toHaveLength(1)
    wrapper.unmount()
  })
  it('reconstructs one assistant turn split across archive pages without losing its earlier parts', async () => {
    const full = applyCoreAppEvent(archivedSnapshot(), {
      event_id: 'assistant-later', thread_id: thread, seq: 4, method: 'core/runItem', created_at: archive.created_at,
      payload: { kind: 'message', thread_id: thread, turn_id: 'old-turn', item_id: 'assistant-later',
        event_id: 'assistant-later', seq: 4, status: 'completed', payload: { type: 'agentMessage', role: 'assistant', content: 'later archived answer' }, created_at_ms: 1798606801000 },
    } as CoreAppEvent)
    // The production byte-bound history selector may split a single turn and
    // repeat its contextual user item on each page.
    const page = (id: string, more: boolean): CoreAppSnapshot => ({
      ...full, core: { ...full.core!, items: { [id]: full.core!.items[id] }, item_order: [id] },
      history_page: { char_limit: 200000, character_count: 100, item_count: 2, total_items: 3, has_more: more,
        next_before_item_id: more ? id : null, next_before_seq: more ? 4 : null },
    })
    const requestRpc = vi.fn(async (name: string, params: Record<string, unknown>) => name === 'session.sunday.archives'
      ? { archives: [archive], next_offset: null }
      : name === 'session.sunday.archive.summary' ? { summary: '> Summary of archived conversation' } : { snapshot: params.before_item_id ? page('old-assistant', false) : page('assistant-later', true) })
    const wrapper = mount(SundayHistoryPanel, {
      props: { mode: 'archives', threadId: thread, requestRpc, transport }, global: { stubs: { Teleport: true } },
    })
    try {
      await flushPromises()
      await wrapper.get('[data-sunday-archive-id="record"]').trigger('click')
      await flushPromises()
      await wrapper.get('.archive-original').trigger('click')
      await flushPromises()
      expect(wrapper.text()).toContain('later archived answer')
      await wrapper.get('.archive-more').trigger('click')
      await flushPromises()
      const actual = wrapper.findAllComponents(MessageView).map(view => view.props('msg'))
      const expected = selectCoreWorkbenchMessages(hydrateSnapshot(full))
      expect(actual.map(msg => msg.id)).toEqual(expected.map(msg => msg.id))
      expect(actual.map(msg => msg.parts)).toEqual(expected.map(msg => msg.parts))
      const assistant = () => wrapper.findAllComponents(MessageView).find(view => view.props('msg').role === 'assistant')!
      await assistant().get('.process-summary').trigger('click')
      await flushPromises()
      expect(assistant().props('processExpandedIds').has(assistant().props('msg').id)).toBe(true)
      expect(wrapper.text()).toContain('archived old assistant answer')
      await assistant().get('.process-summary').trigger('click')
      await flushPromises()
      expect(assistant().props('processExpandedIds').has(assistant().props('msg').id)).toBe(false)
      expect(wrapper.find('.archive-more').exists()).toBe(false)
      expect(requestRpc).toHaveBeenLastCalledWith('session.sunday.archive.read', {
        thread_id: thread, archive_id: 'record', before_item_id: 'assistant-later', before_seq: 4,
      })
    } finally { wrapper.unmount() }
  })
  it('shows the summary by default, restores once and confirms deletion before mutating', async () => {
    let removed = false
    const requestRpc = vi.fn(async (name: string) => {
      if (name === 'session.sunday.archives') return { archives: removed ? [] : [archive], next_offset: null }
      if (name === 'session.sunday.archive.summary') return { summary: '> **User**: test summary' }
      if (name === 'session.sunday.archive.restore') return { restored: true }
      if (name === 'session.sunday.archive.delete') { removed = true; return { deleted: true } }
      throw Error(name)
    })
    const wrapper = mount(SundayHistoryPanel, {props:{mode:'archives',threadId:thread,requestRpc,transport},global:{stubs:{Teleport:true}}})
    try {
      await flushPromises()
      await wrapper.get('[data-sunday-archive-id="record"]').trigger('click')
      await flushPromises()
      expect(wrapper.get('.archive-summary').text()).toContain('test summary')
      expect(wrapper.findAllComponents(MessageView)).toHaveLength(0)
      await wrapper.get('[data-sunday-dialog-confirm]').trigger('click')
      await flushPromises()
      expect(requestRpc).toHaveBeenCalledWith('session.sunday.archive.restore',{thread_id:thread,archive_id:'record'})
      expect(wrapper.get('[data-sunday-dialog-confirm]').attributes('disabled')).toBeDefined()
      await wrapper.get('.archive-delete-action').trigger('click')
      expect(wrapper.find('.archive-delete-warning').exists()).toBe(true)
      expect(requestRpc.mock.calls.some(c=>c[0]==='session.sunday.archive.delete')).toBe(false)
      await wrapper.get('.archive-delete-action').trigger('click')
      expect(wrapper.find('.archive-delete-warning').exists()).toBe(false)
      await wrapper.get('.archive-delete-action').trigger('click')
      await wrapper.get('[data-sunday-dialog-confirm]').trigger('click')
      await flushPromises()
      expect(requestRpc).toHaveBeenCalledWith('session.sunday.archive.delete',{thread_id:thread,archive_id:'record'})
      expect(wrapper.find('[data-sunday-archive-id="record"]').exists()).toBe(false)
      expect(wrapper.emitted('reset')).toBeUndefined()
    } finally { wrapper.unmount() }
  })
  it('polls genuine model summary without blocking original history and can cancel deletion while waiting', async () => {
    vi.useFakeTimers()
    let count = 0
    const requestRpc = vi.fn(async (name: string) => {
      if (name === 'session.sunday.archives') return { archives: [archive], next_offset: null }
      if (name === 'session.sunday.archive.summary') return ++count === 1
        ? { status: 'generating' } : { status: 'ready', summary: 'A concise generated result.' }
      if (name === 'session.sunday.archive.read') return { snapshot: archivedSnapshot() }
      throw Error(name)
    })
    const wrapper = mount(SundayHistoryPanel, {props:{mode:'archives',threadId:thread,requestRpc,transport},global:{stubs:{Teleport:true}}})
    try {
      await flushPromises()
      await wrapper.get('[data-sunday-archive-id="record"]').trigger('click')
      await flushPromises()
      expect(wrapper.get('[data-sunday-dialog-confirm]').attributes('disabled')).toBeDefined()
      expect(wrapper.get('.sunday-app-dialog').classes()).toContain('is-compact-heading')
      await wrapper.get('.archive-delete-action').trigger('click')
      expect(wrapper.find('.archive-delete-warning').exists()).toBe(true)
      await wrapper.get('.archive-delete-action').trigger('click')
      expect(wrapper.find('.archive-delete-warning').exists()).toBe(false)
      await wrapper.get('.archive-original').trigger('click')
      await flushPromises()
      expect(wrapper.text()).toContain('archived old user text')
      await vi.advanceTimersByTimeAsync(1000)
      await wrapper.get('.archive-original').trigger('click')
      expect(wrapper.get('.archive-summary').text()).toContain('A concise generated result.')
      expect(requestRpc.mock.calls.some(c=>c[0]==='session.sunday.archive.delete')).toBe(false)
    } finally { wrapper.unmount(); vi.useRealTimers() }
  })

  it('filters old outcome cards from a reset conversation but can show a later outcome', async () => {
    const old = { id: 'old', delegation_id: 'task1', thread_id: 'n', title: 'old receipt title', summary: 'old result', kind: 'completed', created_at: '2026-12-30T04:00:00' } as SundayOutcome
    const fresh = { ...old, id: 'new', title: 'new receipt title', summary: 'new result', created_at: '2026-12-30T06:00:00' } as SundayOutcome
    const wrapper = mount(ChatThread, {
      props: { messages: [], personalAssistant: true, recentOutcomes: [old, fresh], historyStartedAt: '2026-12-30T05:00:00', transport },
    })
    expect(wrapper.text()).not.toContain('old receipt title')
    expect(wrapper.text()).toContain('new receipt title')
    wrapper.unmount()
  })
})
