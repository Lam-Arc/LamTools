import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import SpeechSynthesisSettings from '../src/components/settings/SpeechSynthesisSettings.vue'
import UiSelect from '../src/components/UiSelect.vue'
import { preferences, recommendPrimaryReadingVoice, saveReadingPreferences, trainedVoiceId } from '../src/speech/replyPlayback'
const { native } = vi.hoisted(() => ({ native: vi.fn() }))
vi.mock('@/split/native', () => ({ splitNative: native, hasSplitNative: () => true }))

it('preserves a retired preference and only downloads the explicitly chosen current voice on confirmation', async () => {
  const original = Object.getOwnPropertyDescriptor(navigator, 'platform')
  Object.defineProperty(navigator, 'platform', { configurable: true, value: 'Win32' })
  vi.stubGlobal('AudioContext', class {})
  localStorage.clear()
  saveReadingPreferences({ voice: 'iris', style: 'auto', rate: 1 })
  const trained = { available: true, ready: false, default: false, bytes: 20_000_000, modelBytes: 18_000_000, runtimeBytes: 2_000_000, runtimeReady: false }
  native.mockImplementation(async (_command, { request }) => {
    if (request.kind === 'workshop_voices') return { voices: [] }
    return { busy: request.kind === 'install', ready: false, studio: { available: true, ready: false }, trained, pack: trainedVoiceId }
  })
  const w = mount(SpeechSynthesisSettings)
  try {
    await flushPromises()
    expect(preferences().voice).toBe('iris')
    expect(w.get('[data-voice-preview]').attributes('disabled')).toBeDefined()
    expect(w.text()).toContain('已下线')
    expect(native.mock.calls.some(([, args]) => args.request.kind === 'install')).toBe(false)
    w.getComponent(UiSelect).vm.$emit('update:modelValue', trainedVoiceId)
    await flushPromises()
    expect(preferences().voice).toBe(trainedVoiceId)
    await w.get('[data-voice-preview]').trigger('click')
    await flushPromises()
    expect(w.text()).toContain('下载并试听')
    expect(native.mock.calls.some(([, args]) => args.request.kind === 'install')).toBe(false)
    await w.findAll('button').find(b => b.text() === '下载并试听')!.trigger('click')
    await flushPromises()
    expect(native).toHaveBeenCalledWith('native_read_aloud', {request:{kind:'install',pack:trainedVoiceId}})
  } finally {
    w.unmount()
    expect(native.mock.calls.some(([, args]) => args.request.kind === 'cancel_install')).toBe(false)
    vi.unstubAllGlobals()
    if (original) Object.defineProperty(navigator, 'platform', original)
    else Reflect.deleteProperty(navigator, 'platform')
    localStorage.clear()
  }
})


it('imports a LoRA on a cold machine, offers one-click preparation in the workshop, and retries without applying it', async () => {
  const original = Object.getOwnPropertyDescriptor(navigator, 'platform')
  Object.defineProperty(navigator, 'platform', { configurable: true, value: 'Win32' })
  vi.stubGlobal('AudioContext', class {
    currentTime = 0
    state = 'running'
    destination = {}
    createGain() { return { connect() {}, disconnect() {} } }
    async close() {}
    async resume() {}
    createBuffer(_: number, count: number, rate: number) {
      return { duration: count / rate, sampleRate: rate, getChannelData: () => new Float32Array(count) }
    }
    createBufferSource() { return { connect() {}, disconnect() {}, start() {}, stop() {} } }
  })
  native.mockClear()
  localStorage.clear()
  saveReadingPreferences({ voice: 'star', style: 'auto', rate: 1 })
  const id = 'user_' + 'd'.repeat(32)
  let imported = false
  let attempts = 0
  let ready = false
  let issue = ''
  const catalog = () => ({ voices: imported ? [{ id, label: 'Synthetic test adapter', sharedPlayback: true }] : [] })
  const status = () => ({
    busy: false, pack: 'shared-base', issue,
    studio: { available: true, ready: false, bytes: 0 },
    sharedPlayback: { available: true, ready, bytes: ready ? 0 : 2_300_000_000,
      runtimeReady: ready, baseReady: ready, codecReady: ready,
      missing: ready ? [] : ['runtime', 'base', 'codec'], voiceIds: imported ? [id] : [] },
  })
  native.mockImplementation(async (command, { request } = {}) => {
    if (command === 'pick_files') return ['C:\\fixture\\manifest.json']
    switch (request.kind) {
      case 'workshop_voices': return catalog()
      case 'workshop_status': return { ...catalog(), busy: false, setup: { state: 'missing', knownBytes: 0, additional: true } }
      case 'workshop_import_voice':
        imported = true; return { importedVoice: id, ...catalog() }
      case 'install':
        expect(request.pack).toBe('shared-base')
        issue = ++attempts === 1 ? 'network' : ''
        ready = attempts > 1
        return status()
      case 'status': return status()
      case 'start':
        expect(request.voice).toBe(id)
        expect(request.text).toBe('你好，这是一段朗读试听。你可以选择自己喜欢的声音。')
        return { total: 1, busy: false }
      case 'next': return { sampleRate: 24000, pcm: btoa('\x01\x00'.repeat(2400)), busy: false }
      case 'stop': return {}
      default: throw new Error('Unexpected RPC ' + request.kind)
    }
  })
  const w = mount(SpeechSynthesisSettings, { global: { stubs: { Teleport: true } } })
  try {
    await flushPromises()
    await w.get('[data-voice-workshop-open]').trigger('click')
    await flushPromises()
    await w.get('[data-workshop-import-lora]').trigger('click')
    await flushPromises()
    expect(w.get('.saved-info').text()).toContain('缺少本地播放组件、共享底模、音频编码模型')
    expect(attempts).toBe(0)
    expect(preferences().voice).toBe('star')
    await w.get('.saved-actions button').trigger('click')
    await flushPromises()
    expect(attempts).toBe(1)
    expect(w.get('.preview-status').text()).toContain('下载中断')
    expect(native.mock.calls.some(([, args]) => args?.request?.kind === 'start')).toBe(false)
    await w.get('[data-workshop-prepare-preview]').trigger('click')
    await flushPromises()
    expect(attempts).toBe(2)
    expect(native.mock.calls.some(([, args]) => args?.request?.kind === 'start' && args.request.voice === id)).toBe(true)
    expect(native.mock.calls.some(([, args]) => ['workshop_prepare', 'workshop_apply'].includes(args?.request?.kind))).toBe(false)
    expect(preferences().voice).toBe('star')
    // A new preview from the same valid cache must not download a third time.
    await w.get('.saved-actions button').trigger('click')
    await flushPromises()
    expect(attempts).toBe(2)
    expect(native.mock.calls.filter(([, args]) => args?.request?.kind === 'start')).toHaveLength(2)
  } finally {
    w.unmount()
    vi.unstubAllGlobals()
    if (original) Object.defineProperty(navigator, 'platform', original)
    else Reflect.deleteProperty(navigator, 'platform')
    localStorage.clear()
  }
})

