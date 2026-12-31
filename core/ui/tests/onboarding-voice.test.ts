import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import { recommendPrimaryReadingVoice, saveReadingPreferences, storedReadingVoice } from '@/speech/replyPlayback'
import OnboardingWizard from '@/components/OnboardingWizard.vue'
import { SUNDAY_LIGHT_THEME } from '@/helpers/theme.ts'
import VoiceSetup from '@/components/OnboardingVoiceSetup.vue'

const { native } = vi.hoisted(() => ({ native: vi.fn() }))
vi.mock('@/split/native', () => ({ splitNative: native, hasSplitNative: () => true }))
afterEach(() => { vi.clearAllMocks(); vi.useRealTimers(); vi.restoreAllMocks() })

it('reattaches to the same backend downloads after the onboarding page has unmounted', async () => {
  vi.useFakeTimers()
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {})
  const installs = new Map<string, string>()
  native.mockImplementation(async (command, { request }) => {
    if (request.kind === 'install') {
      expect(installs.has(command)).toBe(false)
      installs.set(command, request.pack)
    } else expect(request).toEqual({ kind: 'status' })
    const pack = installs.get(command)
    return { busy: Boolean(pack), pack, ready: [], progress: 56, trained: { available: true, ready: false } }
  })
  const first = mount(VoiceSetup)
  await flushPromises()
  expect(installs.size).toBe(0)
  await first.get('[data-voice-module="recognition"] button').trigger('click')
  await first.get('[data-voice-module="reading"] button').trigger('click')
  await flushPromises()
  expect(installs).toEqual(new Map([
    ['native_dictation', 'mixed'],
    ['native_read_aloud', 'sunday-trained-v1'],
  ]))
  expect(first.findAll('progress').map(p => p.attributes('value'))).toEqual(['56', '56'])
  first.unmount()
  const reopen = mount(VoiceSetup)
  try {
    await flushPromises()
    expect(reopen.findAll('progress').map(p => p.attributes('value'))).toEqual(['56', '56'])
    expect(reopen.findAll('button .voice-download__fill').map(p => p.attributes('style')))
      .toEqual(['--voice-download-progress: 0.56;', '--voice-download-progress: 0.56;'])
    expect(reopen.get('[data-voice-module="reading"] button').attributes()).toHaveProperty('disabled')
    expect(native.mock.calls.filter(([, args]) => args.request.kind === 'install')).toHaveLength(2)
    expect(native.mock.calls.every(([, args]) => args.request.kind !== 'cancel_install')).toBe(true)
    expect(reopen.get('audio').attributes('src')).toContain('sunday-welcome.wav')
  } finally { reopen.unmount() }
})

it('keeps network interruption distinct from a permission refusal', async () => {
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {})
  native.mockImplementation(async (command) => command === 'native_dictation'
    ? { busy: false, ready: [], pack: 'mixed', issue: 'network' }
    : Promise.reject({ code: 'permission_denied' }))
  const wizard = mount(VoiceSetup)
  try {
    await flushPromises()
    expect(wizard.get('[data-voice-module="recognition"] [role="alert"]').text()).toContain('网络')
    expect(wizard.get('[data-voice-module="reading"] [role="alert"]').text()).toContain('权限')
  } finally { wizard.unmount() }
})

it('follows a different trained voice shared download, but does not merge the legacy engine', async () => {
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {})
  let legacy = false
  native.mockImplementation(async command => command === 'native_dictation'
    ? { busy: false, ready: [] }
    : { busy: true, pack: legacy ? 'star' : 'sunday-he-yin-v1', progress: 38, trained: { available: true, ready: false } })
  const trained = mount(VoiceSetup)
  await flushPromises()
  expect(trained.get('[data-voice-module="reading"] progress').attributes('value')).toBe('38')
  trained.unmount()
  legacy = true
  const old = mount(VoiceSetup)
  await flushPromises()
  expect(old.find('[data-voice-module="reading"] progress').exists()).toBe(false)
  old.unmount()
})

