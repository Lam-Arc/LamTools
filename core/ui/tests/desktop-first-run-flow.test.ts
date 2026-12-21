import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import LamToolsApp from '@/app/LamToolsApp.vue'
import InlineFileComposer from '@/components/InlineFileComposer.vue'
import UiSelect from '@/components/UiSelect.vue'
import { setUiLanguage } from '@/i18n/index'
import CoreExecutionControls from '@/components/CoreExecutionControls.vue'
import { createLamToolsRuntime } from '@/app/runtime'
import { FIRST_RUN_STORAGE_KEY } from '@/firstRun/firstRun'
import type { LamToolsTransport, TransportMessage, TransportRequest } from '@/transport'

vi.mock('@tauri-apps/api/event', () => ({ listen: async () => () => {} }))

// user:“首屏配置”+(启动数据到齐后自动展示双栏，保存回执推进参数步骤。)
it('opens the real first screen and advances using the saved model returned by the host', async () => {
  let finishModelLoad!: (result: Record<string, unknown>) => void
  const pendingModels = new Promise<Record<string, unknown>>(resolve => { finishModelLoad = resolve })
  const transport: LamToolsTransport = {
    connect: async () => {},
    close: () => {},
    request: (async (req: TransportRequest) => {
      if (req.kind !== 'http') return {}
      const payload = req.path === '/projects' ? { projects: [] } : req.path === '/sessions' ? [] : {}
      return { status: 200, headers: {}, body: new TextEncoder().encode(JSON.stringify(payload)) }
    }) as LamToolsTransport['request'],
    send: () => {},
    subscribe: () => () => {},
    onState: () => () => {},
    getState: () => 'connected',
  }
  const runtime = createLamToolsRuntime({
    transport,
    platform: 'desktop',
    capabilities: { filePicker: false, notifications: false, desktopWindow: false },
  })
  let created = false
  const rpc = vi.spyOn(runtime, 'requestRpc').mockImplementation(async (method) => {
    if (method === 'config.providers.list') return { providers: [] }
    if (method === 'config.models.list') {
      if (created) throw new Error('temporary refresh failure')
      return pendingModels
    }
    if (method === 'config.provider.create') {
      created = true
      return {
        provider: { id: 'example', name: 'Example', has_api_key: true },
        models: [{ id: 'example-model', model_id: 'DeepSeek4.1flash', provider_id: 'example', capability: 'multimodal' }],
      }
    }
    return {}
  })
  vi.stubGlobal('CSS', {})
  const wrapper = mount(LamToolsApp, {
    attachTo: document.body,
    props: { runtime },
    global: { stubs: { Teleport: true } },
  })
  try {
    await flushPromises()
    expect(wrapper.find('[data-onboarding-direct]').exists()).toBe(false)
    finishModelLoad({ models: [] })
    await flushPromises()
    expect(wrapper.get('[data-onboarding-direct]').isVisible()).toBe(true)
    expect(wrapper.get('.workspace-shell').attributes('inert')).toBeDefined()
    const chooseLanguage = async (locale: string) => {
      wrapper.getComponent<typeof UiSelect>('[data-onboarding-language]').vm.$emit('update:modelValue', locale)
      await flushPromises()
    }
    await chooseLanguage('en')
    expect(rpc).toHaveBeenCalledWith('settings.update', { namespace: 'core.language', value: { locale: 'en' } })
    expect(document.documentElement.lang).toBe('en')
    expect(wrapper.get('h1 [lang="zh-Hans"]').text()).toBe('直接开始')
    await chooseLanguage('zh-CN')
    expect(document.documentElement.lang).toBe('zh-CN')
    await wrapper.get('[data-onboarding-custom]').trigger('click')
    await wrapper.get('[data-onboarding-provider-name]').setValue('Example')
    await wrapper.get('[data-onboarding-provider-base-url]').setValue('https://example.com/v1')
    await wrapper.get('[data-onboarding-model-id]').setValue('DeepSeek4.1flash')
    await wrapper.get('[data-onboarding-api-key]').setValue('test-key')
    await wrapper.get('.onboarding-form').trigger('submit')
    await flushPromises()

    const createCalls = rpc.mock.calls.filter(([method]) => method === 'config.provider.create')
    expect(createCalls).toHaveLength(1)
    expect(createCalls[0]?.[1]).toMatchObject({
      models: [{
        model_id: 'DeepSeek4.1flash',
        context_window: 1_000_000,
        max_output_tokens: 192_000,
        capability: 'multimodal',
        thinking_supported: true,
      }],
    })
    expect(wrapper.find('[data-onboarding-submit]').exists()).toBe(false)
    expect(wrapper.get('[data-onboarding-preferences]').isVisible()).toBe(true)
    await wrapper.get('[data-onboarding-preferences]').trigger('submit')
    await flushPromises()
    expect(JSON.parse(localStorage.getItem(FIRST_RUN_STORAGE_KEY) ?? '{}').setupCompleted).toBe(true)
    expect(wrapper.get('.workspace-shell').attributes('inert')).toBeUndefined()
    expect(wrapper.find('[data-first-run]').exists()).toBe(false)
  } finally {
    wrapper.unmount()
    setUiLanguage('zh-CN')
    localStorage.removeItem(FIRST_RUN_STORAGE_KEY)
    vi.unstubAllGlobals()
  }
})

