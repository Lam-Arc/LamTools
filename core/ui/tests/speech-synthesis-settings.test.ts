import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import SpeechSynthesisSettings from '../src/components/settings/SpeechSynthesisSettings.vue'
import UiSelect from '../src/components/UiSelect.vue'
import { preferences } from '../src/speech/replyPlayback'
const { native } = vi.hoisted(() => ({ native: vi.fn() }))
vi.mock('@/split/native', () => ({ splitNative: native, hasSplitNative: () => true }))

it('persists the selected voice and asks before downloading an absent pack', async () => {
  const original = Object.getOwnPropertyDescriptor(navigator, 'platform')
  Object.defineProperty(navigator, 'platform', { configurable: true, value: 'Win32' })
  vi.stubGlobal('AudioContext', class {})
  localStorage.clear()
  native.mockImplementation(async (_command, { request }) => {
    if (request.kind === 'workshop_voices') return { voices: [] }
    return { ready: false, studio: { available: true, ready: false }, bytes: 20000000 }
  })
  const w = mount(SpeechSynthesisSettings)
  try {
    await flushPromises()
    w.findComponent(UiSelect).vm.$emit('update:modelValue', 'iris')
    await flushPromises()
    expect(preferences().voice).toBe('iris')
    await w.findAll('button').find(b => b.text() === '试听')!.trigger('click')
    await flushPromises()
    expect(w.text()).toContain('下载并试听')
    expect(native.mock.calls.some(([, args]) => args.request.kind === 'install')).toBe(false)
    await w.findAll('button').find(b => b.text() === '下载并试听')!.trigger('click')
    await flushPromises()
    expect(native).toHaveBeenCalledWith('native_read_aloud', {request:{kind:'install',pack:'light'}})
  } finally {
    w.unmount()
    vi.unstubAllGlobals()
    if (original) Object.defineProperty(navigator, 'platform', original)
    else Reflect.deleteProperty(navigator, 'platform')
    localStorage.clear()
  }
})
