// @vitest-environment jsdom
import { readFileSync } from 'node:fs'
import { mount } from '@vue/test-utils'
import { h, ref } from 'vue'
import { afterEach, expect, it } from 'vitest'
import CoreContentRoot from '@/components/CoreContentRoot.vue'
import TitleBar from '@/components/TitleBar.vue'
import WorkspaceShell from '@/components/WorkspaceShell.vue'
import { closeContextMenu, contextMenuState } from '@/components/context-menu/context-menu'
import { useWorkspace } from '@/workspace/useWorkspace'

afterEach(() => { closeContextMenu({ restoreFocus: false }); localStorage.clear() })

it('keeps the More menu separate from the project-sidebar button mounted in the right window controls', async () => {
  const workspace = useWorkspace(ref('desktop-titlebar-more'), undefined, undefined, { persist: false })
  const wrapper = mount(WorkspaceShell, {
    attachTo: document.body,
    props: { productName: 'Sunday', platform: 'desktop', compactChrome: true, titlebarLeftSidebar: true, hideComposer: true },
    slots: {
      'root-entry': () => h(CoreContentRoot, { controller: workspace, variant: 'axis', iconOnly: true }),
      'window-controls': ({ leftSidebar }) => h(TitleBar, null, {
        default: () => leftSidebar && h('button', {
          ref: leftSidebar.setElement, 'data-project-sidebar-toggle': '',
          'aria-controls': leftSidebar.controls, 'aria-expanded': leftSidebar.expanded,
          'aria-label': leftSidebar.label, onClick: leftSidebar.toggle,
        }),
      }),
    },
  })
  try {
    const more = wrapper.get('[data-ws2-root-anchor] [data-workspace-more]')
    const sidebar = wrapper.get('[data-window-controls] [data-project-sidebar-toggle]')
    expect(wrapper.find('[data-ws2-root-anchor] [data-project-sidebar-toggle]').exists()).toBe(false)
    expect(more.text()).toBe('')
    expect(more.attributes('aria-label')).toBe('更多')
    expect(more.attributes('aria-haspopup')).toBe('menu')
    expect(sidebar.attributes('aria-expanded')).toBe('true')
    expect(wrapper.get('.drawer-left').attributes('id')).toBe(sidebar.attributes('aria-controls'))

    await more.trigger('click')
    expect(more.attributes('aria-expanded')).toBe('true')
    expect(sidebar.attributes('aria-expanded')).toBe('true')
    expect(contextMenuState.anchor?.type).toBe('rect')
    expect(contextMenuState.items.flatMap((row) => 'label' in row ? [row.label] : [])).toContain('Browser')

    await more.trigger('pointerdown')
    await more.trigger('click')
    expect(more.attributes('aria-expanded')).toBe('false')
    await sidebar.trigger('click')
    expect(sidebar.attributes('aria-expanded')).toBe('false')
    expect(more.attributes('aria-expanded')).toBe('false')
    await sidebar.trigger('click')
    expect(sidebar.attributes('aria-expanded')).toBe('true')

    const initialWidth = window.innerWidth
    try {
      window.innerWidth = 620
      window.dispatchEvent(new Event('resize'))
      await wrapper.vm.$nextTick()
      expect(wrapper.classes()).toContain('workspace-shell--single-column')
      expect(wrapper.find('[data-mobile-drawer-toggle]').exists()).toBe(false)
      expect(wrapper.findAll('[data-ws2-root-anchor] [data-workspace-more]')).toHaveLength(1)
      expect(wrapper.get('[data-window-controls] [data-project-sidebar-toggle]').attributes('aria-expanded')).toBe('false')
    } finally {
      window.innerWidth = initialWidth
      window.dispatchEvent(new Event('resize'))
    }

    await wrapper.setProps({ collapseLeftSidebar: true })
    expect(wrapper.find('[data-project-sidebar-toggle]').exists()).toBe(false)
    expect(wrapper.findAll('[data-workspace-more]')).toHaveLength(1)
  } finally { wrapper.unmount() }
})

it('moves More into the window controls and keeps the sidebar in the left anchor', () => {
  const app = readFileSync('src/app/LamToolsApp.vue', 'utf-8')
  const shell = readFileSync('src/components/WorkspaceShell.vue', 'utf-8')
  expect(app).not.toContain('data-project-sidebar-placement="titlebar-right"')
  expect(app).toMatch(/<WindowControls\b[\s\S]*?<CoreContentRoot\b[^>]*icon-only[\s\S]*?<\/WindowControls>/)
  expect(shell).toMatch(/class="core-root-bento-anchor"[\s\S]*?data-project-sidebar-toggle[\s\S]*?<PanelLeft/)
})
