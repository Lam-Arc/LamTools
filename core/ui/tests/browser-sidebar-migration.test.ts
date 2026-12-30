// @vitest-environment jsdom
import { mount } from '@vue/test-utils'
import { ref } from 'vue'
import { expect, it, vi } from 'vitest'
import AppRail from '@/components/AppRail.vue'
import CoreContentRoot from '@/components/CoreContentRoot.vue'
import { useWorkspace } from '@/workspace/useWorkspace'
import { useWorkspaceToolModules } from '@/right-sidebar/useWorkspaceToolModules'

const menu = vi.hoisted(() => vi.fn())
vi.mock('@/components/context-menu/context-menu', () => ({ openContextMenu: menu }))

// user:“会话工具正常用分屏打开，不需要直接切到broswermode”+(会话工具复用分屏，主区和工作区模式保持当前状态)。
it.each(['agent', 'browser'] as const)('opens reusable session tools beside the %s main surface', async (layout) => {
  const controller = useWorkspace(ref('browser-tools'), undefined, undefined, { persist: false })
  if (layout === 'browser') controller.openBrowserTab('page', 'settings', '设置')
  const mainTab = controller.state.panes.main.activeTab
  const modules = useWorkspaceToolModules({ sessionId: 'session' }, { openSubAgent: vi.fn(), deleteSubAgent: vi.fn() })
  expect(modules.value.map(item => item.id)).toEqual(['checklist', 'resources', 'sub-agents', 'web-search', 'processes', 'rag'])
  const actions = modules.value.map(item => ({
    label: item.title,
    action: () => { controller.openToolSplit(item.id, item.title) },
  }))
  const wrapper = mount(CoreContentRoot, { props: { controller, browserEntries: actions } })
  try {
    await wrapper.get('[data-content-root]').trigger('click')
    const items = menu.mock.lastCall![0].items
    expect(items.slice(-actions.length)).toEqual(actions)
    items.at(-1).action()
    const tool = controller.tabs.value.find(entry => entry.tab.resource === 'tool:rag')!
    expect(tool.pane).not.toBe('main')
    expect(controller.state.panes[tool.pane].activeTab).toBe(tool.tab.id)
    items.at(-2).action()
    expect(controller.tabs.value.find(entry => entry.tab.resource === 'tool:processes')?.pane).toBe(tool.pane)
    items.at(-1).action()
    expect(controller.tabs.value.filter(entry => entry.tab.resource === 'tool:rag')).toEqual([tool])
    expect(controller.state.panes[tool.pane].activeTab).toBe(tool.tab.id)
    expect(controller.state.panes.main.activeTab).toBe(mainTab)
    expect(controller.state.layout).toBe(layout)
  } finally { wrapper.unmount() }
})

it('moves a previously opened main tool into the split and reopens it after collapsing', () => {
  const controller = useWorkspace(ref('legacy-tools'), undefined, undefined, { persist: false })
  const tool = controller.openBrowserTab('page', 'tool:rag', '知识检索')!
  controller.setLayout('agent')
  expect(controller.openToolSplit('rag', '知识检索')?.id).toBe(tool.id)
  const pane = controller.state.activePane
  expect(pane).not.toBe('main')
  expect(controller.state.panes.main.tabs.some(tab => tab.id === tool.id)).toBe(false)
  controller.closePane(pane)
  expect(controller.openToolSplit('rag', '知识检索')?.id).toBe(tool.id)
  expect(controller.parkedFloats.value).toHaveLength(0)
  expect(controller.state.layout).toBe('agent')
})

it('keeps the main surface when the window is too small to split', () => {
  const onInsufficient = vi.fn()
  const controller = useWorkspace(ref('small-tools'), undefined, undefined, { persist: false, onInsufficient })
  controller.setBounds({ x: 0, y: 0, width: 100, height: 100 })
  expect(controller.openToolSplit('rag', '知识检索')).toBeNull()
  expect(onInsufficient).toHaveBeenCalledOnce()
  expect(controller.state.layout).toBe('agent')
  expect(controller.state.mainTab).toBeNull()
})

// user:“别单独占据一列空间了吧”+(更新与设备复用窗口工具按钮，在一个水平控件组内依然可操作)。
it('renders only the two window utilities in compact chrome and preserves their actions', async () => {
  const rail = mount(AppRail, { props: { utilitiesOnly: true, updateAvailable: true } })
  try {
    const toolbar = rail.get('nav')
    expect(toolbar.attributes('data-titlebar-utilities')).toBeDefined()
    expect(toolbar.classes()).toContain('window-control-capsule')
    expect(toolbar.attributes('data-app-rail')).toBeUndefined()
    expect(rail.findAll('button').map(button => [button.attributes('data-rail-update'), button.attributes('data-rail-entry')]))
      .toEqual([['', undefined], [undefined, 'account']])
    await rail.get('[data-rail-update]').trigger('click')
    await rail.get('[data-rail-entry=account]').trigger('click')
    expect(rail.emitted('update')).toHaveLength(1)
    expect(rail.emitted('open')).toEqual([['account']])
    await rail.setProps({ updateAvailable: false })
    expect(toolbar.find('[data-rail-update]').exists()).toBe(false)
    expect(toolbar.find('[data-rail-entry=account]').exists()).toBe(true)
  } finally { rail.unmount() }
})
