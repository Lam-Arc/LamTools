import { afterEach, describe, expect, it, vi } from 'vitest'
import { useCoreUpdateState } from '../src/composables/useCoreUpdateState'

vi.mock('@/helpers/update.ts', () => ({
  getAppVersion: vi.fn().mockResolvedValue('0.4.0'),
  openUpdatePage: vi.fn(),
  quitApp: vi.fn(),
}))
vi.mock('@/i18n/index.ts', () => ({ t: (value: string) => value }))

afterEach(() => vi.useRealTimers())

describe('update background reconnection', () => {
  it('keeps watching a Core download during a brief RPC disconnect', async () => {
    vi.useFakeTimers()
    let status = 0
    const rpc = vi.fn(async (method: string) => {
      if (method === 'update.download') return { ok: true, received: 25, total: 100 }
      if (++status === 1) throw new Error('RPC disconnected')
      if (status === 2) return { ok: true, state: 'downloading', received: 80, total: 100 }
      return { ok: true, state: 'verified', received: 100, total: 100 }
    })
    const ui = useCoreUpdateState(rpc)
    const pending = ui.downloadInstaller()
    await vi.advanceTimersByTimeAsync(410)
    expect(ui.installState.value).toBe('downloading')
    expect(ui.installReceived.value).toBe(80)
    await vi.advanceTimersByTimeAsync(410)
    expect(await pending).toBe(true)
    expect(ui.installState.value).toBe('downloaded')
    expect(rpc.mock.calls.filter(c => c[0] === 'update.download')).toHaveLength(1)
  })

  it('reopens with the host copy of the progress, without starting another transfer', async () => {
    const rpc = vi.fn().mockResolvedValueOnce({
      ok: true, state: 'failed', received: 70, total: 100, error: 'connection interrupted',
    })
    const ui = useCoreUpdateState(rpc)
    await ui.syncFromHost()
    expect(ui.installReceived.value).toBe(70)
    expect(ui.installError.value).toBe('connection interrupted')
    expect(rpc.mock.calls).toEqual([['update.status', {}]])
  })
})

it('refreshes expired offer information without auto-starting the next version', async () => {
  let checked = 0
  const rpc = vi.fn(async (method: string) => {
    if (method === 'update.check') {
      const version = ++checked
      return { status: 'update_available', latest_version: `1.0.${version}`, offer_id: `offer-${version}`, install_supported: true }
    }
    if (method === 'update.download') return { ok: false, reason: 'offer_expired' }
    throw new Error(method)
  })
  const ui = useCoreUpdateState(rpc)
  await ui.check()
  expect(await ui.downloadInstaller()).toBe(false)
  expect(ui.latestVersion.value).toBe('1.0.2')
  expect(ui.installState.value).toBe('idle')
  expect(rpc.mock.calls).toEqual([
    ['update.check', {}], ['update.download', { offer_id: 'offer-1' }], ['update.check', {}],
  ])
})
