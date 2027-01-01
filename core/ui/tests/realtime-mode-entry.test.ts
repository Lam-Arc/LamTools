import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import RealtimeModeEntry from '../src/components/RealtimeModeEntry.vue'
import CoreModelThinkingMenu from '../src/components/CoreModelThinkingMenu.vue'
import { desktopSubtitlesSpeak, setDesktopSubtitlesSpeak } from '../src/speech/subtitleVoicePreference'
import { realtimeModeControllerKey, type RealtimeModeState, type RealtimeModelSelection } from '../src/speech/realtimeModeController'

const local = { id: 'ordinary-tide-record', label: 'Tide', external: false }
const go = { id: 'ordinary-opencode-record', label: 'DeepSeek Flash', external: true }
function fixture(initial: RealtimeModeState = { phase: 'idle', enabled: true }, selection: RealtimeModelSelection | null = local, footerTarget?: HTMLElement, playbackControls = false) {
  let state = initial
  const listeners = new Set<(state: RealtimeModeState) => void>()
  const publish = (next: RealtimeModeState) => { state = next; listeners.forEach(fn => fn(next)) }
  const start = vi.fn(async (model: RealtimeModelSelection) => {
    publish({ phase: 'active', enabled: true, source: model.external ? 'opencode-go' : 'local' })
  })
  const stop = vi.fn(async () => { publish({ phase: 'idle', enabled: true }) })
  const setMicMuted = vi.fn((micMuted: boolean) => publish({ ...state, micMuted }))
  const modelOptions = vi.fn(async (ids: readonly string[]) => [local,go].filter(row => ids.includes(row.id)))
  const controlSpeech = vi.fn(async (action: 'skip' | 'stop' | 'resume') => {
    if (action !== 'skip') publish({ ...state, speechStopped: action === 'stop' })
  })
  const controller = { getState: () => state, start, stop, setMicMuted, modelOptions,
    ...(playbackControls ? { controlSpeech } : {}), subscribe: (fn: (state: RealtimeModeState) => void) => {
    listeners.add(fn); return () => { listeners.delete(fn) }
  } }
  const wrapper = mount(RealtimeModeEntry, { props: { selection: selection ?? undefined, footerTarget }, global: { provide: { [realtimeModeControllerKey]: controller } } })
  return { wrapper, start, stop, setMicMuted, publish, listeners, modelOptions, controlSpeech }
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
    expect(picker.props('modelOptions')?.map(option => option.value)).toEqual([local.id,go.id])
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
    expect(h.wrapper.get('.rt-entry-notice').text()).toBe('Disabled in settings')
    expect(h.start).not.toHaveBeenCalled()
    expect(h.wrapper.find('.rt-start').exists()).toBe(false)
    h.wrapper.unmount()
  })
  it('starts from the capsule without a card; the existing More still explains screen sharing', async () => {
    const h = fixture(undefined, go)
    let finish!: () => void
    h.start.mockImplementationOnce(() => new Promise<void>(resolve => { finish = resolve }))
    try {
      await h.wrapper.setProps({requestRpc: async () => ({value:{}})})
      const start = h.wrapper.get('.rt-entry')
      const description = h.wrapper.get('#' + start.attributes('aria-describedby')).text()
      expect(description).toContain('整屏共享和麦克风')
      expect(description).toContain('屏幕画面和识别文字会发送至 OpenCode Go')
      expect(h.start).not.toHaveBeenCalled()
      await start.trigger('click')
      expect(h.start).toHaveBeenCalledExactlyOnceWith(go)
      expect(h.wrapper.get('.rt-controls').attributes('data-phase')).toBe('starting')
      expect(h.wrapper.find('.rt-panel').exists()).toBe(false)
      expect(h.wrapper.find('.rt-stop').exists()).toBe(true)
      h.publish({phase:'active', enabled:true, source:'opencode-go'})
      finish()
      await flushPromises()
      expect(h.wrapper.find('.rt-panel').exists()).toBe(false)
      await h.wrapper.get('.rt-more').trigger('click')
      await flushPromises()
      expect(h.wrapper.get('.rt-settings-pane').text()).toContain('正在共享整屏')
      expect(h.wrapper.get('.rt-settings-pane').text()).toContain('麦克风音频留在本机')
      await h.wrapper.get('.rt-stop').trigger('click')
      await flushPromises()
      expect(h.stop).toHaveBeenCalledTimes(1)
      expect(h.wrapper.find('.rt-settings').exists()).toBe(false)
      expect(h.wrapper.get('.rt-controls').attributes('data-phase')).toBe('idle')
      expect(h.wrapper.find('.rt-entry').exists()).toBe(true)
    } finally { h.wrapper.unmount() }
  })

  it('keeps an actual startup failure visible without restoring the card and allows a direct retry', async () => {
    const h = fixture()
    h.start.mockRejectedValueOnce(new Error('Microphone permission denied'))
    try {
      await h.wrapper.get('.rt-entry').trigger('click')
      await flushPromises()
      const notice = h.wrapper.get('.rt-entry-notice')
      expect(notice.text()).toContain('Microphone permission denied')
      expect(notice.get('.error-feedback-trigger').text()).toBe('反馈')
      expect(notice.attributes('role')).toBe('alert')
      expect(h.wrapper.find('.rt-panel').exists()).toBe(false)
      await h.wrapper.get('.rt-entry').trigger('click')
      await flushPromises()
      expect(h.start).toHaveBeenCalledTimes(2)
      expect(h.wrapper.find('.rt-entry-notice').exists()).toBe(false)
      expect(h.wrapper.get('.rt-controls').attributes('data-phase')).toBe('active')
    } finally { h.wrapper.unmount() }
  })

  it('still exposes a real transcript warning after the session ends without a card', async () => {
    const h = fixture({phase:'active', enabled:true})
    h.stop.mockImplementationOnce(async () => {
      h.publish({phase:'idle', enabled:true, status:'Transcript could not be saved'})
    })
    try {
      await h.wrapper.get('.rt-stop').trigger('click')
      await flushPromises()
      expect(h.wrapper.get('.rt-entry-notice').text()).toBe('Transcript could not be saved')
      expect(h.wrapper.find('.rt-panel').exists()).toBe(false)
    } finally { h.wrapper.unmount() }
  })

  it.each([
    { dev: false, nativeDebug: 'false', showTimeline: false },
    { dev: true, nativeDebug: '', showTimeline: true },
    { dev: false, nativeDebug: 'true', showTimeline: true },
  ])('keeps the diagnostic timeline in More only in debug builds ($dev/$nativeDebug)', async ({ dev, nativeDebug, showTimeline }) => {
    vi.stubEnv('DEV', dev)
    vi.stubEnv('TAURI_ENV_DEBUG', nativeDebug)
    const timeline = [{ id: 'diagnostic', at: 1000, kind: 'screen', label: 'Internal frame event' }] as const
    const h = fixture({phase:'active', enabled:true, timeline:[...timeline]})
    try {
      await h.wrapper.setProps({requestRpc: async () => ({value:{}})})
      expect(h.wrapper.find('.rt-timeline').exists()).toBe(false)
      await h.wrapper.get('.rt-more').trigger('click')
      await flushPromises()
      const settings = h.wrapper.get('.rt-settings-pane')
      expect(settings.find('.rt-timeline').exists()).toBe(showTimeline)
      expect(settings.text().includes('Internal frame event')).toBe(showTimeline)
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
  expect(normal.wrapper.get('.rt-entry-notice').text()).toContain('模型选择器')
  await normal.wrapper.setProps({ selection: local })
  await normal.wrapper.get('.rt-entry').trigger('click')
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
    expect(h.wrapper.get<HTMLTextAreaElement>('.rt-settings textarea').element.value).toBe('中文回复')
    const exact = '默认用简短中文。\n遇到不清楚的目标先问。'
    await h.wrapper.get('.rt-settings textarea').setValue(exact)
    await h.wrapper.get('form.rt-settings').trigger('submit')
    await flushPromises()
    expect(rpc).toHaveBeenCalledWith('settings.update', {namespace:'core.realtime',value:{constraints:exact}})
    expect(h.wrapper.find('form.rt-settings').exists()).toBe(false)
    await h.wrapper.get('.rt-more').trigger('click')
    await flushPromises()
    expect(h.wrapper.get<HTMLTextAreaElement>('.rt-settings textarea').element.value).toBe(exact)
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
    expect(h.wrapper.find('.rt-stop').exists()).toBe(true)
    expect(h.wrapper.findAll('.rt-toggle')).toHaveLength(2)
    await h.wrapper.get('.rt-settings textarea').setValue('Edited while listening')
    await h.wrapper.get('form.rt-settings').trigger('submit')
    await flushPromises()
    expect(rpc).toHaveBeenLastCalledWith('settings.update', {namespace:'core.realtime', value:{constraints:'Edited while listening'}})
    expect(h.wrapper.find('.rt-settings').exists()).toBe(false)
    expect(h.wrapper.find('.rt-stop').exists()).toBe(true)
    expect(h.start).not.toHaveBeenCalled()
    expect(h.stop).not.toHaveBeenCalled()
    expect(h.setMicMuted).not.toHaveBeenCalled()
  } finally { h.wrapper.unmount() }
})


