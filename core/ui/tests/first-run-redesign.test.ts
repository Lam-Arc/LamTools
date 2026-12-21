import { mount } from '@vue/test-utils'
import { expect, it } from 'vitest'
import CoreStartPage from '@/components/CoreStartPage.vue'

it('keeps project actions visible without the retired guide', async () => {
  const page = mount(CoreStartPage, {
    props: { hasProject: true },
    slots: { onboarding: '<section data-guide>Old guide</section>' },
  })
  try {
    expect(page.find('[data-guide]').exists()).toBe(false)
    expect(page.get('[data-start-new-session]').isVisible()).toBe(true)
    await page.get('[data-start-select-project]').trigger('click')
    expect(page.emitted('select-project')).toHaveLength(1)
  } finally {
    page.unmount()
  }
})
