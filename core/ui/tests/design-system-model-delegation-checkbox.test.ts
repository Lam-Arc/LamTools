import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import CoreSettings from '../src/components/CoreSettings.vue'
import { DEFAULT_THEME } from '../src/helpers/theme'

enableAutoUnmount(afterEach)

// user:“优化现有的，但是不加新功能”+(模型分组保留勾选和取消。旧委派面板的三项授权由 test_superagent_permission_maintenance.py 核对。)
describe('model group membership', () => {
  it.each([true, false])('saves a checkbox change from initial membership %s', async (member) => {
    const wrapper = mount(CoreSettings, { props: {
      providers: [{ id: 'p1', name: 'Provider', api_type: 'openai', base_url: 'https://example.com', has_api_key: true }],
      models: [{ id: 'm1', provider_id: 'p1', model_id: 'model', display_name: 'Model', capability: 'multimodal' }],
      modelGroups: [{ id: 'g1', name: 'Group', model_ids: member ? ['m1'] : [] }],
      section: 'models', catalogView: 'group', density: 'standard', theme: structuredClone(DEFAULT_THEME),
      requestRpc: vi.fn(async () => ({})),
    }, global: { stubs: { Teleport: true } } })
    await flushPromises()
    await wrapper.get('[data-model-group-members="g1"]').trigger('click')
    const checkbox = wrapper.get<HTMLInputElement>('[data-model-group-members-form] input.sunday-checkbox')
    expect(checkbox.element.checked).toBe(member)
    await checkbox.setValue(!member)
    expect(wrapper.emitted('set-model-group-members')).toBeUndefined()
    await wrapper.get('[data-model-group-members-save]').trigger('click')
    expect(wrapper.emitted('set-model-group-members')).toEqual([[{ group_id: 'g1', model_ids: member ? [] : ['m1'] }]])
  })
})
