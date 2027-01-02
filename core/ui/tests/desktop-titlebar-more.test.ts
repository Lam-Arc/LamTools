// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { h, ref } from 'vue'
import { afterEach, expect, it, vi } from 'vitest'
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


import LamToolsApp from '@/app/LamToolsApp.vue'
import { createLamToolsRuntime } from '@/app/runtime'
import { FIRST_RUN_STORAGE_KEY } from '@/firstRun/firstRun'
import type { LamToolsTransport, TransportRequest } from '@/transport'

vi.mock('@tauri-apps/api/event', () => ({ listen: async () => () => {} }))
it('mounts the actual desktop app with More on the left and the sidebar on the right', async () => {
  localStorage.setItem(FIRST_RUN_STORAGE_KEY, JSON.stringify({ setupCompleted: true }))
  const transport: LamToolsTransport = {
    connect: async () => {}, close: () => {},
    request: (async (req: TransportRequest) => {
      if (req.kind !== 'http') return {}
      const payload = req.path === '/projects' ? { projects: [] } : req.path === '/sessions' ? [] : {}
      return { status: 200, headers: {}, body: new TextEncoder().encode(JSON.stringify(payload)) }
    }) as LamToolsTransport['request'],
    send: () => {}, subscribe: () => () => {}, onState: () => () => {}, getState: () => 'connected',
  }
  const runtime = createLamToolsRuntime({
    transport, platform: 'desktop', capabilities: { filePicker: false, notifications: false, desktopWindow: false },
  })
  vi.spyOn(runtime, 'requestRpc').mockImplementation(async method => {
    if (method === 'config.providers.list') return { providers: [{ id: 'p', name: 'Fixture', has_api_key: true }] }
    if (method === 'config.models.list') return { models: [{ id: 'm', model_id: 'fixture', provider_id: 'p', capability: 'text' }], scene_models: { chat: 'm' } }
    return {}
  })
  vi.stubGlobal('CSS', {})
  const wrapper = mount(LamToolsApp, { attachTo: document.body, props: { runtime, showPreviewTitleBar: true }, global: { stubs: { Teleport: true } } })
  try {
    await flushPromises()
    const more = wrapper.get('[data-ws2-root-anchor] [data-workspace-more]')
    const right = wrapper.get('[data-window-controls] [data-project-sidebar-placement="titlebar-right"]')
    expect(wrapper.findAll('[data-workspace-more]')).toHaveLength(1)
    expect(wrapper.findAll('[data-project-sidebar-toggle]')).toHaveLength(1)
    expect(wrapper.get('.drawer-left').attributes('id')).toBe(right.attributes('aria-controls'))
    const before = right.attributes('aria-expanded')
    await right.trigger('click')
    expect(right.attributes('aria-expanded')).not.toBe(before)
    const after = right.attributes('aria-expanded')
    await more.trigger('click')
    expect(more.attributes('aria-expanded')).toBe('true')
    expect(contextMenuState.items.flatMap(row => 'label' in row ? [row.label] : [])).toContain('Browser')
    expect(right.attributes('aria-expanded')).toBe(after)
  } finally {
    wrapper.unmount()
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  }
})
