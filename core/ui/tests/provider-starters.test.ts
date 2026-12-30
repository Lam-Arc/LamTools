// user:“优选一些模型启用，其他默认不启用”+(从两个真实桌面入口保存，自动推荐和手动选择均不能扩大启用集。)
import { afterEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { PROVIDER_PRESETS, presetWithDefaultModel } from '@/data/provider-presets'
import { providerModelOptions } from '@/helpers/providerTemplateEntry'
import { withProviderPresetModels } from '@/data/providerSetup'
import OnboardingWizard from '@/components/OnboardingWizard.vue'
import CoreModelCatalog from '@/components/CoreModelCatalog.vue'
import UiSelect from '@/components/UiSelect.vue'
import { SUNDAY_LIGHT_THEME } from '@/helpers/theme'

enableAutoUnmount(afterEach)
const get = (id: string) => PROVIDER_PRESETS.find(p => p.id === id)!
const options = { stubs: { Teleport: true } }
function create(first: boolean) {
  const save = vi.fn().mockResolvedValue(undefined)
  const page = first
    ? mount(OnboardingWizard, { props: { theme: SUNDAY_LIGHT_THEME, save, firstRun: true }, global: options })
    : mount(CoreModelCatalog, { props: { models: [], providers: [], persistCatalog: save }, global: options })
  return { page, save, prefix: first ? 'onboarding' : 'provider' }
}
it('only installs a narrow pool, with no starter on non-agent or beta-only routes', () => {
  for (const p of PROVIDER_PRESETS) {
    if (p.deploymentRequired) continue
    const choices = providerModelOptions(p)
    expect(choices.length, p.id).toBe(p.directory?.modelCount ?? p.models.length)
    const enabled = p.models.filter(m => m.enabled)
    expect(enabled.length, p.id).toBeLessThanOrEqual(2)
    if (!p.defaultModelId) {
      expect(enabled, p.id).toHaveLength(0)
      expect(choices.length, p.id).toBeGreaterThan(0)
      continue
    }
    expect(enabled.some(m => m.modelId === p.defaultModelId), p.id).toBe(true)
    for (const m of enabled) if (p.directory) {
      expect(m.extra?.tool_call, p.id).toBe(true)
      expect(m.contextWindow, p.id).toBeGreaterThanOrEqual(16_384)
      expect(m.maxOutputTokens, p.id).toBeGreaterThanOrEqual(2_048)
    }
  }
  for (const id of ['autarcho', 'meragpt', 'arcee', 'blueclaw']) expect(get(id).defaultModelId).toBe('')
})
it.each([true, false])('new setup %s keeps the complete directory searchable but enables only two', async first => {
  const { page, save, prefix } = create(first)
  if (!first) await page.get('[data-provider-create]').trigger('click')
  page.getComponent<typeof UiSelect>('[data-' + prefix + '-preset]').vm.$emit('update:modelValue', 'opencode-go')
  await flushPromises()
  const chooser = page.getComponent<typeof UiSelect>('[data-' + prefix + '-model]')
  expect(chooser.props('options').map(o => o.value)).toContain('deepseek-v4-pro')
  await page.get('[data-' + prefix + '-api-key]').setValue('fixture-only')
  await page.get('form').trigger('submit')
  await flushPromises()
  const payload = save.mock.calls[0].at(-1)
  expect(payload.models.filter((m: any) => m.enabled).map((m: any) => m.model_id)).toEqual(['deepseek-v4.1-flash', 'glm-5.3-flash'])
  expect(payload.models.find((m: any) => m.model_id === 'deepseek-v4-pro')).toMatchObject({ enabled: false, is_default: false })
})
it.each([true, false])('empty shortlist %s needs a choice, even with only one catalog row', async first => {
  const { page, save, prefix } = create(first)
  if (!first) await page.get('[data-provider-create]').trigger('click')
  page.getComponent<typeof UiSelect>('[data-' + prefix + '-preset]').vm.$emit('update:modelValue', 'blueclaw')
  await flushPromises()
  await page.get('[data-' + prefix + '-api-key]').setValue('fixture-only')
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(save).not.toHaveBeenCalled()
  const selector = page.getComponent<typeof UiSelect>('[data-' + prefix + '-model]')
  expect(selector.props('modelValue')).toBe('')
  await selector.get('button').trigger('click')
  await flushPromises()
  await selector.get('.ui-select-option').trigger('click')
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(save.mock.calls[0].at(-1).models).toEqual([
    expect.objectContaining({ model_id: 'Qwen3.8-27B', enabled: true, is_default: true }),
  ])
})
it('explicit non-starters displace the second choice, not the user’s default; original remains immutable', () => {
  for (const id of ['opencode-go', 'openrouter']) {
    const p = get(id)
    const explicit = providerModelOptions(p).at(-1)!.value
    const selected = presetWithDefaultModel(p, explicit)
    expect(selected.defaultModelId).toBe(explicit)
    const active = selected.models.filter(m => m.enabled).map(m => m.modelId)
    expect(active).toHaveLength(2)
    expect(active).toContain(explicit)
    expect(active).toContain(p.defaultModelId)
    expect(p.models.some(m => m.modelId === explicit && m.enabled)).toBe(false)
  }
})
it('existing settings allow an uninstalled model by exact ID without duplicating disabled or enabled records', async () => {
  const p = get('openrouter')
  const prior = withProviderPresetModels({
    name: p.name, base_url: p.baseUrl, api_type: p.apiType, extra: { adapter_profile_id: p.adapterProfile },
  }, p)
  const provider = { ...prior, id: 'onboarding-123' }
  const models = prior.models!.map((m, i) => ({ ...m, provider_id: provider.id, id: 'm' + i, enabled: i === 1 }))
  const save = vi.fn().mockResolvedValue(undefined)
  const page = mount(CoreModelCatalog, { props: { providers: [provider], models, persistCatalog: save }, global: options })
  await page.get('[data-model-create]').trigger('click')
  const chooser = page.getComponent<typeof UiSelect>('[data-model-directory]')
  const optionsList = chooser.props('options').map(o => o.value)
  expect(optionsList.length).toBe(p.directory!.modelCount - models.length)
  for (const m of models) expect(optionsList).not.toContain(m.model_id)
  const id = optionsList.at(-1)!
  await chooser.get('button').trigger('click')
  await flushPromises()
  await chooser.get('input').setValue(id)
  await chooser.get('[data-option-id="' + id + '"]').trigger('click')
  expect(page.get('[data-model-id]').element).toHaveProperty('value', id)
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(save).toHaveBeenCalledOnce()
  expect(save).toHaveBeenCalledWith('create-model', expect.objectContaining({
    provider_id: provider.id, model_id: id, enabled: true, is_default: false,
    extra: expect.objectContaining({ adapter_profile_id: 'openai-compatible' }),
  }))
})