it('uses one speech control for skip and stop/resume without muting the microphone or leaving realtime', async () => {
  setDesktopSubtitlesSpeak(true)
  const h = fixture({phase:'active', enabled:true}, local, undefined, true)
  try {
    await h.wrapper.get('button[aria-label="跳过这段"]').trigger('click')
    await flushPromises()
    await h.wrapper.get('button[aria-label="停止播报"]').trigger('click')
    await flushPromises()
    expect(h.wrapper.find('button[aria-label="跳过这段"]').exists()).toBe(false)
    await h.wrapper.get('button[aria-label="继续播报"]').trigger('click')
    await flushPromises()
    expect(h.controlSpeech.mock.calls).toEqual([['skip'], ['stop'], ['resume']])
    expect(h.wrapper.get('.rt-controls').attributes('data-phase')).toBe('active')
    expect(h.stop).not.toHaveBeenCalled()
    expect(h.setMicMuted).not.toHaveBeenCalled()
    expect(desktopSubtitlesSpeak()).toBe(true)
  } finally {
    h.wrapper.unmount()
    setDesktopSubtitlesSpeak(false)
  }
})

it('preserves an unsaved draft after failure and retries the exact constraint', async () => {
  const h = fixture()
  let writes = 0
  const rpc = vi.fn(async (method: string) => {
    if (method === 'settings.update' && writes++ === 0) throw Error('test failure')
    return {value:{constraints:'Prior'}}
  })
  try {
    await h.wrapper.setProps({requestRpc:rpc})
    await h.wrapper.get('.rt-more').trigger('click')
    await flushPromises()
    const form = h.wrapper.get('form.rt-settings')
    expect(form.get('button[type=submit]').attributes('disabled')).toBeDefined()
    await form.get('textarea').setValue('Revised 🐾')
    expect(form.get('.rt-rule-counter').text()).toContain('9 / 2000')
    await form.trigger('submit')
    await flushPromises()
    expect(form.find('[role=alert]').exists()).toBe(true)
    expect((form.get('textarea').element as HTMLTextAreaElement).value).toBe('Revised 🐾')
    await form.trigger('submit')
    await flushPromises()
    expect(h.wrapper.find('form.rt-settings').exists()).toBe(false)
    expect(rpc).toHaveBeenLastCalledWith('settings.update', {namespace:'core.realtime',value:{constraints:'Revised 🐾'}})
  } finally { h.wrapper.unmount() }
})

