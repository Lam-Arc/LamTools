import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import SpeechSynthesisSettings from '../src/components/settings/SpeechSynthesisSettings.vue'
import UiSelect from '../src/components/UiSelect.vue'
import { preferences, saveReadingPreferences, trainedVoiceId } from '../src/speech/replyPlayback'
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
