import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { invoke } from '@tauri-apps/api/core'
import AndroidApp from '@/core-app/AndroidApp.vue'
import AndroidRemoteConnect from '@/components/AndroidRemoteConnect.vue'
import { readDevices, remoteStatus, saveConnectedDevice } from '@/app/remoteSession'
import { queueRemoteDesktop, remoteConnectMessage, takeRemoteDesktop } from '@/core-app/androidRemoteFlow'
import type { LamToolsRuntime } from '@/app/runtime'

vi.mock('@tauri-apps/api/core', () => ({ invoke: vi.fn() }))
vi.mock('@/app/remoteSession', () => ({ remoteStatus: vi.fn(), readDevices: vi.fn(), saveConnectedDevice: vi.fn() }))
vi.mock('@/app/LamToolsApp.vue', () => ({
  default: { template: '<main><slot name="mobile-chat-tools"/></main>' },
}))
const fw = vi.mocked(invoke)
const commands = () => fw.mock.calls.map(([command]) => command)
const runtime = (peer?: string) => ({
  capabilities: { remote: peer ? { peer } : undefined },
  request: vi.fn(async () => ({ status: 200, headers: {}, body: new TextEncoder().encode('{"state":"pending"}') })),
} as unknown as LamToolsRuntime)

beforeEach(() => { vi.resetAllMocks(); sessionStorage.clear(); vi.mocked(readDevices).mockReturnValue([]) })
afterEach(() => vi.useRealTimers())