it('only recommends a not-yet-ready trained pack for a fresh profile without ready legacy playback', () => {
  localStorage.clear()
  const trained = { available: true, ready: false, default: false, bytes: 10, runtimeBytes: 4, modelBytes: 6, runtimeReady: false }
  const old = { available: true, ready: true, bytes: 0 }
  expect(recommendPrimaryReadingVoice({ trained, studio: { ...old, ready: false } })).toBe(true)
  expect(recommendPrimaryReadingVoice({ trained, studio: old })).toBe(false)
  expect(recommendPrimaryReadingVoice({ trained: { ...trained, available: false } })).toBe(false)
  expect(recommendPrimaryReadingVoice({ trained: { ...trained, ready: true } })).toBe(false)
  expect(recommendPrimaryReadingVoice({ trained: { ...trained, ready: true, default: true }, studio: old })).toBe(true)
  saveReadingPreferences({ voice: 'sunday-trained-v1', style: 'soft', rate: 1 }, false)
  expect(storedReadingVoice()).toBeUndefined()
  saveReadingPreferences({ voice: 'star', style: 'soft', rate: 1 })
  expect(recommendPrimaryReadingVoice({ trained })).toBe(false)
  localStorage.clear()
})

it('opens Voice from Windows first-run landing and after the preference step', async () => {
  const platform = Object.getOwnPropertyDescriptor(navigator, 'platform')
  Object.defineProperty(navigator, 'platform', { configurable: true, value: 'Win32' })
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {})
  native.mockResolvedValue({ busy: false, ready: [], trained: { available: true, ready: false } })
  const savePreferences = vi.fn().mockResolvedValue(undefined)
  const wizard = mount(OnboardingWizard, {
    props: { firstRun: true, modelReady: true, theme: SUNDAY_LIGHT_THEME, save: async () => {}, savePreferences },
    global: { stubs: { Teleport: true } },
  })
  try {
    await wizard.get('[data-onboarding-voice-entry]').trigger('click')
    expect(wizard.get('[data-onboarding-voice] h3').text()).toBe('语音识别')
    await wizard.get('.onboarding-voice-actions button').trigger('click')
    expect(wizard.find('[data-onboarding-voice]').exists()).toBe(false)
    expect(savePreferences).not.toHaveBeenCalled()
    await wizard.get('[data-onboarding-continue-setup]').trigger('click')
    await flushPromises()
    await wizard.get('[data-onboarding-preferences]').trigger('submit')
    await flushPromises()
    expect(wizard.find('[data-onboarding-voice]').exists()).toBe(true)
    expect(savePreferences).toHaveBeenCalledOnce()
    expect(wizard.emitted('finish')).toBeUndefined()
    await wizard.get('[data-onboarding-voice-finish]').trigger('click')
    expect(wizard.emitted('finish')).toHaveLength(1)
  } finally {
    wizard.unmount()
    if (platform) Object.defineProperty(navigator, 'platform', platform)
    else Reflect.deleteProperty(navigator, 'platform')
  }
})

it('shows remaining transfer size and downloaded totals in decimal MB or G', async () => {
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {})
  native.mockImplementation(async (command) => command === 'native_dictation'
    ? { busy: false, ready: [], downloads: { mixed: 155162865 } }
    : { busy: true, pack: 'sunday-trained-v1', progress: 42, downloadReceivedBytes: 1_000_000_000,
      downloadTotalBytes: 2_370_000_000, trained: { available: true, ready: false } })
  const voice = mount(VoiceSetup)
  try {
    await flushPromises()
    expect(voice.get('[data-voice-module="recognition"] .voice-module-size').text()).toContain('155.2 MB')
    expect(voice.get('[data-voice-module="reading"] .voice-module-size').text()).toContain('1 G / 2.37 G')
  } finally { voice.unmount() }
})

it('does not make up an unpublished size or ask to download a ready module', async () => {
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {})
  native.mockImplementation(async (command) => command === 'native_dictation'
    ? { busy: false, ready: ['mixed'], downloads: { mixed: 0 } }
    : { busy: false, trained: { available: true, ready: false } })
  const voice = mount(VoiceSetup)
  try {
    await flushPromises()
    expect(voice.find('[data-voice-module="recognition"] .voice-module-size').exists()).toBe(false)
    expect(voice.get('[data-voice-module="recognition"] button').attributes()).toHaveProperty('disabled')
    expect(voice.get('[data-voice-module="reading"] .voice-module-size').text()).toContain('待确认')
  } finally { voice.unmount() }
})

it('installs explicitly cached TTS without presenting a download', async () => {
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {})
  native.mockImplementation(async command => command === 'native_dictation'
    ? { busy: false, ready: [] }
    : { busy: false, trained: { available: true, ready: false, bytes: 0 } })
  const voice = mount(VoiceSetup)
  try {
    await flushPromises()
    const reading = voice.get('[data-voice-module="reading"]')
    expect(reading.get('.voice-module-size').text()).toBe('已缓存，无需下载')
    expect(reading.get('button').text()).toBe('安装')
    expect(native.mock.calls.filter(([, args]) => args.request.kind === 'install')).toHaveLength(0)
    await reading.get('button').trigger('click')
    expect(native).toHaveBeenCalledWith('native_read_aloud', {request:{kind:'install',pack:'sunday-trained-v1'}})
  } finally { voice.unmount() }
})

