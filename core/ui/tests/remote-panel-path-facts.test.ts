import { flushPromises, mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import { beforeEach, expect, it, vi } from 'vitest'
import type { Event } from '@tauri-apps/api/event'
import RemoteConnectionPanel from '../src/components/RemoteConnectionPanel.vue'
import type { RemoteConnectionServices } from '../src/components/remoteConnectionServices'

const hostPush = vi.hoisted(() => new Map<string, (event: Event<unknown>) => void>())
vi.mock('@tauri-apps/api/event', () => ({
  listen: vi.fn(async (name, callback) => {
    hostPush.set(name, callback)
    return () => { hostPush.delete(name) }
  }),
}))

const connected = {
  connected: true,
  peer: 'paired-test-computer',
  view: 'connected',
  layers: { transport: true, device: 'authenticated', core: 'ready', session: 'resumed' },
}

beforeEach(() => hostPush.clear())

it.each(['mobile', 'desktop'] as const)('shows live direct → unknown → relay in the one %s connection details', async (platform) => {
  const services: RemoteConnectionServices = {
    invoke: vi.fn(async (command: string) => {
      if (command === 'p2p_status') return { ...connected, path: 'direct', rttMs: 12 }
      if (command === 'p2p_devices') return { devices: [], revoked: [] }
      return {}
    }),
    copy: vi.fn(),
  }
  const hostWindow = window as Window & { __TAURI_INTERNALS__?: unknown }
  hostWindow.__TAURI_INTERNALS__ = { invoke: services.invoke }
  const wrapper = mount(RemoteConnectionPanel, { props: { platform } })
  try {
    await flushPromises()
    await vi.waitFor(() => expect(hostPush.has("p2p-state")).toBe(true))
    expect(wrapper.findAll('[data-p2p-path]')).toHaveLength(1)
    expect(wrapper.get('[data-p2p-path-value]').text()).toBe('直连')
    expect(wrapper.get('[data-p2p-rtt]').text()).toBe('12 ms')

    hostPush.get('p2p-state')!({ event: 'p2p-state', id: 1, payload: { ...connected, path: 'unknown', rttMs: 0 } })
    await nextTick()
    expect(wrapper.get('[data-p2p-path-value]').text()).toBe('正在判定')
    expect(wrapper.find('[data-p2p-rtt]').exists()).toBe(false)

    hostPush.get('p2p-state')!({ event: 'p2p-state', id: 1, payload: { ...connected, path: 'relay', rttMs: 41 } })
    await nextTick()
    expect(wrapper.get('[data-p2p-path-value]').text()).toBe('经中继')
    expect(wrapper.get('[data-p2p-rtt]').text()).toBe('41 ms')
  } finally {
    wrapper.unmount()
    delete hostWindow.__TAURI_INTERNALS__
  }
})

it('does not claim relay before the host has selected a path from an ordinary pairing code', async () => {
  let reject: (reason: Error) => void = () => {}
  const services: RemoteConnectionServices = {
    invoke: vi.fn(async (command: string) => {
      if (command === 'p2p_status') return { connected: false, view: 'offline' }
      if (command === 'p2p_connect') return new Promise((_, fail) => { reject = fail })
      return {}
    }),
    copy: vi.fn(),
  }
  const wrapper = mount(RemoteConnectionPanel, { props: { platform: 'mobile', services } })
  try {
    await flushPromises()
    await wrapper.get('[data-remote-paste-toggle]').trigger('click')
    await wrapper.get('[data-remote-ticket-input]').setValue('sunday3:ordinary-pairing-fixture')
    await wrapper.get('.device-page__paste button').trigger('click')
    expect(wrapper.get('.device-page__progress').text()).toContain('正在连接电脑')
    expect(wrapper.get('.device-page__progress').text()).not.toContain('中继')
  } finally {
    reject(new Error('test fixture finished'))
    await flushPromises()
    wrapper.unmount()
  }
})
