// (从加载、查看计划、实际服务就绪到保存，不用粘地址或编造 API Key。)
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import DirectCallView from '@/components/DirectCallView.vue'
import CoreModelCatalog from '@/components/CoreModelCatalog.vue'
import OnboardingWizard from '@/components/OnboardingWizard.vue'
import { SUNDAY_LIGHT_THEME } from '@/helpers/theme'
import { splitNative, hasSplitNative } from '@/split/native'

vi.mock('@/split/native', () => ({ hasSplitNative: vi.fn(() => true), splitNative: vi.fn() }))
enableAutoUnmount(afterEach)
const bridge = vi.mocked(splitNative)
const empty = { busy: false, saved: [], enabled: true, active: null, plan: null, error: '' }
const plan = { ...empty, plan: { engine: 'strata', gb: 26.8, engineMissing: true, context: 32768,
  ticket: 'approved-plan', name: 'Qwen4-35B-A3B Compact', warnings: [], free: 130 } }
const started = { ...empty, active: { engine: 'strata', port: 51670, ref: 'strata-compact', model: 'actual-model',
  context: 32768, name: 'Qwen4-35B-A3B Compact' } }
beforeEach(() => {
  vi.clearAllMocks()
  bridge.mockReset()
  vi.mocked(hasSplitNative).mockReturnValue(true)
  bridge.mockResolvedValue(empty)
})
function page(save = vi.fn().mockResolvedValue(undefined), models: any[] = [], providers: any[] = []) {
  return mount(CoreModelCatalog, { props: { models, providers, persistCatalog: save }, global: { stubs: { Teleport: true } } })
}

it('requires an explicit approved plan, then adds only the returned live model through the existing catalog', async () => {
  bridge.mockResolvedValueOnce(empty).mockResolvedValueOnce(plan).mockResolvedValueOnce(started)
  const save = vi.fn().mockResolvedValue(undefined)
  const app = page(save)
  expect(bridge).not.toHaveBeenCalled()
  await app.get('[data-local-models]').trigger('click')
  await flushPromises()
  expect(bridge.mock.calls[0]).toEqual(['native_local_models', { action: 'status' }])
  await app.get('[data-local-plan]').trigger('click')
  await flushPromises()
  expect(app.text()).toContain('26.8 GB')
  expect(save).not.toHaveBeenCalled()
  expect(bridge.mock.calls.map(s => s[1].action)).toEqual(['status', 'plan'])
  await app.get('[data-local-deploy]').trigger('click')
  await flushPromises()
  expect(bridge.mock.calls.at(-1)?.[1]).toEqual({ action: 'deploy', ticket: 'approved-plan' })
  expect(save).not.toHaveBeenCalled()
  await app.get('[data-local-save]').trigger('click')
  await flushPromises()
  expect(save).toHaveBeenCalledTimes(1)
  expect(save.mock.calls[0][0]).toBe('create-provider')
  const payload = save.mock.calls[0][1]
  expect(payload.base_url).toBe('http://127.0.0.1:51670/v1')
  expect(payload.api_key).toBeUndefined()
  expect(payload.models).toEqual([expect.objectContaining({ model_id: 'actual-model', enabled: true, is_default: false })])
  expect(payload.extra.local_runtime).toBe('strata')
})

it('never saves a stale result after the service port changes and preserves existing providers', async () => {
  bridge.mockResolvedValueOnce(empty).mockResolvedValue({ ...empty, items: ['listed', 'second'] })
  const save = vi.fn().mockResolvedValue(undefined)
  const base = 'http://127.0.0.1:8080/v1'
  const app = page(save, [{ id: 'old', provider_id: 'p', model_id: 'old-model' }],
    [{ id: 'p', base_url: base, name: 'My own provider', extra: { local_runtime: 'external' } }])
  await app.get('[data-local-models]').trigger('click')
  await flushPromises()
  await app.get('[data-local-mode]').findAll('button')[2].trigger('click')
  await app.get('[data-local-discover]').trigger('click')
  await flushPromises()
  expect(app.text()).toContain('listed')
  await app.get('[data-local-port]').setValue('1234')
  expect(app.text()).not.toContain('listed')
  await app.get('[data-local-port]').setValue('8080')
  await app.get('[data-local-discover]').trigger('click')
  await flushPromises()
  await app.get('[data-local-save]').trigger('click')
  await flushPromises()
  expect(save.mock.calls[0][0]).toBe('create-model')
  expect(save.mock.calls[0][1]).toMatchObject({ provider_id: 'p', model_id: 'listed' })
})

it('keeps installed and enabled state intact on duplicate saves; stop does not delete a model', async () => {
  bridge.mockResolvedValueOnce(started).mockResolvedValueOnce(empty)
  const save = vi.fn().mockResolvedValue(undefined)
  const app = page(save, [{ id: 'm', model_id: 'actual-model', provider_id: 'p', enabled: false }],
    [{ id: 'p', base_url: 'http://127.0.0.1:51670/v1', extra: { local_ref: 'strata-compact', local_runtime: 'strata' } }])
  await app.get('[data-local-models]').trigger('click')
  await flushPromises()
  expect(app.get('[data-local-save]').attributes('disabled')).toBeDefined()
  await app.get('[data-local-stop]').trigger('click')
  await flushPromises()
  expect(bridge.mock.calls.at(-1)?.[1].action).toBe('stop')
  expect(save).not.toHaveBeenCalled()
})

