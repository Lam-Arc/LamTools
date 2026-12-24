// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { expect, test, vi } from 'vitest'
import CoreModelCatalog from '../src/components/CoreModelCatalog.vue'
import UiSelect from '../src/components/UiSelect.vue'

test('the model catalog saves a background model and can return to following chat', async () => {
  let savedId = 'missing'
  const requestRpc = vi.fn(async (method: string, params?: Record<string, unknown>) => {
    if (method !== 'config.models.background') return {}
    if (params) savedId = String(params.model_id)
    return { model_id: savedId }
  })
  const wrapper = mount(CoreModelCatalog, {
    attachTo: document.body,
    props: {
      models: [
        { id: 'text', model_id: 'text', provider_id: 'provider' },
        { id: 'image', model_id: 'image', provider_id: 'provider', output_type: 'image' },
        { id: 'off', model_id: 'off', provider_id: 'provider', enabled: false },
      ],
      providers: [{ id: 'provider', name: 'Provider', base_url: 'https://example.com' }],
      requestRpc,
    },
  })
  await flushPromises()
  const picker = wrapper.findAllComponents(UiSelect).find((select) => select.attributes('data-background-model') !== undefined)!
  const help = wrapper.get('.mc-background-help')
  const hint = wrapper.get('.mc-background-hint')
  expect(help.attributes('aria-expanded')).toBe('false')
  expect(hint.isVisible()).toBe(false)
  expect(help.attributes('aria-controls')).toBe(hint.attributes('id'))
  expect(help.element.parentElement?.classList.contains('mc-background-control')).toBe(true)
  await help.trigger('click')
  expect(hint.isVisible()).toBe(true)
  expect(help.attributes('aria-expanded')).toBe('true')
  await help.trigger('keydown', { key: 'Escape' })
  expect(hint.isVisible()).toBe(false)
  await help.trigger('click')
  document.body.dispatchEvent(new Event('pointerdown', { bubbles: true }))
  await wrapper.vm.$nextTick()
  expect(help.attributes('aria-expanded')).toBe('false')
  expect(wrapper.get('.mc-secondary').find('[data-background-model]').exists()).toBe(true)
  expect(picker.props('modelValue')).toBe('missing')
  expect(picker.props('options').map((option) => option.value)).toEqual(['', 'missing', 'text'])

  picker.vm.$emit('update:modelValue', 'text')
  await flushPromises()
  expect(requestRpc).toHaveBeenLastCalledWith('config.models.background', { model_id: 'text' })
  expect(picker.props('modelValue')).toBe('text')

  picker.vm.$emit('update:modelValue', '')
  await flushPromises()
  expect(requestRpc).toHaveBeenLastCalledWith('config.models.background', { model_id: '' })
  expect(picker.props('modelValue')).toBe('')
  wrapper.unmount()
})
