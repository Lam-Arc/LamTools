import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import Gallery from '../src/design-system/Gallery.vue'
import { SUNDAY_DARK_THEME, SUNDAY_LIGHT_THEME, themeToCSSVars } from '../src/helpers/theme'

// user:“优化现有的，但是不加新功能”+(展厅的工作区示例跟随当前主题，离开示例与离开展厅时各自恢复。)
it('keeps preview colors in sync and restores the host even with an old saved workspace theme', async () => {
  const root = document.documentElement.style
  const key = '--theme-main-solid'
  const storage = 'sunday.gallery.workspace'
  const previous = root.cssText
  const originalSettings = localStorage.getItem(storage)
  const meta = document.createElement('meta')
  meta.name = 'theme-color'
  meta.content = '#234567'
  document.head.prepend(meta)
  root.setProperty('--theme-titlebar-bg', '#234567', 'important')
  const dark = themeToCSSVars(SUNDAY_DARK_THEME)[key]
  const light = themeToCSSVars(SUNDAY_LIGHT_THEME)[key]
  root.setProperty(key, '#765432', 'important')
  localStorage.setItem(storage, JSON.stringify({ theme: SUNDAY_DARK_THEME }))
  const wrapper = mount(Gallery, { global: { stubs: { Teleport: true } } })
  const search = wrapper.get('input[aria-label="搜索组件"]')
  const choose = async (theme: string) => {
    await wrapper.get('[data-gallery-theme] .ui-select-trigger').trigger('click')
    await wrapper.findAll('.ui-select-option').find(item => item.text() === theme)!.trigger('click')
  }
  const shellColor = () => wrapper.get<HTMLElement>('[data-gallery-split] .workspace-shell').element.style.getPropertyValue(key)
  try {
    await choose('浅色')
    await search.setValue('CoreWorkspace')
    await vi.waitFor(() => expect(wrapper.find('[data-gallery-split]').exists()).toBe(true), { timeout: 5000 })
    await flushPromises()
    expect(shellColor()).toBe(light)
    expect(root.getPropertyValue(key)).toBe(light)
    await choose('深色')
    expect(shellColor()).toBe(dark)
    await choose('浅色')
    expect(shellColor()).toBe(light)
    await search.setValue('SundaySwitch')
    expect(wrapper.find('[data-gallery-split]').exists()).toBe(false)
    expect(root.getPropertyValue(key)).toBe(light)
    expect(root.getPropertyValue('--theme-titlebar-bg')).toBe('#234567')
    expect(meta.content).toBe('#234567')
    await search.setValue('CoreWorkspace')
    await vi.waitFor(() => expect(shellColor()).toBe(light))
    wrapper.unmount()
    expect(root.getPropertyValue(key)).toBe('#765432')
    expect(root.getPropertyPriority(key)).toBe('important')
    expect(root.getPropertyPriority('--theme-titlebar-bg')).toBe('important')
    expect(meta.content).toBe('#234567')
  } finally {
    if (wrapper.exists()) wrapper.unmount()
    root.cssText = previous
    meta.remove()
    if (originalSettings == null) localStorage.removeItem(storage)
    else localStorage.setItem(storage, originalSettings)
  }
}, 10000)
