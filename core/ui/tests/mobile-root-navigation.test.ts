import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import LamToolsApp from '@/app/LamToolsApp.vue'
import { t } from '@/i18n/index.ts'
import { createLamToolsRuntime } from '@/app/runtime'
import type { LamToolsTransport, TransportHttpResponse, TransportRequest } from '@/transport'

vi.mock('@tauri-apps/api/event', () => ({ listen: async () => () => {} }))
vi.mock('@tauri-apps/api/core', async importOriginal => ({ ...await importOriginal<Record<string, unknown>>(), invoke: async () => ({}) }))

function response(body: unknown, status = 200): TransportHttpResponse {
  return { status, headers: {}, body: new TextEncoder().encode(JSON.stringify(body)) }
}

afterEach(() => {
  localStorage.clear()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

async function fixture() {
  const transport: LamToolsTransport = {
    connect: async () => {}, close: () => {},
    request: (async (req: TransportRequest) => {
      if (req.kind !== 'http') return {}
      if (req.path === '/projects') return response({ projects: [{ id: 'project', name: 'Fixture', work_root: 'E:/fixture' }, { id: 'sunday:home:fixture', name: 'Sunday', work_root: 'E:/fixture-sunday' }] })
      if (req.path === '/sessions') return response([{ id: 'sunday:protagonist:fixture', title: 'Sunday', project_id: 'sunday:home:fixture' }, { id: 'chat', title: 'Fixture chat', project_id: 'project' }, { id: 'other', title: 'Other chat', project_id: 'project' }])
      return response({})
    }) as LamToolsTransport['request'],
    send: () => {}, subscribe: () => () => {}, onState: () => () => {}, getState: () => 'connected',
  }
  const runtime = createLamToolsRuntime({
    transport, platform: 'mobile', capabilities: { filePicker: false, notifications: false, desktopWindow: false },
    clientFactory: { createClient: callbacks => ({
      connect: async () => { callbacks.onConnectionState('open') },
      close: () => {}, respondServerRequest: () => false,
      request: async (_method, params) => {
        return { snapshot: { thread_id: String(params?.thread_id || 'chat'), snapshot_seq: 0, status: 'idle', turns: {}, items: {}, item_order: [], queue: [], requests: {} } }
      },
    }) },
  })
  vi.spyOn(runtime, 'requestRpc').mockImplementation(async method => {
    if (method === 'config.providers.list') return { providers: [{ id: 'p', name: 'Fixture', has_api_key: true }] }
    if (method === 'config.models.list') return { models: [{ id: 'm', model_id: 'fixture', provider_id: 'p', capability: 'text' }], scene_models: { chat: 'm' } }
    if (method === 'session.sunday.archives') return { archives: [{ id: 'archive', created_at: '2026-12-30T05:00:00Z', item_count: 2 }], next_offset: null }
    if (method === 'session.sunday.reset') return { reset: true }
    return {}
  })
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
  vi.stubGlobal('CSS', {})
  vi.stubGlobal('matchMedia', vi.fn(query => ({ matches: query.includes('reduced-motion'), media: query, addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {}, dispatchEvent: () => true })))
  const scrollIntoView = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'scrollIntoView')
  Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', { configurable: true, value: vi.fn() })
  const wrapper = mount(LamToolsApp, { attachTo: document.body, props: { runtime }, global: { stubs: { Teleport: true } } })
  await flushPromises()
  const cleanup = () => {
    wrapper.unmount()
    if (scrollIntoView) Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', scrollIntoView)
    else Reflect.deleteProperty(HTMLElement.prototype, 'scrollIntoView')
  }
  return { wrapper, cleanup, runtime }
}


it('switches directly between Sunday and project conversations and returns from More', async () => {
  const eventually = (assert: () => void) => vi.waitFor(assert, { timeout: 5000 })
  const { wrapper, cleanup } = await fixture()
  try {
    const nav = (id: string) => wrapper.get(`[data-mobile-nav="${id}"]`)
    await eventually(() => expect(nav('sunday').attributes('disabled')).toBeUndefined())
    expect(wrapper.findAll('[data-mobile-nav]')).toHaveLength(3)
    expect(wrapper.find('[data-mobile-chat-list]').exists()).toBe(true)
    expect(wrapper.find('[data-mobile-chat-session="sunday:protagonist:fixture"]').exists()).toBe(false)
    await nav('sunday').trigger('click')
    await eventually(() => expect(nav('sunday').attributes('aria-current')).toBe('page'))
    expect(wrapper.find('[data-source-session-id="sunday:protagonist:fixture"]').exists()).toBe(true)
    expect(wrapper.find('[data-mobile-chat-back]').exists()).toBe(false)
    await nav('settings').trigger('click')
    await eventually(() => expect(wrapper.find('.mobile-settings-overview').exists()).toBe(true))
    expect(wrapper.find('[data-settings-section="arrange"]').exists()).toBe(true)
    await wrapper.get('[data-settings-section="library"]').trigger('click')
    await eventually(() => expect(wrapper.find('[data-ui-id="library.root"]').exists()).toBe(true))
    await wrapper.get('[data-full-area-back]').trigger('click')
    await eventually(() => expect(wrapper.find('.mobile-settings-overview').exists()).toBe(true))
    await wrapper.get('[data-settings-section="arrange"]').trigger('click')
    await eventually(() => expect(wrapper.findComponent({ name: 'CoreArrangeManager' }).exists()).toBe(true))
    await nav('settings').trigger('click')
    await eventually(() => expect(wrapper.find('.mobile-settings-overview').exists()).toBe(true))
    await nav('chat').trigger('click')
    await eventually(() => expect(wrapper.find('[data-mobile-chat-list]').exists()).toBe(true))
    await wrapper.get('[data-mobile-chat-session="chat"]').trigger('click')
    await eventually(() => expect(wrapper.find('[data-source-session-id="chat"]').exists()).toBe(true))
    expect(wrapper.find('[data-mobile-bottom-nav]').exists()).toBe(false)
  } finally { cleanup() }
}, 20000)


it('routes the Sunday-only menu to durable archive actions', async () => {
  const { wrapper, cleanup, runtime } = await fixture()
  try {
    await wrapper.get('[data-mobile-nav="sunday"]').trigger('click')
    await vi.waitFor(() => expect(wrapper.find('[data-mobile-chat-more]').exists()).toBe(true))
    const open = async (key: string) => {
      await wrapper.get('[data-mobile-chat-more]').trigger('click')
      await vi.waitFor(() => expect(wrapper.findAll('[role="menuitem"]').some(item => item.text() === t(key))).toBe(true))
      await wrapper.findAll('[role="menuitem"]').find(item => item.text() === t(key))!.trigger('click')
      await flushPromises()
    }
    await open('sundayHistoryReset')
    expect(wrapper.find('.core-confirm__submit').exists()).toBe(true)
    await wrapper.get('.core-confirm__submit').trigger('click')
    await vi.waitFor(() => expect(runtime.requestRpc).toHaveBeenCalledWith('session.sunday.reset', expect.objectContaining({ thread_id: 'sunday:protagonist:fixture', client_message_id: expect.any(String) })))
    await flushPromises()
    await open('sundayHistoryArchives')
    await vi.waitFor(() => expect(wrapper.find('[data-sunday-archive-id="archive"]').exists()).toBe(true))
  } finally { cleanup() }
}, 15000)
