
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import SundayRemoteDesktop from '../src/components/SundayRemoteDesktop.vue'
import type { CrossDeskNativeState } from '../src/remote-desktop/crossdesk-original'
import type { TransportHttpRequest } from '../src/transport/types'

const session = 'a'.repeat(22)
const response = (body: object, status = 200) => ({ status, headers: {}, body: new TextEncoder().encode(JSON.stringify(body)) })
let unmount: (() => void) | undefined
beforeEach(() => {
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
})
afterEach(() => {
  unmount?.()
  unmount = undefined
  vi.unstubAllGlobals()
})

function testViewer(retryDetail?: string) {
  let notify: (state: CrossDeskNativeState) => void = () => {}
  let requests = 0
  const viewer = {
    viewport: vi.fn(async () => {}),
    command: vi.fn(async () => true),
    close: vi.fn(async () => {}),
    subscribe: vi.fn((callback: typeof notify) => { notify = callback; return () => {} }),
  }
  const send = vi.fn(async ({ path }: TransportHttpRequest) => {
    if (path.endsWith('/request')) {
      requests++
      if (requests === 2 && retryDetail) return response({ detail: retryDetail }, 403)
      return response({ id: session, engine: 'crossdesk', crossDeskParityVersion: 1, state: 'active' })
    }
    if (path.endsWith('/state')) return response({ id: session, state: 'active', crossDeskParityVersion: 1 })
    if (path.endsWith('/stop')) return response({ id: session, state: 'ended' })
    throw new Error('Unexpected remote request')
  })
  const wrapper = mount(SundayRemoteDesktop, {
    props: {
      send, paired: true,
      nativeMedia: { peer: 'fixture-device', port: { crossDesk: { open: async () => viewer } } } as never,
    },
    attachTo: document.body,
    global: { stubs: { Teleport: true } },
  })
  unmount = () => wrapper.unmount()
  return { wrapper, send, viewer, fire: (event: CrossDeskNativeState) => notify(event) }
}
const paint = { kind: 'frame-submitted', width: 1280, height: 720 } as const

it('makes control unavailable during reconnect and waits for the native input receipt after a fresh paint', async () => {
  const { wrapper, fire, viewer } = testViewer()
  await flushPromises()
  expect(viewer.subscribe).toHaveBeenCalledOnce()
  fire(paint)
  fire({ kind: 'ready-for-native-input' })
  await flushPromises()
  expect(wrapper.text()).not.toContain('画面已恢复，正在恢复操作')

  fire({ kind: 'connecting' })
  await flushPromises()
  expect(wrapper.find('[data-remote-connection-progress]').text()).toContain('正在重连')
  expect(wrapper.text()).not.toContain('画面已恢复，正在恢复操作')
  expect(wrapper.text()).not.toContain('控制中')

  fire(paint)
  await flushPromises()
  expect(wrapper.find('[role=status].remote-recovery-badge, [role=status].remote-enabling').text()).toContain('画面已恢复，正在恢复操作')
  expect(wrapper.text()).not.toContain('控制中')
  await wrapper.get('canvas').trigger('keydown', { key: 'Enter' })
  await flushPromises()
  expect(viewer.command).not.toHaveBeenCalled()

  fire({ kind: 'ready-for-native-input' })
  await flushPromises()
  expect(wrapper.text()).not.toContain('画面已恢复，正在恢复操作')
  await wrapper.get('canvas').trigger('keydown', { key: 'Enter' })
  await flushPromises()
  expect(viewer.command).toHaveBeenCalledWith({ op: 'keys', keys: ['enter'] })
  fire({ kind: 'input-revoked' })
  await flushPromises()
  expect(wrapper.text()).not.toContain('画面已恢复，正在恢复操作')
})

it.each([
  ['这台已配对设备未获远控权限', '需要重新授权远控'],
  ['未授权', '无法确认远控权限'],
])('distinguishes verified remote refusal from a generic transport refusal (%s)', async (detail, title) => {
  const { wrapper, fire, send } = testViewer(detail)
  await flushPromises()
  fire(paint)
  fire({ kind: 'ready-for-native-input' })
  await flushPromises()
  fire({ kind: 'ended' })
  await flushPromises()
  expect(wrapper.get('[role=alert]').text()).toContain(title)
  expect(send.mock.calls.filter(([request]) => request.path.endsWith('/request'))).toHaveLength(2)
  expect(wrapper.find('.remote-connection-progress__retry').exists()).toBe(false)
})



it('does not report visual or complete recovery when the input signal arrives before paint', async () => {
  const { wrapper, fire } = testViewer()
  await flushPromises()
  fire(paint)
  fire({ kind: 'ready-for-native-input' })
  await flushPromises()
  fire({ kind: 'connecting' })
  fire({ kind: 'ready-for-native-input' })
  await flushPromises()
  expect(wrapper.get('[data-remote-connection-progress]').text()).toContain('正在重连')
  expect(wrapper.text()).not.toContain('画面已恢复')
})

it('reports a previous native session that did not close without starting a replacement', async () => {
  const { wrapper, fire, viewer, send } = testViewer()
  await flushPromises()
  fire(paint)
  fire({ kind: 'ready-for-native-input' })
  await flushPromises()
  viewer.close.mockRejectedValueOnce(new Error('Fixture close failure'))
  fire({ kind: 'ended' })
  await flushPromises()
  expect(wrapper.get('[role=alert]').text()).toContain('上一次远控未关闭')
  expect(wrapper.get('[role=alert]').text()).not.toContain('Fixture close failure')
  expect(send.mock.calls.filter(([request]) => request.path.endsWith('/request'))).toHaveLength(1)
})
