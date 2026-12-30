import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import PluginDocumentFrame from '@/components/PluginDocumentFrame.vue'

afterEach(() => vi.unstubAllGlobals())

it('accepts layout only on the current download handshake, without invoking any RPC', async () => {
  const channels: Array<{ port1: { onmessage: ((e: unknown) => void) | null; postMessage: ReturnType<typeof vi.fn>; close: ReturnType<typeof vi.fn> }; port2: object }> = []
  vi.stubGlobal('MessageChannel', class {
    port1 = { onmessage: null, postMessage: vi.fn(), close: vi.fn() }
    port2 = {}
    constructor() { channels.push(this) }
  })
  const requestRpc = vi.fn()
  const wrapper = mount(PluginDocumentFrame, { attachTo: document.body, props: {
    page: { plugin: 'easynet', id: 'transfer', title: '下载', entry_url: '/api/core/plugin-system/easynet/assets/ui/index.html' },
    scope: { instanceId: 'test-download', workRoot: '' }, visible: true, contentHeight: true, requestRpc,
  } })
  try {
    const frame = wrapper.get('iframe').element as HTMLIFrameElement
    vi.spyOn(frame.contentWindow!, 'postMessage').mockImplementation(() => {})
    const challenge = new URLSearchParams(new URL(frame.src).hash.slice(1)).get('sunday')
    const connect = () => window.dispatchEvent(new MessageEvent('message', { source: frame.contentWindow, origin: 'null', data: { type: 'sunday:connect', challenge } }))
    connect()
    const stale = channels[0].port1.onmessage!
    stale({ data: { type: 'sunday:document-height', height: 812 } })
    await flushPromises()
    expect(frame.style.height).toBe('812px')
    for (const height of [Infinity, 50000, -5, '999']) channels[0].port1.onmessage!({ data: { type: 'sunday:document-height', height } })
    await flushPromises()
    expect(frame.style.height).toBe('812px')
    connect()
    stale({ data: { type: 'sunday:document-height', height: 220 } })
    await flushPromises()
    expect(frame.style.height).toBe('812px')
    channels[1].port1.onmessage!({ data: { type: 'sunday:document-height', height: 540 } })
    await flushPromises()
    expect(frame.style.height).toBe('540px')
    await wrapper.setProps({ page: { plugin: 'easynet', id: 'proxy', title: '代理', entry_url: '/api/core/plugin-system/easynet/assets/ui/index.html' } })
    channels[1].port1.onmessage!({ data: { type: 'sunday:document-height', height: 700 } })
    await flushPromises()
    expect(frame.style.height).toBe('')
    await wrapper.setProps({ contentHeight: false })
    channels[1].port1.onmessage!({ data: { type: 'sunday:document-height', height: 700 } })
    await flushPromises()
    expect(frame.style.height).toBe('')
    expect(frame.sandbox?.toString() || frame.getAttribute('sandbox')).toBe('allow-scripts allow-downloads')
    expect(requestRpc).not.toHaveBeenCalled()
  } finally { wrapper.unmount() }
})
