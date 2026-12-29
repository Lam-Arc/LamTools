/** Regression tests against the real file-library client with controlled native RPC/events. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { listen, type EventCallback } from '@tauri-apps/api/event'
import { fileLibraryClient } from '../src/file-library/client'
vi.mock('@tauri-apps/api/event', () => ({ listen: vi.fn() }))

const id = 'a'.repeat(32), peer = 'pc'
const source = { owner: { kind: 'paired' as const, peer }, source: 'host' as const, path: 'E:/example.bin' }
const row = { id, expectedPeer: peer, direction: 'receive', transferred: 10, state: 'completed' }
const ticks = async () => { for (let i = 0; i < 20; i++) await Promise.resolve() }
function deferred<T>() {
  let resolve!: (value: T) => void, reject!: (error: Error) => void
  const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no })
  return { promise, resolve, reject }
}
function fixture(status: Promise<unknown> = Promise.resolve({ transfers: [] })) {
  let emit: EventCallback<unknown> | undefined
  const cleanup = vi.fn()
  vi.mocked(listen).mockImplementation(async (event, handler) => {
    expect(event).toBe('p2p-state')
    emit = handler as EventCallback<unknown>
    return cleanup
  })
  const rpc = deferred<unknown>()
  const invoke = vi.fn(async (command: string, params?: Record<string, unknown>) => {
    if (command === 'p2p_status') return status
    expect(command).toBe('p2p_call')
    expect(params).toMatchObject({ method: 'file-library/send-host-file', expectedPeer: peer, params: { id, path: source.path } })
    return rpc.promise
  })
  const signal = new AbortController()
  let outcome: 'pending' | 'completed' | 'rejected' = 'pending', error: unknown
  const done = fileLibraryClient(invoke, 'mobile').share(source, peer, id, signal.signal)
    .then(() => { outcome = 'completed' }, cause => { outcome = 'rejected'; error = cause })
  return { rpc, invoke, signal, done, cleanup, outcome: () => outcome, error: () => error,
    emit: (update = row) => emit?.({ event: 'p2p-state', id: 1, payload: { transfers: [update] } }) }
}
beforeEach(() => vi.useFakeTimers())
afterEach(() => { vi.clearAllTimers(); vi.useRealTimers(); vi.resetAllMocks() })

it('settles on the exact receive receipt before the RPC acknowledgement and ignores late timeout', async () => {
  const f = fixture()
  await ticks()
  expect(f.invoke.mock.calls.map(([cmd]) => cmd)).toEqual(['p2p_status', 'p2p_call'])
  f.emit({ ...row, id: 'b'.repeat(32) }); f.emit({ ...row, expectedPeer: 'other' }); f.emit({ ...row, direction: 'send' })
  await ticks()
  expect(f.outcome()).toBe('pending')
  f.emit()
  await ticks()
  const beforeTimeout = f.outcome()
  const cleanupBeforeTimeout = f.cleanup.mock.calls.length
  f.rpc.reject(new Error('RPC timeout'))
  await f.done
  expect(beforeTimeout).toBe('completed')
  expect(cleanupBeforeTimeout).toBe(1)
  expect(f.outcome()).toBe('completed')
  expect(f.cleanup).toHaveBeenCalledOnce()
})

it('does not send again when a completed receipt arrives during the initial status lookup', async () => {
  const status = deferred<unknown>()
  const f = fixture(status.promise)
  await ticks()
  f.emit()
  await ticks()
  const beforeStatus = f.outcome()
  status.resolve({ transfers: [] })
  await ticks()
  f.rpc.resolve({ requested: true, id })
  await f.done
  expect(beforeStatus).toBe('completed')
  expect(f.invoke.mock.calls.map(([cmd]) => cmd)).toEqual(['p2p_status'])
  expect(f.cleanup).toHaveBeenCalledOnce()
})

it('aborts immediately during an outstanding request, without waiting for its native reply', async () => {
  const f = fixture()
  await ticks()
  f.signal.abort()
  await ticks()
  const beforeReply = f.outcome()
  const cleanupBeforeReply = f.cleanup.mock.calls.length
  f.rpc.resolve({ requested: true, id })
  await f.done
  expect(beforeReply).toBe('rejected')
  expect(cleanupBeforeReply).toBe(1)
  expect(f.error()).toMatchObject({ name: 'AbortError' })
})

it('aborts while reading status and never dispatches the request afterwards', async () => {
  const status = deferred<unknown>()
  const f = fixture(status.promise)
  await ticks()
  f.signal.abort()
  await ticks()
  const beforeStatus = f.outcome()
  status.resolve({ transfers: [] })
  await f.done
  expect(beforeStatus).toBe('rejected')
  expect(f.invoke.mock.calls.map(([cmd]) => cmd)).toEqual(['p2p_status'])
  expect(f.cleanup).toHaveBeenCalledOnce()
})

it('the receipt idle deadline applies even while the request has not replied', async () => {
  const f = fixture()
  await ticks()
  await vi.advanceTimersByTimeAsync(59_000)
  f.emit({ ...row, state: 'transferring', transferred: 5 })
  await vi.advanceTimersByTimeAsync(59_000)
  expect(f.outcome()).toBe('pending')
  await vi.advanceTimersByTimeAsync(1000)
  const beforeReply = f.outcome()
  const cleanupBeforeReply = f.cleanup.mock.calls.length
  f.rpc.resolve({ requested: true, id })
  await f.done
  expect(beforeReply).toBe('rejected')
  expect(cleanupBeforeReply).toBe(1)
  expect(f.error()).toBeInstanceOf(Error)
})

it('a request acknowledgement alone does not count as received; failed receipt is authoritative', async () => {
  const f = fixture()
  await ticks()
  f.rpc.resolve({ requested: true, id })
  await ticks()
  expect(f.outcome()).toBe('pending')
  f.emit({ ...row, state: 'failed', message: 'disk full' } as typeof row)
  await f.done
  expect(f.outcome()).toBe('rejected')
  expect(f.error()).toMatchObject({message: 'disk full'})
  expect(f.cleanup).toHaveBeenCalledOnce()
})

it('an existing matching completed snapshot requires no second native request', async () => {
  const f = fixture(Promise.resolve({ transfers: [row] }))
  await f.done
  expect(f.outcome()).toBe('completed')
  expect(f.invoke.mock.calls.map(([cmd]) => cmd)).toEqual(['p2p_status'])
  expect(f.cleanup).toHaveBeenCalledOnce()
})

it('a native request failure without receipt is still surfaced and listener is disposed', async () => {
  const f = fixture()
  await ticks()
  f.rpc.reject(new Error('device unavailable'))
  await f.done
  expect(f.outcome()).toBe('rejected')
  expect(f.error()).toMatchObject({message: 'device unavailable'})
  expect(f.cleanup).toHaveBeenCalledOnce()
  expect(vi.getTimerCount()).toBe(0)
})

it('a historical failed event during preflight does not prevent a deliberate retry', async () => {
  const status = deferred<unknown>()
  const f = fixture(status.promise)
  await ticks()
  f.emit({ ...row, state: 'failed' })
  await ticks()
  expect(f.outcome()).toBe('pending')
  status.resolve({ transfers: [{ ...row, state: 'failed' }] })
  await ticks()
  expect(f.invoke.mock.calls.map(([cmd]) => cmd)).toEqual(['p2p_status', 'p2p_call'])
  f.emit({ ...row, state: 'transferring' })
  f.emit()
  await f.done
  expect(f.outcome()).toBe('completed')
  f.rpc.resolve({ requested: true, id })
  expect(f.cleanup).toHaveBeenCalledOnce()
  expect(vi.getTimerCount()).toBe(0)
})
