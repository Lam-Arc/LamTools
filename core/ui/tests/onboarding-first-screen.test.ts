import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import OnboardingWizard from '@/components/OnboardingWizard.vue'
import UiSelect from '@/components/UiSelect.vue'
import { SUNDAY_LIGHT_THEME } from '@/helpers/theme'
import { hasFirstRunProjectSession, readFirstRunMemory, writeFirstRunMemory, FIRST_RUN_STORAGE_KEY } from '@/firstRun/firstRun'
import { PROVIDER_PRESETS } from '@/data/provider-presets'

// user:“opencode go 启用 DeepSeek 4.1flash 和几个性价比比较高的即可”+(首屏精选型号优先，其他型号可搜索但不自动启用。)
it('offers recommended Go models first and keeps the rest searchable and disabled on save', async () => {
  const save = vi.fn().mockResolvedValue(undefined)
  const wizard = mount(OnboardingWizard, { props: { theme: SUNDAY_LIGHT_THEME, save, firstRun: true }, global: { stubs: { Teleport: true } } })
  try {
    wizard.getComponent<typeof UiSelect>('[data-onboarding-preset]').vm.$emit('update:modelValue', 'opencode-go')
    await flushPromises()
    const modelSelect = wizard.findAllComponents(UiSelect).find(select => select.props('ariaLabel') === '模型')!
    expect(modelSelect.props('modelValue')).toBe('deepseek-v4.1-flash')
    // user:“优选一些模型启用，其他默认不启用”+(首屏保留按需选择；未选择就不启用。)
    const ids = modelSelect.props('options').map(option => option.value)
    expect(ids.slice(0, 2)).toEqual(['deepseek-v4.1-flash', 'glm-5.3-flash'])
    expect(ids).toContain('deepseek-v4-pro')
    await wizard.get('[data-onboarding-api-key]').setValue('test-key')
    await wizard.get('.onboarding-form').trigger('submit')
    await flushPromises()
    const go = PROVIDER_PRESETS.find(preset => preset.id === 'opencode-go')!
    const models = save.mock.calls[0][0].models
    expect(models).toHaveLength(go.models.length)
    expect(models).toEqual(expect.arrayContaining([
      expect.objectContaining({ model_id: 'deepseek-v4.1-flash', enabled: true, is_default: true, max_output_tokens: 192_000 }),
      expect.objectContaining({ model_id: 'deepseek-v4-pro', enabled: false, is_default: false }),
    ]))
  } finally {
    wizard.unmount()
  }
})

// user:“首屏配置，左白色背景‘直接开始’，右黑色背景白色控件多步”+(首屏可跳过，配置路径先模型再参数。)
it('offers direct entry and advances from the model to global preferences', async () => {
  const save = vi.fn().mockResolvedValue(undefined)
  const wizard = mount(OnboardingWizard, { props: { theme: SUNDAY_LIGHT_THEME, save, firstRun: true }, global: { stubs: { Teleport: true } } })
  expect(wizard.get('.onboarding-direct h1 [lang="zh-Hans"]').text()).toBe('直接开始')
  await wizard.get('[data-onboarding-direct]').trigger('click')
  expect(wizard.emitted('skip')).toHaveLength(1)
  await wizard.get('[data-onboarding-custom]').trigger('click')
  await wizard.get('[data-onboarding-quick-start]').trigger('click')
  expect(wizard.emitted('skip')).toHaveLength(2)
  await wizard.get('[data-onboarding-provider-name]').setValue('Example')
  await wizard.get('[data-onboarding-provider-base-url]').setValue('https://example.com/v1')
  await wizard.get('[data-onboarding-model-id]').setValue('example-chat')
  await wizard.get('[data-onboarding-api-key]').setValue('key')
  await wizard.get('form').trigger('submit')
  await flushPromises()
  expect(wizard.emitted('finish')).toBeUndefined()
  expect(save.mock.calls[0][0]).toEqual(expect.objectContaining({ onboarding_request_id: expect.any(String) }))
  await wizard.get('[data-onboarding-instructions]').setValue('先说明计划')
  await wizard.get('[data-onboarding-preferences]').trigger('submit')
  await flushPromises()
  expect(wizard.emitted('finish')).toHaveLength(1)
  wizard.unmount()
})

it('clears an old model on provider changes and reuses an unchanged save request after a lost reply', async () => {
  const save = vi.fn().mockRejectedValue(new Error('连接中断'))
  const wizard = mount(OnboardingWizard, { props: { theme: SUNDAY_LIGHT_THEME, save, firstRun: true }, global: { stubs: { Teleport: true } } })
  const choose = async (value: string) => {
    if (value === 'custom') {
      await wizard.get('[data-onboarding-custom]').trigger('click')
      return
    }
    await wizard.get('[data-onboarding-back-to-presets]').trigger('click')
    wizard.getComponent<typeof UiSelect>('[data-onboarding-preset]').vm.$emit('update:modelValue', value)
    await flushPromises()
  }
  await choose('custom')
  await wizard.get('[data-onboarding-model-id]').setValue('old')
  await choose('deepseek')
  expect(wizard.find('[data-onboarding-model-id]').exists()).toBe(false)
  await choose('custom')
  expect((wizard.get('[data-onboarding-model-id]').element as HTMLInputElement).value).toBe('')
  await wizard.get('[data-onboarding-provider-name]').setValue('Example')
  await wizard.get('[data-onboarding-provider-base-url]').setValue('https://example.com/v1')
  await wizard.get('[data-onboarding-model-id]').setValue('new')
  await wizard.get('[data-onboarding-api-key]').setValue('key')
  await wizard.get('form').trigger('submit')
  await flushPromises()
  await wizard.get('form').trigger('submit')
  await flushPromises()
  expect(save.mock.calls[1][0].onboarding_request_id).toBe(save.mock.calls[0][0].onboarding_request_id)
  expect(wizard.get('[role="alert"]').text()).toBe('连接中断')
  wizard.unmount()
})

it('resumes saved setup choices and only advances for a registered work folder', () => {
  const projects = [{ workRoot: 'E:/project' }]
  expect(hasFirstRunProjectSession(projects, 'E:/elsewhere')).toBe(false)
  expect(hasFirstRunProjectSession(projects, 'E:/project')).toBe(true)
  try {
    writeFirstRunMemory({ setupCompleted: true })
    expect(readFirstRunMemory().setupCompleted).toBe(true)
  } finally {
    localStorage.removeItem(FIRST_RUN_STORAGE_KEY)
  }
})
