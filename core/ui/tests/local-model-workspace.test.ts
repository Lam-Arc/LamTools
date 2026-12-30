// (独立入口、真实设备读数和可复验的工具检查。)
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import DesktopLocalModels from '@/components/DesktopLocalModels.vue'
import CoreSettings from '@/components/CoreSettings.vue'
import { SUNDAY_LIGHT_THEME } from '@/helpers/theme'
import { splitNative, hasSplitNative } from '@/split/native'

vi.mock('@/split/native', async (original) => ({
  ...await original<typeof import('@/split/native')>(), hasSplitNative: vi.fn(() => true), splitNative: vi.fn(),
}))
vi.mock('@/core-app/overlayAction.ts', async original => ({
  ...await original<typeof import('@/core-app/overlayAction.ts')>(), refreshOverlayState: vi.fn(),
}))
enableAutoUnmount(afterEach)
const bridge = vi.mocked(splitNative)
const empty = { busy: false, saved: [], enabled: true, active: null, plan: null, error: '' }
const ready = { ...empty, device: { ramMiB: 32768, ramFreeMiB: 16384, gpu: 'Test RTX', vramMiB: 12288, vramFreeMiB: 8192 },
  disk: { path: 'E:\\weights\\private', free: 145, unavailable: false } }
const live = { ...ready, active: { name: 'Qwen4-35B-A3B · Compact', model: 'actual-model', port: 56790,
  engine: 'strata', context: 32768, ref: 'strata-compact' } }
beforeEach(() => {
  vi.mocked(hasSplitNative).mockReturnValue(true)
  bridge.mockReset().mockResolvedValue(ready)
})
afterEach(() => vi.useRealTimers())

it('gives local models a desktop settings tab instead of a duplicate toolbar button', async () => {
  const app = mount(CoreSettings, { props: { models: [], providers: [], section: 'models', commandShellPlatform: 'windows',
    theme: SUNDAY_LIGHT_THEME, density: 'standard', persistCatalog: vi.fn(), requestRpc: vi.fn(async () => ({})) },
    global: { stubs: { Teleport: true } } })
  const tabs = app.get('[data-settings-models-view]').findAll('button')
  expect(tabs).toHaveLength(3)
  expect(app.find('[data-local-models]').exists()).toBe(false)
  expect(app.find('[data-local-panel]').exists()).toBe(false)
  await tabs[1].trigger('click')
  await flushPromises()
  expect(app.get('[data-local-panel]').text()).toContain('Test RTX')
  expect(tabs[1].attributes('aria-checked')).toBe('true')
  await tabs[0].trigger('click')
  await flushPromises()
  expect(app.find('[data-local-panel]').exists()).toBe(false)
})

it('distinguishes the weight folder from the Agent catalog and a conditional runtime download', async () => {
  const app = mount(DesktopLocalModels)
  await flushPromises()
  const info = app.get('[data-local-device]')
  expect(info.text()).toContain('模型文件夹')
  expect(app.text()).toContain('缺少 Strata 组件时需下载约 64 MB')
  expect(app.text()).not.toContain('首次检查会下载')
})

