import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { computed, defineComponent, h, ref } from 'vue'
import { mount, flushPromises } from '@vue/test-utils'
import { EditorView } from '@codemirror/view'
import { useWorkspace } from '../src/workspace/useWorkspace'
import { createWorkspace } from '../src/workspace/model'
import { parseWorkspace, serializeWorkspace } from '../src/workspace/persist'
import { createAuxiliaryWorkspace } from '../src/auxiliary/workspace'
import { useAuxiliaryChat } from '../src/auxiliary/useAuxiliaryChat'
import { DirectTransport } from '../src/transport/directTransport'
import CoreAuxiliaryChat from '../src/components/CoreAuxiliaryChat.vue'
import { AuxiliaryWorkspaceKey } from '../src/auxiliary/workspace'
import { createWorkbench } from '../src/workbench/createWorkbench'
import type { CoreMessage } from '../src/types'
import type { SplitTab } from '../src/workspace/types'
import type { LamToolsTransport } from '../src/transport'

vi.mock('../src/workbench/createWorkbench', () => ({ createWorkbench: vi.fn() }))
const wrappers: ReturnType<typeof mount>[] = []
beforeEach(() => {
  // CodeMirror measures text ranges during dispatch. jsdom provides no layout.
  const createRange = document.createRange.bind(document)
  vi.spyOn(document, 'createRange').mockImplementation(() => Object.assign(createRange(), {
    getClientRects: () => document.createElement('span').getClientRects(),
    getBoundingClientRect: () => new DOMRect(),
  }))
})
afterEach(() => { wrappers.splice(0).forEach(w => w.unmount()); vi.restoreAllMocks(); localStorage.clear(); vi.clearAllMocks() })
const anchor = { document_id: 'm1', block_id: 'body|0', start: 0, end: 5, quote: 'hello', prefix: 'Say ', suffix: ' world', session_id: 'origin' }
function environment() {
  const fork = { close: vi.fn() } as unknown as LamToolsTransport
  const transport = { fork: vi.fn(() => fork), close: vi.fn() } as unknown as LamToolsTransport
  return { transport, modelId: ref('model-a'), models: ref([]), sourceSessionId: ref('origin'), workRoot: ref('E:/project'), projectId: ref('project'), openMain: vi.fn(), jump: vi.fn(), refreshSessions: vi.fn() }
}
function mockWorkbench() {
  const runtime = {
    messages: ref<CoreMessage[]>([]), attachments: ref([]), composerText: ref(''), activeSessionId: ref<string | null>(null), turnActive: ref(false),
    createSession: vi.fn(async () => { runtime.activeSessionId.value = 'aux-session'; return { id: 'aux-session' } }),
    selectSession: vi.fn().mockResolvedValue(undefined), close: vi.fn(), stop: vi.fn(),
    actionMode: ref<'send' | 'stop' | 'resume'>('send'), hasMoreHistory: ref(false), processExpandedIds: ref(new Set<string>()), activeTurnId: ref(''), turnState: ref('idle'), toggleProcess: vi.fn(),
    approval: { submitAnswer: vi.fn().mockResolvedValue(undefined) },
    composer: { submit: vi.fn().mockResolvedValue({ status: 'started', ok: true }), skipQuestions: vi.fn().mockResolvedValue(undefined) },
  }
  vi.mocked(createWorkbench).mockReturnValue(runtime as unknown as ReturnType<typeof createWorkbench>)
  return runtime
}
function chat(tab: SplitTab, env = environment()) {
  let controller!: ReturnType<typeof useAuxiliaryChat>
  const wrapper = mount(defineComponent({ setup() { controller = useAuxiliaryChat(tab, env); return () => h('div') } })); wrappers.push(wrapper)
  return { controller, env }
}
// user:“搭配这个测评，实现”辅助对话”功能”+(独立侧屏聊天保留原文、草稿和来源，不切换或关闭主聊天)。
describe('auxiliary conversation acceptance', () => {
  it('opens and restores a conversation alongside the main area without creating a main tab', async () => {
    let workspace!: ReturnType<typeof createAuxiliaryWorkspace>, split!: ReturnType<typeof useWorkspace>
    const env = environment()
    wrappers.push(mount(defineComponent({ setup() {
      split = useWorkspace(computed(() => 'aux-test'))
      workspace = createAuxiliaryWorkspace(split, env)
      return () => h('div')
    } })))
    split.setBounds({ x: 0, y: 0, width: 1400, height: 980 })
    const side = split.split('main', 'right')!
    const first = workspace.open({ anchor }, side)
    expect(workspace.open({ anchor })).toBe(first)
    const conversations = split.tabs.value.filter(entry => entry.tab.kind === 'conversation')
    expect(conversations).toHaveLength(1)
    expect(conversations[0].pane).toBe(side)
    expect(conversations[0].tab.context?.anchor?.quote).toBe('hello')
    expect(split.state.mainTab).toBeNull()
    const restored = parseWorkspace(serializeWorkspace(split.model.value), createWorkspace([], ''))
    expect(restored.dropped).toBe(0)
    expect(restored.model).toEqual(split.model.value)
    expect(env.openMain).not.toHaveBeenCalled()
    split.activate('main', 'agent-main')
    expect(split.state.activePane).toBe('main')
    workspace.open({ anchor })
    expect(split.state.activePane).toBe(side)
  })
  it('creates its own session and keeps questions separate from additional information', async () => {
    const runtime = mockWorkbench(), tab: SplitTab = { id: 'aux', kind: 'conversation', title: '辅助对话', resource: '', context: { anchor } }
    const { controller, env } = chat(tab)
    controller.draft.value = '解释这个词'; await controller.send()
    expect(runtime.createSession).toHaveBeenCalledTimes(1)
    expect(tab.resource).toBe('aux-session')
    expect(vi.mocked(createWorkbench).mock.calls[0][0].getTurnOptions?.()).toMatchObject({ auxiliary_additional_information: { selected_text: 'hello' } })
    expect(runtime.composerText.value).toContain('解释这个词')
    expect(controller.draft.value).toBe('')
    controller.draft.value = '还有例子吗'; await controller.send()
    expect(runtime.composerText.value).toBe('还有例子吗')
    expect(runtime.createSession).toHaveBeenCalledTimes(1)
    expect(env.transport.fork).toHaveBeenCalledTimes(1)
    expect(env.openMain).not.toHaveBeenCalled()
  })
  it('retains a failed question and its reference for retry', async () => {
    const runtime = mockWorkbench(); runtime.composer.submit.mockResolvedValueOnce({ status: 'started', ok: false })
    const { controller } = chat({ id: 'retry', kind: 'conversation', title: '辅助对话', resource: '', context: { anchor } })
    controller.draft.value = '为什么'; await controller.send()
    expect(controller.draft.value).toBe('为什么')
    await controller.send()
    expect(runtime.composerText.value).toBe('为什么')
    expect(controller.draft.value).toBe('')
  })
  it('resumes saved history and disconnects only the auxiliary runtime', async () => {
    const runtime = mockWorkbench(), { env } = chat({ id: 'resume', kind: 'conversation', title: '辅助对话', resource: 'saved' })
    await flushPromises()
    expect(runtime.selectSession).toHaveBeenCalledWith('saved')
    wrappers.pop()!.unmount()
    expect(runtime.close).toHaveBeenCalled()
    expect(env.transport.close).not.toHaveBeenCalled()
  })
  it('forks the authenticated transport with a separate connection lifecycle', async () => {
    const fetchImpl = vi.fn().mockResolvedValue(new Response('ok'))
    const primary = new DirectTransport({ apiBase: 'http://localhost:1234', token: 'test-token', fetchImpl })
    const close = vi.spyOn(primary, 'close'), fork = primary.fork()
    expect(fork).not.toBe(primary)
    await fork.request({ kind: 'http', method: 'GET', path: '/sessions' }); await fork.close()
    expect(fetchImpl.mock.calls[0][1].headers.Authorization).toBe('Bearer test-token')
    expect(close).not.toHaveBeenCalled()
  })
  it('does not submit an input-method confirmation or Shift+Enter', async () => {
    const runtime = mockWorkbench(), env = environment()
    const wrapper = mount(CoreAuxiliaryChat, { props: { tab: { id: 'ime', kind: 'conversation', resource: '', title: '辅助对话' }, visible: true }, global: {
      provide: { [AuxiliaryWorkspaceKey as symbol]: { environment: env } },
      stubs: { UiSelect: true, CoreSendStopButton: true, ChatThread: true },
    } }); wrappers.push(wrapper)
    const input = wrapper.get<HTMLElement>('[role="textbox"]')
    const editor = EditorView.findFromDOM(input.element)!
    editor.dispatch({ changes: { from: 0, insert: '我的问题' } })
    await input.trigger('keydown', { key: 'Enter', isComposing: true })
    await input.trigger('keydown', { key: 'Enter', shiftKey: true })
    expect(runtime.createSession).not.toHaveBeenCalled()
    await input.trigger('keydown', { key: 'Enter' }); await flushPromises()
    expect(runtime.createSession).toHaveBeenCalledTimes(1)
  })
  it('stops its own answer without discarding the next drafted question', async () => {
    const runtime = mockWorkbench(), env = environment(); runtime.turnActive.value = true
    const wrapper = mount(CoreAuxiliaryChat, { props: { tab: { id: 'stop', kind: 'conversation', resource: 'saved', title: '辅助对话' }, visible: true }, global: {
      provide: { [AuxiliaryWorkspaceKey as symbol]: { environment: env } },
      stubs: { UiSelect: true, CoreSendStopButton: true, ChatThread: true },
    } }); wrappers.push(wrapper); await flushPromises()
    const editor = EditorView.findFromDOM(wrapper.get<HTMLElement>('[role="textbox"]').element)!
    editor.dispatch({ changes: { from: 0, insert: '下一条问题' } })
    await wrapper.find('form').trigger('submit'); await flushPromises()
    expect(runtime.stop).toHaveBeenCalledTimes(1)
    expect(editor.state.doc.toString()).toBe('下一条问题')
    expect(env.transport.close).not.toHaveBeenCalled()
  })
  it('cleans up a session creation that finishes after the pane was closed', async () => {
    const runtime = mockWorkbench()
    let complete!: (session: { id: string }) => void
    runtime.createSession.mockImplementationOnce(() => new Promise(resolve => { complete = resolve }))
    const { controller, env } = chat({ id: 'closing', kind: 'conversation', title: '辅助对话', resource: '' })
    controller.draft.value = '保留这个问题'; const pending = controller.send()
    wrappers.pop()!.unmount(); complete({ id: 'late-session' }); await pending
    expect(runtime.composer.submit).not.toHaveBeenCalled()
    expect(runtime.close.mock.calls.length).toBeGreaterThanOrEqual(2)
    expect(env.transport.close).not.toHaveBeenCalled()
    expect(localStorage.getItem('lamtools:auxiliary-draft:closing')).toBe('保留这个问题')
  })
  it('pins its model independently of main chat model changes', () => {
    mockWorkbench()
    const { controller, env } = chat({ id: 'model', kind: 'conversation', title: '辅助对话', resource: '', modelId: 'model-a' })
    env.modelId.value = 'main-model-b'
    expect(controller.modelId.value).toBe('model-a')
    controller.modelId.value = 'aux-model-c'
    expect(createWorkbench).toHaveBeenCalled()
    const options = vi.mocked(createWorkbench).mock.calls[0][0]
    expect(options.getTurnOptions?.()).toMatchObject({ model_id: 'aux-model-c', active_mode: 'consider' })
    expect(env.modelId.value).toBe('main-model-b')
  })
})

