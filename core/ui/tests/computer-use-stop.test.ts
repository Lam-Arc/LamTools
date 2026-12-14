import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent } from 'vue'
import { useComputerUseOverlay } from '../src/computerUse/useComputerUseOverlay'
import ComputerUseOverlay from '../src/computerUse/ComputerUseOverlay.vue'

const tauri = vi.hoisted(() => ({
  invoke: vi.fn(async (command: string, _params?: unknown) => command === 'get_api_base' ? 'http://fixture.invalid' : undefined),
  label: 'computer-use-overlay-0123456789ab',
}))

const TASK = '0123456789ab'
const OTHER = 'acacacacacac'
const status = (state = 'running', task_id = TASK) => Response.json({
  active: ['running', 'paused', 'stopping'].includes(state), session: { task_id, state },
})
const mockFetch = vi.fn()
const closeCalls = () => nativeCommands().filter(([cmd]) => cmd === 'computer_use_overlay_close')
const nativeCommands = () => tauri.invoke.mock.calls.map(([command, params]) => [command, params])
let view: ReturnType<typeof mount>
const pressNativeEscape = () => window.dispatchEvent(new Event('sunday:computer-use-stop'))

async function start() {
  view = mount(ComputerUseOverlay)
  await vi.waitFor(() => expect(tauri.invoke.mock.calls.some(([cmd]) => cmd === 'computer_use_overlay_ready')).toBe(true))
}
beforeEach(() => {
  mockFetch.mockReset().mockImplementation((_url, options) => {
    if (options?.method === 'POST') return Promise.resolve(new Response('', { status: 503 }))
    return Promise.resolve(status())
  })
  vi.stubGlobal('fetch', mockFetch)
  vi.stubGlobal('__TAURI_INTERNALS__', {
    invoke: tauri.invoke,
    metadata: {
      currentWindow: { label: tauri.label },
      currentWebview: { label: tauri.label, windowLabel: tauri.label },
    },
  })
  tauri.invoke.mockClear()
})
afterEach(() => {
  view?.unmount()
  vi.unstubAllGlobals()
})
describe('Computer Use overlay stop', () => {
  it('keeps the same real capsule mounted on 503 and retries with the scoped task', async () => {
    await start()
    await view.get('button').trigger('click')
    await flushPromises()
    expect(closeCalls()).toHaveLength(0)
    expect(view.text()).toContain('未确认停止')
    expect(view.get('button').attributes('disabled')).toBeUndefined()
    mockFetch.mockImplementation((_, options) => {
      if (options?.method === 'POST') {
        expect(JSON.parse(options.body)).toMatchObject({ action: 'stop', task_id: TASK })
        return Promise.resolve(status('stopped'))
      }
      return Promise.resolve(status())
    })
    await view.get('button').trigger('click')
    await flushPromises()
    expect(mockFetch.mock.calls.filter(([, options]) => options?.method === 'POST').map(([, options]) => JSON.parse(options.body))).toEqual([{ action: 'stop', task_id: TASK }, { action: 'stop', task_id: TASK }])
    await vi.waitFor(() => expect(closeCalls()).toEqual([['computer_use_overlay_close', { taskId: TASK }]]))
  })

  it('shares one in-flight request between a button click and native Escape, waits for a terminal state', async () => {
    await start()
    let resolve!: (response: Response) => void
    const pending = new Promise<Response>((r) => { resolve = r })
    mockFetch.mockImplementation((_, options) => options?.method === 'POST' ? pending : Promise.resolve(status('stopping')))
    pressNativeEscape()
    await view.get('button').trigger('click')
    pressNativeEscape()
    await flushPromises()
    expect(mockFetch.mock.calls.filter(([, options]) => options?.method === 'POST')).toHaveLength(1)
    resolve(status('stopping'))
    await flushPromises()
    expect(closeCalls()).toHaveLength(0)
    expect(view.text()).toContain('正在停止')
    mockFetch.mockImplementation(() => Promise.resolve(status('stopped')))
    await vi.waitFor(() => expect(closeCalls()).toEqual([['computer_use_overlay_close', { taskId: TASK }]]), { timeout: 1600 })
  })

  it('never closes on a successful status for some other task; Escape can retry a timed out attempt', async () => {
    await start()
    mockFetch.mockImplementation((_, opts) => opts?.method === 'POST' ? Promise.resolve(status('stopped', OTHER)) : Promise.resolve(status()))
    pressNativeEscape()
    await flushPromises()
    expect(view.text()).toContain('未确认停止')
    expect(closeCalls()).toHaveLength(0)
    mockFetch.mockImplementation((_, opts) => opts?.method === 'POST' ? Promise.reject(new DOMException('Timeout', 'TimeoutError')) : Promise.resolve(status()))
    pressNativeEscape()
    await flushPromises()
    expect(view.text()).toContain('未确认停止')
    expect(closeCalls()).toHaveLength(0)
    expect(view.get('button').attributes('disabled')).toBeUndefined()
  })
})

describe('main window overlay lifecycle', () => {
  it('opens the new task and a late close remains scoped to the old task', async () => {
    view = mount(defineComponent({
      setup() {
        useComputerUseOverlay()
        return () => null
      },
    }))
    await vi.waitFor(() => expect(nativeCommands()).toContainEqual(['computer_use_overlay_open', { taskId: TASK }]))
    mockFetch.mockImplementation(() => Promise.resolve(status('running', OTHER)))
    await vi.waitFor(() => expect(nativeCommands().filter(([command]) => String(command).startsWith('computer_use_overlay_'))).toEqual([
      ['computer_use_overlay_open', { taskId: TASK }],
      ['computer_use_overlay_close', { taskId: TASK }],
      ['computer_use_overlay_open', { taskId: OTHER }],
    ]), { timeout: 2100 })
  })
})