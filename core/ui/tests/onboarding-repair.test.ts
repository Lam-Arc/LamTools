import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import { SUNDAY_DARK_THEME } from '../src/helpers/theme'
import OnboardingWizard from '../src/components/OnboardingWizard.vue'
import UiSelect from '../src/components/UiSelect.vue'
import { firstRunVisibleAfterStartup, readFirstRunMemory, writeFirstRunMemory } from '../src/firstRun/firstRun'

afterEach(() => { document.body.replaceChildren() })

// user:“开局的引导体验极差且有bug”+(自定义服务配置一次就能生成可用于聊天的模型，保存失败可重试。)
it('opens directly on configuration and retries a failed save without losing the form', async () => {
  const save = vi.fn().mockRejectedValueOnce(new Error('保存失败')).mockResolvedValueOnce(undefined)
  const wrapper = mount(OnboardingWizard, {
    attachTo: document.body,
    props: { theme: SUNDAY_DARK_THEME, save },
    global: { stubs: { Teleport: true } },
  })
  try {
    expect(wrapper.find('[role="dialog"]').exists()).toBe(true)
    expect(wrapper.find('[data-onboarding-api-key]').exists()).toBe(false)
    await wrapper.getComponent(UiSelect).vm.$emit('update:modelValue', 'custom')
    await wrapper.get('[data-onboarding-provider-name]').setValue('My provider')
    await wrapper.get('[data-onboarding-provider-base-url]').setValue('https://example.com/v1')
    await wrapper.get('[data-onboarding-model-id]').setValue('chat-model')
    await wrapper.get('[data-onboarding-api-key]').setValue('test-key')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toBe('保存失败')
    expect(wrapper.emitted('finish')).toBeUndefined()
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(save).toHaveBeenCalledTimes(2)
    expect(save).toHaveBeenLastCalledWith(expect.objectContaining({
      api_key: 'test-key',
      models: [expect.objectContaining({ model_id: 'chat-model', is_default: true })],
    }))
    expect(wrapper.emitted('finish')).toHaveLength(1)
  } finally {
    wrapper.unmount()
  }
})

it('blocks duplicate submits and dismissal during a save', async () => {
  let resolveSave!: () => void
  const save = vi.fn(() => new Promise<void>(resolve => { resolveSave = resolve }))
  const wrapper = mount(OnboardingWizard, {
    props: { theme: SUNDAY_DARK_THEME, save },
    global: { stubs: { Teleport: true } },
  })
  try {
    await wrapper.getComponent(UiSelect).vm.$emit('update:modelValue', 'custom')
    await wrapper.get('[data-onboarding-provider-name]').setValue('My provider')
    await wrapper.get('[data-onboarding-provider-base-url]').setValue('https://example.com/v1')
    await wrapper.get('[data-onboarding-model-id]').setValue('chat-model')
    await wrapper.get('[data-onboarding-api-key]').setValue('test-key')
    await wrapper.get('form').trigger('submit')
    await wrapper.get('form').trigger('submit')
    await wrapper.get('[role="dialog"]').trigger('keydown', { key: 'Escape' })
    expect(wrapper.get('[data-onboarding-skip]').attributes('disabled')).toBeDefined()
    expect(wrapper.emitted('skip')).toBeUndefined()
    expect(save).toHaveBeenCalledTimes(1)
    resolveSave()
    await flushPromises()
  } finally {
    wrapper.unmount()
  }
})

it('waits for projects, sessions and models before showing the checklist', () => {
  const startup = { projects: true, sessions: true, models: true }
  const memory = readFirstRunMemory(null)
  for (const key of Object.keys(startup)) {
    expect(firstRunVisibleAfterStartup({ ...startup, [key]: false }, false, memory)).toBe(false)
  }
  expect(firstRunVisibleAfterStartup(startup, true, memory)).toBe(false)
  expect(firstRunVisibleAfterStartup(startup, false, memory)).toBe(true)
  const storage = new Map<string, string>()
  const adapter = { getItem: (key: string) => storage.get(key) ?? null, setItem: (key: string, value: string) => { storage.set(key, value) } }
  writeFirstRunMemory({ started: true }, adapter)
  expect(firstRunVisibleAfterStartup(startup, true, readFirstRunMemory(adapter))).toBe(true)
  writeFirstRunMemory({ dismissed: true }, adapter)
  expect(firstRunVisibleAfterStartup(startup, true, readFirstRunMemory(adapter))).toBe(false)
})

it('handles Escape inside the preset menu without dismissing the dialog', async () => {
  const wrapper = mount(OnboardingWizard, {
    attachTo: document.body,
    props: { theme: SUNDAY_DARK_THEME, save: vi.fn() },
  })
  try {
    const trigger = document.querySelector<HTMLButtonElement>('[data-onboarding-preset] button')!
    trigger.click()
    await flushPromises()
    const option = document.querySelector<HTMLButtonElement>('.ui-select-option')!
    option.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    expect(wrapper.emitted('skip')).toBeUndefined()
    expect(document.activeElement).toBe(trigger)
  } finally {
    wrapper.unmount()
  }
})
