import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import CoreSettings from '@/components/CoreSettings.vue'
import { coreSettingsSectionsForPlatform, settingsSectionIcon } from '@/components/settingsSections'
import { DEFAULT_THEME } from '@/helpers/theme'

vi.mock('@/components/settings/SpeechRecognitionSettings.vue', () => ({
  default: { template: '<section data-test-recognition>语音输入</section>' },
}))
vi.mock('@/components/settings/SpeechSynthesisSettings.vue', () => ({
  default: { template: '<section data-test-synthesis>朗读与音色</section>' },
}))

describe('Windows speech settings', () => {
  it('registers one speech item with an icon and keeps models as the default', () => {
    const sections = coreSettingsSectionsForPlatform('windows')
    expect(sections[0]?.id).toBe('models')
    expect(sections.filter(item => item.id === 'speech')).toHaveLength(1)
    expect(settingsSectionIcon(sections.find(item => item.id === 'speech')?.icon)).toBeTruthy()
    for (const platform of ['linux', 'web', 'mobile', 'other']) {
      expect(coreSettingsSectionsForPlatform(platform).some(item => item.id === 'speech')).toBe(false)
    }
  })

  it('opens both voice features from the same Settings entry', async () => {
    const wrapper = mount(CoreSettings, {
      props: {
        models: [], providers: [], density: 'standard', theme: structuredClone(DEFAULT_THEME),
        commandShellPlatform: 'windows',
      },
      global: { stubs: { Teleport: true } },
    })
    try {
      expect(wrapper.find('[data-ui-id="settings.speech"]').exists()).toBe(false)
      await wrapper.get('button[data-settings-section="speech"]').trigger('click')
      await flushPromises()
      const panel = wrapper.get('[data-ui-id="settings.speech"]')
      expect(panel.get('h1').text()).toBe('语音')
      expect(panel.get('[data-test-recognition]').text()).toBe('语音输入')
      expect(panel.get('[data-test-synthesis]').text()).toBe('朗读与音色')
      expect(wrapper.emitted('section-change')).toContainEqual(['speech'])
    } finally { wrapper.unmount() }
  })
})
