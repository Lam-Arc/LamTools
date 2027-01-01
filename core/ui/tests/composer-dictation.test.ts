// user:“本地轻量语音识别功能”+(只把确认的听写放进草稿；下载、录音、完成、取消彼此独立)。
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import ComposerDictation from '@/components/ComposerDictation.vue'
import { capturePcm } from '@/composer/dictationAudio'
import { splitNative } from '@/split/native'

vi.mock('@/split/native', () => ({ splitNative: vi.fn() }))
vi.mock('@/composer/dictationAudio', () => ({ capturePcm: vi.fn() }))

enableAutoUnmount(afterEach)
const stop = vi.fn()
let frame: (pcm: Int16Array, rate: number) => void
let ready: string[]
function render() {
  return mount(ComposerDictation, { props: { session: 'chat1' } })
}
beforeEach(() => {
  ready = ['mixed']
  vi.clearAllMocks()
  localStorage.clear()
  vi.mocked(capturePcm).mockImplementation(async (onFrame) => {
    frame = onFrame
    return { stop, setMuted: vi.fn() }
  })
  vi.mocked(splitNative).mockImplementation(async (_cmd, args) => {
    const { kind } = args.request as { kind: string }
    if (kind === 'install') ready = ['mixed']
    if (kind === 'feed') return { text: '今天' }
    if (kind === 'finish') return { text: '今天的会议记录' }
    return { ready, busy: false, downloads: { zh: 42531842, mixed: 155162865 } }
  })
})

it('first click only offers the Mixed module; downloading never turns the microphone on', async () => {
  ready = []
  const view = render()
  expect(splitNative).not.toHaveBeenCalled()
  await view.get('[data-dictation-mic]').trigger('click')
  await flushPromises()
  expect(view.text()).not.toContain('43 MB')
  expect(view.text()).toContain('155 MB')
  await view.get('[data-pack=mixed]').trigger('click')
  await flushPromises()
  expect(capturePcm).not.toHaveBeenCalled()
  expect(view.emitted('commit')).toBeUndefined()
})
it('streams a preview, stops capture and commits once without sending', async () => {
  const view = render()
  await view.get('[data-dictation-mic]').trigger('click')
  await flushPromises()
  frame(Int16Array.from([234, -543]), 16000)
  await flushPromises()
  expect(view.emitted('live-transcript')).toEqual([['今天']])
  expect(view.find('[data-dictation-panel]').exists()).toBe(false)
  expect(view.findAll('[data-dictation-done]')).toHaveLength(1)
  expect(view.emitted('commit')).toBeUndefined()
  await view.get('[data-dictation-done]').trigger('click')
  await flushPromises()
  expect(stop).toHaveBeenCalledTimes(1)
  expect(view.emitted('commit')).toEqual([['今天的会议记录']])
  expect(view.emitted('live-transcript')?.at(-1)).toEqual([''])
  expect(view.emitted('submit')).toBeUndefined()
  expect(vi.mocked(splitNative).mock.calls.map(([, args]) => (args.request as { kind: string }).kind))
    .toEqual(['status', 'begin', 'feed', 'finish'])
})
it.each(['escape', 'switch', 'unmount'])('discards audio and releases the microphone on %s', async reason => {
  const view = render()
  await view.get('[data-dictation-mic]').trigger('click')
  await flushPromises()
  if (reason === 'escape') window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
  if (reason === 'switch') await view.setProps({ session: 'other' })
  if (reason === 'unmount') view.unmount()
  await flushPromises()
  expect(stop).toHaveBeenCalled()
  expect(view.emitted('commit')).toBeUndefined()
  expect(splitNative).toHaveBeenCalledWith('native_dictation', { request: expect.objectContaining({ kind: 'abort' }) })
})
it('mic denial never leaves a live recorder or modifies a draft', async () => {
  vi.mocked(capturePcm).mockRejectedValue(new DOMException('', 'NotAllowedError'))
  const view = render()
  await view.get('[data-dictation-mic]').trigger('click')
  await flushPromises()
  expect(view.text()).toContain('麦克风')
  expect(view.emitted('commit')).toBeUndefined()
})
it('late permission completion after a session change stops immediately', async () => {
  let grant!: (v: Awaited<ReturnType<typeof capturePcm>>) => void
  vi.mocked(capturePcm).mockImplementation(() => new Promise(resolve => { grant = resolve }))
  const view = render()
  await view.get('[data-dictation-mic]').trigger('click')
  await flushPromises()
  await view.setProps({ session: 'other' })
  grant({ stop, setMuted: vi.fn() })
  await flushPromises()
  expect(stop).toHaveBeenCalled()
  expect(view.emitted('commit')).toBeUndefined()
})

it('queues the first capture frame until the recognizer is ready', async () => {
  vi.mocked(capturePcm).mockImplementationOnce(async (push) => {
    push(Int16Array.from([17, 42]), 16000)
    await Promise.resolve()
    return { stop, setMuted: vi.fn() }
  })
  const view = render()
  await view.get('[data-dictation-mic]').trigger('click')
  await flushPromises()
  expect(vi.mocked(splitNative).mock.calls.map(([, args]) => (args.request as { kind: string }).kind))
    .toEqual(['status', 'begin', 'feed'])
})

