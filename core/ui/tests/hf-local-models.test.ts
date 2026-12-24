// (能先看适配依据，明确点击才下载，不替用户切默认模型。)
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import UiSelect from "@/components/UiSelect.vue"
import DesktopLocalModels from '@/components/DesktopLocalModels.vue'
import { splitNative } from '@/split/native'
vi.mock('@/split/native', async (original) => ({
  ...await original<typeof import('@/split/native')>(), hasSplitNative: vi.fn(() => true), splitNative: vi.fn(),
}))
enableAutoUnmount(afterEach)
const bridge = vi.mocked(splitNative)
const top = {
  id: 'q3-8', name: 'Qwen3 8B', repo: 'Qwen/Qwen3-8B-GGUF', quant: 'Q4_K_M', purpose: 'chat',
  ticket: 'pinned', bytes: 5027783488, downloadBytes: 5066793539, engineBytes: 39010051,
  backend: 'vulkan', context: 32768, contextNative: 32768, contextMax: 131072, contextOptions: [131072, 65536, 32768], threads: 6, temperature: 0.7, gpuLayers: 'auto',
  vramNeedMiB: 6610, ramNeedMiB: 6610, available: true, cached: false, reason: '',
}
const cached = { ...top, id: 'coder7', name: 'Qwen2.5 Coder 7B', purpose: 'code', ticket: 'offline',
  cached: true, downloadBytes: 0, engineBytes: 0 }
const blocked = { ...top, id: 'q3-32', name: 'Qwen3 32B', available: false, reason: 'memory' }
const ready = { busy: false, enabled: true, saved: [], active: null, plan: null, error: '',
  hub: [top, cached, blocked], disk: { path: 'E:\\hidden\\weights', media: 'hdd', free: 905 },
  device: { gpu: 'RTX 4070 SUPER', vramFreeMiB: 9000, vramMiB: 12282, ramFreeMiB: 15000, ramMiB: 32300 } }
beforeEach(() => {
  bridge.mockReset().mockImplementation(async (_cmd, args) => args.action === 'hub_status'
    ? { busy: false, hubStatus: 'online' } : ready)
})

it('connects anonymously without starting a download, then sends only the selected fixed plan', async () => {
  const app = mount(DesktopLocalModels)
  await flushPromises()
  expect(bridge.mock.calls.map(c => c[1])).toEqual([{ action: 'status' }, { action: 'hub_status', model: 'q3-8', mirror: false }])
  const hub = app.get('[data-hub]')
  expect(app.find('[data-local-discover]').exists()).toBe(false)
  expect(app.find('[data-local-plan]').exists()).toBe(false)
  expect(hub.text()).toContain('Qwen3 8B')
  expect(hub.text()).toContain('Hugging Face')
  expect(hub.text()).toContain('Q4_K_M')
  expect(hub.text()).toContain('32K')
  expect(hub.text()).toContain('128K')
  expect(hub.text()).toContain('Vulkan')
  expect(hub.text()).toContain('5.1 GB')
  expect(app.text()).toContain('HDD')
  expect(app.text()).not.toContain('hidden')
  expect(app.find('[data-hub-item="q3-32"]').exists()).toBe(false)
  await hub.get('[data-hub-start]').trigger('click')
  await flushPromises()
  expect(bridge.mock.calls.at(-1)?.[1]).toEqual({ action: 'hub_deploy', model: 'q3-8', ticket: 'pinned', mirror: false })
  await app.getComponent<typeof UiSelect>('[data-hub-context]').get('.ui-select-trigger').trigger('click')
  await flushPromises()
  const contextOption = [...document.querySelectorAll<HTMLButtonElement>('.ui-select-menu .ui-select-option')].find(item => item.textContent?.trim() === '64K')!
  expect(contextOption).toBeTruthy()
  contextOption.click()
  await flushPromises()
  expect(hub.get('.hub-engine').text()).toContain('64K')
  await hub.get('[data-hub-start]').trigger('click')
  await flushPromises()
  expect(bridge.mock.calls.at(-1)?.[1]).toEqual({
    action: 'hub_deploy', model: 'q3-8', ticket: 'pinned', mirror: false, context: 65536,
  })
})

