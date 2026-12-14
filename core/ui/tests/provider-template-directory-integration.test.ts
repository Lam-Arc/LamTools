import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import CoreModelCatalog from '@/components/CoreModelCatalog.vue'
import OnboardingWizard from '@/components/OnboardingWizard.vue'
import UiSelect from '@/components/UiSelect.vue'
import { SUNDAY_LIGHT_THEME } from '@/helpers/theme'

enableAutoUnmount(afterEach)

const url = 'https://synthetic.openai.azure.com/openai/v1'
const expectedAzure = {
  base_url: url,
  models: [expect.objectContaining({ model_id: 'production-deployment-example', enabled: true, is_default: true })],
}

it('settings selects the real Azure template by search and registers one user-provided deployment', async () => {
  const persistCatalog = vi.fn().mockResolvedValue(undefined)
  const page = mount(CoreModelCatalog, { attachTo: document.body, props: { models: [], providers: [], persistCatalog } })
  await page.get('[data-provider-create]').trigger('click')
  await page.get('[data-provider-preset] button').trigger('click')
  await flushPromises()
  const search = document.querySelector<HTMLInputElement>('.ui-select-search')!
  search.value = 'azure'
  search.dispatchEvent(new Event('input', { bubbles: true }))
  await flushPromises()
  const options = Array.from(document.querySelectorAll<HTMLButtonElement>('.ui-select-option'))
  expect(options.length).toBeGreaterThan(0)
  expect(options.length).toBeLessThan(20)
  const azure = options.find(option => /\bazure\b/i.test(option.textContent ?? ''))!
  azure.click()
  await flushPromises()
  await page.get('[data-provider-base-url]').setValue(url)
  await page.get('[data-provider-api-key]').setValue('fixture-not-a-key')
  await page.get('[data-provider-deployment]').setValue('production-deployment-example')
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(persistCatalog).toHaveBeenCalledOnce()
  expect(persistCatalog).toHaveBeenCalledWith('create-provider', expect.objectContaining(expectedAzure))
})

it('onboarding saves the same Azure payload and no directory model IDs', async () => {
  const save = vi.fn().mockResolvedValue(undefined)
  const wizard = mount(OnboardingWizard, { props: { theme: SUNDAY_LIGHT_THEME, save, firstRun: true }, global: { stubs: { Teleport: true } } })
  const select = wizard.getComponent<typeof UiSelect>('[data-onboarding-preset]')
  expect(select.props('options').some(option => option.value === 'azure')).toBe(true)
  select.vm.$emit('update:modelValue', 'azure')
  await flushPromises()
  await wizard.get('[data-onboarding-provider-base-url]').setValue(url)
  await wizard.get('[data-onboarding-api-key]').setValue('fixture-not-a-key')
  await wizard.get('[data-onboarding-provider-deployment]').setValue('production-deployment-example')
  await wizard.get('form').trigger('submit')
  await flushPromises()
  expect(save).toHaveBeenCalledOnce()
  expect(save).toHaveBeenCalledWith(expect.objectContaining(expectedAzure))
})