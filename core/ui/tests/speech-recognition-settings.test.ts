import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import SpeechRecognitionSettings from '@/components/settings/SpeechRecognitionSettings.vue'
import ComposerDictation from '@/components/ComposerDictation.vue'
import { capturePcm } from '@/composer/dictationAudio'
import { splitNative } from '@/split/native'
import { readDictationShortcut, preferredDictationPack } from '@/composer/dictationPreferences'

vi.mock('@/split/native', () => ({ splitNative: vi.fn() }))
vi.mock('@/composer/dictationAudio', () => ({ capturePcm: vi.fn() }))
enableAutoUnmount(afterEach)

const models = { ready: ['zh'], downloads: { zh: 0, mixed: 134_000_000 }, turns_download: 643854, turns_ready: false }
function press(key: string, code: string, extra: KeyboardEventInit = {}, target: EventTarget = window) {
  const event = new KeyboardEvent('keydown', { key, code, cancelable: true, bubbles: true, ctrlKey: true, shiftKey: true, ...extra })
  target.dispatchEvent(event)
  return event
}
beforeEach(() => {
  localStorage.clear()
  vi.resetAllMocks()
  vi.mocked(capturePcm).mockResolvedValue({ stop: vi.fn(), setMuted: vi.fn() })
  vi.mocked(splitNative).mockImplementation(async (_name, args) => {
    const { kind } = args.request as { kind: string }
    if (kind === 'finish') return { busy: false, text: '读出来的内容' }
    if (kind === 'begin' || kind === 'abort') return { busy: false, text: '' }
    return { busy: false, ...models }
  })
})

it('shows one explicit download for a fresh or legacy-Chinese-only installation', async () => {
  const view = mount(SpeechRecognitionSettings)
  await flushPromises()
  expect(view.get('[data-stt-legacy]').text()).toContain('旧版中文包仍保留')
  expect(view.find('[data-stt-pack="zh"]').exists()).toBe(false)
  expect(view.find('[data-stt-pack="turns"]').exists()).toBe(false)
  expect(view.find('[data-stt-selected]').exists()).toBe(false)
  expect(view.findAll('[data-stt-install]')).toHaveLength(1)
  expect(view.get('[data-stt-install]').text()).toContain('下载语音识别模块')
  expect(view.get('[data-stt-install]').text()).toContain('134 MB')
  expect(vi.mocked(splitNative).mock.calls).toEqual([['native_dictation', { request: { kind: 'status' } }]])
  expect(capturePcm).not.toHaveBeenCalled()
})

it('downloads Mixed only on click and recognizes readiness without changing the legacy preference', async () => {
  localStorage.setItem('sunday.dictation.pack', 'zh')
  vi.mocked(splitNative).mockImplementation(async (_name, args) => {
    if ((args.request as { kind: string }).kind === 'install') return { ...models, ready: ['zh', 'mixed'], busy: false }
    return { ...models, busy: false }
  })
  const view = mount(SpeechRecognitionSettings)
  await flushPromises()
  await view.get('[data-stt-install]').trigger('click')
  await flushPromises()
  expect(vi.mocked(splitNative).mock.calls.map(([, data]) => data.request))
    .toEqual([{ kind: 'status' }, { kind: 'install', pack: 'mixed' }])
  expect(preferredDictationPack()).toBe('mixed')
  expect(localStorage.getItem('sunday.dictation.pack')).toBe('zh')
  expect(view.find('[data-stt-pack="mixed"] [data-stt-selected]').exists()).toBe(true)
  expect(view.find('[data-stt-install]').exists()).toBe(false)
  expect(capturePcm).not.toHaveBeenCalled()
})

it('a fresh installation has no migration warning, and Mixed cache is shown ready without downloads', async () => {
  vi.mocked(splitNative).mockResolvedValueOnce({ ...models, ready: [], busy: false })
  const fresh = mount(SpeechRecognitionSettings)
  await flushPromises()
  expect(fresh.find('[data-stt-legacy]').exists()).toBe(false)
  expect(fresh.findAll('[data-stt-install]')).toHaveLength(1)
  vi.mocked(splitNative).mockResolvedValueOnce({ ...models, ready: ['mixed'], busy: false, turns_ready: true })
  const cached = mount(SpeechRecognitionSettings)
  await flushPromises()
  expect(cached.find('[data-stt-selected]').exists()).toBe(true)
  expect(cached.find('[data-stt-install]').exists()).toBe(false)
  expect(vi.mocked(splitNative).mock.calls.map(([, data]) => data.request)).toEqual([{ kind: 'status' }, { kind: 'status' }])
})

