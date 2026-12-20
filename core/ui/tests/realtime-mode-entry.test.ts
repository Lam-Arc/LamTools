import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import RealtimeModeEntry from '../src/components/RealtimeModeEntry.vue'
import CoreModelThinkingMenu from '../src/components/CoreModelThinkingMenu.vue'
import { desktopSubtitlesSpeak, setDesktopSubtitlesSpeak } from '../src/speech/subtitleVoicePreference'
import { realtimeModeControllerKey, type RealtimeModeState, type RealtimeModelSelection } from '../src/speech/realtimeModeController'

const local = { id: 'ordinary-tide-record', label: 'Tide', external: false }
const go = { id: 'ordinary-opencode-record', label: 'DeepSeek Flash', external: true }
function fixture(initial: RealtimeModeState = { phase: 'idle', enabled: true }, selection: RealtimeModelSelection | null = local, footerTarget?: HTMLElement) {
  let state = initial
  const listeners = new Set<(state: RealtimeModeState) => void>()
  const publish = (next: RealtimeModeState) => { state = next; listeners.forEach(fn => fn(next)) }
  const start = vi.fn(async () => { publish({ phase: 'active', enabled: true }) })
  const stop = vi.fn(async () => { publish({ phase: 'idle', enabled: true }) })
  const setMicMuted = vi.fn((micMuted: boolean) => publish({ ...state, micMuted }))
  const modelOptions = vi.fn(async (ids: readonly string[]) => [local,go].filter(row => ids.includes(row.id)))
  const controller = { getState: () => state, start, stop, setMicMuted, modelOptions, subscribe: (fn: (state: RealtimeModeState) => void) => {
    listeners.add(fn); return () => { listeners.delete(fn) }
  } }
  const wrapper = mount(RealtimeModeEntry, { props: { selection: selection ?? undefined, footerTarget }, global: { provide: { [realtimeModeControllerKey]: controller } } })
  return { wrapper, start, stop, setMicMuted, publish, listeners, modelOptions }
}

it('chooses a distinct realtime model in More, shares the normal catalog, and persists without switching a live turn', async () => {
  const key = 'sunday.realtime.model-record'
  localStorage.removeItem(key)
  const modelCatalog = () => [
    {value:local.id, label:'Tide', group:'Local'},
    {value:go.id, label:'DeepSeek', group:'OpenCode Go'},
    {value:'unsupported-model', label:'Unsupported', group:'Other'},
  ]
  const rpc = vi.fn(async () => ({value:{constraints:'Previous constraint'}}))
  const h = fixture(undefined, go)
  let restored
  try {
    await h.wrapper.setProps({modelCatalog, requestRpc:rpc})
    await h.wrapper.get('.rt-entry').trigger('click')
    await flushPromises()
    expect(h.start).not.toHaveBeenCalled() // ordinary model must not opt in on its own
    const picker = h.wrapper.getComponent(CoreModelThinkingMenu)
    expect(picker.props('modelOnly')).toBe(true)
    expect(picker.props('modelOptions').map(option => option.value)).toEqual([local.id,go.id])
    expect(picker.props('modelValue')).toBe('')
    picker.vm.$emit('update:modelValue','unsupported-model')
    expect(localStorage.getItem(key)).toBeNull()
    picker.vm.$emit('update:modelValue',local.id)
    await flushPromises()
    expect(localStorage.getItem(key)).toBe(local.id)
    await h.wrapper.get('.rt-setting-actions button[type=button]').trigger('click')
    await h.wrapper.get('.rt-entry').trigger('click')
    await flushPromises()
    expect(h.start).toHaveBeenCalledExactlyOnceWith(local)
    await h.wrapper.get('.rt-more').trigger('click')
    await flushPromises()
    expect(h.wrapper.get('.rt-model-preference').text()).toContain('下次进入')
    h.wrapper.getComponent(CoreModelThinkingMenu).vm.$emit('update:modelValue',go.id)
    await flushPromises()
    expect(h.stop).not.toHaveBeenCalled()
    expect(h.start).toHaveBeenCalledTimes(1)
    expect(h.wrapper.props('selection')).toEqual(go) // does not write the normal model binding
    expect(rpc).not.toHaveBeenCalledWith('settings.update',expect.anything())
    restored = fixture(undefined, local)
    await restored.wrapper.setProps({modelCatalog, requestRpc:rpc})
    await flushPromises()
    await restored.wrapper.get('.rt-entry').trigger('click')
    await flushPromises()
    expect(restored.start).toHaveBeenCalledExactlyOnceWith(go)
  } finally { h.wrapper.unmount(); restored?.wrapper.unmount(); localStorage.removeItem(key) }
})

