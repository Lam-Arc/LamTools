
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import ComposerDictation from '@/components/ComposerDictation.vue'
import { capturePcm } from '@/composer/dictationAudio'
import { splitNative } from '@/split/native'

vi.mock('@/split/native', () => ({ splitNative: vi.fn() }))
vi.mock('@/composer/dictationAudio', () => ({ capturePcm: vi.fn() }))
enableAutoUnmount(afterEach)
let frame: (pcm: Int16Array, rate: number) => void
let turnsReady: boolean
let replies: Record<string, unknown>[]
const stop = vi.fn()
const bytes = new Int16Array(2560)
async function open() {
  const view = mount(ComposerDictation, { props: { session: 'session-voice' } })
  await view.get('[data-dictation-mic]').trigger('contextmenu')
  await flushPromises()
  return view
}
beforeEach(() => {
  vi.resetAllMocks()
  localStorage.clear()
  turnsReady = true
  replies = []
  vi.mocked(capturePcm).mockImplementation(async (onFrame) => {
    frame = onFrame
    return { stop, setMuted: vi.fn() }
  })
  vi.mocked(splitNative).mockImplementation(async (_cmd, args) => {
    const { kind } = args.request as { kind: string }
    if (kind === 'feed') return replies.shift()
    if (kind === 'finish') return { text: '' }
    return { ready: ['mixed'], downloads: {}, busy: false, turns_ready: turnsReady, turns_download: turnsReady ? 0 : 643_854 }
  })
})

// user:“不需要选择环境”+(Windows 使用内置检测组件，组件缺失时保持禁用，不自动下载或打开麦克风。)
it('disables continuous speech when the Windows component is unavailable', async () => {
  turnsReady = false
  const view = await open()
  const turns = view.get('[data-speech-turns]')
  expect((turns.element as HTMLButtonElement).disabled).toBe(true)
  await turns.trigger('click')
  await flushPromises()
  expect(vi.mocked(splitNative).mock.calls.map(([,args])=>args.request)).toEqual([{kind:'status'}])
  expect(capturePcm).not.toHaveBeenCalled()
})

it('starts a ready continuous recognizer only on request, without a download', async () => {
  const view = await open()
  expect(vi.mocked(splitNative).mock.calls.map(([,args])=>args.request)).toEqual([{kind:'status'}])
  expect(capturePcm).not.toHaveBeenCalled()
  await view.get('[data-speech-turns]').trigger('click')
  await flushPromises()
  expect(splitNative).toHaveBeenCalledTimes(2)
  expect(capturePcm).toHaveBeenCalledTimes(1)
  expect(splitNative).toHaveBeenCalledWith('native_dictation', {
    request: expect.objectContaining({ kind: 'begin', pack: 'mixed', turns: true }),
  })
})

it('keeps partial text and two distinct completed turns without submitting either', async () => {
  replies = [
    { text: '会议改到三点', turn_done: '' },
    { text: '会议改到三点，不，三点半', turn_done: '' },
    { text: '', turn_done: '会议改到三点，不，三点半' },
    { text: '再提醒我', turn_done: '' },
    { text: '', turn_done: '再提前十分钟提醒我' },
  ]
  const view = await open()
  await view.get('[data-speech-turns]').trigger('click')
  await flushPromises()
  for (let i = 0; i < 5; i++) { frame(bytes, 16000); await flushPromises() }
  expect(view.findAll('[data-speech-completed]').map(n => n.text())).toEqual([
    '会议改到三点，不，三点半', '再提前十分钟提醒我',
  ])
  expect(view.emitted('commit')).toBeUndefined()
  expect(view.emitted('submit')).toBeUndefined()
  await view.get('[data-dictation-done]').trigger('click')
  await flushPromises()
  expect(stop).toHaveBeenCalledWith(true)
  expect(view.emitted('commit')).toEqual([['会议改到三点，不，三点半\n再提前十分钟提醒我']])
  expect(view.emitted('submit')).toBeUndefined()
})

it('does not publish completed or unfinished text after switching conversations', async () => {
  replies = [{ text: '', turn_done: '先看这份笔记' }]
  const view = await open()
  await view.get('[data-speech-turns]').trigger('click')
  await flushPromises()
  frame(bytes, 16000)
  await flushPromises()
  expect(view.findAll('[data-speech-completed]')).toHaveLength(1)
  await view.setProps({ session: 'next' })
  await flushPromises()
  expect(view.findAll('[data-speech-completed]')).toHaveLength(0)
  expect(view.emitted('commit')).toBeUndefined()
  expect(stop).toHaveBeenCalled()
})


it('recovers the completed text after a microphone interruption, and still never sends it', async () => {
  replies = [{ text: '', turn_done: '保留已经听清的一句' }, { issue: 'interrupted' }]
  const view = await open()
  await view.get('[data-speech-turns]').trigger('click')
  await flushPromises()
  frame(bytes, 16000)
  await flushPromises()
  frame(bytes, 16000)
  await flushPromises()
  expect(view.emitted('commit')).toBeUndefined()
  expect(view.find('[data-speech-keep]').exists()).toBe(true)
  await view.get('[data-speech-keep]').trigger('click')
  expect(view.emitted('commit')).toEqual([['保留已经听清的一句']])
  expect(view.emitted('submit')).toBeUndefined()
})

it('relays locally persisted fragments while speaking and sends the end as a separate event', async () => {
  const fragment = { kind: 'stt_commit', session: 'voice', seq: 0, turn: 0, audio_ms: 640, text: '一段' }
  const end = { kind: 'stt_turn_end', session: 'voice', seq: 1, turn: 0, audio_ms: 2560, reason: 'pause' }
  replies = [
    { text: '一段（草稿）', turn_done: '', speaking: true, speech_events: [fragment] },
    { text: '', turn_done: '一段', speaking: false, speech_events: [end] },
  ]
  const view = await open()
  await view.get('[data-speech-turns]').trigger('click')
  await flushPromises()
  frame(bytes, 16000)
  await flushPromises()
  expect(view.emitted('speechEvent')).toEqual([[fragment]])
  expect(view.findAll('[data-speech-completed]')).toHaveLength(0)
  frame(bytes, 16000)
  await flushPromises()
  expect(view.emitted('speechEvent')).toEqual([[fragment], [end]])
  expect(view.findAll('[data-speech-completed]')).toHaveLength(1)
  expect(view.emitted('commit')).toBeUndefined()
  expect(view.emitted('submit')).toBeUndefined()
})