// user:“不是针对第一个对话的设置”+(已有模型直达全局偏好，已有的项目重试时只打开会话。)
it('keeps an already-created project and saves global agent preferences', async () => {
  const workRoot = 'E:/Example'
  const project = { id: 'project', work_root: workRoot, name: 'Example' }
  const session = { id: 'thread', title: 'New session', metadata: { work_root: workRoot } }
  const createProject = vi.fn(() => ({ project, session }))
  const listeners = new Set<(message: TransportMessage) => void>()
  const scrollIntoView = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'scrollIntoView')
  Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', { configurable: true, value: vi.fn() })
  const transport: LamToolsTransport = {
    connect: async () => {},
    close: () => {},
    request: (async (req: TransportRequest) => {
      if (req.kind !== 'http') return {}
      let payload: unknown = {}
      if (req.path === '/projects') payload = req.method === 'POST' ? createProject() : { projects: [] }
      if (req.path === '/sessions') payload = []
      return { status: 200, headers: {}, body: new TextEncoder().encode(JSON.stringify(payload)) }
    }) as LamToolsTransport['request'],
    send: () => {},
    subscribe: handler => {
      listeners.add(handler)
      return () => { listeners.delete(handler) }
    },
    onState: () => () => {},
    getState: () => 'connected',
  }
  const runtime = createLamToolsRuntime({
    transport,
    platform: 'desktop',
    capabilities: { filePicker: false, notifications: false, desktopWindow: false },
  })
  const rpc = vi.spyOn(runtime, 'requestRpc').mockImplementation(async method => {
    if (method === 'config.providers.list') return { providers: [{ id: 'p', name: 'Provider', has_api_key: true }] }
    if (method === 'config.models.list') return { models: [{ id: 'm', model_id: 'chat-model', provider_id: 'p', capability: 'text' }], scene_models: { chat: 'm' } }
    return {}
  })
  const realConnect = runtime.workbench.connect
  vi.spyOn(runtime.workbench, 'connect')
    .mockRejectedValueOnce(new Error('会话暂时无法打开'))
    .mockRejectedValueOnce(new Error('会话暂时无法打开'))
    .mockRejectedValueOnce(new Error('会话暂时无法打开'))
    .mockImplementation(realConnect)
  vi.stubGlobal('CSS', {})
  const wrapper = mount(LamToolsApp, { attachTo: document.body, props: { runtime }, global: { stubs: { Teleport: true } } })
  try {
    await flushPromises()
    await wrapper.get('[data-onboarding-continue-setup]').trigger('click')
    await flushPromises()
    expect(wrapper.get('[data-onboarding-preferences]').isVisible()).toBe(true)
    await wrapper.get('[data-onboarding-instructions]').setValue('修改前先说明计划')
    await wrapper.get('[data-onboarding-memory] input').setValue(false)
    await wrapper.get('[data-onboarding-preferences]').trigger('submit')
    await flushPromises()
    expect(rpc).toHaveBeenCalledWith('config.agents_md.set', { content: '修改前先说明计划' })
    expect(rpc).toHaveBeenCalledWith('settings.update', { namespace: 'core.memory', value: { enabled: false } })
    expect(wrapper.find('[data-first-run]').exists()).toBe(false)
    await wrapper.get('[data-start-new-project]').trigger('click')
    await wrapper.get('[data-project-cancel]').trigger('click')
    expect(wrapper.find('[data-first-run]').exists()).toBe(false)
    await wrapper.get('[data-start-new-project]').trigger('click')
    await wrapper.get('[data-project-root]').setValue(workRoot)
    await wrapper.get('.core-project-create').trigger('submit')
    await flushPromises()

    expect(createProject).toHaveBeenCalledTimes(1)
    expect(wrapper.find('.core-project-create').exists()).toBe(false)
    await vi.waitFor(() => expect(runtime.workbench.activeSessionId.value).toBeNull(), { timeout: 5000 })
    await wrapper.get('[data-start-select-project]').trigger('click')
    await wrapper.get('[data-project-picker-item="project"]').trigger('click')
    await flushPromises()
    expect(createProject).toHaveBeenCalledTimes(1)
    expect(runtime.workbench.activeSessionId.value).toBe('thread')
    expect(wrapper.getComponent(CoreExecutionControls).props('activeMode')).toBe('work')
    expect(wrapper.find('[data-first-run]').exists()).toBe(false)
    const editor = wrapper.getComponent(InlineFileComposer)
    expect(editor.props('modelValue')).toBe('')
    editor.vm.$emit('update:modelValue', 'Draft')
    await flushPromises()
    expect(editor.props('modelValue')).toBe('Draft')
    expect(rpc.mock.calls.some(([method]) => method === 'config.provider.create')).toBe(false)

    const publishRow = async (type: 'systemMessage' | 'userMessage', seq: number) => {
      const id = `row-${seq}`
      for (const listener of listeners) {
        listener({
          channel: 'rpc',
          type: 'event',
          method: 'thread/snapshot',
          params: {
            thread_id: 'thread', snapshot_seq: seq, status: 'idle', item_order: [id],
            items: { [id]: { item_id: id, type, seq, status: 'completed', content: [{ type: 'text', text: '测试消息' }] } },
          },
        })
      }
      await flushPromises()
      expect(runtime.workbench.snapshot.value?.items?.[id]?.type).toBe(type)
    }
    await publishRow('systemMessage', 1)
    expect(wrapper.find('[data-first-run]').exists()).toBe(false)
    await publishRow('userMessage', 2)
    expect(wrapper.find('[data-first-run]').exists()).toBe(false)
  } finally {
    wrapper.unmount()
    if (scrollIntoView) Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', scrollIntoView)
    else Reflect.deleteProperty(HTMLElement.prototype, 'scrollIntoView')
    localStorage.removeItem(FIRST_RUN_STORAGE_KEY)
    vi.unstubAllGlobals()
  }
}, 9_000)
