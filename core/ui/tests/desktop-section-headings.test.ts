// @vitest-environment jsdom
import { mount } from '@vue/test-utils'
import { expect, it } from 'vitest'
import SettingsShell from '@/components/SettingsShell.vue'

const sections = [{ id: 'models', label: '模型' }, { id: 'permissions', label: '权限' }]

// user:“类似此处就重复显示了‘模型’，其余项同理”+(导航已提供名称的分区启用标题去重，独立页面保留标题)。
it('marks sections with visible navigation and keeps the content landmark named', async () => {
  const shell = mount(SettingsShell, { props: { sections } })
  try {
    expect(shell.attributes('data-section-nav')).toBeDefined()
    expect(shell.get('main').attributes('aria-label')).toBe('模型')
    await shell.get('[data-settings-section=permissions]').trigger('click')
    expect(shell.get('main').attributes('aria-label')).toBe('权限')
    await shell.setProps({ hideNav: true })
    expect(shell.attributes('data-section-nav')).toBeUndefined()
    await shell.setProps({ externalSectionNav: true })
    expect(shell.attributes('data-section-nav')).toBeDefined()
  } finally {
    shell.unmount()
  }
})
