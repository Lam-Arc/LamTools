import { mount, flushPromises } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import Action from '../src/components/ComposerLocalModelAction.vue'
import { setUiLanguage } from '../src/i18n/index.ts'
const mocks = vi.hoisted(() => ({ native: vi.fn() }))
vi.mock('@/split/native', () => ({ splitNative: mocks.native }))
const record = (ref: string, configured = true, runtimeState = 'stopped') => ({ref, name: ref === 'a' ? 'Target 35B' : 'Running 8B', configured, runtimeState})
const state = (activeRef: string | null = null, busy = false, loadingRef: string | null = null) => ({library:[record('a'),record('b')],activeRef,busy,loadingRef})
afterEach(() => { mocks.native.mockReset(); vi.useRealTimers(); setUiLanguage('zh-CN') })
describe('composer local runtime shortcut', () => {
  it('starts exact saved ref with an explicit click and shows a running state', async () => {
    mocks.native.mockResolvedValueOnce(state()).mockResolvedValueOnce({}).mockResolvedValueOnce(state('a'))
    const w=mount(Action,{props:{reference:'a'}}); await flushPromises()
    expect(mocks.native.mock.calls).toEqual([['native_local_models',{action:'library_status'}]])
    await w.get('[data-composer-local-start]').trigger('click'); await flushPromises()
    expect(mocks.native).toHaveBeenCalledWith('native_local_models',{action:'start_saved',reference:'a'})
    expect(w.find('[data-composer-local-start]').exists()).toBe(false)
    w.unmount()
  })
  it('explicitly switches and never stops on selection', async () => {
    mocks.native.mockResolvedValueOnce(state('b')).mockResolvedValueOnce({}).mockResolvedValueOnce(state('a'))
    const w=mount(Action,{props:{reference:'a'}}); await flushPromises()
    await w.get('[data-composer-local-start]').trigger('click'); await flushPromises()
    expect(mocks.native).toHaveBeenCalledWith('native_local_models',{action:'switch_saved',reference:'a'})
    w.unmount()
  })
  it('explains the model switch before committing and localizes the consequence', async () => {
    mocks.native.mockResolvedValueOnce(state('b')).mockResolvedValueOnce({}).mockResolvedValueOnce(state('a'))
    const w=mount(Action,{props:{reference:'a'}}); await flushPromises()
    try {
      expect(w.get('[role="status"]').text()).toBe('会停止 Running 8B，再启动 Target 35B')
      expect(w.get('[role="status"]').attributes('title')).toBe('会停止 Running 8B，再启动 Target 35B')
      expect(mocks.native).toHaveBeenCalledTimes(1)
      setUiLanguage('en'); await w.vm.$nextTick()
      expect(w.get('[role="status"]').text()).toBe('Stops Running 8B, then starts Target 35B')
      expect(w.get('[data-composer-local-start]').text()).toBe('Switch and start')
      await w.get('[data-composer-local-start]').trigger('click'); await flushPromises()
      expect(w.find('[data-composer-local-start]').exists()).toBe(false)
    } finally { w.unmount() }
  })
  it('does not expose a raw runtime reference when the active model is missing from the library', async () => {
    mocks.native.mockResolvedValueOnce(state('unknown-runtime-ref'))
    const w=mount(Action,{props:{reference:'a'}}); await flushPromises()
    try {
      expect(w.get('[role="status"]').text()).toBe('会停止 当前模型，再启动 Target 35B')
      expect(w.text()).not.toContain('unknown-runtime-ref')
      expect(mocks.native).toHaveBeenCalledTimes(1)
    } finally { w.unmount() }
  })
  it('routes unconfigured models to management and does not start', async () => {
    mocks.native.mockResolvedValueOnce({ ...state(), library:[record('a',false)] })
    const w=mount(Action,{props:{reference:'a'}}); await flushPromises()
    expect(w.find('[data-composer-local-start]').exists()).toBe(false)
    await w.get('[data-composer-local-manage]').trigger('click')
    expect(w.emitted('manage')).toHaveLength(1)
    expect(mocks.native).toHaveBeenCalledTimes(1); w.unmount()
  })
  it('does not display start while the runtime is loading', async () => {
    mocks.native.mockResolvedValueOnce(state(null,true,'a'))
    const w=mount(Action,{props:{reference:'a'}}); await flushPromises()
    expect(w.find('[data-composer-local-start]').exists()).toBe(false); w.unmount()
  })
  it('shows async start failure and provides management', async () => {
    mocks.native.mockResolvedValueOnce(state()).mockResolvedValueOnce({}).mockResolvedValueOnce(state()).mockResolvedValueOnce({error:'GPU unavailable'})
    const w=mount(Action,{props:{reference:'a'}}); await flushPromises()
    await w.get('[data-composer-local-start]').trigger('click'); await flushPromises()
    expect(w.text()).toContain('GPU unavailable')
    expect(w.find('[data-composer-local-manage]').exists()).toBe(true)
    w.unmount()
  })
  it('ignores outdated status after changing model', async () => {
    let finish!: (value: ReturnType<typeof state>) => void
    mocks.native.mockReturnValueOnce(new Promise(resolve => { finish=resolve })).mockResolvedValueOnce(state('b'))
    const w=mount(Action,{props:{reference:'a'}})
    await w.setProps({reference:'b'}); await flushPromises()
    finish(state()); await flushPromises()
    expect(w.find('[data-composer-local-start]').exists()).toBe(false); w.unmount()
  })
})
import Menu from '../src/components/CoreModelThinkingMenu.vue'
describe('model menu integration', () => {
  it('shows shortcut only when the model picker is open and a managed ref is supplied', async () => {
    mocks.native.mockResolvedValue(state())
    const w=mount(Menu,{props:{modelValue:'a',modelOptions:[{value:'a',label:'Local A'}],thinkingMode:'off',localModelRef:'a'}})
    expect(w.find('[data-composer-local-action]').exists()).toBe(false)
    await w.get('.core-model-thinking-menu__trigger').trigger('click'); await flushPromises()
    expect(w.find('[data-composer-local-action]').exists()).toBe(true)
    await w.setProps({localModelRef:''}); await flushPromises()
    expect(w.find('[data-composer-local-action]').exists()).toBe(false)
    w.unmount()
  })
})