it('shows measured hardware, hides personal paths, and delegates folder choice to native only', async () => {
  const app = mount(DesktopLocalModels)
  await flushPromises()
  const info = app.get('[data-local-device]')
  expect(info.text()).toContain('Test RTX')
  expect(info.text()).toContain('145.0 GB')
  expect(info.text()).toContain('E:')
  expect(info.text()).not.toContain('private')
  expect(info.findAll('[role=progressbar]').map(n => n.attributes('aria-valuenow'))).toEqual(['8192', '16384'])
  await info.get('[aria-expanded]').trigger('click')
  expect(info.text()).toContain('E:\\weights\\private')
  bridge.mockResolvedValue({ ...ready, disk: { path: 'D:\\new', free: 800 } })
  await app.get('[data-local-storage]').trigger('click')
  await flushPromises()
  expect(bridge.mock.calls.at(-1)).toEqual(['native_local_models', { action: 'storage' }])
  expect(info.text()).toContain('D:')
  expect(info.text()).not.toContain('new')
})
it('does not invent missing readings or start a tool check when opening a page', async () => {
  bridge.mockResolvedValue(empty)
  const app = mount(DesktopLocalModels)
  await flushPromises()
  expect(app.find('[role=progressbar]').exists()).toBe(false)
  expect(app.find('[data-local-verify]').exists()).toBe(false)
  expect(app.text()).not.toContain('0.0 GB')
  expect(bridge.mock.calls.map(c => c[1].action)).toEqual(['status'])
})
it('checks tools only on request, polls the same model and reports the actual outcome', async () => {
  vi.useFakeTimers()
  bridge.mockResolvedValueOnce(live).mockResolvedValueOnce({ ...live, check: { state: 'running' } })
    .mockResolvedValueOnce({ ...live, check: { state: 'passed', durationMs: 1240 } })
  const app = mount(DesktopLocalModels)
  await flushPromises()
  const button = app.get('[data-local-verify]')
  expect(bridge).toHaveBeenCalledOnce()
  await button.trigger('click')
  await flushPromises()
  expect(bridge.mock.calls.at(-1)?.[1]).toEqual({ action: 'verify' })
  expect(button.attributes('disabled')).toBeDefined()
  await vi.advanceTimersByTimeAsync(1100)
  await flushPromises()
  expect(app.get('[data-local-check]').attributes('data-local-check')).toBe('passed')
  expect(button.attributes('disabled')).toBeUndefined()
  expect(bridge.mock.calls.map(c => c[1].action)).toEqual(['status', 'verify', 'status'])
})
it('keeps an unverified model usable for text and an unavailable disk recoverable', async () => {
  bridge.mockResolvedValueOnce({ ...live, check: { state: 'unsupported' } })
    .mockResolvedValueOnce({ ...ready, disk: { path: 'E:\\missing', unavailable: true, free: 0 } })
  const app = mount(DesktopLocalModels)
  await flushPromises()
  expect(app.get('[data-local-check]').attributes('data-local-check')).toBe('unsupported')
  expect(app.get('[data-local-save]').attributes('disabled')).toBeUndefined()
  await app.get('[data-local-stop]').trigger('click')
  await flushPromises()
  expect(app.get('[data-local-plan]').attributes('disabled')).toBeDefined()
  expect(app.get('[data-local-storage]').attributes('disabled')).toBeUndefined()
})

it('uses the official source unless the user opts in to a mirror at confirmation', async () => {
  bridge.mockResolvedValue({ ...ready, plan: { engine: 'strata', name: 'Qwen4-35B-A3B · Compact',
    context: 32768, ticket: 'confirmed', gb: 27.7, free: 145, warnings: [], bundledVision: true } })
  const app = mount(DesktopLocalModels)
  await flushPromises()
  expect(app.text()).toContain('27.7 GB')
  expect(app.text()).toContain('0.9 GB')
  const mirror = app.get('[data-local-mirror] input')
  expect((mirror.element as HTMLInputElement).checked).toBe(false)
  await mirror.setValue(true)
  await app.get('[data-local-deploy]').trigger('click')
  await flushPromises()
  expect(bridge.mock.calls.at(-1)?.[1]).toEqual({ action: 'deploy', ticket: 'confirmed', mirror: true })
})

it('does not expose desktop actions on a mobile settings host with a native bridge', async () => {
  const app = mount(CoreSettings, { props: { models: [], providers: [], section: 'models', commandShellPlatform: 'mobile',
    theme: SUNDAY_LIGHT_THEME, density: 'standard', persistCatalog: vi.fn(), requestRpc: vi.fn(async () => ({})) },
    global: { stubs: { Teleport: true } } })
  await flushPromises()
  expect(app.get('[data-settings-models-view]').findAll('button')).toHaveLength(2)
  expect(app.find('[data-local-models]').exists()).toBe(false)
  expect(app.find('[data-local-panel]').exists()).toBe(false)
})

