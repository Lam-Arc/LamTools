import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import OnboardingWizard from '@/components/OnboardingWizard.vue'
import { SUNDAY_LIGHT_THEME } from '@/helpers/theme'
import { loadAgentPreferences, saveAgentPreferences } from '@/firstRun/agentPreferences'
import UiSelect from '@/components/UiSelect.vue'

it('saves a native-language choice before the first model is configured', async () => {
  const saveLanguage = vi.fn().mockResolvedValue(undefined)
  const wizard = mount(OnboardingWizard, {
    props: { theme: SUNDAY_LIGHT_THEME, firstRun: true, save: vi.fn(), saveLanguage },
    global: { stubs: { Teleport: true } },
  })
  try {
    const language = wizard.getComponent<typeof UiSelect>('[data-onboarding-language]')
    expect(language.props('options').map(option => option.label)).toEqual(['简体中文', '繁體中文', '日本語', 'English'])
    language.vm.$emit('update:modelValue', 'ja')
    await flushPromises()
    expect(saveLanguage).toHaveBeenCalledWith('ja')
    expect(wizard.get('[data-onboarding-language] button').text()).toBe('日本語')
    expect(wizard.find('[data-onboarding-submit]').exists()).toBe(true)
    expect(wizard.find('[data-onboarding-preferences]').exists()).toBe(false)
  } finally {
    wizard.unmount()
  }
})

// user:“主要是去调一些偏好，比如语言，默认行为，全局约束，记忆开关之类的，不是针对第一个对话的设置”+(使用现有全局配置，只写用户改过的项。)
it('loads and writes the existing global agent preferences', async () => {
  const rpc = vi.fn(async (method: string, params: Record<string, unknown>) => {
    if (method === 'config.agents_md.get') return { agents_md: { content: 'Existing rules' } }
    if (method !== 'settings.get') return {}
    if (params.namespace === 'core.runtimeControls') return { value: { permission_preset: 'ask' } }
    if (params.namespace === 'core.memory') return { value: { enabled: true } }
    return {}
  })
  const initial = await loadAgentPreferences(rpc)
  expect(initial).toEqual({ permissionPreset: 'ask', instructions: 'Existing rules', memoryEnabled: true })
  rpc.mockClear()
  await saveAgentPreferences(rpc, { ...initial, permissionPreset: 'auto', memoryEnabled: false }, initial)
  expect(rpc.mock.calls).toEqual([
    ['settings.update', { namespace: 'core.runtimeControls', value: { permission_preset: 'auto' } }],
    ['settings.update', { namespace: 'core.memory', value: { enabled: false } }],
  ])
})

it('keeps global constraints and memory choices visible after a failed save', async () => {
  const initial = { permissionPreset: 'ask', instructions: '已有规则', memoryEnabled: true } as const
  const savePreferences = vi.fn().mockRejectedValueOnce(new Error('保存失败')).mockResolvedValueOnce(undefined)
  const wizard = mount(OnboardingWizard, {
    props: { theme: SUNDAY_LIGHT_THEME, firstRun: true, modelReady: true, save: vi.fn(),
      loadPreferences: async () => initial, savePreferences },
    global: { stubs: { Teleport: true } },
  })
  try {
    expect(wizard.get('[data-onboarding-language] button').isVisible()).toBe(true)
    await wizard.get('[data-onboarding-continue-setup]').trigger('click')
    await flushPromises()
    expect(wizard.get('h2 [lang="zh-Hans"]').text()).toBe('代理偏好')
    expect(wizard.get('[data-onboarding-quick-start]').isVisible()).toBe(true)
    expect(wizard.find('[data-onboarding-thinking]').exists()).toBe(false)
    await wizard.get('[data-onboarding-instructions]').setValue('更新规则')
    await wizard.get('[data-onboarding-memory] input').setValue(false)
    await wizard.get('[data-onboarding-preferences]').trigger('submit')
    await flushPromises()
    expect(wizard.get('[role="alert"]').text()).toBe('保存失败')
    expect(wizard.emitted('finish')).toBeUndefined()
    await wizard.get('[data-onboarding-preferences]').trigger('submit')
    await flushPromises()
    expect(savePreferences).toHaveBeenLastCalledWith({ ...initial, instructions: '更新规则', memoryEnabled: false }, initial)
    expect(wizard.emitted('finish')).toHaveLength(1)
  } finally {
    wizard.unmount()
  }
})

it('can undo a saved preference before retrying a later failed write', async () => {
  const initial = { permissionPreset: 'ask', instructions: '', memoryEnabled: true } as const
  const baseline = { ...initial }
  const rpc = vi.fn().mockResolvedValueOnce({}).mockRejectedValueOnce(new Error('memory unavailable')).mockResolvedValue({})
  await expect(saveAgentPreferences(rpc, { ...initial, permissionPreset: 'auto', memoryEnabled: false }, baseline)).rejects.toThrow('memory unavailable')
  await saveAgentPreferences(rpc, { ...initial, memoryEnabled: false }, baseline)
  expect(rpc.mock.calls.slice(2)).toEqual([
    ['settings.update', { namespace: 'core.runtimeControls', value: { permission_preset: 'ask' } }],
    ['settings.update', { namespace: 'core.memory', value: { enabled: false } }],
  ])
})

it('defaults fresh users to auto while preserving explicit and legacy ask', async () => {
  for (const [settings, expected] of [
    [{}, 'auto'],
    [{ approval_policy: 'require' }, 'ask'],
    [{ permission_preset: 'ask' }, 'ask'],
    [{ permission_preset: 'full_access' }, 'full_access'],
  ] as const) {
    const rpc = vi.fn(async (method: string, params: Record<string, unknown>) =>
      method === 'settings.get' && params.namespace === 'core.runtimeControls' ? { value: settings } : {})
    expect((await loadAgentPreferences(rpc)).permissionPreset).toBe(expected)
  }
})

it('selects Auto on the actual fresh onboarding preferences screen', async () => {
  const wizard = mount(OnboardingWizard, {
    props: { theme: SUNDAY_LIGHT_THEME, firstRun: true, modelReady: true, save: vi.fn() },
    global: { stubs: { Teleport: true } },
  })
  try {
    await wizard.get('[data-onboarding-continue-setup]').trigger('click')
    await flushPromises()
    const selector = wizard.get('[data-onboarding-preferences]').findComponent(UiSelect)
    expect(selector.props('modelValue')).toBe('auto')
  } finally { wizard.unmount() }
})