it('submits the actual auxiliary question card only to its own workbench', async () => {
  const runtime = mockWorkbench(), env = environment()
  runtime.activeSessionId.value = 'aux-owned'
  runtime.messages.value = [{ id: 'm1', role: 'assistant', content: '', timestamp: '2026-01-01T00:00:00Z', parts: [{
    id: 'p1', partType: 'questionGroup', status: 'pending', metadata: { question_group_id: 'aux-g', questions: [{ id: 'q1', title: '继续吗？', type: 'single', required: true, options: [{ label: '继续' }] }] },
  }] }]
  runtime.approval.submitAnswer.mockRejectedValueOnce(new Error('辅助会话未提交'))
  const wrapper = mount(CoreAuxiliaryChat, { props: { tab: { id: 'question', kind: 'conversation', resource: 'aux-owned', title: '辅助对话' }, visible: true }, global: {
    provide: { [AuxiliaryWorkspaceKey as symbol]: { environment: env } },
    stubs: { UiSelect: true, CoreSendStopButton: true, teleport: true },
  } }); wrappers.push(wrapper); await flushPromises()
  await wrapper.get('.question-group__choice').trigger('click')
  await wrapper.get('[data-question-submit]').trigger('click')
  await flushPromises()
  expect(runtime.approval.submitAnswer).toHaveBeenCalledWith('Q1 继续吗？：继续', { 'aux-g': { q1: '继续' } })
  expect(wrapper.get('.question-group__submit-error').text()).toBe('辅助会话未提交')
  expect(wrapper.get('[data-question-group]').attributes('data-state')).toBe('pending')
  await wrapper.get('[data-question-submit]').trigger('click')
  await flushPromises()
  expect(runtime.approval.submitAnswer).toHaveBeenCalledTimes(2)
  expect(wrapper.get('[data-question-group]').attributes('data-state')).toBe('answered')
  expect(env.openMain).not.toHaveBeenCalled()
})

