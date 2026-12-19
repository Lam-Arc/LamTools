import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import SpeechSynthesisSettings from '../src/components/settings/SpeechSynthesisSettings.vue'
import VoiceWorkshop from '../src/components/VoiceWorkshop.vue'
const { native } = vi.hoisted(() => ({ native: vi.fn() }))
vi.mock('@/split/native', () => ({ splitNative: native, hasSplitNative: () => true }))
beforeEach(() => {
  Object.defineProperty(navigator, 'platform', { configurable: true, value: 'Win32' })
  vi.stubGlobal('AudioContext', class {})
  native.mockReset()
  native.mockResolvedValue({ ready: true, studio: { ready: true, available: true }, voices: [] })
  localStorage.clear()
})
afterEach(() => vi.unstubAllGlobals())
describe('TTS presentation redesign', () => {
  it('uses the shared accessible subtitle switch and preserves the workshop entry', async () => {
    const w = mount(SpeechSynthesisSettings)
    await flushPromises()
    expect(w.get('input[role="switch"]').attributes('aria-label')).toBe('朗读桌面字幕')
    expect(w.get('[data-voice-preview]').text()).toContain('试听')
    expect(w.get('[data-voice-workshop-open]').text()).toContain('音色工坊')
    w.unmount()
  })
  it('shows import guidance, naming and the voice library without starting jobs', async () => {
    const id = 'user_' + 'a'.repeat(32)
    native.mockResolvedValue({ busy: false, voices: [{ id, label: '爱弥斯 S2' }] })
    const w = mount(VoiceWorkshop)
    await flushPromises()
    expect(w.get('dialog').attributes('aria-label')).toBe('音色工坊')
    expect(w.get('[data-workshop-import]').text()).toContain('添加录音')
    expect(w.get('.workshop-result').text()).toContain('爱弥斯 S2')
    expect(w.get('[data-voice-train]').attributes('disabled')).toBeDefined()
    expect(native.mock.calls.every(([, args]) => ['workshop_status', 'workshop_voices'].includes(args.request.kind))).toBe(true)
    w.unmount()
  })
  it('keeps disabled training explanations and live status accessible', async () => {
    const w = mount(VoiceWorkshop)
    await flushPromises()
    expect(w.get('#voice-training-hint').text()).toContain('至少 10 段')
    expect(w.get('[data-voice-train]').attributes('aria-describedby')).toBe('voice-training-hint')
    expect(w.get('input').attributes('maxlength')).toBe('48')
    w.unmount()
  })
})
