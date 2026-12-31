import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import ComposerDictation from '@/components/ComposerDictation.vue'
import { capturePcm, type PcmCapture } from '@/composer/dictationAudio'
import { splitNative } from '@/split/native'
import {
  DictationPresentation, overlayTranscript, sttWaveform, STT_PRESENTATION_EVENT,
  type STTPresentationDetail,
} from '@/composer/dictationPresentation'

vi.mock('@/split/native', () => ({ splitNative: vi.fn() }))
vi.mock('@/composer/dictationAudio', () => ({ capturePcm: vi.fn() }))
enableAutoUnmount(afterEach)

let observed: STTPresentationDetail[]
let feature: (pcm: Int16Array, rate: number) => void
let finishText: string
let feedResponses: Array<Record<string, unknown>>
const stop = vi.fn(async () => {})
const receive = (event: Event) => observed.push((event as CustomEvent<STTPresentationDetail>).detail)

beforeEach(() => {
  observed = []
  finishText = '这是完整文字'
  feedResponses = []
  vi.clearAllMocks()
  window.addEventListener(STT_PRESENTATION_EVENT, receive)
  vi.mocked(capturePcm).mockImplementation(async (onFrame) => {
    feature = onFrame
    return { stop, setMuted: vi.fn() }
  })
  vi.mocked(splitNative).mockImplementation(async (_cmd, args) => {
    const { kind } = args.request as { kind: string }
    if (kind === 'status') return { busy: false, ready: ['mixed'], turns_ready: true, downloads: {} }
    if (kind === 'feed') return feedResponses.shift() ?? { busy: false, text: '临时文字' }
    if (kind === 'finish') return { busy: false, text: finishText }
    return { busy: false, text: '' }
  })
})
afterEach(() => {
  window.removeEventListener(STT_PRESENTATION_EVENT, receive)
  vi.useRealTimers()
})

it('reports seven normalized segments and does not infer loudness from silence', () => {
  const silence = sttWaveform(new Int16Array(140))
  expect(silence).toEqual([0, 0, 0, 0, 0, 0, 0])
  const samples = new Int16Array(140)
  samples.fill(8192, 20, 40)
  samples.fill(-32768, 100, 120)
  const waveform = sttWaveform(samples)
  expect(waveform[1]).toBeGreaterThan(0.9)
  expect(waveform[5]).toBe(1)
  expect(waveform).toHaveLength(7)
  expect(waveform.every(level => level >= 0 && level <= 1)).toBe(true)
})

it('projects confirmed text and live preview without duplicating or rewriting the prefix', () => {
  expect(overlayTranscript(['第一句'], '这一轮', '这一轮的草稿')).toBe('第一句\n这一轮的草稿')
  expect(overlayTranscript(['第一句'], '这一轮', '识别器另改了开头')).toBe('第一句\n这一轮')
  expect(overlayTranscript([], '', '🐇'.repeat(480))).toBe('🐇'.repeat(240))
})

it('limits combined audio/text updates to 20Hz and cannot emit a pending frame after ending', async () => {
  vi.useFakeTimers({ toFake: ['performance', 'setTimeout', 'clearTimeout'] })
  const p = new DictationPresentation('captured')
  p.transcript('尚未取得麦克风')
  expect(observed).toEqual([])
  p.start()
  p.start()
  p.audio(new Int16Array(70))
  p.transcript('草')
  p.transcript('草稿')
  expect(observed.map(e => e.kind)).toEqual(['start', 'frame'])
  await vi.advanceTimersByTimeAsync(49)
  expect(observed).toHaveLength(2)
  await vi.advanceTimersByTimeAsync(1)
  expect(observed[2]).toMatchObject({ kind: 'frame', text: '草稿' })
  p.transcript('短句')
  p.end('completed', '完整短句')
  p.end('cancelled')
  await vi.advanceTimersByTimeAsync(100)
  expect(observed.map(e => e.kind)).toEqual(['start', 'frame', 'frame', 'end'])
  expect(observed[3]).toEqual({ kind: 'end', session: 'captured', reason: 'completed', text: '完整短句' })
})

it('uses the actual composer capture path, sends visible draft and a completed end, and never submits', async () => {
  const view = mount(ComposerDictation, { props: { session: 'chat' } })
  await view.get('[data-dictation-mic]').trigger('click')
  await flushPromises()
  expect(observed.map(e => e.kind)).toEqual(['start'])
  feature(new Int16Array(224).fill(4100), 16000)
  await flushPromises()
  await new Promise(resolve => setTimeout(resolve, 70))
  expect(observed.find(e => e.kind === 'frame' && e.text === '临时文字')).toBeDefined()
  const firstFrame = observed.find(e => e.kind === 'frame')
  expect(firstFrame).toMatchObject({ session: observed[0].session })
  await view.get('[data-dictation-done]').trigger('click')
  await flushPromises()
  expect(observed.at(-1)).toEqual({ kind: 'end', reason: 'completed', session: observed[0].session, text: '这是完整文字' })
  expect(view.emitted('commit')).toEqual([['这是完整文字']])
  expect(view.emitted('submit')).toBeUndefined()
})

it('does not start before microphone permission, and sends a cancellation if capture was silent', async () => {
  let allow!: (value: PcmCapture) => void
  vi.mocked(capturePcm).mockImplementation(() => new Promise(resolve => { allow = resolve }))
  const view = mount(ComposerDictation, { props: { session: 'chat' } })
  await view.get('[data-dictation-mic]').trigger('click')
  await flushPromises()
  expect(observed).toEqual([])
  allow({ stop, setMuted: vi.fn() })
  await flushPromises()
  expect(observed.map(e => e.kind)).toEqual(['start'])
  finishText = ''
  await view.get('[data-dictation-done]').trigger('click')
  await flushPromises()
  expect(observed.map(e => e.kind)).toEqual(['start', 'end'])
  expect(observed[1]).toMatchObject({ kind: 'end', reason: 'cancelled', text: '' })
})

it('keeps stable segments in the continuous mode and cancels the active presentation on a session switch', async () => {
  const view = mount(ComposerDictation, { props: { session: 'chat' } })
  await view.get('[data-dictation-mic]').trigger('contextmenu')
  await flushPromises()
  await view.get('[data-speech-turns]').trigger('click')
  await flushPromises()
  feedResponses = [
    { text: '打开哔哩', turn_done: '', speaking: true, speech_events: [
      { kind: 'stt_commit', session: 'a', seq: 0, turn: 0, audio_ms: 160, text: '打开' },
    ] },
    { text: '切换哔哩', turn_done: '', speaking: true, speech_events: [] },
  ]
  feature(new Int16Array(224).fill(4100), 16000)
  await flushPromises()
  await new Promise(resolve => setTimeout(resolve, 70))
  expect(observed.at(-1)).toMatchObject({ kind: 'frame', text: '打开哔哩' })
  feature(new Int16Array(224).fill(4400), 16000)
  await flushPromises()
  await new Promise(resolve => setTimeout(resolve, 70))
  expect(observed.at(-1)).toMatchObject({ kind: 'frame', text: '打开' })
  await view.setProps({ session: 'other-chat' })
  expect(observed.at(-1)).toMatchObject({ kind: 'end', reason: 'cancelled' })
});
