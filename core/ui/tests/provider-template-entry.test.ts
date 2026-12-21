import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import { SUNDAY_LIGHT_THEME } from '@/helpers/theme'
import UiSelect from '@/components/UiSelect.vue'
import OnboardingWizard from '@/components/OnboardingWizard.vue'
import CoreModelCatalog from '@/components/CoreModelCatalog.vue'
import { withProviderPresetModels } from '@/data/providerSetup'

vi.mock('@/data/providerSetup', () => ({ withProviderPresetModels: vi.fn(payload => payload) }))
vi.mock('@/data/provider-presets', async importOriginal => {
  const real = await importOriginal<typeof import('@/data/provider-presets')>()
  return { ...real, inferKnownModel: vi.fn().mockReturnValue({ extra: { capability: 'text' } }), inferredModelExtra: vi.fn().mockReturnValue({ adapter_profile_id: 'unexpected-other-route' }), PROVIDER_PRESETS: [{
    id: 'test-azure', name: 'Azure Test', label: 'Azure Test', group: 'standard', apiType: 'responses',
    baseUrl: 'https://{resource}.openai.azure.com/openai/v1', baseUrlEditable: true,
    deploymentRequired: true, adapterProfile: 'openai-responses', extra: { adapter_profile_override: { auth: 'api-key' } },
    defaultModelId: 'not-a-deployment', models: [],
  }, ...['sap-resource-group', 'watsonx-project'].map(tenantField => ({
    id: tenantField, tenantField, name: tenantField, label: tenantField, group: 'standard', apiType: 'openai',
    baseUrl: 'https://tenant.example.test/v1', adapterProfile: 'openai-compatible', defaultModelId: 'chat', models: [],
  }))] }
})
enableAutoUnmount(afterEach)
afterEach(() => vi.clearAllMocks())

it('searches by case-insensitive label or provider ID and remains keyboard operable', async () => {
  const wrapper = mount(UiSelect, { attachTo: document.body, props: {
    modelValue: 'alpha', options: [
      { value: 'alpha', label: 'Alpha Service', group: 'Common' },
      ...Array.from({ length: 330 }, (_, i) => ({ value: `vendor-${i}`, label: `Vendor ${i}`, group: 'Other' })),
      { value: 'last-provider-name', label: '末尾供应商', group: 'Other' },
    ], searchPlaceholder: 'Search template',
  } })
  await wrapper.get('button').trigger('click')
  await flushPromises()
  const search = document.querySelector<HTMLInputElement>('.ui-select-search')!
  expect(search).toBe(document.activeElement)
  search.value = 'LAST'
  search.dispatchEvent(new Event('input', { bubbles: true }))
  await flushPromises()
  const items = document.querySelectorAll('.ui-select-option')
  expect([...items].map(item => item.textContent?.trim())).toEqual(['末尾供应商'])
  search.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }))
  expect(items[0]).toBe(document.activeElement)
  ;(items[0] as HTMLButtonElement).click()
  expect(wrapper.emitted('update:modelValue')).toEqual([['last-provider-name']])
  await wrapper.get('button').trigger('click')
  await flushPromises()
  expect(document.querySelector<HTMLInputElement>('.ui-select-search')!.value).toBe('')
  expect(document.querySelectorAll('.ui-select-option')).toHaveLength(332)
})

it('does not add search to ordinary selects', async () => {
  const wrapper = mount(UiSelect, { props: { modelValue: 'x', options: [{ value: 'x', label: 'X' }] } })
  await wrapper.get('button').trigger('click')
  await flushPromises()
  expect(document.querySelector('.ui-select-search')).toBeNull()
})

it('onboarding blocks incomplete template URLs and does not submit an official model ID in place of a deployment', async () => {
  const save = vi.fn().mockResolvedValue(undefined)
  const wizard = mount(OnboardingWizard, { props: { theme: SUNDAY_LIGHT_THEME, save, firstRun: true }, global: { stubs: { Teleport: true } } })
  const chooser = wizard.getComponent<typeof UiSelect>('[data-onboarding-preset]')
  expect(chooser.props('searchPlaceholder')).toBeTruthy()
  chooser.vm.$emit('update:modelValue', 'test-azure')
  await flushPromises()
  await wizard.get('[data-onboarding-api-key]').setValue('test-key')
  await wizard.get('form').trigger('submit')
  expect(save).not.toHaveBeenCalled()
  await wizard.get('[data-onboarding-provider-base-url]').setValue('https://resource.openai.azure.com/openai/v1')
  await wizard.get('form').trigger('submit')
  expect(save).not.toHaveBeenCalled()
  await wizard.get('[data-onboarding-provider-deployment]').setValue('my-deployment')
  await wizard.get('form').trigger('submit')
  await flushPromises()
  expect(withProviderPresetModels).toHaveBeenCalledWith(expect.objectContaining({ api_type: 'responses' }), expect.objectContaining({ id: 'test-azure' }), 'my-deployment', undefined)
  expect(save).toHaveBeenCalledOnce()
})