it('retries a failed read, cancels a constraint edit, and restores focus on Escape', async () => {
  const footer = document.createElement('div')
  document.body.append(footer)
  const h = fixture(undefined, local, footer)
  let reads = 0
  const rpc = vi.fn(async (_method: string) => {
    if (reads++ === 0) throw Error('test read failure')
    return {value:{constraints:'Keep me'}}
  })
  try {
    await h.wrapper.setProps({requestRpc:rpc})
    const more = footer.querySelector<HTMLButtonElement>('.rt-more')!
    more.click()
    await flushPromises()
    expect(document.activeElement?.tagName).toBe('H2')
    const retry = footer.querySelector<HTMLButtonElement>('[role=alert] button')!
    retry.click()
    await flushPromises()
    const textarea = footer.querySelector<HTMLTextAreaElement>('textarea')!
    textarea.value = 'Discard me'
    textarea.dispatchEvent(new Event('input', {bubbles:true}))
    textarea.dispatchEvent(new KeyboardEvent('keydown', {bubbles:true,key:'Escape'}))
    await flushPromises()
    expect(footer.querySelector('form')).toBeNull()
    expect(document.activeElement).toBe(more)
    more.click()
    await flushPromises()
    expect(footer.querySelector('textarea')?.value).toBe('Keep me')
    expect(rpc.mock.calls.map(call => call[0])).toEqual(['settings.get','settings.get','settings.get'])
  } finally { h.wrapper.unmount(); footer.remove() }
})
it('can clear saved constraints to use default behavior without starting realtime mode', async () => {
  const h = fixture()
  const rpc = vi.fn(async () => ({value:{constraints:'Something saved'}}))
  try {
    await h.wrapper.setProps({requestRpc:rpc})
    await h.wrapper.get('.rt-more').trigger('click')
    await flushPromises()
    await h.wrapper.get('.rt-setting-line > button').trigger('click')
    expect((h.wrapper.get('textarea').element as HTMLTextAreaElement).value).toBe('')
    await h.wrapper.get('form.rt-settings').trigger('submit')
    await flushPromises()
    expect(rpc).toHaveBeenLastCalledWith('settings.update', {namespace:'core.realtime',value:{constraints:''}})
    expect(h.start).not.toHaveBeenCalled()
  } finally { h.wrapper.unmount() }
})

