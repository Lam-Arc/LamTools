// user:“同时因数量激增，UI同步重做”+(大目录可按供应商与完整模型 ID 查找，选中结果即带入真实模型。)
import { afterEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import CoreModelCatalog from '@/components/CoreModelCatalog.vue'
import OnboardingWizard from '@/components/OnboardingWizard.vue'
import { SUNDAY_LIGHT_THEME } from '@/helpers/theme'
import { PROVIDER_PRESETS } from '@/data/provider-presets'

enableAutoUnmount(afterEach)
const provider = PROVIDER_PRESETS.find(p => p.directory && !p.tenantField && !p.directory.needsSetup && p.modelCatalogIds!.length > 25)!
const model = provider.modelCatalogIds!.at(-1)!
const lookup = provider.id + ' ' + model

it('settings finds a non-starter model, saves its exact ID and keeps a bounded option list', async () => {
  const save = vi.fn().mockResolvedValue(undefined)
  const page = mount(CoreModelCatalog, { props: { models: [], providers: [], persistCatalog: save }, global: { stubs: { Teleport: true } } })
  await page.get('[data-provider-create]').trigger('click')
  await page.get('[data-provider-preset] button').trigger('click')
  await flushPromises()
  const chooser = page.get('[data-provider-preset]')
  expect(chooser.findAll('.ui-select-option').length).toBeLessThan(55)
  await chooser.get('input').setValue(lookup)
  const row = chooser.get('[data-option-id="' + provider.id + '"]')
  expect(row.attributes('data-secondary')).toBe(model)
  await row.trigger('click')
  expect(page.get('[data-provider-model]').text()).toContain(model)
  await page.get('[data-provider-api-key]').setValue('fixture-only')
  await page.get('form').trigger('submit')
  await flushPromises()
  const models = save.mock.calls[0][1].models
  expect(models.filter((m: any) => m.is_default)).toEqual([expect.objectContaining({ model_id: model, enabled: true })])
  expect(models.length).toBeLessThanOrEqual(6)
})

it('onboarding also finds unlisted models; clearing a miss restores the recommended entries', async () => {
  const save = vi.fn().mockResolvedValue(undefined)
  const wizard = mount(OnboardingWizard, { props: { theme: SUNDAY_LIGHT_THEME, save, firstRun: true }, global: { stubs: { Teleport: true } } })
  const chooser = wizard.get('[data-onboarding-preset]')
  await chooser.get('button').trigger('click')
  await flushPromises()
  const input = chooser.get('input')
  await input.setValue('no-such-origin-8888888')
  expect(chooser.findAll('.ui-select-option')).toHaveLength(0)
  await input.setValue('')
  expect(chooser.find('[data-option-id="opencode-go"]').exists()).toBe(true)
  await input.setValue(lookup)
  await chooser.get('[data-option-id="' + provider.id + '"]').trigger('click')
  await wizard.get('[data-onboarding-api-key]').setValue('fixture-only')
  await wizard.get('form').trigger('submit')
  await flushPromises()
  expect(save.mock.calls[0][0].models.find((m: any) => m.is_default).model_id).toBe(model)
})