it('shows time instead of a fictitious transfer percentage while checking downloaded weights', async () => {
  bridge.mockResolvedValueOnce({ ...ready, busy: true, phase: 'check_weights', elapsedSeconds: 628, progress: 100 })
  const app = mount(DesktopLocalModels)
  await flushPromises()
  const status = app.get('[role=status]')
  expect(status.text()).toContain('10:28')
  expect(status.text()).not.toContain('100%')
  expect(status.get('[role=progressbar]').attributes('aria-valuenow')).toBeUndefined()
})

it('does not let a late background status response cancel a stop or resurrect a job', async () => {
  vi.useFakeTimers()
  let finish!: (value: unknown) => void
  const response = new Promise(resolve => { finish = resolve })
  bridge.mockResolvedValueOnce(live).mockReturnValueOnce(response).mockResolvedValueOnce(empty)
  const app = mount(DesktopLocalModels)
  await flushPromises()
  await vi.advanceTimersByTimeAsync(6600)
  expect(bridge).toHaveBeenCalledTimes(2)
  const stop = app.get('[data-local-stop]')
  expect(stop.attributes('disabled')).toBeUndefined()
  await stop.trigger('click')
  await flushPromises()
  finish(live)
  await flushPromises()
  expect(app.find('[data-local-stop]').exists()).toBe(false)
  expect(bridge.mock.calls.at(-1)?.[1].action).toBe('stop')
})


it('retains the running model when one status request fails, retries, then accepts a confirmed stop', async () => {
  vi.useFakeTimers()
  bridge.mockResolvedValueOnce(live)
    .mockRejectedValueOnce(new Error('Model management status timed out'))
    .mockResolvedValueOnce(live)
    .mockResolvedValueOnce(ready)
  const app = mount(DesktopLocalModels)
  await flushPromises()
  expect(app.find('[data-local-stop]').exists()).toBe(true)
  await vi.advanceTimersByTimeAsync(6500)
  await flushPromises()
  expect(app.find('[data-local-stop]').exists()).toBe(true)
  expect(app.get('[data-local-status-error]').text()).toContain('Model management status timed out')
  await vi.advanceTimersByTimeAsync(6500)
  await flushPromises()
  expect(app.find('[data-local-status-error]').exists()).toBe(false)
  expect(app.find('[data-local-stop]').exists()).toBe(true)
  await vi.advanceTimersByTimeAsync(6500)
  await flushPromises()
  expect(app.find('[data-local-stop]').exists()).toBe(false)
  expect(bridge.mock.calls.map(c => c[1].action)).toEqual(['status','status','status','status'])
})

it('retries a failed initial status read even with no known active model', async () => {
  vi.useFakeTimers()
  bridge.mockRejectedValueOnce(new Error('Management IPC unavailable')).mockResolvedValueOnce(live)
  const app = mount(DesktopLocalModels)
  await flushPromises()
  expect(app.get('[data-local-status-error]').text()).toContain('Management IPC unavailable')
  expect(app.find('[data-local-stop]').exists()).toBe(false)
  await vi.advanceTimersByTimeAsync(6500)
  await flushPromises()
  expect(app.find('[data-local-stop]').exists()).toBe(true)
  expect(app.find('[data-local-status-error]').exists()).toBe(false)
})

it('does not discard an ongoing load or confuse a status failure with a model operation error', async () => {
  vi.useFakeTimers()
  bridge.mockResolvedValueOnce({...ready,busy:true,phase:'load',loading:{engine:'strata',name:'Loading Qwen',context:32768}})
    .mockRejectedValueOnce(new Error('Management read interrupted'))
    .mockResolvedValueOnce(live)
  const app = mount(DesktopLocalModels)
  await flushPromises()
  await vi.advanceTimersByTimeAsync(850)
  await flushPromises()
  expect(app.find('[data-local-stop]').exists()).toBe(true)
  expect(app.get('[data-local-status-error]').text()).toContain('Management read interrupted')
  await vi.advanceTimersByTimeAsync(850)
  await flushPromises()
  expect(app.find('[data-local-status-error]').exists()).toBe(false)
  expect(app.find('[data-local-stop]').exists()).toBe(true)
})
