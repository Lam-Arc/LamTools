import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { invoke } from '@tauri-apps/api/core'
import { listen } from '@tauri-apps/api/event'
import AndroidApp from '@/core-app/AndroidApp.vue'
import AndroidRemoteConnect from '@/components/AndroidRemoteConnect.vue'
import { queueRemoteDesktop } from '@/core-app/androidRemoteFlow'
import type { LamToolsRuntime } from '@/app/runtime'
import { requestRemoteHttp } from '@/transport/remoteTransport'

const peer = 'paired-windows'
const session = 'AAAAAAAAAAAAAAAAAAAAAA'
const release = vi.fn()
vi.mock('@tauri-apps/api/core', () => ({ invoke: vi.fn() }))
vi.mock('@tauri-apps/api/event', () => ({ listen: vi.fn(async () => () => {}) }))
vi.mock('@/transport/remoteTransport', () => ({ requestRemoteHttp: vi.fn() }))
vi.mock('@/app/LamToolsApp.vue', () => ({ default: { template: '<main />' } }))
vi.mock('@/app/remoteSession', () => ({
  readDevices: () => [{ id: peer, name: 'Windows', ticket: 'test' }],
  saveConnectedDevice: vi.fn(),
  remoteStatus: async () => ({ peer, connected: true, layers: { device: 'authenticated', transport: true } }),
  reserveDesktopRemote: () => ({ current: () => true, release }),
}))

const fw = vi.mocked(invoke)
const transport = vi.mocked(requestRemoteHttp)
const response = (status: number, data: object) => ({
  status, headers: {}, body: new TextEncoder().encode(JSON.stringify(data)),
})
function enter() {
  queueRemoteDesktop(peer)
  const runtime = { capabilities: { remote: { peer } } } as unknown as LamToolsRuntime
  return mount(AndroidApp, { props: { runtime }, attachTo: document.body })
}

beforeEach(() => {
  vi.resetAllMocks()
  vi.stubEnv('VITE_SUNDAY_REMOTE_BACKEND', 'crossdesk-original')
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} unobserve() {} })
  fw.mockImplementation(async command => {
    if (command === 'p2p_crossdesk_enabled') return true
    if (command === 'p2p_video_candidate_enabled') return false // Intentionally off on original builds.
    if (command === 'p2p_crossdesk_open') return { handle: 7, linkEpoch: 42 }
    if (command === 'p2p_crossdesk_close') return {}
    if (command === 'p2p_crossdesk_viewport') return true
    throw new Error('Unexpected IPC: ' + command)
  })
  transport.mockImplementation(async req => req.path.endsWith('/request')
    ? response(200, { id: session, engine: 'crossdesk', state: 'active', crossDeskParityVersion: 1,
      crossDeskManagedRegistrationVersion: 1 })
    : req.path.endsWith('/state') ? response(200, { id: session, state:'active', crossDeskParityVersion:1 }) : response(200, { state: 'ended' }))
})
afterEach(() => { vi.unstubAllEnvs(); vi.unstubAllGlobals(); vi.useRealTimers(); sessionStorage.clear() })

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
  it('retire on background and reopen the same paired viewer with a fresh reservation', async () => {
    const hidden = vi.spyOn(document, 'hidden', 'get').mockReturnValue(false)
    const visibility = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible')
    const app = enter()
    try {
      await vi.waitFor(() => expect(fw.mock.calls.filter(([cmd])=>cmd==='p2p_crossdesk_open')).toHaveLength(1))
      hidden.mockReturnValue(true); visibility.mockReturnValue('hidden')
      document.dispatchEvent(new Event('visibilitychange'))
      await flushPromises()
      expect(release).toHaveBeenCalledOnce()
      expect(app.findComponent({name:'SundayRemoteDesktop'}).exists()).toBe(false)
      hidden.mockReturnValue(false); visibility.mockReturnValue('visible')
      document.dispatchEvent(new Event('visibilitychange'))
      await vi.waitFor(() => expect(fw.mock.calls.filter(([cmd])=>cmd==='p2p_crossdesk_open')).toHaveLength(2))
      const opens=fw.mock.calls.filter(([cmd])=>cmd==='p2p_crossdesk_open')
      expect(opens.every(([,args])=>args?.expectedPeer===peer)).toBe(true)
      expect(app.text()).not.toContain('当前无法固定原有连接')
    } finally { app.unmount(); hidden.mockRestore(); visibility.mockRestore(); await flushPromises() }
  })
  it('bounds picture-without-control, never treats frame as input, and retries a fresh viewer', async () => {
    vi.useFakeTimers()
    const app=enter()
    try {
      await vi.waitFor(()=>expect(fw.mock.calls.filter(([cmd])=>cmd==='p2p_crossdesk_open')).toHaveLength(1))
      await flushPromises()
      const callback=vi.mocked(listen).mock.calls.find(([topic])=>topic==='sunday-crossdesk-remote')?.[1]
      expect(callback).toBeTruthy()
      callback?.({payload:{handle:7,kind:'frame-submitted',width:1920,height:1080}} as any)
      await flushPromises()
      await vi.advanceTimersByTimeAsync(600)
      expect(document.body.textContent).toContain('正在启用控制')
      expect(document.querySelector('.remote-live')).toBeNull()
      await vi.advanceTimersByTimeAsync(711)
      callback?.({payload:{handle:7,kind:'ready-for-native-input'}} as any)
      await flushPromises()
      expect(document.querySelector('.remote-original-frame')).not.toBeNull()
      expect(document.body.textContent).not.toContain('正在启用控制')
      callback?.({payload:{handle:7,kind:'input-revoked'}} as any)
      await vi.advanceTimersByTimeAsync(15_100)
      await flushPromises()
      expect(document.body.textContent).toContain('控制授权未能确认')
      expect(document.body.textContent).not.toContain('当前无法固定原有连接')
      const retry=app.find('.remote-connection-progress__retry')
      expect(retry.exists()).toBe(true)
      await retry.trigger('click')
      await vi.waitFor(()=>expect(fw.mock.calls.filter(([cmd])=>cmd==='p2p_crossdesk_open')).toHaveLength(2))
    } finally { app.unmount(); await flushPromises() }
  })
  it('pins an automatic foreground fallback native dial to the same saved peer', async () => {
    const complete=vi.fn(async()=>true)
    fw.mockResolvedValue({peer,resume:'sunday1:fixture',name:'Windows'})
    const panel=mount(AndroidRemoteConnect,{props:{
      device:{id:peer,name:'Windows',ticket:'sunday1:fixture'},
      exactResume:true,prepare:async()=> 'not-ready',complete,
    }})
    try {
      await vi.waitFor(()=>expect(fw).toHaveBeenCalledWith('p2p_connect',expect.objectContaining({
        ticket:'sunday1:fixture',expectedPeer:peer,connectAttempt:expect.any(String),
      })))
      await flushPromises()
      expect(complete).toHaveBeenCalledWith(expect.objectContaining({peer}))
    } finally {panel.unmount()}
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