it('does not fall back to an ordinary or external model if the stored realtime model vanishes', async () => {
  const key = 'sunday.realtime.model-record'
  localStorage.setItem(key,local.id)
  const h = fixture(undefined,go)
  try {
    await h.wrapper.setProps({modelCatalog:() => [{value:go.id,label:'DeepSeek'}],
      requestRpc:async () => ({value:{}})})
    await flushPromises()
    await h.wrapper.get('.rt-entry').trigger('click')
    await flushPromises()
    expect(h.start).not.toHaveBeenCalled()
    expect(localStorage.getItem(key)).toBe(local.id)
    expect(h.wrapper.getComponent(CoreModelThinkingMenu).props('modelValue')).toBe('')
  } finally { h.wrapper.unmount(); localStorage.removeItem(key) }
})
describe('desktop Realtime Mode entry', () => {
  it('does not appear on hosts with no controller', () => {
    const wrapper = mount(RealtimeModeEntry)
    expect(wrapper.find('button').exists()).toBe(false)
    wrapper.unmount()
  })
  it('does not activate until user enters, shows compact controls instead of the active timeline, and stops', async () => {
    const h = fixture()
    expect(h.start).not.toHaveBeenCalled()
    expect(h.wrapper.find('.rt-stop').exists()).toBe(false)
    await h.wrapper.get('.rt-entry').trigger('click')
    expect(h.start).toHaveBeenCalledTimes(1)
    await flushPromises()
    h.publish({ phase:'active', enabled:true, timeline:[{ id:'g1',at:1000,kind:'screen',label:'<img src=x>' }] })
    await flushPromises()
    expect(h.wrapper.find('.rt-panel').exists()).toBe(false)
    expect(h.wrapper.find('.rt-route').exists()).toBe(false)
    expect(h.wrapper.findAll('button')).toHaveLength(3)
    const [mic, voice] = h.wrapper.findAll('.rt-toggle')
    expect(mic.attributes('aria-pressed')).toBe('true')
    await mic.trigger('click')
    expect(h.setMicMuted).toHaveBeenCalledWith(true)
    expect(mic.attributes('aria-pressed')).toBe('false')
    setDesktopSubtitlesSpeak(false)
    await voice.trigger('click')
    expect(desktopSubtitlesSpeak()).toBe(true)
    expect(voice.attributes('aria-pressed')).toBe('true')
    setDesktopSubtitlesSpeak(false)
    await h.wrapper.get('.rt-stop').trigger('click')
    expect(h.stop).toHaveBeenCalledTimes(1)
    await flushPromises()
    expect(h.wrapper.find('.rt-stop').exists()).toBe(false)
    h.wrapper.unmount()
    expect(h.listeners.size).toBe(0)
  })
  it('explains disabled settings without calling start', async () => {
    const h = fixture({ phase:'idle', enabled:false, disabledReason:'Disabled in settings' })
    await h.wrapper.get('.rt-entry').trigger('click')
    expect(h.wrapper.get('.rt-status').text()).toBe('Disabled in settings')
    expect(h.start).not.toHaveBeenCalled()
    expect(h.wrapper.find('.rt-start').exists()).toBe(false)
    h.wrapper.unmount()
  })
  it.each([
    { dev: false, nativeDebug: 'false', showTimeline: false },
    { dev: true, nativeDebug: '', showTimeline: true },
    { dev: false, nativeDebug: 'true', showTimeline: true },
  ])('gates only the diagnostic timeline ($dev/$nativeDebug)', async ({ dev, nativeDebug, showTimeline }) => {
    vi.stubEnv('DEV', dev)
    vi.stubEnv('TAURI_ENV_DEBUG', nativeDebug)
    const timeline = [{ id: 'diagnostic', at: 1000, kind: 'screen', label: 'Internal frame event' }] as const
    const h = fixture({ phase: 'idle', enabled: true, status: 'Starting screen share', timeline: [...timeline] }, null)
    try {
      await h.wrapper.get('.rt-entry').trigger('click')
      await h.wrapper.setProps({ selection: local })
      const panel = h.wrapper.get('.rt-panel')
      const heading = showTimeline ? '\u5b9e\u65f6\u65f6\u95f4\u8f74' : '\u5b9e\u65f6\u6a21\u5f0f'
      expect(panel.attributes('aria-label')).toBe(heading)
      expect(panel.get('header').text()).toBe(heading)
      expect(panel.get('.rt-status').text()).toBe('Starting screen share')
      expect(panel.get('.rt-status').attributes('role')).toBe('status')
      expect(panel.find('.rt-start').exists()).toBe(true)
      expect(panel.find('.rt-timeline').exists()).toBe(showTimeline)
      expect(panel.text().includes('Internal frame event')).toBe(showTimeline)

      h.publish({ phase: 'error', enabled: true, error: 'Microphone permission denied', timeline: [...timeline] })
      await flushPromises()
      expect(panel.get('.rt-status').text()).toBe('Microphone permission denied')
      expect(panel.get('.rt-status').attributes('role')).toBe('alert')
      expect(panel.find('.rt-timeline').exists()).toBe(showTimeline)
    } finally {
      h.wrapper.unmount()
      vi.unstubAllEnvs()
    }
  })

  it('can stop while a startup request is pending', async () => {
    const h = fixture()
    let finish!: () => void
    h.start.mockImplementationOnce(() => new Promise<void>(r => { finish = r }))
    await h.wrapper.get('.rt-entry').trigger('click')
    await h.wrapper.get('.rt-stop').trigger('click')
    await flushPromises()
    expect(h.stop).toHaveBeenCalledTimes(1)
    finish()
    await flushPromises()
    expect(h.wrapper.find('.rt-stop').exists()).toBe(false)
    h.wrapper.unmount()
  })
})


