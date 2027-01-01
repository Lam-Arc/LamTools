import { ref } from 'vue'
import { describe, expect, it } from 'vitest'
import { reorderTab } from '../src/workspace/tabs'
import { useWorkspace } from '../src/workspace/useWorkspace'

// user:“优化现有的，但是不加新功能”+(直接测试现行控制器和真实标签实例，不再导入已下线的布局内核。)
function workspace() {
  const controller = useWorkspace(ref('browser-tabs'), undefined, undefined, { persist: false })
  controller.setBounds({ x: 0, y: 0, width: 1500, height: 960 })
  const pane = controller.split('main', 'right')!
  const open = (title: string, target = pane) => controller.add('browser', `https://example.com/${title}`, title, target)!
  return { controller, state: controller.state, pane, open }
}

describe('browser tab order and lifecycle', () => {
  it('opens tabs into the pane and makes the newest one active', () => {
    const { state, pane, open } = workspace()
    const a = open('a'), b = open('b')
    expect(state.panes[pane].tabs.map(tab => tab.id)).toEqual([a.id, b.id])
    expect(state.panes[pane].activeTab).toBe(b.id)
  })

  it('reuses an existing tab with the same url when reuse is requested', () => {
    const { controller, state } = workspace()
    const url = 'https://example.com/one'
    const first = controller.openBrowserTab('browser', url, 'a', {}, true)!
    const again = controller.openBrowserTab('browser', url, 'b', {}, true)
    expect(again).toBe(first)
    expect(state.panes.main.tabs.filter(tab => tab.kind === 'browser')).toHaveLength(1)
    expect(state.panes.main.activeTab).toBe(first.id)
  })

  it('reorders within a pane and keeps the active tab', () => {
    const { controller, state, pane, open } = workspace()
    const a = open('a'), b = open('b'), c = open('c')
    controller.reorderTab(pane, 2, 0)
    expect(state.panes[pane].tabs.map(tab => tab.id)).toEqual([c.id, a.id, b.id])
    expect(state.panes[pane].activeTab).toBe(c.id)
    controller.reorderTab(pane, 1, 2)
    expect(state.panes[pane].tabs.map(tab => tab.id)).toEqual([c.id, b.id, a.id])
    expect(state.panes[pane].activeTab).toBe(c.id)
  })

  it('ignores reorder requests for unknown tabs or panes', () => {
    const { controller, pane, open } = workspace()
    open('a')
    const model = controller.model.value
    expect(reorderTab(model, pane, -1, 0)).toBe(model)
    expect(reorderTab(model, 'missing-pane', 0, 0)).toBe(model)
  })

  it('moves the active tab to its neighbour when it is closed', () => {
    const { controller, state, pane, open } = workspace()
    const a = open('a'), b = open('b'), c = open('c')
    controller.closeTab(pane, c)
    expect(state.panes[pane].tabs.map(tab => tab.id)).toEqual([a.id, b.id])
    expect(state.panes[pane].activeTab).toBe(b.id)
  })

  it('moves a tab to another pane without duplicating content', () => {
    const { controller, state, pane, open } = workspace()
    const other = controller.split(pane, 'bottom')!
    const a = open('a'), b = open('b', other)
    controller.moveTab({ pane, index: 0 }, { pane: other, index: 1 })
    expect(state.panes[other].tabs.map(tab => tab.id)).toEqual([b.id, a.id])
    expect(state.panes[pane]).toBeUndefined()
    expect(controller.tabs.value.find(entry => entry.tab.id === a.id)?.tab).toBe(a)
  })
})