it('records a physical key, rejects a reserved combination, then disables or restores the binding', async () => {
  const view = mount(SpeechRecognitionSettings, { attachTo: document.body })
  await flushPromises()
  await view.get('[data-stt-record]').trigger('click')
  expect(press('M', 'KeyM').defaultPrevented).toBe(true)
  for (const key of ['B', 'E', 'K', 'N', 'O']) {
    expect(press(key, 'Key' + key).defaultPrevented).toBe(true)
    expect(readDictationShortcut()).toBe('Ctrl+Shift+Space')
  }
  expect(press('K', 'KeyK', { shiftKey: false, altKey: true }).defaultPrevented).toBe(true)
  await flushPromises()
  expect(readDictationShortcut()).toBe('Ctrl+Shift+Space')
  expect(view.get('[data-stt-shortcut-feedback]').text()).toContain('其他用途')
  press('J', 'KeyJ')
  await flushPromises()
  expect(readDictationShortcut()).toBe('Ctrl+Shift+J')
  expect(view.get('[data-stt-shortcut-keys]').text()).toContain('J')
  await view.get('[data-stt-disable]').trigger('click')
  expect(readDictationShortcut()).toBe('')
  await view.get('[data-stt-reset]').trigger('click')
  expect(readDictationShortcut()).toBe('Ctrl+Shift+Space')
  expect(capturePcm).not.toHaveBeenCalled()
})

it('starts and ends visible chat dictation on the configured key, never submits the draft', async () => {
  localStorage.setItem('sunday.dictation.shortcut', 'Ctrl+Shift+J')
  vi.mocked(splitNative).mockResolvedValueOnce({ ...models, ready: ['mixed', 'zh'], turns_ready: true, busy: false })
  const view = mount(ComposerDictation, { attachTo: document.body, props: { session: 'chat' } })
  const mic = view.get('[data-dictation-mic]').element
  vi.spyOn(mic, 'getClientRects').mockReturnValue({ length: 1 } as DOMRectList)
  press(' ', 'Space')
  press('J', 'KeyJ', { isComposing: true })
  await flushPromises()
  expect(splitNative).not.toHaveBeenCalled()
  expect(press('J', 'KeyJ').defaultPrevented).toBe(true)
  await flushPromises()
  expect(capturePcm).toHaveBeenCalledTimes(1)
  press('J', 'KeyJ', { repeat: true })
  await flushPromises()
  expect(view.emitted('commit')).toBeUndefined()
  press('J', 'KeyJ')
  await flushPromises()
  expect(view.emitted('commit')).toEqual([['读出来的内容']])
  expect(view.emitted('submit')).toBeUndefined()
})

it('does not start from a hidden composer, a settings surface, or with shortcuts disabled', async () => {
  const view = mount(ComposerDictation, { attachTo: document.body, props: { session: 'chat' } })
  const mic = view.get('[data-dictation-mic]').element
  const rects = vi.spyOn(mic, 'getClientRects').mockReturnValue({ length: 0 } as DOMRectList)
  press(' ', 'Space')
  rects.mockReturnValue({ length: 1 } as DOMRectList)
  const dialog = document.createElement('div')
  dialog.setAttribute('role', 'dialog')
  document.body.append(dialog)
  try {
    press(' ', 'Space', {}, dialog)
    localStorage.setItem('sunday.dictation.shortcut', '')
    press(' ', 'Space')
    await flushPromises()
    expect(capturePcm).not.toHaveBeenCalled()
    expect(splitNative).not.toHaveBeenCalled()
  } finally { dialog.remove() }
})

it('keeps the last download progress visibly stale and automatically recovers after a lost status reply', async () => {
  vi.useFakeTimers()
  const native = vi.mocked(splitNative)
  native.mockReset()
  native.mockResolvedValueOnce({ ...models, busy: true, pack: 'mixed', phase: 'download', progress: 42 })
    .mockRejectedValueOnce(new Error('fixture status timed out'))
    .mockResolvedValueOnce({ ...models, busy: false, ready: ['mixed'], turns_ready: true })
  const view = mount(SpeechRecognitionSettings)
  try {
    await flushPromises()
    expect(view.get('[data-stt-download] progress').attributes('value')).toBe('42')
    await vi.advanceTimersByTimeAsync(550)
    await flushPromises()
    expect(view.get('[data-stt-status-stale]').text()).toContain('fixture status timed out')
    expect(view.find('[data-stt-refresh]').exists()).toBe(true)
    expect(view.get('[data-stt-download] progress').attributes('value')).toBe('42')
    expect(view.get('[data-stt-cancel]').attributes('disabled')).toBeDefined()
    await vi.advanceTimersByTimeAsync(1500)
    await flushPromises()
    expect(view.find('[data-stt-status-stale]').exists()).toBe(false)
    expect(view.find('[data-stt-download]').exists()).toBe(false)
    expect(view.find('[data-stt-selected]').exists()).toBe(true)
    expect(native.mock.calls.map(([, data]) => data.request)).toEqual([{ kind: 'status' }, { kind: 'status' }, { kind: 'status' }])
  } finally { view.unmount(); vi.useRealTimers() }
})