it('only quotes the available model part when the total CUDA size is undetermined', async () => {
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {})
  native.mockImplementation(async command => command === 'native_dictation'
    ? { busy: false, ready: [] }
    : { busy: false, trained: { available: true, ready: false, modelBytes: 2_370_598_880 } })
  const voice = mount(VoiceSetup)
  try {
    await flushPromises()
    const reading = voice.get('[data-voice-module="reading"]')
    expect(reading.get('.voice-module-size').text()).toBe('共享模型 2.37 G，CUDA 运行组件待定')
    expect(reading.get('button').text()).toBe('下载')
  } finally { voice.unmount() }
})

it('starts indeterminate inside the button and gives way to verified transfer progress', async () => {
  vi.useFakeTimers()
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {})
  let reply!: (value: Record<string, unknown>) => void
  let status: Record<string, unknown> = { busy: false, ready: [] }
  native.mockImplementation(async (command, { request }) => {
    if (command !== 'native_dictation') return { busy: false, trained: { available: false, ready: false } }
    if (request.kind === 'install') return new Promise(resolve => { reply = resolve })
    return status
  })
  const voice = mount(VoiceSetup)
  try {
    await flushPromises()
    const row = voice.get('[data-voice-module="recognition"]')
    const button = row.get('button')
    expect(button.find('.voice-download__track').exists()).toBe(false)
    await button.trigger('click')
    expect(button.attributes('disabled')).toBeDefined()
    expect(button.attributes('aria-busy')).toBe('true')
    expect(button.get('.voice-download__track').attributes('aria-hidden')).toBe('true')
    expect(row.get('progress').attributes('value')).toBeUndefined()
    expect(row.text()).not.toContain('0%')
    reply(status = { busy: true, pack: 'mixed', ready: [], progress: 0, downloadTotalBytes: 0 })
    await flushPromises()
    expect(button.find('.voice-download__sweep').exists()).toBe(true)
    expect(row.get('progress').attributes('value')).toBeUndefined()
    status = { busy: true, pack: 'mixed', ready: [], progress: 42, downloadReceivedBytes: 42, downloadTotalBytes: 100 }
    await vi.advanceTimersByTimeAsync(1500)
    await flushPromises()
    expect(button.find('.voice-download__sweep').exists()).toBe(false)
    expect(button.get('.voice-download__fill').attributes('style')).toContain('--voice-download-progress: 0.42')
    expect(row.get('progress').attributes('value')).toBe('42')
    status = { busy: true, pack: 'mixed', ready: [], progress: 69, downloadReceivedBytes: 69, downloadTotalBytes: 100 }
    await vi.advanceTimersByTimeAsync(1500)
    await flushPromises()
    expect(button.get('.voice-download__fill').attributes('style')).toContain('--voice-download-progress: 0.69')
    status = { busy: false, pack: 'mixed', ready: ['mixed'] }
    await vi.advanceTimersByTimeAsync(1500)
    await flushPromises()
    expect(button.classes()).toContain('voice-download--complete')
    expect(button.find('.voice-download__track').exists()).toBe(false)
    expect(button.attributes('aria-busy')).toBeUndefined()
    expect(button.text()).toBe('已就绪')
  } finally { voice.unmount() }
})

it('does not animate a preinstalled module, and sees known zero only with an actual total', async () => {
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {})
  native.mockImplementation(async command => command === 'native_dictation'
    ? { busy: false, ready: ['mixed'] }
    : { busy: true, pack: 'sunday-trained-v1', progress: 0, downloadReceivedBytes: 0, downloadTotalBytes: 2800,
      trained: { available: true, ready: false } })
  const voice = mount(VoiceSetup)
  try {
    await flushPromises()
    const recognition = voice.get('[data-voice-module="recognition"] button')
    expect(recognition.text()).toBe('已就绪')
    expect(recognition.classes()).not.toContain('voice-download--complete')
    const reading = voice.get('[data-voice-module="reading"]')
    expect(reading.get('progress').attributes('value')).toBe('0')
    expect(reading.find('button').find('.voice-download__sweep').exists()).toBe(false)
    expect(reading.get('button').get('.voice-download__fill').attributes('style')).toContain('--voice-download-progress: 0')
  } finally { voice.unmount() }
})
