import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import CoreModelCatalog from '../src/components/CoreModelCatalog.vue'

describe('model toggle preserves saved settings', () => {
  for (const outputType of ['text', 'image', 'video', 'audio']) {
    for (const enabled of [false, true]) {
      it(`preserves ${outputType} when changing enabled to ${enabled}`, async () => {
        const wrapper = mount(CoreModelCatalog, {
          props: {
            providers: [{ id: 'fixture-provider', name: 'Fixture' }],
            models: [{ id: 'fixture-record', provider_id: 'fixture-provider', model_id: 'fixture-model',
              display_name: 'Fixture Model', enabled: !enabled, output_type: outputType }],
          },
          global: { stubs: { Teleport: true } },
        })
        if (enabled) await wrapper.get('[data-disabled-model-details]').trigger('click')
        const toggle = wrapper.get('[data-model-tile-toggle="fixture-record"] input[type="checkbox"]')
        await toggle.setValue(enabled)
        expect(wrapper.emitted('update-model')?.[0]?.[0]).toMatchObject({
          model_record_id: 'fixture-record', enabled, output_type: outputType,
        })
        wrapper.unmount()
      })
    }
  }
})