it('never uses a legacy zh cache as a fallback after a failed Mixed installation', async () => {
  localStorage.setItem('sunday.dictation.pack', 'zh')
  vi.mocked(splitNative).mockResolvedValueOnce({ ready: ['zh'], issue: 'network', busy: false, pack: 'mixed' })
  const view = render()
  await view.get('[data-dictation-mic]').trigger('click')
  await flushPromises()
  expect(capturePcm).not.toHaveBeenCalled()
  expect(view.find('[data-pack=zh]').exists()).toBe(false)
  expect(view.get('[data-pack=mixed]').text()).toContain('下载语音识别模块')
  expect(vi.mocked(splitNative).mock.calls.map(([, args]) => args.request)).toEqual([{ kind: 'status' }])
  expect(localStorage.getItem('sunday.dictation.pack')).toBe('zh')
})
it('starts Mixed even with older zh preference and uses only embedded VAD for continuous speech', async () => {
  localStorage.setItem('sunday.dictation.pack', 'zh')
  vi.mocked(splitNative).mockResolvedValueOnce({ ready: ['zh', 'mixed'], turns_ready: true, busy: false })
  const view = render()
  await view.get('[data-dictation-mic]').trigger('contextmenu')
  await flushPromises()
  await view.get('[data-speech-turns]').trigger('click')
  await flushPromises()
  expect(splitNative).toHaveBeenCalledWith('native_dictation', {
    request: expect.objectContaining({ kind: 'begin', pack: 'mixed', turns: true }),
  })
  expect(vi.mocked(splitNative).mock.calls.map(([, args]) => (args.request as { kind: string }).kind))
    .toEqual(['status', 'begin'])
})
it('a late result cannot edit a different conversation', async () => {
  const view = render()
  await view.get('[data-dictation-mic]').trigger('click')
  await flushPromises()
  let resolve!: (reply: unknown) => void
  vi.mocked(splitNative).mockImplementationOnce(() => new Promise(done => { resolve = done }))
  await view.get('[data-dictation-done]').trigger('click')
  await flushPromises()
  await view.setProps({ session: 'chat2' })
  resolve({ text: '这段不该出现', busy: false })
  await flushPromises()
  expect(view.emitted('commit')).toBeUndefined()
  expect(view.find('[data-dictation-panel]').exists()).toBe(false)
})

it('no speech retains the draft and offers a retry', async () => {
  const view = render()
  await view.get('[data-dictation-mic]').trigger('click')
  await flushPromises()
  vi.mocked(splitNative).mockResolvedValueOnce({ text: '', busy: false })
  await view.get('[data-dictation-done]').trigger('click')
  await flushPromises()
  expect(view.emitted('commit')).toBeUndefined()
  expect(view.text()).toContain('没有听清')
  expect(view.text()).toContain('重试')
})

it('ends capture if the device produces no audio frames at all', async () => {
  vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval', 'performance'] })
  try {
    const view = render()
    await view.get('[data-dictation-mic]').trigger('click')
    await flushPromises()
    vi.advanceTimersByTime(6000)
    await flushPromises()
    expect(stop).toHaveBeenCalled()
    expect(view.text()).toContain('麦克风不可用')
    expect(view.emitted('commit')).toBeUndefined()
  } finally {
    vi.useRealTimers()
  }
})

it('does not treat actual silent frames as a broken input device', async () => {
  vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval', 'performance'] })
  try {
    const view = render()
    await view.get('[data-dictation-mic]').trigger('click')
    await flushPromises()
    for (let seconds = 0; seconds < 8; seconds++) {
      frame(new Int16Array(2560), 16000)
      await flushPromises()
      vi.advanceTimersByTime(1000)
    }
    expect(stop).not.toHaveBeenCalled()
    expect(view.text()).toContain('正在听写')
    view.unmount()
  } finally {
    vi.useRealTimers()
  }
})

it('retains initial speech even if the first local load takes longer than an ordinary IPC request', async () => {
  let loaded!: (value: unknown) => void
  vi.mocked(splitNative).mockResolvedValueOnce({ ready, busy: false })
    .mockImplementationOnce(() => new Promise(resolve => { loaded = resolve }))
  const view = render()
  await view.get('[data-dictation-mic]').trigger('click')
  await flushPromises()
  for (let seconds = 0; seconds < 18; seconds++) frame(new Int16Array(16000), 16000)
  await flushPromises()
  expect(view.get('[role=status]').text()).toBe('正在听写')
  expect(view.find('[data-dictation-panel]').exists()).toBe(false)
  expect(splitNative).toHaveBeenCalledTimes(2)
  loaded({ busy: false })
  await flushPromises()
  expect(view.emitted('live-transcript')).toEqual([['今天']])
  expect(view.find('[data-dictation-panel]').exists()).toBe(false)
  expect(view.findAll('[data-dictation-done]')).toHaveLength(1)
  const frames = vi.mocked(splitNative).mock.calls.map(([, args]) => args.request as { kind: string; seq: number })
    .filter(request => request.kind === 'feed')
  expect(frames.map(item => item.seq)).toEqual(Array.from({ length: 18 }, (_, i) => i))
})
