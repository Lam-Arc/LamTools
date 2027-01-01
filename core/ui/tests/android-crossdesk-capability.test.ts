import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { invoke } from '@tauri-apps/api/core'
import AndroidApp from '@/core-app/AndroidApp.vue'
import { queueRemoteDesktop } from '@/core-app/androidRemoteFlow'
import type { LamToolsRuntime } from '@/app/runtime'
import { requestRemoteHttp } from '@/transport/remoteTransport'

const peer = 'paired-windows'
const session = 'AAAAAAAAAAAAAAAAAAAAAA'
const release = vi.fn()
let blockReservation = false
vi.mock('@tauri-apps/api/core', () => ({ invoke: vi.fn() }))
vi.mock('@tauri-apps/api/event', () => ({ listen: vi.fn(async () => () => {}) }))
vi.mock('@/transport/remoteTransport', () => ({ requestRemoteHttp: vi.fn() }))
vi.mock('@/app/LamToolsApp.vue', () => ({ default: { template: '<main />' } }))
vi.mock('@/app/remoteSession', () => ({
  readDevices: () => [{ id: peer, name: 'Windows', ticket: 'test' }],
  saveConnectedDevice: vi.fn(),
  remoteStatus: async () => ({ peer, connected: true, layers: { device: 'authenticated', transport: true } }),
  reserveDesktopRemote: () => blockReservation ? undefined : ({ current: () => true, release }),
  desktopReservationBlockReason: () => blockReservation ? 'background_native_dial_in_progress' : undefined,
}))

const fw = vi.mocked(invoke)
const transport = vi.mocked(requestRemoteHttp)
const response = (status: number, data: object) => ({
  status, headers: {}, body: new TextEncoder().encode(JSON.stringify(data)),
})
function enter() {
  queueRemoteDesktop(peer)
  const runtime = { capabilities: { remote: { peer } } } as unknown as LamToolsRuntime
  return mount(AndroidApp, { props: { runtime } })
}

beforeEach(() => {
  vi.resetAllMocks()
  blockReservation = false
  vi.stubEnv('VITE_SUNDAY_REMOTE_BACKEND', 'crossdesk-original')
  fw.mockImplementation(async command => {
    if (command === 'p2p_crossdesk_enabled') return true
    if (command === 'p2p_video_candidate_enabled') return false // Intentionally off on original builds.
    if (command === 'p2p_crossdesk_open') return { handle: 7, linkEpoch: 42 }
    if (command === 'p2p_crossdesk_close') return {}
    throw new Error('Unexpected IPC: ' + command)
  })
  transport.mockImplementation(async req => req.path.endsWith('/request')
    ? response(200, { id: session, engine: 'crossdesk', state: 'active', crossDeskParityVersion: 1,
      crossDeskManagedRegistrationVersion: 1 })
    : response(200, { state: 'ended' }))
})
afterEach(() => { vi.unstubAllEnvs(); sessionStorage.clear() })

describe('Android paired remote entry', () => {
  it('reaches the original viewer when the unrelated legacy video candidate is disabled', async () => {
    const app = enter()
    try {
      await vi.waitFor(() => expect(fw).toHaveBeenCalledWith('p2p_crossdesk_open', {
        expectedPeer: peer, session, managedRegistrationVersion: 1,
      }))
      expect(transport).toHaveBeenCalledWith(expect.objectContaining({
        method: 'POST', path: '/native-remote-desktop/request',
      }), peer, undefined)
      expect(fw.mock.calls.some(([cmd]) => cmd.startsWith('p2p_video_'))).toBe(false)
    } finally { app.unmount(); await flushPromises() }
    expect(release).toHaveBeenCalledOnce()
  })
  it('identifies a missing local bridge without blaming the computer or trying fallback video', async () => {
    fw.mockRejectedValue(new Error('unknown command'))
    const app = enter()
    try {
      await vi.waitFor(() => expect(app.text()).toContain('此设备的远控组件未就绪'))
      // Some builds send preflight diagnostics via /stop even before requesting a session.
      expect(transport.mock.calls.every(([req]) => req.path === '/native-remote-desktop/stop')).toBe(true)
      expect(fw.mock.calls.map(([cmd]) => cmd)).toEqual(['p2p_crossdesk_enabled'])
      expect(release).toHaveBeenCalledOnce()
    } finally { app.unmount() }
  })
  it('keeps a remote 503 distinct from a missing local viewer', async () => {
    transport.mockResolvedValue(response(503, { detail: 'not available' }))
    const app = enter()
    try {
      await vi.waitFor(() => expect(app.text()).toContain('电脑端远控不可用'))
      expect(transport.mock.calls.some(([req]) => req.path === '/native-remote-desktop/request')).toBe(true)
      expect(fw.mock.calls.some(([cmd]) => cmd === 'p2p_crossdesk_open')).toBe(false)
    } finally { app.unmount() }
  })
  it('does not select the original capability on a non-original build', async () => {
    vi.stubEnv('VITE_SUNDAY_REMOTE_BACKEND', '')
    transport.mockResolvedValue(response(503, { detail: 'not available' }))
    const app = enter()
    try {
      await vi.waitFor(() => expect(fw).toHaveBeenCalledWith('p2p_video_candidate_enabled'))
      expect(fw.mock.calls.some(([cmd]) => cmd.startsWith('p2p_crossdesk_'))).toBe(false)
    } finally { app.unmount() }
  })
})

it('exposes the real AndroidApp reservation refusal in the user-opened feedback draft', async () => {
  blockReservation = true
  const app = enter()
  try {
    await vi.waitFor(() => expect(app.get('[role=alert]').text()).toContain('设备正在后台重连'))
    await app.get('.error-feedback-trigger').trigger('click')
    await flushPromises()
    const draft = document.querySelector<HTMLTextAreaElement>('dialog[open] textarea')!.value
    expect(draft).toContain('reserve-link: background_native_dial_in_progress')
    expect(draft).toContain('Observed operation:')
    expect(draft).toContain('Expected behavior:')
    expect(transport.mock.calls.some(([request]) => request.path.endsWith('/request'))).toBe(false)
  } finally { app.unmount(); await flushPromises() }
})