it('does not adopt a preset default as a side effect of preparing an imported voice', () => {
  const trained = { available: true, ready: true, default: true, bytes: 0,
    modelBytes: 0, runtimeBytes: 0, runtimeReady: true }
  expect(recommendPrimaryReadingVoice({ trained, pack: 'star' })).toBe(true)
  expect(recommendPrimaryReadingVoice({ trained, pack: 'shared-base' })).toBe(false)
})

it('exports independently selected voice, disables blank text, and scopes cancellation', async () => {
  const original = Object.getOwnPropertyDescriptor(navigator, 'platform')
  Object.defineProperty(navigator, 'platform', { configurable:true, value:'Win32' })
  vi.stubGlobal('AudioContext', class {})
  native.mockClear(); localStorage.clear()
  saveReadingPreferences({ voice:'star', style:'auto', rate:1 })
  const id = 'user_' + 'e'.repeat(32)
  let complete: (value: unknown) => void = () => {}
  native.mockImplementation(async (_cmd, { request }) => {
    if (request.kind === 'workshop_voices') return { voices:[{id,label:'Local test voice'}] }
    if (request.kind === 'export_wav') return new Promise(resolve => { complete = resolve })
    if (request.kind === 'stop') { complete({ issue:'stale' }); return {} }
    return { busy:false, studio:{available:true,ready:true} }
  })
  const w = mount(SpeechSynthesisSettings)
  try {
    await flushPromises()
    expect(w.get('[data-wav-export]').attributes('disabled')).toBeDefined()
    await w.get('[data-wav-text]').setValue('  ')
    expect(w.get('[data-wav-export]').attributes('disabled')).toBeDefined()
    w.get('.wav-voice').getComponent(UiSelect).vm.$emit('update:modelValue',id)
    await w.get('[data-wav-text]').setValue('A test.')
    await w.get('[data-wav-export]').trigger('click')
    await flushPromises()
    const first = native.mock.calls.find(([, a]) => a.request.kind === 'export_wav')![1].request
    expect(first).toMatchObject({text:'A test.',voice:id,style:'auto',rate:1})
    expect(preferences().voice).toBe('star')
    expect(w.get('[data-wav-text]').attributes('disabled')).toBeDefined()
    await w.get('[data-wav-cancel]').trigger('click'); await flushPromises()
    expect(native).toHaveBeenCalledWith('native_read_aloud',{request:{kind:'stop',id:first.id}})
    expect(w.get('.wav-status').text()).toBe('已取消')
    await w.get('[data-wav-export]').trigger('click'); await flushPromises()
    complete({path:'C:/test/output.wav'}); await flushPromises()
    expect(w.get('.wav-status').text()).toContain('C:/test/output.wav')
    await w.get('[data-wav-export]').trigger('click'); await flushPromises()
    complete({cancelled:true}); await flushPromises()
    expect(w.get('.wav-status').text()).toBe('已取消')
  } finally {
    w.unmount(); vi.unstubAllGlobals(); localStorage.clear()
    if (original) Object.defineProperty(navigator,'platform',original)
    else Reflect.deleteProperty(navigator,'platform')
  }
})
