import { mount, flushPromises } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import WorkflowView from '../../src/lamtools_core/plugins/bundled/workflow/ui/WorkflowView.vue'

const host = vi.hoisted(() => ({
  openPanel: undefined as (() => void) | undefined,
  rpc: vi.fn(async () => ({})),
}))

vi.mock('../src/components/ChatThread.vue', () => ({ default: { template: '<div />' } }))
vi.mock('../../src/lamtools_core/plugins/bundled/workflow/ui/WorkflowCanvas.vue', () => ({ default: { template: '<div />' } }))
vi.mock('../../src/lamtools_core/plugins/bundled/workflow/ui/WorkflowInspector.vue', () => ({ default: { template: '<div />' } }))

vi.mock('../src/plugins/context', async () => {
  const { ref, computed } = await import('vue')
  return {
    useCorePluginModeContext: () => ({
      requestRpc: host.rpc,
      projects: ref([]),
      selectedProjectId: ref(null),
      selectedProject: computed(() => null),
      activeProjectId: computed(() => null),
      activeProject: computed(() => null),
      availableModels: ref([]),
      selectedModelId: ref(''),
      permissionPreset: ref(''),
      composerText: ref(''),
      ensureRightPanelOpen: host.openPanel,
      lastEvent: ref(null),
      chat: { messages: ref([]), activeTurnRunning: ref(false) },
    }),
    usePluginModeRuntime: () => ({ register: () => () => {} }),
  }
})

describe('workflow host initialization', () => {
  it.each([false, true])('loads workflows when optional panel hook is present: %s', async (withPanel) => {
    // user:“优化现有的，但是不加新功能”+(有无旧宿主右栏钩子都能加载工作流)。
    const openPanel = vi.fn()
    host.openPanel = withPanel ? openPanel : undefined
    host.rpc.mockClear()
    const wrapper = mount(WorkflowView, { shallow: true, global: { stubs: { Teleport: true } } })
    await flushPromises()
    expect(openPanel).toHaveBeenCalledTimes(withPanel ? 1 : 0)
    expect(host.rpc.mock.calls.length).toBeGreaterThan(0)
    wrapper.unmount()
  })
})