it('places the expanded settings above the clipped sidebar while keeping the capsule in its footer', async () => {
  const shell = document.createElement('main')
  shell.className = 'workspace-shell'
  const drawer = document.createElement('aside')
  drawer.style.overflow = 'hidden'
  const footer = document.createElement('div')
  document.body.append(shell)
  shell.append(drawer)
  drawer.append(footer)
  const h = fixture(undefined, local, footer)
  try {
    await h.wrapper.setProps({requestRpc: async () => ({value:{constraints:'Prior'}})})
    footer.querySelector<HTMLButtonElement>('.rt-more')!.click()
    await flushPromises()
    const pane = shell.querySelector<HTMLElement>(':scope > .rt-settings-pane')!
    expect(pane).not.toBeNull()
    expect(drawer.contains(pane)).toBe(false)
    expect(footer.querySelector('.rt-controls')).not.toBeNull()
    expect(h.start).not.toHaveBeenCalled()
  } finally { h.wrapper.unmount(); shell.remove() }
})


it('persists subtitle backdrop through realtime settings without submitting rules or changing the session', async () => {
  const h = fixture({phase:'active', enabled:true})
  const stored: Record<string, unknown> = {constraints:'Prior'}
  let failNext = false
  const rpc = vi.fn(async (method: string, payload: Record<string, unknown>) => {
    if (method === 'settings.update') {
      if (failNext) { failNext = false; throw new Error('storage unavailable') }
      Object.assign(stored, payload.value)
    }
    return {value:{...stored}}
  })
  try {
    await h.wrapper.setProps({requestRpc:rpc})
    const open = () => h.wrapper.get('.rt-more').trigger('click')
    const checkbox = () => h.wrapper.get<HTMLInputElement>('label:has(span) input[type="checkbox"]')
    await open()
    await flushPromises()
    expect(checkbox().element.checked).toBe(false)
    await h.wrapper.get('.rt-settings textarea').setValue('Unsaved notes')
    await checkbox().setValue(true)
    await flushPromises()
    expect(checkbox().element.checked).toBe(true)
    expect(rpc).toHaveBeenLastCalledWith('settings.update', {namespace:'core.realtime',value:{subtitle_backdrop:true}})
    expect(stored).toEqual({constraints:'Prior', subtitle_backdrop:true})
    expect(h.wrapper.get<HTMLTextAreaElement>('.rt-settings textarea').element.value).toBe('Unsaved notes')
    await open()
    await open()
    await flushPromises()
    expect(checkbox().element.checked).toBe(true)
    failNext = true
    await checkbox().setValue(false)
    await flushPromises()
    expect(checkbox().element.checked).toBe(true)
    expect(h.wrapper.find('[role="alert"]').exists()).toBe(true)
    await checkbox().setValue(false)
    await flushPromises()
    expect(checkbox().element.checked).toBe(false)
    expect(stored.subtitle_backdrop).toBe(false)
    expect(h.start).not.toHaveBeenCalled()
    expect(h.stop).not.toHaveBeenCalled()
    expect(h.setMicMuted).not.toHaveBeenCalled()
  } finally { h.wrapper.unmount() }
})

