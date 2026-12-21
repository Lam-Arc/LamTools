import { flushPromises } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import { useBrowserDownloadHandoff } from '@/app/useBrowserDownloadHandoff'

type RequestNotice = { tab: string; url: string }
type HeaderAck = RequestNotice & { cookie: string; userAgent: string }
const mock = vi.hoisted(() => ({
  requestRegistration: undefined as Promise<void> | undefined,
  onRequest: undefined as ((notice: RequestNotice) => void) | undefined,
  onHeader: undefined as ((notice: HeaderAck) => void) | undefined,
}))
vi.mock('@/split/native', () => ({
  hasSplitNative: () => true,
  subscribeBrowserDownloadRequests: async (f: typeof mock.onRequest) => {
    mock.onRequest = f
    await mock.requestRegistration
    return () => { if (mock.onRequest === f) mock.onRequest = undefined }
  },
  subscribeBrowserDownloadHeaders: async (f: typeof mock.onHeader) => {
    mock.onHeader = f
    return () => { if (mock.onHeader === f) mock.onHeader = undefined }
  },
  browserDownloadHeaders: async (tab: string, url: string) => {
    mock.onHeader?.({ tab, url, cookie: '', userAgent: '' })
  },
  browserDownloadTakeover: async (ready: boolean) => ready,
  browserDownloadRetry: vi.fn(),
}))

type TaskState = 'active' | 'complete' | 'paused' | 'gone'
type Snapshot = { downloads?: Array<{ gid: string; status: TaskState; completedLength: number; totalLength: number }> }
const row = (gid: string, status: TaskState) => ({
  gid, status, completedLength: status === 'complete' ? 1000 : 300, totalLength: 1000,
})
const fakeTimeout = new Error('Request timed out')
function deferred() {
  let resolve!: (payload: Snapshot) => void
  let reject!: (error: Error) => void
  const promise = new Promise<Snapshot>((yes, no) => { resolve = yes; reject = no })
  return { promise, resolve, reject }
}
function setup(status: (request: number) => Snapshot | Promise<Snapshot>) {
  vi.useFakeTimers()
  let count = 0
  const rpc = vi.fn(async (method: string, params?: Record<string, unknown>) => {
    if (method === 'easynet.transfer.add') {
      const gid = String(params?.url).split('/').at(-1)!
      return { gid, filename: gid + '.bin' }
    }
    if (method === 'easynet.transfer.action') return { applied: true }
    if (method === 'easynet.status') return status(++count)
    throw new Error(method)
  })
  const handoff = useBrowserDownloadHandoff({ requestRpc: rpc, toast: vi.fn() })
  const events: Array<Record<string, TaskState>> = []
  const progress = (event: Event) => {
    const { tasks } = (event as CustomEvent<{ tasks: Array<{ gid: string; status: TaskState }> }>).detail
    events.push(Object.fromEntries(tasks.map(({ gid, status }) => [gid, status])))
  }
  window.addEventListener('sunday:easynet-download-progress', progress)
  return {
    handoff, rpc, events, count: () => count,
    async add(gid: string) {
      expect(mock.onRequest).toBeDefined()
      mock.onRequest?.({ tab: 'fixture-tab', url: 'https://example.invalid/' + gid })
      await flushPromises()
    },
    async action(gid: string, action: string) {
      window.dispatchEvent(new CustomEvent('sunday:easynet-download-action', { detail: { gid, action } }))
      await flushPromises()
    },
    dispose() {
      handoff.stop()
      window.removeEventListener('sunday:easynet-download-progress', progress)
      vi.useRealTimers()
    },
  }
}

it('does not let a delayed active reply leave a completed job looking active', async () => {
  const old = deferred()
  const s = setup(n => n === 1 ? { downloads: [] } : n === 2 ? old.promise : { downloads: [row('A', 'complete')] })
  try {
    await s.handoff.start()
    await s.add('A')
    await vi.advanceTimersByTimeAsync(1500)
    old.resolve({ downloads: [row('A', 'active')] })
    await flushPromises()
    await vi.advanceTimersByTimeAsync(3000)
    expect(s.events.at(-1)).toEqual({ A: 'complete' })
    const firstComplete = s.events.findIndex(event => event.A === 'complete')
    expect(s.events.slice(firstComplete + 1).every(event => event.A === 'complete')).toBe(true)
    const finishedCalls = s.count()
    await vi.advanceTimersByTimeAsync(3000)
    expect(s.count()).toBe(finishedCalls)
  } finally { s.dispose() }
})

