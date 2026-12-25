import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import LamToolsApp from '@/app/LamToolsApp.vue'
import { createLamToolsRuntime } from '@/app/runtime'
import type { LamToolsTransport, TransportHttpResponse, TransportRequest } from '@/transport'

vi.mock('@tauri-apps/api/event', () => ({ listen: async () => () => {} }))

function response(body: unknown, status = 200): TransportHttpResponse {
  return { status, headers: {}, body: new TextEncoder().encode(JSON.stringify(body)) }
}

afterEach(() => {
  localStorage.clear()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

async function fixture() {
  const requests: Array<{ req: TransportRequest; resolve: (value: TransportHttpResponse) => void }> = []
  const transport: LamToolsTransport = {
    connect: async () => {}, close: () => {},
    request: (async (req: TransportRequest) => {
      if (req.kind !== 'http') return {}
      if (/^\/sessions\/(?:chat|other)\/attachments\/reference/.test(req.path)) {
        return await new Promise<TransportHttpResponse>(resolve => requests.push({ req, resolve }))
      }
      if (req.path === '/projects') return response({ projects: [{ id: 'project', name: 'Fixture', work_root: 'E:/fixture' }] })
      if (req.path === '/sessions') return response([{ id: 'chat', title: 'Fixture chat', project_id: 'project' }, { id: 'other', title: 'Other chat', project_id: 'project' }])
      return response({})
    }) as LamToolsTransport['request'],
    send: () => {}, subscribe: () => () => {}, onState: () => () => {}, getState: () => 'connected',
  }
  let sent: Record<string, unknown> | undefined
  let accept!: (value: Record<string, unknown>) => void
  const turnReply = new Promise<Record<string, unknown>>(resolve => { accept = resolve })
  const runtime = createLamToolsRuntime({
    transport, platform: 'desktop', capabilities: { filePicker: false, notifications: false, desktopWindow: false },
    clientFactory: { createClient: callbacks => ({
      connect: async () => { callbacks.onConnectionState('open') },
      close: () => {}, respondServerRequest: () => false,
      request: async (method, params) => {
        if (method === 'turn/start') { sent = params; return turnReply }
        return { snapshot: { thread_id: String(params?.thread_id || 'chat'), snapshot_seq: 0, status: 'idle', turns: {}, items: {}, item_order: [], queue: [], requests: {} } }
      },
    }) },
  })
  vi.spyOn(runtime, 'requestRpc').mockImplementation(async method => {
    if (method === 'config.providers.list') return { providers: [{ id: 'p', name: 'Fixture', has_api_key: true }] }
    if (method === 'config.models.list') return { models: [{ id: 'm', model_id: 'fixture', provider_id: 'p', capability: 'text' }], scene_models: { chat: 'm' } }
    return {}
  })
  vi.stubGlobal('CSS', {})
  vi.stubGlobal('matchMedia', vi.fn(query => ({ matches: query.includes('reduced-motion'), media: query, addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {}, dispatchEvent: () => true })))
  const scrollIntoView = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'scrollIntoView')
  Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', { configurable: true, value: vi.fn() })
  const wrapper = mount(LamToolsApp, { attachTo: document.body, props: { runtime }, global: { stubs: { Teleport: true } } })
  await flushPromises()
  await wrapper.get('[data-session-select="chat"]').trigger('click')
  await flushPromises()
  const cleanup = () => {
    wrapper.unmount()
    if (scrollIntoView) Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', scrollIntoView)
    else Reflect.deleteProperty(HTMLElement.prototype, 'scrollIntoView')
  }
  const drop = (...names: string[]) => window.dispatchEvent(new CustomEvent('lamtools:drop-files', { detail: names.map(name => `E:/fixture/${name}`) }))
  const succeed = (index: number, name: string, id: string) => requests[index].resolve(response({ id, filename: name, size: 5, mime_type: 'text/plain', preview_type: 'text', path: `E:/fixture/${name}` }))
  return { wrapper, runtime, requests, drop, succeed, cleanup, sent: () => sent, accept }
}

it('keeps the first attachment visible during upload and offers a real retry after failure', async () => {
  const { wrapper, runtime, requests, drop, succeed, cleanup } = await fixture()
  try {
    drop('document.txt')
    await flushPromises()
    expect(requests).toHaveLength(1)
    expect(runtime.workbench.composerText.value).toContain('pending://')
    expect(wrapper.find('.attachment-entry--uploading').exists()).toBe(true)
    expect(runtime.workbench.attachments.value).toEqual([])
    requests[0].resolve(response({ detail: 'fixture upload unavailable' }, 503))
    await flushPromises()
    expect(wrapper.find('.attachment-entry--failed').exists()).toBe(true)
    await wrapper.get('[data-attachment-retry]').trigger('click')
    await flushPromises()
    expect(requests).toHaveLength(2)
    expect(wrapper.find('.attachment-entry--uploading').exists()).toBe(true)
    succeed(1, 'document.txt', 'uploaded-fixture')
    await flushPromises()
    expect(wrapper.find('.attachment-entry--failed').exists()).toBe(false)
    expect(runtime.workbench.composerText.value).not.toContain('pending://')
    expect(runtime.workbench.attachments.value).toMatchObject([{ attachment_id: 'uploaded-fixture' }])
  } finally {
    cleanup()
  }
})


it('keeps failures and unfinished files separate in a batch', async () => {
  const { wrapper, runtime, requests, drop, succeed, cleanup } = await fixture()
  try {
    drop('first.txt', 'second.txt')
    await flushPromises()
    expect(wrapper.findAll('.attachment-entry--uploading')).toHaveLength(2)
    requests[0].resolve(response({ detail: 'fixture refused' }, 503))
    await flushPromises()
    expect(requests).toHaveLength(2)
    expect(wrapper.findAll('.attachment-entry--uploading')).toHaveLength(1)
    expect(wrapper.findAll('.attachment-entry--failed')).toHaveLength(1)
    succeed(1, 'second.txt', 'second')
    await flushPromises()
    expect(runtime.workbench.attachments.value).toMatchObject([{ attachment_id: 'second' }])
    await wrapper.get('[data-attachment-retry]').trigger('click')
    await flushPromises()
    expect(requests).toHaveLength(3)
    succeed(2, 'first.txt', 'first')
    await flushPromises()
    expect(wrapper.findAll('.attachment-entry')).toHaveLength(2)
    expect(wrapper.find('.attachment-entry--failed').exists()).toBe(false)
    expect(runtime.workbench.attachments.value.map(item => item.type === 'attachment' && item.attachment_id)).toEqual(['second', 'first'])
  } finally { cleanup() }
})

it('a late upload from another session cannot erase the current pending file', async () => {
  const { wrapper, runtime, requests, drop, succeed, cleanup } = await fixture()
  try {
    drop('old.txt')
    await flushPromises()
    await wrapper.get('[data-session-select="other"]').trigger('click')
    await flushPromises()
    drop('new.txt')
    await flushPromises()
    expect(requests).toHaveLength(2)
    expect(wrapper.find('.attachment-entry--uploading').text()).toContain('new.txt')
    succeed(0, 'old.txt', 'old')
    await flushPromises()
    expect(wrapper.find('.attachment-entry--uploading').text()).toContain('new.txt')
    expect(runtime.workbench.composerText.value).not.toContain('old.txt')
    requests[1].resolve(response({ detail: 'fixture refused' }, 503))
    await flushPromises()
    expect(wrapper.find('.attachment-entry--failed').text()).toContain('new.txt')
    expect(runtime.workbench.attachments.value).toEqual([])
  } finally { cleanup() }
})

it('an accepted submission clears only sent files, not an upload begun while awaiting its receipt', async () => {
  const { wrapper, runtime, requests, drop, succeed, cleanup, sent, accept } = await fixture()
  try {
    drop('sent.txt')
    await flushPromises()
    succeed(0, 'sent.txt', 'sent')
    await flushPromises()
    expect(runtime.workbench.attachments.value).toMatchObject([{ attachment_id: 'sent' }])
    const submitting = runtime.workbench.composer.submit({ clearComposer: true })
    await vi.waitFor(() => expect(sent()?.client_message_id).toBeTypeOf('string'))
    drop('new.txt')
    await flushPromises()
    expect(requests).toHaveLength(2)
    accept({ events: [{ event_id: 'accepted', seq: 1, thread_id: 'chat', turn_id: 'fixture-turn', client_message_id: sent()!.client_message_id, method: 'turn/accepted', created_at: new Date().toISOString(), payload: { input: [] } }] })
    await submitting
    await flushPromises()
    expect(runtime.workbench.attachments.value).toEqual([])
    expect(wrapper.find('.attachment-entry--uploading').text()).toContain('new.txt')
    expect(wrapper.text()).not.toContain('sent.txt')
    requests[1].resolve(response({ detail: 'fixture refused' }, 503))
    await flushPromises()
    expect(wrapper.find('.attachment-entry--failed').text()).toContain('new.txt')
  } finally { cleanup() }
})


it('removing an uploading attachment does not resurrect it when the late response succeeds', async () => {
  const { wrapper, runtime, requests, drop, succeed, cleanup } = await fixture()
  try {
    drop('removed.txt')
    await flushPromises()
    expect(requests).toHaveLength(1)
    await wrapper.get('[data-attachment-remove]').trigger('click')
    await flushPromises()
    expect(wrapper.find('.attachment-entry').exists()).toBe(false)
    expect(runtime.workbench.composerText.value).not.toContain('removed.txt')
    succeed(0, 'removed.txt', 'removed')
    await flushPromises()
    expect(wrapper.find('.attachment-entry').exists()).toBe(false)
    expect(runtime.workbench.attachments.value).toEqual([])
    expect(runtime.workbench.composerText.value).not.toContain('removed.txt')
    expect(requests).toHaveLength(1)
  } finally { cleanup() }
})


it('returns to a failed attachment with its original retry action after switching chats', async () => {
  const { wrapper, runtime, requests, drop, succeed, cleanup } = await fixture()
  try {
    drop('failed.txt')
    await flushPromises()
    requests[0].resolve(response({ detail: 'fixture refused' }, 503))
    await flushPromises()
    expect(wrapper.find('.attachment-entry--failed').exists()).toBe(true)
    await wrapper.get('[data-session-select="other"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('.attachment-entry--failed').exists()).toBe(false)
    await wrapper.get('[data-session-select="chat"]').trigger('click')
    await flushPromises()
    expect(runtime.workbench.composerText.value).toContain('pending://')
    expect(wrapper.find('.attachment-entry--failed').text()).toContain('failed.txt')
    expect(requests).toHaveLength(1)
    await wrapper.get('[data-attachment-retry]').trigger('click')
    await flushPromises()
    expect(requests).toHaveLength(2)
    succeed(1, 'failed.txt', 'recovered')
    await flushPromises()
    expect(runtime.workbench.attachments.value).toMatchObject([{ attachment_id: 'recovered' }])
  } finally { cleanup() }
})

it('settles an upload in the original parked chat, then restores its actual uploaded attachment', async () => {
  const { wrapper, runtime, requests, drop, succeed, cleanup } = await fixture()
  try {
    drop('parked.txt')
    await flushPromises()
    await wrapper.get('[data-session-select="other"]').trigger('click')
    await flushPromises()
    succeed(0, 'parked.txt', 'parked')
    await flushPromises()
    expect(wrapper.find('.attachment-entry').exists()).toBe(false)
    expect(runtime.workbench.attachments.value).toEqual([])
    await wrapper.get('[data-session-select="chat"]').trigger('click')
    await flushPromises()
    expect(runtime.workbench.composerText.value).toContain('E:/fixture/parked.txt')
    expect(wrapper.find('.attachment-entry').text()).toContain('parked.txt')
    expect(runtime.workbench.attachments.value).toMatchObject([{ attachment_id: 'parked' }])
    expect(requests).toHaveLength(1)
  } finally { cleanup() }
})

it('retains a failure that arrives while its originating chat is parked', async () => {
  const { wrapper, runtime, requests, drop, cleanup } = await fixture()
  try {
    drop('parked-failed.txt')
    await flushPromises()
    await wrapper.get('[data-session-select="other"]').trigger('click')
    await flushPromises()
    requests[0].resolve(response({ detail: 'fixture refused parked' }, 503))
    await flushPromises()
    expect(wrapper.find('.attachment-entry').exists()).toBe(false)
    await wrapper.get('[data-session-select="chat"]').trigger('click')
    await flushPromises()
    expect(runtime.workbench.composerText.value).toContain('pending://')
    expect(wrapper.find('.attachment-entry--failed').text()).toContain('parked-failed.txt')
    expect(wrapper.find('[data-attachment-retry]').exists()).toBe(true)
    expect(requests).toHaveLength(1)
  } finally { cleanup() }
})


it('shows a restarted orphan placeholder as failed and never automatically retransmits it', async () => {
  localStorage.setItem('lamtools-core.composer.draft.chat', '@"pending://lost/restart.txt"')
  const { wrapper, requests, runtime, sent, cleanup } = await fixture()
  try {
    const token = wrapper.get('.composer-file-token')
    expect(token.attributes('data-status')).toBe('failed')
    expect(token.attributes('title')).toContain('\u53ef\u79fb\u9664\u540e\u91cd\u65b0\u6dfb\u52a0')
    await token.trigger('mousedown', { button: 0 })
    await flushPromises()
    expect(requests).toHaveLength(0)
    expect(runtime.workbench.attachments.value).toEqual([])
    expect(runtime.workbench.composerText.value).toContain('pending://')
    expect(sent()).toBeUndefined()
  } finally { cleanup() }
})


it('removing a failed tray entry after its inline reference disappears releases the old retry source', async () => {
  const { wrapper, runtime, requests, drop, cleanup } = await fixture()
  try {
    drop('old-source.txt')
    await flushPromises()
    requests[0].resolve(response({ detail: 'fixture refused' }, 503))
    await flushPromises()
    const previous = runtime.workbench.composerText.value
    expect(previous).toContain('pending://')
    const remove = wrapper.get('[data-attachment-remove]')
    // The text is removed and the still-rendered tray's removal action fires
    // before the asynchronous text watcher gets a chance to reconcile it.
    runtime.workbench.composerText.value = ''
    await remove.trigger('click')
    await flushPromises()
    expect(wrapper.find('.attachment-entry').exists()).toBe(false)
    runtime.workbench.composerText.value = previous
    await flushPromises()
    await wrapper.get('.composer-file-token').trigger('mousedown', { button: 0 })
    await flushPromises()
    // A now-orphaned pasted token must not reconstruct the removed source.
    expect(requests).toHaveLength(1)
    expect(wrapper.find('.attachment-entry').exists()).toBe(false)
  } finally { cleanup() }
})