it('opens the empty model state with one working destination and no dead selector', async () => {
  const h = fixture(undefined, null)
  const openModelSettings = vi.fn()
  try {
    await h.wrapper.setProps({modelCatalog: () => [], openModelSettings, requestRpc:async () => ({value:{}})})
    await h.wrapper.get('button[aria-label="实时模式设置"]').trigger('click')
    await flushPromises()
    const model = h.wrapper.get('.rt-model-preference')
    expect(model.find('[data-core-model-thinking-menu]').exists()).toBe(false)
    expect(model.findAll('button')).toHaveLength(1)
    expect(model.get('button').text()).toContain('配置模型')
    await model.get('button').trigger('click')
    expect(openModelSettings).toHaveBeenCalledOnce()
    expect(h.wrapper.find('[role=dialog]').exists()).toBe(false)
    expect(h.start).not.toHaveBeenCalled()
  } finally { h.wrapper.unmount() }
})

it('gives each subtitle control a distinct switch, preserves pending text and can dismiss only the draft', async () => {
  const h = fixture()
  const rpc = vi.fn(async (_method: string) => ({value:{constraints:'原有约束',subtitle_backdrop:false}}))
  try {
    setDesktopSubtitlesSpeak(false)
    await h.wrapper.setProps({requestRpc:rpc, openSpeechSettings:()=>{}})
    await h.wrapper.get('.rt-more').trigger('click')
    await flushPromises()
    const settings=h.wrapper.get('[role=dialog]')
    expect(settings.findAll('[role=switch]').map(x=>x.attributes('aria-label'))).toEqual(['朗读桌面字幕','字幕暗底'])
    await settings.get('textarea').setValue('草稿')
    await settings.get('[role=switch][aria-label="朗读桌面字幕"]').setValue(true)
    expect(desktopSubtitlesSpeak()).toBe(true)
    expect(h.wrapper.get('.rt-rule-counter').text()).toContain('2 / 2000')
    await settings.get('button[aria-label="关闭"]').trigger('click')
    expect(rpc.mock.calls.every(([method])=>method!=='settings.update')).toBe(true)
    await h.wrapper.get('.rt-more').trigger('click')
    await flushPromises()
    expect(h.wrapper.get('textarea').element.value).toBe('原有约束')
    expect(h.wrapper.get<HTMLInputElement>('[aria-label="朗读桌面字幕"]').element.checked).toBe(true)
  } finally { h.wrapper.unmount(); setDesktopSubtitlesSpeak(false) }
})

it('shows the real model list failure rather than replacing it with a generic message', async () => {
  const h = fixture()
  try {
    h.modelOptions.mockRejectedValue(new Error('读取实时模式模型失败：本机服务连接中断'))
    await h.wrapper.setProps({modelCatalog:() => [{value:local.id,label:'Tide'}], requestRpc:async () => ({value:{}})})
    await h.wrapper.get('.rt-entry').trigger('click')
    await flushPromises()
    expect(h.wrapper.get('.rt-settings-message').text()).toContain('本机服务连接中断')
  } finally { h.wrapper.unmount() }
})
