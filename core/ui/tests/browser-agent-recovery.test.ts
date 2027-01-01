import { afterEach, beforeEach, expect, it, vi } from 'vitest'

const invoke = vi.hoisted(() => vi.fn<(command: string) => Promise<unknown>>())
vi.mock('@tauri-apps/api/core', () => ({ invoke }))
const first = 'http://127.0.0.1:5001'
const second = 'http://127.0.0.1:5002'
const pending = '/api/core/browser/agent/pending'
const empty = { ok: true, json: async () => ({ requests: [] }) }
const request = { ok: true, json: async () => ({ requests: [{ id: '1', command: 'browser_tabs', args: {} }] }) }
const fetchMock = vi.fn<(url: string, init?: RequestInit) => Promise<typeof empty | typeof request>>()
let stop: () => void
let startBrowserAgentBridge: () => () => void

beforeEach(async () => {
  vi.resetModules()
  startBrowserAgentBridge = (await import('@/browser/agentBridge')).startBrowserAgentBridge
  vi.useFakeTimers()
  vi.stubGlobal('__TAURI_INTERNALS__', {})
  invoke.mockReset().mockResolvedValue(first)
  fetchMock.mockReset().mockResolvedValue(empty)
  vi.stubGlobal('fetch', fetchMock)
  stop = startBrowserAgentBridge()
})
afterEach(() => {
  stop()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

// user:“优化现有的，但是不加新功能”+(只缓存成功地址，避免一次重启后所有浏览器操作都超时。)
it('retries a rejected or missing address and caches the next successful lookup', async () => {
  invoke.mockRejectedValueOnce('backend not yet started').mockResolvedValueOnce(null)
  await vi.advanceTimersByTimeAsync(800)
  expect(invoke).toHaveBeenCalledTimes(3)
  expect(fetchMock.mock.calls).toEqual([[first + pending], [first + pending]])
})

it('refreshes the address after the old endpoint disappears', async () => {
  invoke.mockResolvedValueOnce(first).mockResolvedValue(second)
  fetchMock.mockRejectedValueOnce(new Error('offline'))
  await vi.advanceTimersByTimeAsync(400)
  expect(fetchMock.mock.calls).toEqual([[first + pending], [second + pending]])
})

it('looks up the endpoint after a failed poll without replaying a command', async () => {
  invoke.mockResolvedValueOnce(first).mockResolvedValue(second)
  fetchMock.mockResolvedValueOnce({ ...request, ok: false })
  await vi.advanceTimersByTimeAsync(400)
  expect(fetchMock.mock.calls).toEqual([[first + pending], [second + pending]])
  expect(invoke.mock.calls).toEqual([['get_api_base'], ['get_api_base']])
})

it('does not use a late lookup from a previous session', async () => {
  const old = Promise.withResolvers<string>()
  invoke.mockReturnValueOnce(old.promise).mockResolvedValue(second)
  await vi.advanceTimersByTimeAsync(200)
  stop()
  stop = startBrowserAgentBridge()
  await vi.advanceTimersByTimeAsync(200)
  old.resolve(first)
  await vi.advanceTimersByTimeAsync(200)
  expect(fetchMock.mock.calls).toEqual([[second + pending], [second + pending]])
})

it('does not poll a retired address after stop and restart', async () => {
  await vi.advanceTimersByTimeAsync(200)
  stop()
  invoke.mockResolvedValue(second)
  stop = startBrowserAgentBridge()
  await vi.advanceTimersByTimeAsync(200)
  expect(fetchMock.mock.calls).toEqual([[first + pending], [second + pending]])
})

it.each(['ok', 'failure'])('clears the command timer after %s and posts once to the original host', async outcome => {
  fetchMock.mockResolvedValueOnce(request)
  invoke.mockResolvedValueOnce(first)
  if (outcome === 'ok') invoke.mockResolvedValueOnce([])
  else invoke.mockRejectedValueOnce('failed')
  await vi.advanceTimersByTimeAsync(200)
  stop()
  expect(fetchMock).toHaveBeenCalledTimes(2)
  const [target, options] = fetchMock.mock.calls[1]
  expect(target).toBe(first + '/api/core/browser/agent/result')
  expect(JSON.parse(String(options?.body))).toMatchObject({ id: '1', ok: outcome === 'ok' })
  expect(vi.getTimerCount()).toBe(0)
})

it('reports a hung command once and releases the queue', async () => {
  fetchMock.mockResolvedValueOnce(request)
  invoke.mockResolvedValueOnce(first).mockReturnValueOnce(new Promise(() => {}))
  await vi.advanceTimersByTimeAsync(30400)
  const writes = fetchMock.mock.calls.filter(([, options]) => options?.method === 'POST')
  expect(writes).toHaveLength(1)
  expect(JSON.parse(String(writes[0][1]?.body)).error.message).toContain('超时')
  expect(fetchMock.mock.calls.at(-1)?.[0]).toBe(first + pending)
})