describe('Android remote first use and return', () => {
  it('enters a focused first-pair page from chat and starts the real scanner only on an explicit click', async () => {
    fw.mockResolvedValueOnce({ ticket: null })
    const app = mount(AndroidApp, { props: { runtime: runtime() } })
    try {
      expect(commands()).toEqual([])
      await app.get('[data-mobile-remote-desktop]').trigger('click')
      expect(app.get('button.connect-primary').text()).toBe('扫描电脑二维码')
      expect(app.get('.connect-alternate').text()).toBe('粘贴配对码')
      expect(commands()).toEqual([])
      await app.get('button.connect-primary').trigger('click')
      await flushPromises()
      expect(commands()).toEqual(['p2p_scan'])
      expect(app.find('textarea').exists()).toBe(false)
      expect(app.find('.android-remote-connect').exists()).toBe(true)
      window.dispatchEvent(new Event('sunday:back', { cancelable: true }))
      await flushPromises()
      expect(app.find('.android-remote-connect').exists()).toBe(false)
    } finally { app.unmount() }
  })

  it('moves from native scanner to positively confirmed waiting to the exact authenticated PC', async () => {
    vi.useFakeTimers()
    fw.mockResolvedValueOnce({ ticket: 'sunday3:valid' })
      .mockRejectedValueOnce('[pairing_pending] 等待电脑确认')
      .mockResolvedValueOnce({ peer: 'pc-a', resume: 'sunday1:resume', name: '电脑' })
    const page = mount(AndroidRemoteConnect)
    try {
      await page.get('button.connect-primary').trigger('click')
      await flushPromises()
      expect(page.get('[role=status]').text()).toContain('在电脑的「远程连接」里确认')
      expect(page.emitted('ready')).toBeUndefined()
      await vi.advanceTimersByTimeAsync(2500)
      expect(commands()).toEqual(['p2p_scan', 'p2p_connect', 'p2p_connect'])
      expect(page.emitted('ready')?.[0][0]).toEqual({ peer: 'pc-a', ticket: 'sunday3:valid', resume: 'sunday1:resume', name: '电脑' })
    } finally { page.unmount() }
  })

  it('does not infer waiting from a transport disconnect and the code fallback stays available', async () => {
    vi.useFakeTimers()
    fw.mockRejectedValueOnce('closed by peer: done (code 0)')
    const page = mount(AndroidRemoteConnect)
    try {
      await page.get('.connect-alternate').trigger('click')
      await page.get('textarea').setValue('sunday3:fixture')
      await page.get('form').trigger('submit')
      await flushPromises()
      expect(page.get('[role=alert]').text()).toContain('连接中断了')
      await vi.advanceTimersByTimeAsync(10_000)
      expect(commands()).toEqual(['p2p_connect'])
      expect(page.find('textarea').exists()).toBe(true)
    } finally { page.unmount() }
  })

  it('keeps approval cancellation strictly local and never polls or opens again', async () => {
    vi.useFakeTimers()
    fw.mockResolvedValueOnce({ ticket: 'sunday3:valid' }).mockRejectedValueOnce('等待电脑确认')
    const page = mount(AndroidRemoteConnect)
    try {
      await page.get('button.connect-primary').trigger('click')
      await flushPromises()
      await page.get('.connect-alternate').trigger('click')
      await vi.advanceTimersByTimeAsync(10_000)
      expect(commands()).toEqual(['p2p_scan', 'p2p_connect'])
      expect(page.emitted('close')).toHaveLength(1)
      expect(page.emitted('ready')).toBeUndefined()
    } finally { page.unmount() }
  })

  it('pauses the authenticated wait when backgrounded and resumes only that request on return', async () => {
    vi.useFakeTimers()
    fw.mockResolvedValueOnce({ ticket: 'sunday3:valid' }).mockRejectedValueOnce('等待电脑确认')
    fw.mockRejectedValueOnce('等待电脑确认')
    const visibility = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible')
    const page = mount(AndroidRemoteConnect)
    try {
      await page.get('button.connect-primary').trigger('click')
      await flushPromises()
      visibility.mockReturnValue('hidden')
      document.dispatchEvent(new Event('visibilitychange'))
      await vi.advanceTimersByTimeAsync(6000)
      expect(commands()).toEqual(['p2p_scan', 'p2p_connect'])
      visibility.mockReturnValue('visible')
      document.dispatchEvent(new Event('visibilitychange'))
      await vi.advanceTimersByTimeAsync(2500)
      expect(commands()).toEqual(['p2p_scan', 'p2p_connect', 'p2p_connect'])
      expect(page.emitted('ready')).toBeUndefined()
    } finally { page.unmount(); visibility.mockRestore() }
  })

  it('discards a late successful dial after cancel and closes only that new native tunnel', async () => {
    let finish!: (value: unknown) => void
    fw.mockImplementationOnce(() => new Promise(resolve => { finish = resolve as typeof finish }))
    fw.mockResolvedValueOnce(null)
    const page = mount(AndroidRemoteConnect)
    try {
      await page.get('.connect-alternate').trigger('click')
      await page.get('textarea').setValue('sunday3:fixture')
      await page.get('form').trigger('submit')
      await page.get('.connect-back').trigger('click')
      finish({ peer: 'pc-a', resume: 'sunday1:resume' })
      await flushPromises()
      expect(commands()).toEqual(['p2p_connect', 'p2p_disconnect'])
      expect(page.emitted('close')).toHaveLength(1)
      expect(page.emitted('ready')).toBeUndefined()
    } finally { page.unmount() }
  })

  it('shows a predictable chooser with multiple PCs, and a row needs no second enter button', async () => {
    vi.mocked(readDevices).mockReturnValue([
      { id: 'a', name: '家', ticket: 'sunday1:a' }, { id: 'b', name: '办公室', ticket: 'sunday1:b' },
    ])
    vi.mocked(remoteStatus).mockResolvedValue(null)
    fw.mockRejectedValueOnce('deadline has elapsed')
    const app = mount(AndroidApp, { props: { runtime: runtime() } })
    try {
      await app.get('[data-mobile-remote-desktop]').trigger('click')
      await flushPromises()
      expect(commands()).toEqual([])
      expect(app.findAll('.device-hub__row')).toHaveLength(2)
      await app.findAll('.device-hub__row')[1].trigger('click')
      await flushPromises()
      expect(fw).toHaveBeenCalledWith('p2p_connect', expect.objectContaining({ ticket: 'sunday1:b' }))
      expect(app.get('[role=alert]').text()).toContain('没连上电脑')
      expect(saveConnectedDevice).not.toHaveBeenCalled()
    } finally { app.unmount() }
  })

  it('returns with one known PC on one explicit tap, and consumes only an unexpired one-shot handoff', async () => {
    vi.mocked(readDevices).mockReturnValue([{ id: 'a', name: '家', ticket: 'sunday1:a' }])
    fw.mockRejectedValueOnce('deadline has elapsed')
    const app = mount(AndroidApp, { props: { runtime: runtime() } })
    try {
      expect(commands()).toEqual([])
      await app.get('[data-mobile-remote-desktop]').trigger('click')
      await flushPromises()
      expect(commands()).toEqual(['p2p_connect'])
      expect(app.find('.device-hub__row').exists()).toBe(false)
    } finally { app.unmount() }
    queueRemoteDesktop('exact-peer')
    expect(takeRemoteDesktop()).toBe('exact-peer')
    expect(takeRemoteDesktop()).toBe('')
    vi.useFakeTimers()
    queueRemoteDesktop('expired-peer')
    vi.advanceTimersByTime(60_100)
    expect(takeRemoteDesktop()).toBe('')
    expect(remoteConnectMessage('[device_revoked] 已撤销')).toEqual({ text: '电脑没有授权这次连接。请在电脑上重新生成配对码，再试一次。' })
  })
})
