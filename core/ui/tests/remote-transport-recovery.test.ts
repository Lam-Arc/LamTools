import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { invoke } from '@tauri-apps/api/core'
import { listen } from '@tauri-apps/api/event'
import { ensureRemote, remoteStatus } from '../src/app/remoteSession'
import { RemoteTransport } from '../src/transport/remoteTransport'

vi.mock('@tauri-apps/api/core', () => ({ invoke: vi.fn() }))
vi.mock('@tauri-apps/api/event', () => ({ listen: vi.fn() }))
vi.mock('../src/app/remoteSession', () => ({ ensureRemote: vi.fn(), remoteStatus: vi.fn() }))

type NativeEvent = { event: string; id: number; payload: unknown }
const listeners = new Map<string, (event: NativeEvent) => void>()
const closeListener = vi.fn((event: string) => listeners.delete(event))
const usable = { connected: true, view: 'connected', peer: 'trusted-desk' }
const degraded = {
  ...usable,
  view: 'degraded',
  reason: 'core_unavailable',
  layers: { transport: true, core: 'down', session: 'resumed' },
}
const down = { connected: false, view: 'waiting' }
let transport: RemoteTransport

function emit(event: string, payload: unknown): void {
  listeners.get(event)?.({ event, id: 1, payload })
}

beforeEach(() => {
  vi.resetAllMocks()
  listeners.clear()
  vi.mocked(listen).mockImplementation(async (event, handle) => {
    listeners.set(event, handle as (event: NativeEvent) => void)
    return () => { closeListener(event) }
  })
  vi.mocked(remoteStatus).mockResolvedValue(usable)
  transport = new RemoteTransport()
})

afterEach(async () => {
  await transport.close()
  vi.useRealTimers()
})