it('onboarding reuses native GGUF import with explicit activation, no global replacement', async () => {
  const save = vi.fn().mockResolvedValue(undefined)
  const setup = mount(OnboardingWizard, { props: { firstRun: true, theme: SUNDAY_LIGHT_THEME, save }, global: { stubs: { Teleport: true } } })
  bridge.mockResolvedValueOnce(empty).mockResolvedValueOnce({ ...empty, plan: { ...plan.plan, gb: 0.04, engine: 'llama', name: 'Mini' } })
    .mockResolvedValueOnce({ ...empty, active: { ...started.active, engine: 'llama', model: 'mini', ref: 'llama-1' } })
  await setup.get('[data-local-models]').trigger('click')
  await flushPromises()
  await setup.get('[data-local-mode]').findAll('button')[1].trigger('click')
  await setup.get('[data-local-import]').trigger('click')
  await flushPromises()
  expect(bridge.mock.calls[1][1]).toEqual({ action: 'import', backend: 'vulkan' })
  await setup.get('[data-local-deploy]').trigger('click')
  await flushPromises()
  await setup.get('[data-local-save]').trigger('click')
  await flushPromises()
  expect(save.mock.calls[0][0].models).toEqual([expect.objectContaining({ model_id: 'mini', is_default: true })])
  expect(save.mock.calls[0][0].onboarding_request_id).toBeTruthy()
  expect(setup.find('[data-onboarding-preferences]').exists()).toBe(true)
})

it('never exposes host controls in a browser-only view', () => {
  vi.mocked(hasSplitNative).mockReturnValue(false)
  expect(page().find('[data-local-models]').exists()).toBe(false)
  expect(bridge).not.toHaveBeenCalled()
})

it('reopens the right plan after leaving and doesn’t lose its disk, progress, or selection', async () => {
  bridge.mockResolvedValueOnce({ ...empty, plan: { ...plan.plan, engine: 'llama', backend: 'cpu',
    folder: 'E:\\Sunday\\packages', name: 'Mini', gb: 0, engineMissing: false } })
    .mockResolvedValueOnce({ ...empty, busy: true, phase: 'weights', progress: 37 }).mockResolvedValueOnce(empty)
  const app = page()
  await app.get('[data-local-models]').trigger('click')
  await flushPromises()
  expect(app.get('[data-local-mode]').findAll('button')[1].attributes('aria-checked')).toBe('true')
  expect(app.get('[data-local-panel]').text()).toContain('E:')
  await app.get('[data-local-deploy]').trigger('click')
  await flushPromises()
  expect(app.get('[data-local-panel]').text()).toContain('37%')
  await app.get('[data-local-stop]').trigger('click')
  await flushPromises()
  expect(app.find('progress').exists()).toBe(false)
})

it('keeps the active model usable after a failed save and lets the user retry', async () => {
  bridge.mockResolvedValue(started)
  const save = vi.fn().mockRejectedValueOnce(new Error('storage full')).mockResolvedValueOnce(undefined)
  const app = page(save)
  await app.get('[data-local-models]').trigger('click')
  await flushPromises()
  await app.get('[data-local-save]').trigger('click')
  await flushPromises()
  expect(app.get('[data-local-panel] [role=alert]').text()).toContain('storage full')
  await app.get('[data-local-save]').trigger('click')
  await flushPromises()
  expect(save).toHaveBeenCalledTimes(2)
  expect(app.find('[data-local-panel]').exists()).toBe(false)
})


it('reopens the chosen server on its own port without probing other local services', async () => {
  const save = vi.fn().mockResolvedValue(undefined)
  const app = page(save, [], [{ id: 'p', name: 'Local', base_url: 'http://127.0.0.1:11434/v1', extra: {local_runtime: 'external'} }])
  await app.get('[data-provider-edit="p"]').trigger('click')
  await flushPromises()
  expect((app.get('[data-local-port]').element as HTMLInputElement).value).toBe('11434')
  expect(bridge.mock.calls.map(s => s[1].action)).toEqual(['status'])
})

it('rechecks an existing service before save and never persists a vanished model', async () => {
  const save = vi.fn().mockResolvedValue(undefined)
  bridge.mockResolvedValueOnce(empty).mockResolvedValueOnce({ ...empty, items: ['gone'] })
    .mockResolvedValueOnce({ ...empty, items: ['other'] })
  const app = page(save)
  await app.get('[data-local-models]').trigger('click')
  await flushPromises()
  await app.get('[data-local-mode]').findAll('button')[2].trigger('click')
  await app.get('[data-local-discover]').trigger('click')
  await flushPromises()
  await app.get('[data-local-save]').trigger('click')
  await flushPromises()
  expect(save).not.toHaveBeenCalled()
  expect(app.get('[data-local-panel] [role=alert]').text()).toBeTruthy()
  expect(app.find('[data-local-save]').exists()).toBe(false)
})