it('filters by purpose and allows verified cached launch even when the network is unavailable', async () => {
  bridge.mockImplementation(async (_cmd, args) => args.action === 'hub_status' ? { busy: false, hubStatus: 'offline' } : ready)
  const app = mount(DesktopLocalModels)
  await flushPromises()
  expect(app.get('[data-hub-connection]').text()).toContain('未连接')
  await app.get('[data-hub-filter="code"]').trigger('click')
  expect(app.get('[data-hub-start]').text()).toContain('启动')
  expect(app.get('[data-hub-start]').text()).not.toContain('下载')
  await app.get('[data-hub-start]').trigger('click')
  await flushPromises()
  expect(bridge.mock.calls.at(-1)?.[1]).toEqual({ action: 'hub_deploy', model: 'coder7', ticket: 'offline', mirror: false })
})

it('keeps blocked models inspectable but not actionable, and the mirror opt-in separate', async () => {
  const app = mount(DesktopLocalModels)
  await flushPromises()
  await app.get('[data-hub-filter="all"]').trigger('click')
  await app.get('[data-hub-item="q3-32"]').trigger('click')
  expect(app.get('[data-hub-start]').attributes('disabled')).toBeDefined()
  expect(app.text()).toContain('内存')
  await app.get('[data-hub-mirror] input').setValue(true)
  await flushPromises()
  expect(bridge.mock.calls.at(-1)?.[1]).toEqual({ action: 'hub_status', model: 'q3-32', mirror: true })
  expect(app.text()).toContain('hf-mirror.com')
})

it('never makes network calls for design previews or when resuming another active model', async () => {
  mount(DesktopLocalModels, { props: { preview: true } })
  await flushPromises()
  expect(bridge).not.toHaveBeenCalled()
  const save = vi.fn().mockResolvedValue(null)
  bridge.mockResolvedValue({ ...ready, active: { ...top, engine: 'llama', hf: 'q3-8', ref: 'hf-q3-8', model: 'hf-q3-8',
    port: 56600, context: 2048, maxOutputTokens: 256 } })
  const app = mount(DesktopLocalModels, { props: { save } })
  await flushPromises()
  expect(bridge).toHaveBeenCalledOnce()
  expect(app.text()).toContain('2K')
  await app.get('[data-local-save]').trigger('click')
  await flushPromises()
  expect(save.mock.calls[0][0].models[0]).toMatchObject({ temperature: .7, context_window: 2048, max_output_tokens: 256, is_default: false })
})

it('keeps late responses for the previous model from replacing the selected revision', async () => {
  let settle!: (value: object) => void
  const first = new Promise<object>(resolve => { settle = resolve })
  bridge.mockResolvedValueOnce(ready).mockReturnValueOnce(first).mockResolvedValueOnce({ busy: false, hubStatus: 'mismatch' })
  const app = mount(DesktopLocalModels)
  await flushPromises()
  await app.get('[data-hub-item="coder7"]').trigger('click')
  await flushPromises()
  settle({ busy: false, hubStatus: 'online' })
  await flushPromises()
  expect(bridge.mock.calls.at(-1)?.[1]).toEqual({ action: 'hub_status', model: 'coder7', mirror: false })
  expect(app.get('[data-hub-connection]').text()).toContain('版本不符')
  expect(app.get('[data-hub-start]').attributes('disabled')).toBeUndefined()
})

it('refreshes the local plan on CPU override without deploying or connecting to a different source', async () => {
  const app = mount(DesktopLocalModels)
  await flushPromises()
  bridge.mockResolvedValueOnce({ ...ready, cpuOnly: true, hub: [{ ...top, backend: 'cpu', vramNeedMiB: 0 }] })
  await app.get('[data-hub-cpu] input').setValue(true)
  await flushPromises()
  expect(bridge.mock.calls.at(-1)?.[1]).toEqual({ action: 'hub_refresh', backend: 'cpu' })
  expect(app.get('.hub-engine').text()).toContain('CPU')
  expect(app.get('[data-hub-estimates]').text()).toContain('不使用')
})