it('does not repeat a possibly accepted download when its install reply is lost', async () => {
  vi.useFakeTimers()
  const native = vi.mocked(splitNative)
  native.mockReset()
  native.mockResolvedValueOnce({ ...models, busy: false })
    .mockRejectedValueOnce(new Error('fixture install acknowledgment lost'))
    .mockResolvedValueOnce({ ...models, busy: true, pack: 'mixed', phase: 'download', progress: 12 })
  const view = mount(SpeechRecognitionSettings)
  try {
    await flushPromises()
    await view.get('[data-stt-install]').trigger('click')
    await flushPromises()
    expect(view.get('[data-stt-status-stale]').text()).toContain('fixture install acknowledgment lost')
    expect(view.get('[data-stt-install]').attributes('disabled')).toBeDefined()
    await view.get('[data-stt-install]').trigger('click')
    await view.get('[data-stt-refresh]').trigger('click')
    await flushPromises()
    expect(view.find('[data-stt-status-stale]').exists()).toBe(false)
    expect(view.get('[data-stt-download] progress').attributes('value')).toBe('12')
    expect(native.mock.calls.map(([, data]) => data.request)).toEqual([{ kind: 'status' }, { kind: 'install', pack: 'mixed' }, { kind: 'status' }])
  } finally { view.unmount(); vi.useRealTimers() }
})

it('backs off repeated status failures and recovers the actual domain error', async () => {
  vi.useFakeTimers()
  const native = vi.mocked(splitNative)
  native.mockReset()
  native.mockRejectedValueOnce('fixture offline').mockRejectedValueOnce('fixture still offline')
    .mockResolvedValueOnce({ ...models, busy: false, pack: 'mixed', issue: 'network' })
  const view = mount(SpeechRecognitionSettings)
  try {
    await flushPromises()
    expect(view.get('[data-stt-status-stale]').text()).toContain('fixture offline')
    await vi.advanceTimersByTimeAsync(1500)
    await flushPromises()
    expect(view.get('[data-stt-status-stale]').text()).toContain('fixture still offline')
    await vi.advanceTimersByTimeAsync(1500)
    expect(native).toHaveBeenCalledTimes(2)
    await vi.advanceTimersByTimeAsync(1500)
    await flushPromises()
    expect(view.find('[data-stt-status-stale]').exists()).toBe(false)
    expect(view.get('[role=alert]').text()).toContain('\u4e0b\u8f7d\u4e2d\u65ad')
    expect(view.get('[data-stt-install]').attributes('disabled')).toBeUndefined()
    expect(native).toHaveBeenCalledTimes(3)
  } finally { view.unmount(); vi.useRealTimers() }
})

it('does not repeat a lost cancel reply, and retires pending retry timers when the page closes', async () => {
  vi.useFakeTimers()
  const native = vi.mocked(splitNative)
  native.mockReset()
  native.mockResolvedValueOnce({ ...models, busy: true, pack: 'mixed', phase: 'download', progress: 37 })
    .mockRejectedValueOnce('fixture cancel acknowledgment lost')
  const view = mount(SpeechRecognitionSettings)
  try {
    await flushPromises()
    await view.get('[data-stt-cancel]').trigger('click')
    await flushPromises()
    expect(view.get('[data-stt-status-stale]').text()).toContain('fixture cancel acknowledgment lost')
    expect(view.get('[data-stt-download] progress').attributes('value')).toBe('37')
    expect(view.get('[data-stt-cancel]').attributes('disabled')).toBeDefined()
    await view.get('[data-stt-cancel]').trigger('click')
    view.unmount()
    await vi.advanceTimersByTimeAsync(12000)
    expect(native.mock.calls.map(([, data]) => data.request)).toEqual([{ kind: 'status' }, { kind: 'cancel_install' }])
  } finally { vi.useRealTimers() }
})