it('keeps management controls hidden in a nonpersisting gallery, even on native desktop', () => {
  const app = mount(CoreModelCatalog, { props: {models: [], providers: []} })
  expect(app.find('[data-local-models]').exists()).toBe(false)
  expect(bridge).not.toHaveBeenCalled()
})

it('does not swallow onboarding save errors or restart the service when retrying', async () => {
  const save = vi.fn().mockRejectedValueOnce(new Error('disk full')).mockResolvedValueOnce(undefined)
  bridge.mockResolvedValueOnce(started)
  mount(OnboardingWizard, { props: { firstRun: true, theme: SUNDAY_LIGHT_THEME, save } })
  const click = async (selector: string) => {
    const target = document.querySelector<HTMLButtonElement>(selector)
    expect(target).toBeTruthy()
    target!.click()
    await flushPromises()
  }
  await click('[data-local-models]')
  await click('[data-local-save]')
  expect(document.querySelector('[data-local-panel] [role=alert]')?.textContent).toContain('disk full')
  await click('[data-local-save]')
  expect(save.mock.calls[0][0].onboarding_request_id).toBe(save.mock.calls[1][0].onboarding_request_id)
  expect(document.querySelector('[data-onboarding-preferences]')).toBeTruthy()
})


it('allows a local model on the direct console without showing a fake key, but still blocks unconfigured cloud models', async () => {
  const models = [
    { model_record_id: 'local', display_name: 'Local', output_type: 'text', has_api_key: false, key_optional: true },
    { model_record_id: 'other', display_name: 'Other', output_type: 'text', has_api_key: false },
  ]
  const requestRpc = vi.fn(async (method: string) => method === 'direct.catalog' ? { models } : { calls: [] })
  const app = mount(DirectCallView, { props: { requestRpc, persistParameters: false } })
  await flushPromises()
  await app.get('[data-direct-model="local"]').trigger('click')
  await app.get('[data-direct-input]').setValue('Hello')
  expect(app.get('[data-direct-model="local"]').find('.dc-warn').exists()).toBe(false)
  expect(app.get('[data-direct-run]').attributes('disabled')).toBeUndefined()
  await app.get('[data-direct-model="other"]').trigger('click')
  expect(app.get('[data-direct-model="other"]').find('.dc-warn').exists()).toBe(true)
  expect(app.get('[data-direct-run]').attributes('disabled')).toBeDefined()
})

it('counts explicitly keyless local providers as configured for first run but never takes this hint from user extra', async () => {
  const { credentialsConfigured } = await import('@/components/model-catalog/access')
  expect(credentialsConfigured({ has_api_key: false, key_optional: true })).toBe(true)
  expect(credentialsConfigured({ has_api_key: true })).toBe(true)
  const untrusted = { has_api_key: false, extra: { key_optional: true, local_runtime: 'llama' } }
  expect(credentialsConfigured(untrusted)).toBe(false)
  expect(credentialsConfigured(null)).toBe(false)
})

it('selects a Tide-compatible local .strata through the existing catalog and saves only the actual model name', async () => {
  const available = {...empty,tideCompact:{available:false,canImport:true,context:262144,minFreeMiB:8600,message:'官方一键配置建议使用 12 GB'}}
  const selected = {...available,plan:{name:'Distinct Local Pack',engine:'strata',tideImport:true,
    ticket:'strata-plan',gb:0,free:50,context:0,warnings:['低于官方一键配置的显存估算。']}}
  const imported = {...available,active:{engine:'strata',port:51670,ref:'tide-compact-v1-sha256-custom',
    model:'sunday-tide-compact-custom',name:'Distinct Local Pack',context:262144,tide:true,custom:true}}
  bridge.mockResolvedValueOnce(available).mockResolvedValueOnce(selected).mockResolvedValue(imported)
  const save = vi.fn().mockResolvedValue(undefined)
  const root = page(save)
  await root.get('[data-local-models]').trigger('click')
  await flushPromises()
  expect(root.find('[data-local-tide-deploy]').exists()).toBe(false)
  expect(root.text()).toContain('官方一键配置建议使用 12 GB')
  expect(root.find('[data-local-tide-drop]').exists()).toBe(true)
  await root.get('[data-local-tide-select]').trigger('click')
  await flushPromises()
  expect(bridge.mock.calls[1]).toEqual(['native_local_models',{action:'tide_select'}])
  expect(root.text()).toContain('Distinct Local Pack')
  expect(root.text()).not.toContain('256K')
  expect(root.find('[data-local-save]').exists()).toBe(false)
  expect(root.text()).toContain('低于官方一键配置的显存估算')
  await root.get('[data-local-deploy]').trigger('click')
  await flushPromises()
  expect(bridge.mock.calls[2]).toEqual(['native_local_models',{action:'deploy',ticket:'strata-plan'}])
  expect(save).not.toHaveBeenCalled()
  await root.get('[data-local-save]').trigger('click')
  await flushPromises()
  expect(save.mock.calls[0][1].models).toEqual([expect.objectContaining({model_id:imported.active.model, display_name:imported.active.name})])
})