it('routes auxiliary skip to its own paused workbench and preserves the draft', async () => {
  const runtime = mockWorkbench(), env = environment()
  runtime.activeSessionId.value = 'aux-owned'
  runtime.actionMode.value = 'resume'
  runtime.turnState.value = 'paused'
  runtime.messages.value = [{ id: 'm1', role: 'assistant', content: '', timestamp: '', parts: [{
    id:'p1', partType:'questionGroup', status:'pending', metadata: { question_group_id:'aux-skip-g', questions:[{id:'q1', title:'继续吗？', type:'single', required:true, options:[{label:'继续'}]}] },
  }] }]
  const wrapper = mount(CoreAuxiliaryChat, { props: { tab:{id:'skip',kind:'conversation',resource:'aux-owned',title:'辅助对话'},visible:true}, global:{
    provide:{[AuxiliaryWorkspaceKey as symbol]:{environment:env}}, stubs:{UiSelect:true, CoreSendStopButton:true, teleport:true},
  } }); wrappers.push(wrapper); await flushPromises()
  const editor = EditorView.findFromDOM(wrapper.get<HTMLElement>('[role="textbox"]').element)!
  editor.dispatch({changes:{from:0,insert:'保留草稿'}})
  runtime.composer.skipQuestions.mockRejectedValueOnce(new Error('暂未确认'))
  await wrapper.get('[data-question-skip]').trigger('click'); await flushPromises()
  expect(runtime.composer.skipQuestions).toHaveBeenCalledWith({partId:'p1',groupId:'aux-skip-g'})
  expect(wrapper.get('[role="alert"]').text()).toContain('暂未确认')
  expect(wrapper.get('[data-question-group]').attributes('data-state')).toBe('pending')
  expect(editor.state.doc.toString()).toBe('保留草稿')
  runtime.activeSessionId.value = 'unrelated'
  await wrapper.get('[data-question-skip]').trigger('click'); await flushPromises()
  expect(runtime.composer.skipQuestions).toHaveBeenCalledTimes(1)
  expect(env.openMain).not.toHaveBeenCalled()
})
