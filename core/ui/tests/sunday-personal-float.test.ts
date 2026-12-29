// @vitest-environment jsdom
import { mount } from '@vue/test-utils'
import { h, ref } from 'vue'
import { describe, it, expect } from 'vitest'
import { useWorkspace } from '@/workspace/useWorkspace'
import { computeYieldInsets, parseWorkspace, serializeWorkspace } from '@/workspace'
import CoreWorkspace from '@/components/CoreWorkspace.vue'
import CoreWorkspaceFloat from '@/components/CoreWorkspaceFloat.vue'

function workspace(singleColumn = false) {
  const controller = useWorkspace(ref('personal-float'), undefined, undefined, { persist: false, singleColumn: () => singleColumn })
  controller.setBounds({ x: 0, y: 0, width: 1200, height: 760 })
  return controller
}

describe('Sunday personal workspace', () => {
  it('folds the split and floating panels without closing tabs or losing serialized state', () => {
    const c = workspace()
    const pane = c.split('main', 'right')!
    const editor = c.add('editor', 'draft.md', 'Draft', pane)!
    const browser = c.add('browser', 'https://example.test', 'Existing', 'main')!
    c.setSurfaceMode(browser.id, 'float')
    c.enterPersonalLayout()
    expect(c.state.layout).toBe('agent')
    expect(c.state.mainTab).toBeNull()
    expect(Object.keys(c.state.panes)).toEqual(['main'])
    expect(c.floats.value).toHaveLength(0)
    expect(c.state.panes.main.tabs).toContainEqual(editor)
    expect(c.state.panes.main.tabs).toContainEqual(browser)
    const restored = parseWorkspace(serializeWorkspace(c.model.value), c.model.value).model
    expect(restored.tree.kind).toBe('leaf')
    expect(restored.surfaces[editor.id].resource).toBe('draft.md')
    expect(restored.surfaces[browser.id].resource).toBe('https://example.test')
    // The ordinary controls still open the user's own panes.
    expect(c.setSurfaceMode(browser.id, 'float').ok).toBe(true)
    expect(c.split('main', 'right')).toBeTruthy()
  })
  it('opens agent browser pages in compact yielding floats without taking over the conversation', () => {
    const c = workspace()
    const first = c.addAgentBrowserTab('https://example.test/search', 'Search', undefined, 'float')!
    expect(first.personalAuxiliary).toBe(true)
    expect(c.state.mainTab).toBeNull()
    expect(Object.keys(c.state.panes)).toEqual(['main'])
    expect(c.floats.value).toHaveLength(1)
    expect(c.floats.value[0].yieldEnabled).toBe(true)
    expect(c.floats.value[0].rect.width).toBeLessThan(600)
    expect(c.floats.value[0].rect.x + c.floats.value[0].rect.width).toBeLessThanOrEqual(1200)
    const second = c.addAgentBrowserTab('https://example.test/result', 'Result', first.id, 'float')!
    expect(c.floats.value.map(v => v.tab.id)).toEqual([first.id, second.id])
    expect(c.floats.value[0].rect.x).toBeGreaterThan(c.floats.value[1].rect.x)
    expect(c.floats.value[0].rect.y).toBeGreaterThan(c.floats.value[1].rect.y)
    const inset = computeYieldInsets(c.geometry.value.areas.main.rect, c.floats.value.map(v => v.rect))
    expect(inset.right).toBeGreaterThan(0)
    expect(c.state.mainTab).toBeNull()
  })
  it('preserves manual panels independently from a grouped automatic stack', () => {
    const c = workspace()
    const manual = c.add('browser', 'https://manual.test', 'Manual', 'main')!
    c.setSurfaceMode(manual.id, 'float')
    const first = c.addAgentBrowserTab('https://auto.test', 'Auto', undefined, 'float')!
    c.focusFloat(first.id)
    const second = c.addAgentBrowserTab('https://next.test', 'Next', undefined, 'float')!
    expect(c.floats.value.map(v => v.tab.id)).toEqual([manual.id, first.id, second.id])
    expect(manual.personalAuxiliary).toBeUndefined()
  })
  it('keeps ordinary Agent browser split behavior outside Sunday', () => {
    const c = workspace()
    const tab = c.addAgentBrowserTab('https://example.test', 'Ordinary')!
    expect(tab.personalAuxiliary).toBeUndefined()
    expect(c.placementOf(tab.id)?.kind).toBe('area')
    expect(c.floats.value).toHaveLength(0)
    expect(Object.keys(c.state.panes)).toHaveLength(2)
  })
  it('uses the same compact float on a narrow desktop without replacing chat', () => {
    const c = workspace(true)
    c.setBounds({ x: 0, y: 0, width: 390, height: 560 })
    const tab = c.addAgentBrowserTab('https://example.test', 'Narrow', undefined, 'float')!
    expect(c.placementOf(tab.id)?.kind).toBe('float')
    expect(c.state.mainTab).toBeNull()
    expect(c.floats.value[0].rect.width).toBeLessThanOrEqual(390)
  })
  it('switches and moves the entire stack with only the front page visible', async () => {
    const c = workspace()
    const ids = Array.from({ length: 5 }, (_, i) => c.addAgentBrowserTab('https://example.test/' + i, 'Page ' + i, undefined, 'float')!.id)
    const wrapper = mount(CoreWorkspace, { props: { controller: c, workRoot: '' }, slots: {
      default: ({ tab, visible }: any) => h('div', { 'data-probe': tab.id, 'data-visible': String(visible) })
    } })
    try {
      expect(wrapper.findAll('.is-stack-rear')).toHaveLength(4)
      expect(wrapper.findAll('.ws2-float__head')).toHaveLength(1)
      expect(wrapper.get('.ws2-float__stack-count').text()).toBe('5')
      const before = c.floats.value.at(-1)!.rect
      await wrapper.get('.ws2-float__stack-count').trigger('click')
      expect(c.floats.value.at(-1)!.tab.id).toBe(ids[0])
      expect(c.floats.value.at(-1)!.rect).toEqual(before)
      expect(wrapper.get('[data-probe="' + ids[0] + '"]').attributes('data-visible')).toBe('true')
      expect(wrapper.get('[data-probe="' + ids[4] + '"]').attributes('data-visible')).toBe('false')
      c.moveFloat(ids[0], { ...before, x: before.x - 50, y: before.y + 10 })
      expect(c.floats.value.at(-1)!.rect.x).toBe(before.x - 50)
      expect(c.floats.value.at(-2)!.rect.x).toBe(before.x - 38)
      c.collapseFloat(ids[0])
      expect(c.floats.value).toHaveLength(4)
      expect(c.parkedFloats.value.some(v => v.id === ids[0])).toBe(true)
    } finally { wrapper.unmount() }
  })
  it('renders the actual floating component with existing interaction controls', () => {
    const c = workspace()
    const tab = c.addAgentBrowserTab('https://example.test', 'Search', undefined, 'float')!
    const f = c.floats.value[0]
    const wrapper = mount(CoreWorkspaceFloat, { props: { tab, rect: f.rect, active: true, yieldEnabled: false } })
    try {
      expect(wrapper.classes()).toContain('is-personal-auxiliary')
      expect(wrapper.find('[data-ws2-float-pin]').exists()).toBe(true)
      expect(wrapper.findAll('button')).toHaveLength(3)
      const target = wrapper.emitted('content-target')?.[0]?.[0] as { rects: () => { contentRect: { x: number; y: number; width: number; height: number } } }
      expect(target.rects().contentRect).toEqual({
        x: f.rect.x + 10, y: f.rect.y + 73, width: f.rect.width - 20, height: f.rect.height - 85,
      })
    } finally { wrapper.unmount() }
  })
})