describe('ordinary remote Workbench readiness', () => {
  it('binds RPC, attachment HTTP, and notifications to the active Workbench device', async () => {
    transport = new RemoteTransport('trusted-desk')
    vi.mocked(invoke).mockResolvedValue({ status: 200 })
    await transport.connect()
    await transport.request({ method: 'thread/list' })
    await transport.request({ kind: 'http', method: 'POST', path: '/attachments', body: new Uint8Array([1, 200]) })
    transport.send({ type: 'notification', channel: 'rpc', method: 'initialized' })

    expect(invoke).toHaveBeenNthCalledWith(1, 'p2p_call', expect.objectContaining({
      method: 'thread/list', expectedPeer: 'trusted-desk',
    }))
    expect(invoke).toHaveBeenNthCalledWith(2, 'p2p_call', expect.objectContaining({
      method: 'core_http', expectedPeer: 'trusted-desk', params: expect.objectContaining({ body_b64: 'Acg=' }),
    }))
    expect(invoke).toHaveBeenNthCalledWith(3, 'p2p_call', expect.objectContaining({
      method: 'initialized', expectedPeer: 'trusted-desk',
    }))
  })

  it('does not attach events or announce readiness from the next selected device', async () => {
    transport = new RemoteTransport('trusted-desk')
    const receive = vi.fn()
    transport.subscribe(receive)
    await transport.connect()

    emit('p2p-event', { peer: 'trusted-desk', method: 'thread/updated', params: { example: 'A' } })
    emit('p2p-state', { ...usable, peer: 'other-trusted-desk' })
    emit('p2p-event', { peer: 'other-trusted-desk', method: 'thread/updated', params: { example: 'B' } })
    emit('p2p-event', { method: 'thread/gap' })
    expect(transport.getState()).toBe('disconnected')
    expect(receive).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({
      method: 'thread/updated', params: { example: 'A' },
    }))
    expect(ensureRemote).not.toHaveBeenCalled()
  })

  it('does not replay even a safe read into the next selected device', async () => {
    transport = new RemoteTransport('trusted-desk')
    await transport.connect()
    vi.mocked(invoke).mockRejectedValueOnce('previous device disconnected')
    vi.mocked(remoteStatus).mockResolvedValueOnce(down)
    vi.mocked(ensureRemote).mockResolvedValueOnce('other-trusted-desk')
    await expect(transport.request({ method: 'thread/list' })).rejects.toThrow('previous device disconnected')
    expect(invoke).toHaveBeenCalledOnce()
    expect(ensureRemote).toHaveBeenCalledOnce()
  })

  it('keeps the tunnel, reports Core outage and catches up from the existing sequence once on recovery', async () => {
    const receive = vi.fn()
    const state = vi.fn()
    transport.subscribe(receive)
    transport.onState(state)
    await transport.connect()
    expect(transport.getState()).toBe('connected')
    expect(receive).not.toHaveBeenCalled()

    emit('p2p-state', degraded)
    expect(transport.getState()).toBe('reconnecting')
    expect(receive).not.toHaveBeenCalled()

    emit('p2p-state', usable)
    emit('p2p-state', { ...usable, rttMs: 20 })
    expect(transport.getState()).toBe('connected')
    expect(state.mock.calls.flat()).toEqual(['disconnected', 'connecting', 'connected', 'reconnecting', 'connected'])
    expect(receive).toHaveBeenCalledExactlyOnceWith({
      type: 'notification', channel: 'rpc', method: 'thread/gap', params: { reason: 'remote_recovered' },
    })
    expect(ensureRemote).not.toHaveBeenCalled()
  })

  it('never tells the Workbench a transport-only progress report is Core readiness', async () => {
    vi.mocked(remoteStatus).mockResolvedValue(degraded)
    const state = vi.fn()
    transport.onState(state)
    await transport.connect()
    emit('p2p-progress', { phase: 'connected' })
    await Promise.resolve()
    expect(state).not.toHaveBeenCalledWith('connected')
  })

  it('does not overwrite fresher native events with an in-flight startup snapshot', async () => {
    let resolveStatus!: (status: typeof usable) => void
    vi.mocked(remoteStatus).mockImplementationOnce(() => new Promise(resolve => { resolveStatus = resolve }))
    const connect = transport.connect()
    await vi.waitFor(() => expect(remoteStatus).toHaveBeenCalledOnce())
    emit('p2p-state', degraded)
    resolveStatus(usable)
    await connect
    expect(transport.getState()).not.toBe('connected')
  })

  it('redials after a physical loss and catches up on the same trusted route', async () => {
    vi.useFakeTimers()
    vi.mocked(ensureRemote).mockResolvedValueOnce('trusted-desk')
    const receive = vi.fn()
    transport.subscribe(receive)
    await transport.connect()
    emit('p2p-progress', { phase: 'lost' })
    expect(transport.getState()).toBe('disconnected')
    await vi.advanceTimersByTimeAsync(1_000)
    expect(ensureRemote).toHaveBeenCalledOnce()
    expect(transport.getState()).toBe('connected')
    expect(receive).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ method: 'thread/gap' }))
  })

  it('releases a listener installed after close rather than resurrecting the old transport', async () => {
    let finish!: (stop: () => void) => void
    vi.mocked(listen).mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    const connecting = transport.connect()
    await transport.close()
    const unlisten = vi.fn()
    finish(unlisten)
    await connecting
    expect(unlisten).toHaveBeenCalledOnce()
    expect(transport.getState()).toBe('disconnected')
    expect(remoteStatus).not.toHaveBeenCalled()
  })

  it('never replays a mutation, but retries a safe read after a physical reconnection', async () => {
    vi.mocked(invoke).mockRejectedValueOnce('broken tunnel')
    vi.mocked(remoteStatus).mockResolvedValueOnce(down)
    await expect(transport.request({ method: 'thread/send' })).rejects.toThrow('没有确认送达')
    expect(invoke).toHaveBeenCalledOnce()
    expect(ensureRemote).not.toHaveBeenCalled()

    vi.mocked(invoke).mockRejectedValueOnce('broken tunnel').mockResolvedValueOnce({ sessions: [] })
    vi.mocked(remoteStatus).mockResolvedValueOnce(down).mockResolvedValueOnce(usable)
    vi.mocked(ensureRemote).mockResolvedValueOnce('trusted-desk')
    await expect(transport.request({ method: 'thread/list' })).resolves.toEqual({ sessions: [] })
    expect(ensureRemote).toHaveBeenCalledOnce()
    expect(invoke).toHaveBeenCalledTimes(3)
  })


  it.each(['call', 'status', 'dial', 'recovered-status'])('retiring a device during %s stops the old request from redialing or replaying', async phase => {
    transport = new RemoteTransport('trusted-desk')
    await transport.connect()
    let release!: () => void
    if (phase === 'call') {
      vi.mocked(invoke).mockImplementationOnce(() => new Promise((_, reject) => { release = () => reject('old tunnel lost') }))
    } else {
      vi.mocked(invoke).mockRejectedValueOnce('old tunnel lost')
    }
    if (phase === 'status') {
      vi.mocked(remoteStatus).mockImplementationOnce(() => new Promise(resolve => { release = () => resolve(down) }))
    } else {
      vi.mocked(remoteStatus).mockResolvedValueOnce(down)
    }
    if (phase === 'dial') {
      vi.mocked(ensureRemote).mockImplementationOnce(() => new Promise(resolve => { release = () => resolve('trusted-desk') }))
    } else {
      vi.mocked(ensureRemote).mockResolvedValueOnce('trusted-desk')
    }
    if (phase === 'recovered-status') {
      vi.mocked(remoteStatus).mockImplementationOnce(() => new Promise(resolve => { release = () => resolve(usable) }))
    } else {
      vi.mocked(remoteStatus).mockResolvedValueOnce(usable)
    }
    vi.mocked(invoke).mockResolvedValueOnce({ sessions: ['old-device-result'] })
    const result = transport.request({ method: 'thread/list' }).then(
      value => ({ value }), error => ({ error }),
    )
    await vi.waitFor(() => expect(release).toBeTypeOf('function'))
    await transport.close()
    release()
    expect(await result).toHaveProperty('error')
    expect(invoke).toHaveBeenCalledOnce()
    expect(ensureRemote).toHaveBeenCalledTimes(phase === 'dial' || phase === 'recovered-status' ? 1 : 0)
  })

  it('does not allow an old request to retry after the same transport is connected again', async () => {
    await transport.connect()
    let rejectOld!: (error: unknown) => void
    vi.mocked(invoke).mockImplementationOnce(() => new Promise((_, reject) => { rejectOld = reject }))
    vi.mocked(invoke).mockResolvedValue({ sessions: ['new-connection'] })
    const pending = transport.request({ method: 'thread/list' }).then(value => ({ value }), error => ({ error }))
    await vi.waitFor(() => expect(rejectOld).toBeTypeOf('function'))
    await transport.close()
    await transport.connect()
    vi.mocked(remoteStatus).mockResolvedValueOnce(down).mockResolvedValueOnce(usable)
    vi.mocked(ensureRemote).mockResolvedValueOnce('trusted-desk')
    rejectOld('retired request')
    expect(await pending).toHaveProperty('error')
    expect(ensureRemote).not.toHaveBeenCalled()
    expect(invoke).toHaveBeenCalledOnce()
    await expect(transport.request({ method: 'thread/list' })).resolves.toEqual({ sessions: ['new-connection'] })
    expect(invoke).toHaveBeenCalledTimes(2)
  })

  it('rejects newly queued calls and drops fire-and-forget frames after a transport is closed', async () => {
    await transport.connect()
    await transport.close()
    vi.mocked(invoke).mockResolvedValue({ sessions: [] })
    await expect(transport.request({ method: 'thread/list' })).rejects.toThrow()
    transport.send({ type: 'notification', channel: 'rpc', method: 'initialized' })
    expect(invoke).not.toHaveBeenCalled()
  })
  it('unsubscribes all native events and ignores a delivery queued before close', async () => {
    await transport.connect()
    const layerEvent = listeners.get('p2p-state')
    await transport.close()
    expect(closeListener.mock.calls.map(([name]) => name).sort()).toEqual(['p2p-event', 'p2p-progress', 'p2p-state'])
    layerEvent?.({ event: 'p2p-state', id: 1, payload: usable })
    expect(transport.getState()).toBe('disconnected')
  })
})