it('settings also blocks tenant placeholders and clears template state when switching to custom', async () => {
  const save = vi.fn().mockResolvedValue(undefined)
  const page = mount(CoreModelCatalog, { props: { models: [], providers: [], persistCatalog: save }, global: { stubs: { Teleport: true } } })
  await page.get('[data-provider-create]').trigger('click')
  const chooser = page.getComponent<typeof UiSelect>('[data-provider-preset]')
  expect(chooser.props('searchPlaceholder')).toBeTruthy()
  chooser.vm.$emit('update:modelValue', 'test-azure')
  await flushPromises()
  await page.get('[data-provider-api-key]').setValue('test-key')
  await page.get('form').trigger('submit')
  expect(save).not.toHaveBeenCalled()
  await page.get('[data-provider-base-url]').setValue('https://resource.openai.azure.com/openai/v1')
  await page.get('form').trigger('submit')
  expect(save).not.toHaveBeenCalled()
  chooser.vm.$emit('update:modelValue', '')
  await flushPromises()
  expect((page.get('[data-provider-api-key]').element as HTMLInputElement).value).toBe('')
  expect((page.get('[data-provider-base-url]').element as HTMLInputElement).value).toBe('')
  expect((page.get('textarea').element as HTMLTextAreaElement).value).toBe('{}')
  expect(page.find('[data-provider-deployment]').exists()).toBe(false)
  const protocol = page.getComponent<typeof UiSelect>('[data-provider-api-type]')
  expect(protocol.props('options').map(option => option.value)).toEqual(expect.arrayContaining(['gemini', 'responses']))
  protocol.vm.$emit('update:modelValue', 'gemini')
  await page.get('[data-provider-name]').setValue('Custom Gemini')
  await page.get('[data-provider-base-url]').setValue('https://custom.example.test')
  await page.get('[data-provider-api-key]').setValue('custom-test-key')
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(save).toHaveBeenCalledOnce()
  expect(save).toHaveBeenCalledWith('create-provider', expect.objectContaining({
    api_type: 'gemini', base_url: 'https://custom.example.test', extra: { adapter_profile_id: 'gemini' }, api_key: 'custom-test-key',
  }))
  expect(withProviderPresetModels).not.toHaveBeenCalled()
})

it('settings submits the actual deployment name, not the directory model ID', async () => {
  const persistCatalog = vi.fn().mockResolvedValue(undefined)
  const page = mount(CoreModelCatalog, { props: { models: [], providers: [], persistCatalog }, global: { stubs: { Teleport: true } } })
  await page.get('[data-provider-create]').trigger('click')
  page.getComponent<typeof UiSelect>('[data-provider-preset]').vm.$emit('update:modelValue', 'test-azure')
  await flushPromises()
  await page.get('[data-provider-base-url]').setValue('https://resource.openai.azure.com/openai/v1')
  await page.get('[data-provider-api-key]').setValue('test-key')
  await page.get('[data-provider-deployment]').setValue('blue-prod')
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(persistCatalog).toHaveBeenCalledOnce()
  expect(withProviderPresetModels).toHaveBeenCalledWith(expect.objectContaining({
    api_type: 'responses',
    extra: { adapter_profile_id: 'openai-responses', adapter_profile_override: { auth: 'api-key' } },
  }), expect.objectContaining({ id: 'test-azure' }), 'blue-prod', undefined)
})


it('keeps an explicitly chosen custom protocol even if a known model suggests another route', async () => {
  const save = vi.fn().mockResolvedValue(undefined)
  const wizard = mount(OnboardingWizard, { props: { theme: SUNDAY_LIGHT_THEME, save, firstRun: true }, global: { stubs: { Teleport: true } } })
  await wizard.get('[data-onboarding-custom]').trigger('click')
  wizard.findAllComponents(UiSelect).find(select => select.props('ariaLabel') === '接口类型')!.vm.$emit('update:modelValue', 'gemini')
  await wizard.get('[data-onboarding-provider-name]').setValue('Custom Gemini')
  await wizard.get('[data-onboarding-provider-base-url]').setValue('https://synthetic.example.test')
  await wizard.get('[data-onboarding-model-id]').setValue('known-model')
  await wizard.get('[data-onboarding-api-key]').setValue('mock-key')
  await wizard.get('form').trigger('submit')
  await flushPromises()
  expect(save).toHaveBeenCalledOnce()
  const payload = save.mock.calls[0][0]
  expect(payload).toMatchObject({ api_type: 'gemini', extra: { adapter_profile_id: 'gemini' } })
  expect(payload.models[0].extra?.adapter_profile_id).toBeUndefined()
})