it('uses the normal model record without a realtime-only provider picker', async () => {
  const h = fixture(undefined, go)
  expect(h.wrapper.find('.rt-options').exists()).toBe(false)
  expect(h.wrapper.get('.rt-entry').attributes('title')).toContain('OpenCode Go')
  await h.wrapper.get('.rt-entry').trigger('click')
  expect(h.start).toHaveBeenCalledExactlyOnceWith(go)
  h.wrapper.unmount()

  const normal = fixture(undefined, null)
  await normal.wrapper.get('.rt-entry').trigger('click')
  expect(normal.start).not.toHaveBeenCalled()
  expect(normal.wrapper.get('.rt-status').text()).toContain('模型选择器')
  await normal.wrapper.setProps({ selection: local })
  await normal.wrapper.get('.rt-start').trigger('click')
  expect(normal.start).toHaveBeenCalledExactlyOnceWith(local)
  normal.wrapper.unmount()
})


it('keeps the entry and all three active controls in the same footer capsule', async () => {
  const footer = document.createElement('div')
  document.body.append(footer)
  const h = fixture(undefined, local, footer)
  try {
    await flushPromises()
    const entry = footer.querySelector<HTMLButtonElement>('.rt-entry')!
    expect(entry).not.toBeNull()
    expect(entry.querySelector('.rt-entry-wave circle')).toBeNull()
    expect(entry.querySelector('.rt-entry-wave path')).not.toBeNull()
    expect(entry.querySelector('.rt-entry-separator')).not.toBeNull()
    expect(footer.querySelector('.rt-stop')).toBeNull()
    const capsule = footer.querySelector('.rt-controls')
    entry.click()
    await flushPromises()
    expect(h.start).toHaveBeenCalledExactlyOnceWith(local)
    expect(footer.querySelector('.rt-entry')).toBeNull()
    expect(footer.querySelector('.rt-controls')).toBe(capsule)
    expect(footer.querySelectorAll('.rt-toggle')).toHaveLength(2)
    expect(h.wrapper.find('.rt-stop').exists()).toBe(false)
    footer.querySelector<HTMLButtonElement>('.rt-stop')!.click()
    await flushPromises()
    expect(footer.querySelector('.rt-entry')).not.toBeNull()
  } finally { h.wrapper.unmount(); footer.remove() }
})