it('follows a newly handed-off B immediately without marking it gone from the older A-only snapshot', async () => {
  const old = deferred()
  const s = setup(n => n === 1 ? { downloads: [] } : n === 2 ? old.promise : {
    downloads: [row('A', 'complete'), row('B', n === 3 ? 'active' : 'complete')],
  })
  try {
    await s.handoff.start()
    await s.add('A')
    await s.add('B')
    expect(s.count()).toBe(2)
    old.resolve({ downloads: [row('A', 'complete')] })
    await flushPromises()
    expect(s.events.at(-1)).toEqual({ A: 'complete', B: 'active' })
    expect(s.events.some(event => event.B === 'gone')).toBe(false)
    await vi.advanceTimersByTimeAsync(1500)
    expect(s.events.at(-1)).toEqual({ A: 'complete', B: 'complete' })
  } finally { s.dispose() }
})

it('coalesces an explicit pause and resume with a pending progress read, rather than blocking actions', async () => {
  const old = deferred()
  const s = setup(n => n === 1 ? { downloads: [] } : n === 2 ? old.promise : {
    downloads: [row('A', n === 3 ? 'active' : 'complete')],
  })
  try {
    await s.handoff.start()
    await s.add('A')
    await s.action('A', 'pause')
    await s.action('A', 'resume')
    expect(s.rpc.mock.calls.filter(([method]) => method === 'easynet.transfer.action').map(([, p]) => p)).toEqual([
      { gid: 'A', action: 'pause' }, { gid: 'A', action: 'resume' },
    ])
    expect(s.count()).toBe(2)
    old.resolve({ downloads: [row('A', 'paused')] })
    await flushPromises()
    expect(s.count()).toBe(3)
    expect(s.events.at(-1)).toEqual({ A: 'active' })
    expect(s.events.some(event => event.A === 'paused')).toBe(false)
    await vi.advanceTimersByTimeAsync(1500)
    expect(s.events.at(-1)).toEqual({ A: 'complete' })
  } finally { s.dispose() }
})

it('keeps one request in flight until the transport deadline and retries after timeout and a missing snapshot', async () => {
  const stalled = deferred()
  const s = setup(n => n === 1 ? { downloads: [] } : n === 2 ? stalled.promise
    : n === 3 ? {} : { downloads: [row('A', 'complete')] })
  try {
    await s.handoff.start()
    await s.add('A')
    await vi.advanceTimersByTimeAsync(29_999)
    expect(s.count()).toBe(2)
    expect(s.events).toEqual([])
    stalled.reject(fakeTimeout)
    await flushPromises()
    await vi.advanceTimersByTimeAsync(1)
    expect(s.count()).toBe(3)
    expect(s.events).toEqual([])
    await vi.advanceTimersByTimeAsync(1500)
    expect(s.count()).toBe(4)
    expect(s.events).toEqual([{ A: 'complete' }])
  } finally { s.dispose() }
})

it('cleans the timer on stop and ignores the stopped request after a new handoff lifetime starts', async () => {
  const old = deferred()
  const s = setup(n => n === 1 || n === 3 ? { downloads: [] } : n === 2 ? old.promise : {
    downloads: [row('B', 'complete')],
  })
  try {
    await s.handoff.start()
    await s.add('A')
    s.handoff.stop()
    expect(mock.onRequest).toBeUndefined()
    expect(mock.onHeader).toBeUndefined()
    await vi.advanceTimersByTimeAsync(6000)
    expect(s.count()).toBe(2)
    expect(s.events).toEqual([])
    await s.handoff.start()
    await s.add('B')
    expect(s.events.at(-1)?.B).toBe('complete')
    const displayed = [...s.events]
    old.resolve({ downloads: [row('A', 'active')] })
    await flushPromises()
    await vi.advanceTimersByTimeAsync(6000)
    expect(s.events).toEqual(displayed)
    expect(s.count()).toBe(4)
  } finally { s.dispose() }
})

it('does not leave native listeners or enable readiness after stopping during subscription', async () => {
  let finishRegistration!: () => void
  mock.requestRegistration = new Promise(resolve => { finishRegistration = resolve })
  const s = setup(() => ({ downloads: [] }))
  try {
    const starting = s.handoff.start()
    expect(mock.onRequest).toBeDefined()
    s.handoff.stop()
    finishRegistration()
    await starting
    expect(mock.onRequest).toBeUndefined()
    expect(mock.onHeader).toBeUndefined()
    expect(s.count()).toBe(0)
  } finally {
    mock.requestRegistration = undefined
    s.dispose()
  }
})