it('keeps the existing adapter on ordinary edits but clears stale transport settings when the API type changes', async () => {
  const provider = {
    id: 'existing', name: 'Existing', base_url: 'https://example.test', api_type: 'openai',
    extra: { adapter_profile_id: 'openai-responses', adapter_profile_override: { auth: 'api-key' }, request_body: { old: true }, reasoning: { old: true } },
  }
  const persistCatalog = vi.fn().mockResolvedValue(undefined)
  const page = mount(CoreModelCatalog, { props: { models: [], providers: [provider], persistCatalog }, global: { stubs: { Teleport: true } } })
  await page.get('[data-provider-edit="existing"]').trigger('click')
  await page.get('[data-provider-name]').setValue('Renamed')
  await page.get('form').trigger('submit')
  await flushPromises()
  const same = persistCatalog.mock.calls[0][1]
  expect(same.extra).toMatchObject({ adapter_profile_override: { auth: 'api-key' } })
  expect(same.extra).not.toHaveProperty('adapter_profile_id')
  expect(same).not.toHaveProperty('api_key')

  await page.get('[data-provider-edit="existing"]').trigger('click')
  page.getComponent<typeof UiSelect>('[data-provider-api-type]').vm.$emit('update:modelValue', 'gemini')
  await flushPromises()
  await page.get('form').trigger('submit')
  await flushPromises()
  const changed = persistCatalog.mock.calls[1][1]
  expect(changed).toMatchObject({ api_type: 'gemini', extra: {
    adapter_profile_id: 'gemini', adapter_profile_override: {}, request_body: {}, reasoning: {},
  } })
  expect(changed.extra.adapter_profile_override).toEqual({})
  expect(changed.extra.request_body).toEqual({})
  expect(changed.extra.reasoning).toEqual({})
  expect(changed).not.toHaveProperty('api_key')
})

it('keeps SAP resource groups separate from IBM projects and never submits invalid identifiers', async () => {
  const persistCatalog = vi.fn().mockResolvedValue(undefined)
  const page = mount(CoreModelCatalog, { props: { models: [], providers: [], persistCatalog }, global: { stubs: { Teleport: true } } })
  await page.get('[data-provider-create]').trigger('click')
  const selector = page.getComponent<typeof UiSelect>('[data-provider-preset]')
  selector.vm.$emit('update:modelValue', 'sap-resource-group')
  await flushPromises()
  expect(page.get('[data-provider-tenant]').element).toHaveProperty('value', 'default')
  expect(page.get('[data-provider-api-key]').attributes('aria-label')).toBe('Access Token')
  await page.get('[data-provider-tenant]').setValue('my-group')
  selector.vm.$emit('update:modelValue', 'watsonx-project')
  await flushPromises()
  expect(page.get('[data-provider-tenant]').element).toHaveProperty('value', '')
  await page.get('[data-provider-api-key]').setValue('fixture-key')
  await page.get('[data-provider-tenant]').setValue('bad: header')
  await page.get('form').trigger('submit')
  expect(persistCatalog).not.toHaveBeenCalled()
  await page.get('[data-provider-tenant]').setValue('team_1')
  await page.get('form').trigger('submit')
  expect(withProviderPresetModels).toHaveBeenCalledWith(expect.anything(), expect.anything(), undefined, 'team_1')
})

it('onboarding requires a valid project and drops it on service change', async () => {
  const save = vi.fn().mockResolvedValue(undefined)
  const wizard = mount(OnboardingWizard, { props: { theme: SUNDAY_LIGHT_THEME, save, firstRun: true }, global: { stubs: { Teleport: true } } })
  const selector = wizard.getComponent<typeof UiSelect>('[data-onboarding-preset]')
  selector.vm.$emit('update:modelValue', 'watsonx-project')
  await flushPromises()
  await wizard.get('[data-onboarding-api-key]').setValue('fixture-key')
  await wizard.get('[data-onboarding-tenant]').setValue('bad: header')
  await wizard.get('form').trigger('submit')
  expect(save).not.toHaveBeenCalled()
  wizard.getComponent<typeof UiSelect>('[data-onboarding-preset]').vm.$emit('update:modelValue', 'sap-resource-group')
  await flushPromises()
  expect(wizard.get('[data-onboarding-tenant]').element).toHaveProperty('value', 'default')
  await wizard.get('[data-onboarding-api-key]').setValue('fixture-key')
  await wizard.get('form').trigger('submit')
  expect(withProviderPresetModels).toHaveBeenCalledWith(expect.anything(), expect.anything(), 'chat', 'default')
})


it.each([['', '/v1/messages'], ['/v1/', '/messages']])('routes custom Anthropic at %s without repeating the version', async (path, endpoint) => {
  const save = vi.fn().mockResolvedValue(undefined)
  const page = mount(CoreModelCatalog, { props: { models: [], providers: [], persistCatalog: save }, global: { stubs: { Teleport: true } } })
  await page.get('[data-provider-create]').trigger('click')
  page.getComponent<typeof UiSelect>('[data-provider-api-type]').vm.$emit('update:modelValue', 'anthropic')
  await page.get('[data-provider-name]').setValue('Custom Anthropic')
  await page.get('[data-provider-base-url]').setValue('https://custom.example.test' + path)
  await page.get('[data-provider-api-key]').setValue('custom-test-key')
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(save.mock.calls[0][1].extra).toEqual({
    adapter_profile_id: 'anthropic-messages', adapter_profile_override: { auth: 'x-api-key', endpoint },
  })
})
