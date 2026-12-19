import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ComputerUseOverlay from '../src/computerUse/ComputerUseOverlay.vue'
import { ESCAPE_EVENT } from '../src/computerUse/computerUseStatus'

const mocked = vi.hoisted(() => ({ invoke: vi.fn(), enabled: vi.fn(), remote: vi.fn() }))
const taskId = 'abcdef123456'
vi.mock('@tauri-apps/api/core', () => ({ invoke: mocked.invoke }))
vi.mock('@tauri-apps/api/webviewWindow', () => ({ getCurrentWebviewWindow: () => ({ label: `computer-use-overlay-${taskId}` }) }))
vi.mock('../src/remote-desktop/windows-native-media', () => ({ windowsNativeMediaEnabled: mocked.enabled }))
vi.mock('../src/computerUse/controlSources', () => ({ readExternalControl: mocked.remote, externalControlIcon: vi.fn() }))

function api(presentation?: 'capsule' | 'cursor-only') {
  let running = true
  return vi.fn(async (url: string) => {
    if (url.endsWith('/control')) running = false
    return { ok: true, json: async () => ({ active: running, session: {
      task_id: taskId, state: running ? 'running' : 'stopped', cursor: [120, 90], presentation,
    } }) }
  })
}

describe('realtime computer control indicator', () => {
  beforeEach(() => {
    mocked.invoke.mockReset().mockImplementation(async (command: string) => command === 'get_api_base' ? 'http://127.0.0.1:1234' : undefined)
    mocked.enabled.mockReset().mockResolvedValue(false)
    mocked.remote.mockReset().mockResolvedValue(null)
  })
  afterEach(() => vi.unstubAllGlobals())

  it('adds no duplicate cursor or click area and still stops via Escape', async () => {
    const requests = api('cursor-only')
    vi.stubGlobal('fetch', requests)
    const view = mount(ComputerUseOverlay)
    try {
      await flushPromises()
      expect(view.find('.cu-cursor').exists()).toBe(false)
      expect(view.text()).not.toContain('正在控制你的电脑')
      expect(mocked.invoke).toHaveBeenCalledWith('computer_use_overlay_set_rects', {taskId,rects:[]})
      expect(mocked.invoke).toHaveBeenCalledWith('computer_use_overlay_ready', {taskId})
      window.dispatchEvent(new Event(ESCAPE_EVENT))
      await flushPromises()
      expect(requests).toHaveBeenCalledWith(expect.stringMatching(/\/control$/), expect.objectContaining({
        body: JSON.stringify({action:'stop',task_id:taskId}),
      }))
      expect(mocked.invoke).toHaveBeenCalledWith('computer_use_overlay_close', {taskId})
    } finally { view.unmount() }
  })

  it('keeps the ordinary Sunday control capsule, including on older Core builds', async () => {
    vi.stubGlobal('fetch', api())
    const view = mount(ComputerUseOverlay)
    try {
      await flushPromises()
      expect(view.find('.cu-cursor').exists()).toBe(true)
      expect(view.text()).toContain('正在控制你的电脑')
    } finally { view.unmount() }
  })

  it('does not hide the separate remote device capsule', async () => {
    vi.stubGlobal('fetch', api('cursor-only'))
    mocked.enabled.mockResolvedValue(true)
    mocked.remote.mockResolvedValue({id:'owned-peer',peer:'tablet',deviceType:'phone'})
    const view = mount(ComputerUseOverlay)
    try {
      await flushPromises()
      expect(view.find('.cu-cursor').exists()).toBe(false)
      expect(view.text()).toContain('正在控制你的电脑')
      const capsule = view.findComponent({name:'ComputerUseCapsule'})
      expect(capsule.exists()).toBe(true)
      expect(capsule.props('sources')).toEqual(['phone'])
    } finally { view.unmount() }
  })
})
