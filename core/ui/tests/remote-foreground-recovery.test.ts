import { expect, it, vi } from 'vitest'
import { invoke } from '@tauri-apps/api/core'
import { ensureRemote, remoteStatus } from '../src/app/remoteSession'
import { RemoteTransport } from '../src/transport/remoteTransport'

vi.mock('@tauri-apps/api/core', () => ({ invoke: vi.fn() }))
vi.mock('@tauri-apps/api/event', () => ({ listen: vi.fn(async () => () => {}) }))
vi.mock('../src/app/remoteSession', () => ({ ensureRemote: vi.fn(), remoteStatus: vi.fn() }))

it('foreground checks the native link and requests incremental recovery', async () => {
  vi.mocked(remoteStatus).mockResolvedValue({ connected: true, view: 'connected' })
  vi.mocked(invoke).mockResolvedValue(true)
  const transport = new RemoteTransport()
  const receive = vi.fn()
  transport.subscribe(receive)
  try {
    await transport.connect()
    const visible = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible')
    try {
      document.dispatchEvent(new Event('visibilitychange'))
      await vi.waitFor(() => expect(receive).toHaveBeenCalledWith(expect.objectContaining({ method: 'thread/gap' })))
      expect(invoke).toHaveBeenCalledWith('p2p_probe')
      expect(ensureRemote).not.toHaveBeenCalled()
    } finally {
      visible.mockRestore()
    }
  } finally {
    await transport.close()
  }
})

it('a slow Core foreground ping must not redial the still authenticated tunnel', async () => {
  vi.clearAllMocks()
  vi.useFakeTimers()
  const usable = { connected: true, view: 'connected', peer: 'desk' }
  vi.mocked(remoteStatus).mockResolvedValue(usable)
  const transport = new RemoteTransport('desk')
  await transport.connect()
  const visible = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible')
  try {
    // The RPC timed out, not the underlying transport. Native exposes
    // Core degradation separately from physical connection state.
    vi.mocked(invoke).mockResolvedValue(false)
    vi.mocked(remoteStatus).mockResolvedValue({
      ...usable, view: 'degraded', reason: 'core_unavailable',
      layers: { transport: true, core: 'down', session: 'resumed' },
    })
    document.dispatchEvent(new Event('visibilitychange'))
    await vi.advanceTimersByTimeAsync(1200)
    expect(ensureRemote).not.toHaveBeenCalled()
    expect(transport.getState()).toBe('reconnecting')
  } finally {
    visible.mockRestore()
    await transport.close()
    vi.useRealTimers()
  }
})

it('a failed ping with a newer healthy status catches up without a redial', async () => {
  vi.clearAllMocks()
  vi.useFakeTimers()
  vi.mocked(remoteStatus).mockResolvedValue({ connected: true, view: 'connected', peer: 'desk' })
  vi.mocked(invoke).mockResolvedValue(false)
  const transport = new RemoteTransport('desk')
  const receive = vi.fn()
  transport.subscribe(receive)
  await transport.connect()
  const visible = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible')
  try {
    document.dispatchEvent(new Event('visibilitychange'))
    await vi.advanceTimersByTimeAsync(1200)
    expect(ensureRemote).not.toHaveBeenCalled()
    expect(receive).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ method: 'thread/gap' }))
  } finally {
    visible.mockRestore()
    await transport.close()
    vi.useRealTimers()
  }
})

it('a failed foreground ping still redials when the real link went away', async () => {
  vi.clearAllMocks()
  vi.useFakeTimers()
  const usable = { connected: true, view: 'connected', peer: 'desk' }
  vi.mocked(remoteStatus).mockResolvedValue(usable)
  vi.mocked(invoke).mockResolvedValue(false)
  vi.mocked(ensureRemote).mockResolvedValue('desk')
  const transport = new RemoteTransport('desk')
  const receive = vi.fn()
  transport.subscribe(receive)
  await transport.connect()
  const visible = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible')
  try {
    vi.mocked(remoteStatus).mockResolvedValueOnce({ connected: false, view: 'waiting', peer: 'desk' })
    document.dispatchEvent(new Event('visibilitychange'))
    await vi.advanceTimersByTimeAsync(1200)
    expect(ensureRemote).toHaveBeenCalledOnce()
    expect(transport.getState()).toBe('connected')
    expect(receive).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ method: 'thread/gap' }))
  } finally {
    visible.mockRestore()
    await transport.close()
    vi.useRealTimers()
  }
})