it('keeps one reachable bottom-left stop when the running sidebar gets hidden', async () => {
  const footer = document.createElement('div')
  document.body.append(footer)
  const h = fixture({phase:'active',enabled:true}, local, footer)
  try {
    expect(footer.querySelectorAll('.rt-stop')).toHaveLength(1)
    await h.wrapper.setProps({ footerVisible: false })
    expect(footer.querySelector('.rt-stop')).toBeNull()
    expect(h.wrapper.find('.rt-mode--floating .rt-stop').exists()).toBe(true)
    await h.wrapper.setProps({ footerVisible: true })
    expect(h.wrapper.find('.rt-stop').exists()).toBe(false)
    expect(footer.querySelectorAll('.rt-stop')).toHaveLength(1)
  } finally { h.wrapper.unmount(); footer.remove() }
})

it('opens settings from the three strokes without entering live mode and saves only the realtime preference', async () => {
  const h = fixture()
  let saved = '中文回复'
  const rpc = vi.fn(async (method: string, payload: Record<string, unknown>) => {
    if (method === 'settings.update') saved = (payload.value as {constraints:string}).constraints
    return {value:{constraints:saved}}
  })
  try {
    await h.wrapper.setProps({requestRpc: rpc})
    await h.wrapper.get('.rt-more').trigger('click')
    await flushPromises()
    expect(h.start).not.toHaveBeenCalled()
    expect(rpc).toHaveBeenCalledWith('settings.get', {namespace:'core.realtime'})
    expect(h.wrapper.get('.rt-settings textarea').element.value).toBe('中文回复')
    const exact = '默认用简短中文。\n遇到不清楚的目标先问。'
    await h.wrapper.get('.rt-settings textarea').setValue(exact)
    await h.wrapper.get('form.rt-settings').trigger('submit')
    await flushPromises()
    expect(rpc).toHaveBeenCalledWith('settings.update', {namespace:'core.realtime',value:{constraints:exact}})
    expect(h.wrapper.find('form.rt-settings').exists()).toBe(false)
    await h.wrapper.get('.rt-more').trigger('click')
    await flushPromises()
    expect(h.wrapper.get('.rt-settings textarea').element.value).toBe(exact)
    expect(h.start).not.toHaveBeenCalled()
  } finally { h.wrapper.unmount() }
})

it('saves constraints without stopping, restarting or muting the active session', async () => {
  const h = fixture({phase:'active', enabled:true})
  const rpc = vi.fn(async () => ({value:{constraints:'Prior'}}))
  try {
    await h.wrapper.setProps({requestRpc:rpc})
    await h.wrapper.get('.rt-more').trigger('click')
    await flushPromises()
    expect(h.wrapper.get('.rt-stop').exists()).toBe(true)
    expect(h.wrapper.findAll('.rt-toggle')).toHaveLength(2)
    await h.wrapper.get('.rt-settings textarea').setValue('Edited while listening')
    await h.wrapper.get('form.rt-settings').trigger('submit')
    await flushPromises()
    expect(rpc).toHaveBeenLastCalledWith('settings.update', {namespace:'core.realtime', value:{constraints:'Edited while listening'}})
    expect(h.wrapper.find('.rt-settings').exists()).toBe(false)
    expect(h.wrapper.get('.rt-stop').exists()).toBe(true)
    expect(h.start).not.toHaveBeenCalled()
    expect(h.stop).not.toHaveBeenCalled()
    expect(h.setMicMuted).not.toHaveBeenCalled()
  } finally { h.wrapper.unmount() }
})
