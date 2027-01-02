// user:“最有情感，最快，性能最好”+(同一时间只有一条答复在响；消息切换、暂停、取消和首次下载都有明确边界)。
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import MessageView from '../src/components/MessageView.vue'
import ReplyReader from '../src/components/ReplyReader.vue'
import { ReplyPlayback, replyPlaybackEvents, setLinkedReplyListening, type ReplyPlaybackEnd } from '../src/speech/replyPlayback'
import { spokenAnswer, StreamingReplyText } from '../src/speech/spokenAnswer'
import { createFakeTransport } from './fake-transport'
import { installDesktopSubtitleLink } from '../src/speech/desktopSubtitleLink'
import { setDesktopSubtitlesSpeak } from '../src/speech/subtitleVoicePreference'
const { send, host } = vi.hoisted(() => ({ send: vi.fn(), host: vi.fn(() => true) }))
vi.mock('@/split/native', async importOriginal => ({
  ...await importOriginal<typeof import('../src/split/native')>(), splitNative: send, hasSplitNative: host,
}))
const wrappers: { unmount(): void }[] = []
const audible: { start: ReturnType<typeof vi.fn>; stop: ReturnType<typeof vi.fn>; onended?: () => void }[] = []
const contexts: Context[] = []
let suspended = false
class Context {
  currentTime = 0
  destination = {}
  state = 'running'
  readonly gain = {
    value: 1, cancelScheduledValues: vi.fn(), setValueAtTime: vi.fn(), linearRampToValueAtTime: vi.fn(),
    cancelAndHoldAtTime: vi.fn(),
  }
  constructor() { contexts.push(this) }
  createGain() { return { gain: this.gain, connect: vi.fn(), disconnect: vi.fn() } }
  async resume() { suspended = false; this.state = 'running' }
  async suspend() { suspended = true; this.state = 'suspended' }
  async close() { this.state = 'closed' }
  createBuffer(_: number, n: number, rate: number) {
    const a = new Float32Array(n)
    return { duration: n / rate, sampleRate: rate, getChannelData: () => a, copyToChannel: (b: Float32Array) => a.set(b) }
  }
  createBufferSource() {
    const s = { connect: vi.fn(), disconnect: vi.fn(), start: vi.fn(), stop: vi.fn() }
    audible.push(s)
    return s
  }
}
const ready = { busy: false, studio: { available: true, ready: true, bytes: 0 } }
const frame = { busy: false, sampleRate: 24000, pcm: btoa('\x01\x00'.repeat(2400)) }
function render(text = '你好，欢迎回来。') {
  const w = mount(ReplyReader, { props: { text } })
  wrappers.push(w)
  return w
}
beforeEach(() => {
  localStorage.clear()
  vi.stubGlobal('AudioContext', Context)
  host.mockReturnValue(true)
  send.mockImplementation(async (_name, { request }) => {
    if (request.kind === 'start') return { busy: false, total: 1 }
    if (request.kind === 'next') return frame
    return ready
  })
})
afterEach(async () => {
  wrappers.splice(0).forEach(w => w.unmount())
  await flushPromises()
  audible.length = 0
  contexts.length = 0
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

describe('desktop answer reading', () => {

  it('sends readable formula text to actual reply playback rather than LaTeX source', async () => {
    const w = render('结果是 $x^2+1=3$。')
    await w.get('[data-reader-play]').trigger('click')
    await flushPromises()
    const start = send.mock.calls.find(([, args]) => args.request.kind === 'start')
    expect(start?.[1].request.text).toBe('结果是 x 的平方 加 1 等于 3。')
  })
  it('keeps the reply control focused on playback, without duplicating settings', () => {
    const w = mount(ReplyReader, { props: { text: '朗读预览', preview: true } })
    wrappers.push(w)
    expect(w.find('[data-reader-voice], [data-reader-style], [data-reader-rate], [data-reader-pack]').exists()).toBe(false)
    expect(w.find('[data-reader-pause]').exists()).toBe(true)
    expect(w.find('[data-reader-prev]').exists()).toBe(true)
    expect(w.find('[data-reader-next]').exists()).toBe(true)
    expect(send).not.toHaveBeenCalled()
  })
  it('always starts with the saved Core voice, style and rate and never edits preferences inline', async () => {
    localStorage.setItem('sunday.reply-reader.v1', JSON.stringify({ voice: 'iris', style: 'auto', rate: 1 }))
    Object.defineProperty(window, '__TAURI_INTERNALS__', { value: {}, configurable: true })
    let saved = { voice: 'star', style: 'soft', rate: 1.1 }
    try {
      send.mockImplementation(async (_name, { request }) => {
        if (request.kind === 'preferences_get') return { configured: true, preferences: saved }
        if (request.kind === 'start') return { busy: false, total: 1 }
        if (request.kind === 'next') return frame
        return ready
      })
      const w = render()
      await w.get('[data-reader-play]').trigger('click')
      await flushPromises()
      expect(send.mock.calls.find(([, args]) => args.request.kind === 'start')?.[1].request).toMatchObject(saved)
      expect(w.find('[data-reader-voice], [data-reader-style], [data-reader-rate], [data-reader-pack]').exists()).toBe(false)
      await w.get('[data-reader-close]').trigger('click')
      saved = { voice: 'star', style: 'bright', rate: .9 }
      await w.get('[data-reader-play]').trigger('click')
      await flushPromises()
      expect(send.mock.calls.filter(([, args]) => args.request.kind === 'start').at(-1)?.[1].request).toMatchObject(saved)
      expect(send.mock.calls.some(([, args]) => args.request.kind === 'preferences_set')).toBe(false)
    } finally {
      delete (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__
    }
  })
  it('keeps prose, not executable blocks, hidden links or attachment targets', () => {
    const text = spokenAnswer(['## 你好', '看[这个页面](https://example.com/private?token=1234)。',
      '~~~sh', 'echo hidden', '~~~', '![照片](file:///D:/private.jpg)', '这是 **重点**。'].join('\n'))
    expect(text).toContain('这个页面')
    expect(text).toContain('重点')
    expect(text).not.toMatch(/https|private|echo|token|图片|###|\*\*/)
  })
  it('is beside copy on desktop replies including active ones and does nothing at mount', async () => {
    const w = mount(MessageView, { props: { msg: { id: 'assistant:a', role: 'assistant', content: '回复', parts: [], timestamp: '' },
      transport: createFakeTransport(), messageActions: true } })
    wrappers.push(w)
    expect(w.find('[data-assistant-actions] [data-message-copy] + [data-reader-play]').exists()).toBe(true)
    expect(w.findAll('[data-reader-play]')).toHaveLength(1)
    expect(send).not.toHaveBeenCalled()
    await w.setProps({ turnActive: true, activeTurnId: 'a' })
    expect(w.find('[data-reader-play]').exists()).toBe(true)
    expect(send).not.toHaveBeenCalled()
    host.mockReturnValue(false)
    expect(render().find('[data-reader-play]').exists()).toBe(false)
  })
  it('turns the exact same focused button into stop before status returns and ignores late status', async () => {
    let resolve!: (value: unknown) => void
    send.mockImplementationOnce(() => new Promise(done => { resolve = done }))
    const w = render()
    const initial = w.get('[data-reader-play]')
    await initial.trigger('click')
    const stop = w.get('[data-reader-close]')
    expect(stop.element).toBe(initial.element)
    expect(stop.attributes('aria-label')).toBe('停止朗读')
    await stop.trigger('click')
    resolve(ready)
    await flushPromises()
    expect(w.get('[data-reader-play]').element).toBe(initial.element)
    expect(send.mock.calls.map(([, args]) => args.request.kind)).toEqual(['status'])
    expect(audible).toHaveLength(0)
  })

  it('keeps the read-only reply action after compaction, even without turn metadata', async () => {
    const msg = { id: 'historical-id', role: 'assistant' as const, content: '旧会话中的正文', parts: [], timestamp: '' }
    const w = mount(MessageView, { props: { msg, transport: createFakeTransport(), messageActions: true,
      lockedMessageIds: new Set([msg.id]) } })
    wrappers.push(w)
    expect(w.find('[data-message-copy] + [data-reader-play]').exists()).toBe(true)
    expect(w.find('[data-message-fork]').exists()).toBe(false)
    await w.get('[data-reader-play]').trigger('click')
    await flushPromises()
    expect(audible[0].start).toHaveBeenCalled()
    await w.setProps({ voiceScope: 'a-new-session' })
    await flushPromises()
    expect(audible[0].stop).toHaveBeenCalled()
    expect(w.find('[data-reader-close]').exists()).toBe(false)
  })

  it('requires an explicit download and never sends text in the status check', async () => {
    send.mockResolvedValueOnce({ busy: false, studio: { available: true, ready: false, bytes: 2_042_833_824 } })
    const w = render()
    await w.get('[data-reader-play]').trigger('click')
    await flushPromises()
    expect(w.get('[data-reader-install]').text()).toContain('下载')
    expect(send.mock.calls).toEqual([['native_read_aloud', { request: { kind: 'status' } }]])
    await w.get('[data-reader-close]').trigger('click')
    expect(audible.length).toBe(0)
  })
  it('plays every streamed packet in order, including a busy retry without double-advancing', async () => {
    const studio = { ...ready, studio: { available: true, ready: true, bytes: 0 } }
    send.mockResolvedValueOnce(studio).mockResolvedValueOnce({ busy: false, total: 1 })
      .mockResolvedValueOnce({ busy: true }).mockResolvedValueOnce({ ...frame, continues: true })
      .mockResolvedValueOnce({ ...frame, continues: false })
    const w = render()
    await w.get('[data-reader-play]').trigger('click')
    await flushPromises()
    expect(send.mock.calls[1][1].request.voice).toBe('star')
    expect(send.mock.calls.slice(2).map(call => call[1].request.seq)).toEqual([0, 0, 1])
    expect(audible).toHaveLength(2)
    expect(audible[0].start).toHaveBeenCalledWith(.012)
    expect(audible[1].start).toHaveBeenCalledWith(.112)
    expect(w.get('[data-reader-open]').attributes('data-mode')).toBe('playing')
  })
  it('honors a retired voice preference without audio, downloads, or replacement', async () => {
    const pref = JSON.stringify({ voice: 'iris', style: 'auto', rate: 1 })
    localStorage.setItem('sunday.reply-reader.v1', pref)
    const w = render()
    await w.get('[data-reader-play]').trigger('click')
    await flushPromises()
    expect(w.get('[data-reader-open]').text()).toContain('已下线')
    expect(w.get('[data-reader-open]').findAll('button')).toHaveLength(0)
    expect(w.find('[data-reader-install]').exists()).toBe(false)
    expect(send).not.toHaveBeenCalled()
    expect(audible).toHaveLength(0)
    expect(localStorage.getItem('sunday.reply-reader.v1')).toBe(pref)
  })
  it.each([[false, false, 'star'], [true, false, 'star'], [true, true, 'star'], [true, true, 'sunday-trained-v1']])(
    'switches to approved and installed trained voice only without an explicit selection (%s/%s/%s)', async (approved, installed, result) => {
      if (approved && installed && result === 'star') localStorage.setItem('sunday.reply-reader.v1', JSON.stringify({ voice: 'star' }))
      send.mockResolvedValueOnce({ ...ready, trained: { available: true, ready: installed, default: approved, bytes: 1 } })
      const w = render()
      await w.get('[data-reader-play]').trigger('click')
      await flushPromises()
      const starts = send.mock.calls.filter(call => call[1].request.kind === 'start')
      expect(starts.map(call => call[1].request.voice)).toEqual([result])
      expect(send.mock.calls.some(call => call[1].request.kind === 'install')).toBe(false)
    },
  )
  it.each(['sunday-he-yin-v1', 'sunday-qing-ling-v1'])('starts an explicitly selected optional voice %s on the common route', async id => {
    const status = { available: true, ready: true, default: false, bytes: 0, runtimeBytes: 0, modelBytes: 0, runtimeReady: true }
    const storage = JSON.stringify({ voice: id })
    localStorage.setItem('sunday.reply-reader.v1', storage)
    send.mockResolvedValueOnce({ ...ready, trainedVoices: { [id]: status, 'sunday-trained-v1': { ...status, default: true } } })
    const w = render()
    await w.get('[data-reader-play]').trigger('click')
    await flushPromises()
    expect(send.mock.calls.filter(call => call[1].request.kind === 'start').map(call => call[1].request.voice)).toEqual([id])
    expect(send.mock.calls.some(call => call[1].request.kind === 'install')).toBe(false)
    expect(localStorage.getItem('sunday.reply-reader.v1')).toBe(storage)
  })
  it('never hides a saved unavailable optional voice or switches it silently', async () => {
    const storage = JSON.stringify({ voice: 'sunday-he-yin-v1' })
    localStorage.setItem('sunday.reply-reader.v1', storage)
    send.mockResolvedValueOnce({ ...ready, trainedVoices: {
      'sunday-he-yin-v1': { available: false, ready: false, default: false },
      'sunday-qing-ling-v1': { available: true, ready: true, default: false },
    } })
    const w = render()
    await w.get('[data-reader-play]').trigger('click')
    await flushPromises()
    expect(w.get('[data-reader-open]').attributes('data-mode')).toBe('error')
    expect(send.mock.calls.map(call => call[1].request.kind)).toEqual(['status'])
    expect(localStorage.getItem('sunday.reply-reader.v1')).toBe(storage)
  })
  it('pauses and stops; an older row cannot stop a newer voice', async () => {
    const a = render()
    const b = render('再试一次。')
    await a.get('[data-reader-play]').trigger('click')
    await flushPromises()
    expect(audible[0].start).toHaveBeenCalled()
    await a.get('[data-reader-pause]').trigger('click')
    await flushPromises()
    expect(suspended).toBe(true)
    await b.get('[data-reader-play]').trigger('click')
    await flushPromises()
    expect(audible[0].stop).toHaveBeenCalled()
    expect(audible[1].start).toHaveBeenCalled()
    expect(a.find('[data-reader-pause]').exists()).toBe(false)
    await b.get('[data-reader-close]').trigger('click')
    await flushPromises()
    expect(audible[1].stop).toHaveBeenCalled()
  })
  it('ignores an audio response that arrives after stop', async () => {
    let resolve!: (x: unknown) => void
    send.mockResolvedValueOnce(ready).mockResolvedValueOnce({ busy: false, total: 1 })
      .mockImplementationOnce(() => new Promise(r => { resolve = r }))
    const w = render()
    await w.get('[data-reader-play]').trigger('click')
    await flushPromises()
    await w.get('[data-reader-close]').trigger('click')
    resolve(frame)
    await flushPromises()
    expect(audible).toHaveLength(0)
    expect(w.find('[data-reader-play]').exists()).toBe(true)
  })
})

// user:“TTS 现在先不用继续推进情感，做流式 TTS”+(先读已成句的正文，且没有结束时不空轮询或朗读工具输出)。
describe('speak the active reply as it grows', () => {
  it('commits a clause once and waits for an unfinished tail, markup, or decimal', () => {
    const f = new StreamingReplyText()
    expect(f.take('小实验开始。接下来')).toBe('小实验开始。')
    expect(f.take('小实验开始。接下来用 1.')).toBe('')
    expect(f.take('小实验开始。接下来用 1.5 秒。看[')).toBe('接下来用 1.5 秒。')
    expect(f.take('小实验开始。接下来用 1.5 秒。看[这里。')).toBe('')
    expect(f.take('小实验开始。接下来用 1.5 秒。看[这里。](https://example.test/a.b)')).toBe('看这里。')
    expect(f.take('小实验开始。接下来用 1.5 秒。看[这里。](https://example.test/a.b) 尾巴', true)).toBe('尾巴')
  })

  it('skips a fenced code block across deltas', () => {
    const f = new StreamingReplyText()
    expect(f.take('先说一句。\n\n' + '~~~sh\necho private: bad!')).toBe('先说一句。')
    expect(f.take('先说一句。\n\n' + '~~~sh\necho private: bad!\n~~~\n然后继续。')).toBe('然后继续。')
  })

  it('does not replay a prefix that was rewritten after it was read', () => {
    const f = new StreamingReplyText()
    expect(f.take('开门。')).toBe('开门。')
    expect(() => f.take('修正后开窗。')).toThrow('changed')
  })

  it('plays before completion, waits quietly, then drains the final tail once', async () => {
    let complete = false
    let total = 0
    const words: string[] = []
    send.mockImplementation(async (_name, { request }) => {
      if (request.kind === 'stream_start') return { busy: false, total }
      if (request.kind === 'stream_append') {
        words.push(request.text)
        return { busy: false, total: ++total }
      }
      if (request.kind === 'stream_finish') { complete = true; return { busy: false, total } }
            if (request.kind === 'next') {
        if (request.seq === total) return complete ? { busy: false, finished: true } : { busy: false, waiting: true }
        return { ...frame, finished: complete && request.seq === total - 1 }
      }
      return ready
    })
    const w = mount(ReplyReader, { props: { text: '先这里。后', live: true } })
    wrappers.push(w)
    await w.get('[data-reader-play]').trigger('click')
    await flushPromises()
    expect(words).toEqual(['先这里。'])
    expect(audible).toHaveLength(1)
    expect(complete).toBe(false)
    audible[0].onended?.()
    await flushPromises()
    expect(w.get('[data-reader-open]').attributes('data-mode')).toBe('waiting')
    expect(send.mock.calls.filter(c => c[1].request.kind === 'next')).toHaveLength(1)
    await w.setProps({ text: '先这里。后面说完了', live: false })
    await flushPromises()
    expect(words).toEqual(['先这里。', '后面说完了'])
    expect(complete).toBe(true)
    expect(audible).toHaveLength(2)
    audible[1].onended?.()
    await flushPromises()
    expect(w.find('[data-reader-open]').exists()).toBe(false)
  })

  it('stops immediately on interruption rather than sending the incomplete tail', async () => {
    send.mockImplementation(async (_name, { request }) => {
      if (request.kind === 'stream_start') return { busy: false, total: 0 }
      if (request.kind === 'stream_append') return { busy: false, total: 1 }
      if (request.kind === 'next') return frame
      return ready
    })
    const w = mount(ReplyReader, { props: { text: '先这里。后', live: true } })
    wrappers.push(w)
    await w.get('[data-reader-play]').trigger('click')
    await flushPromises()
    expect(audible).toHaveLength(1)
    await w.setProps({ live: false, interrupted: true })
    await flushPromises()
    expect(audible[0].stop).toHaveBeenCalled()
    expect(send.mock.calls.filter(c => c[1].request.kind === 'stream_append')).toHaveLength(1)
    expect(send.mock.calls.find(c => c[1].request.kind === 'stream_finish')).toBeUndefined()
  })
})

describe('reply playback lifecycle events', () => {
  it('reports actual audio start and waits for every source to naturally end', async () => {
    send.mockResolvedValueOnce(ready).mockResolvedValueOnce({ busy: false, total: 1 })
      .mockResolvedValueOnce({ ...frame, continues: true }).mockResolvedValueOnce(frame)
    const playback = new ReplyPlayback(() => {})
    const events = vi.fn()
    replyPlaybackEvents.addEventListener('started', events)
    replyPlaybackEvents.addEventListener('ended', events)
    try {
      await playback.open('Hello world.', false, 'subtitle-a')
      await flushPromises()
      expect(audible).toHaveLength(2)
      expect(events).not.toHaveBeenCalled()
      audible[0].onended?.()
      expect(events.mock.calls.map(([event]) => event.type)).toEqual(['started'])
      audible[1].onended?.()
      expect(events.mock.calls.map(([event]) => event.type)).toEqual(['started', 'ended'])
      expect(events.mock.calls[1][0].detail).toEqual({
        playbackId: 'subtitle-a', reason: 'completed', at: expect.any(Number),
      })
      playback.close()
      expect(events).toHaveBeenCalledTimes(2)
    } finally {
      replyPlaybackEvents.removeEventListener('started', events)
      replyPlaybackEvents.removeEventListener('ended', events)
      playback.close()
    }
  })

  it('uses the last audio end time even if the streaming service finalizes later', async () => {
    let total = 0
    let finalized = false
    const clock = vi.spyOn(Date, 'now').mockReturnValue(1234)
    send.mockImplementation(async (_name, { request }) => {
      if (request.kind === 'stream_start') return { busy: false, total }
      if (request.kind === 'stream_append') return { busy: false, total: ++total }
      if (request.kind === 'stream_finish') { finalized = true; return { busy: false, total } }
      if (request.kind === 'next') return request.seq < total ? frame
        : { busy: false, finished: finalized, waiting: !finalized }
      return ready
    })
    const playback = new ReplyPlayback(() => {})
    const ended = vi.fn()
    replyPlaybackEvents.addEventListener('ended', ended)
    try {
      await playback.open('Hello world!', true, 'subtitle-c')
      await flushPromises()
      expect(audible).toHaveLength(1)
      audible[0].onended?.()
      expect(ended).not.toHaveBeenCalled()
      clock.mockReturnValue(5678)
      playback.update('Hello world!', false)
      await flushPromises()
      expect(ended.mock.calls[0][0].detail).toEqual({
        playbackId: 'subtitle-c', reason: 'completed', at: 1234,
      })
    } finally {
      replyPlaybackEvents.removeEventListener('ended', ended)
      playback.close()
      clock.mockRestore()
    }
  })

  it.each(['stop', 'switch', 'failure'])('never reports completion on %s', async action => {
    if (action === 'failure') send.mockResolvedValueOnce(ready)
      .mockResolvedValueOnce({ busy: false, issue: 'engine' })
    const playback = new ReplyPlayback(() => {})
    const events: ReplyPlaybackEnd[] = []
    const record = (event: Event) => events.push((event as CustomEvent<ReplyPlaybackEnd>).detail)
    replyPlaybackEvents.addEventListener('ended', record)
    let replacement: ReplyPlayback | undefined
    try {
      await playback.open('Hello world.', false, 'subtitle-b')
      await flushPromises()
      if (action === 'stop') playback.close()
      if (action === 'switch') replacement = new ReplyPlayback(() => {})
      audible[0]?.onended?.()
      expect(events).toEqual([{ playbackId: 'subtitle-b', reason: 'cancelled', at: expect.any(Number) }])
    } finally {
      replyPlaybackEvents.removeEventListener('ended', record)
      playback.close()
      replacement?.close()
    }
  })
})


describe('speech while an explicitly linked subtitle receives dictation', () => {
  const voice = '\x00\x20'
  const silence = '\x00\x00'
  const threeSeconds = {
    ...frame, pcm: btoa(voice.repeat(24_000) + silence.repeat(6_000) + voice.repeat(42_000)),
  }

  it('ducks in exactly half a second and resumes the same PCM from the last pause', async () => {
    vi.useFakeTimers()
    send.mockResolvedValueOnce(ready).mockResolvedValueOnce({ busy: false, total: 1 })
      .mockResolvedValueOnce(threeSeconds)
    const player = new ReplyPlayback(() => {})
    const ended = vi.fn()
    replyPlaybackEvents.addEventListener('ended', ended)
    try {
      await player.open('One, two and three.', false, 'linked-audio')
      await flushPromises()
      const audio = contexts[0]
      audio.currentTime = 1.9
      expect(setLinkedReplyListening('wrong-id', true)).toBe(false)
      expect(audio.gain.linearRampToValueAtTime).not.toHaveBeenCalled()
      expect(setLinkedReplyListening('linked-audio', true)).toBe(true)
      expect(audio.gain.linearRampToValueAtTime).toHaveBeenCalledWith(0, 2.4)
      expect(audible).toHaveLength(1)
      expect(audible[0].stop).not.toHaveBeenCalled()
      audio.currentTime = 2.4
      vi.advanceTimersByTime(500)
      expect(audible[0].stop).toHaveBeenCalledOnce()
      expect(audible).toHaveLength(1)
      expect(ended).not.toHaveBeenCalled()
      audio.currentTime = 4.0
      expect(setLinkedReplyListening('linked-audio', false)).toBe(true)
      expect(audio.gain.linearRampToValueAtTime).toHaveBeenLastCalledWith(1, 4.12)
      expect(audible).toHaveLength(2)
      const [, resumedOffset] = audible[1].start.mock.calls[0]
      expect(resumedOffset).toBeGreaterThan(1.1)
      expect(resumedOffset).toBeLessThan(1.25)
      expect(send.mock.calls.filter(c => c[1].request.kind === 'next')).toHaveLength(1)
      audible[1].onended?.()
      expect(ended).toHaveBeenCalledOnce()
      expect(ended.mock.calls[0][0].detail).toMatchObject({ playbackId: 'linked-audio', reason: 'completed' })
    } finally {
      player.close()
      replyPlaybackEvents.removeEventListener('ended', ended)
    }
  })

  it('does not publish completion during the fade, even if the last packet ends naturally', async () => {
    vi.useFakeTimers()
    send.mockResolvedValueOnce(ready).mockResolvedValueOnce({ busy: false, total: 1 })
      .mockResolvedValueOnce(threeSeconds)
    const player = new ReplyPlayback(() => {})
    const ended = vi.fn()
    replyPlaybackEvents.addEventListener('ended', ended)
    try {
      await player.open('A longer utterance.', false, 'short-hold')
      await flushPromises()
      const audio = contexts[0]
      audio.currentTime = 2.95
      setLinkedReplyListening('short-hold', true)
      audible[0].onended?.()
      expect(ended).not.toHaveBeenCalled()
      setLinkedReplyListening('short-hold', false)
      expect(audible).toHaveLength(1)
      audio.currentTime = 3.45
      vi.advanceTimersByTime(500)
      expect(audible).toHaveLength(2)
      audible[1].onended?.()
      expect(ended).toHaveBeenCalledOnce()
    } finally {
      player.close()
      replyPlaybackEvents.removeEventListener('ended', ended)
    }
  })

  it('makes no sound if dictation is already active before playback opens', async () => {
    const player = new ReplyPlayback(() => {})
    try {
      player.setListening(true)
      await player.open('Start only after the microphone ends.', false, 'pre-listen')
      await flushPromises()
      expect(audible).toHaveLength(0)
      expect(contexts[0].gain.setValueAtTime).toHaveBeenCalledWith(0, 0)
      expect(send.mock.calls.some(c => c[1].request.kind === 'next')).toBe(false)
      expect(setLinkedReplyListening('pre-listen', false)).toBe(true)
      await flushPromises()
      expect(audible).toHaveLength(1)
    } finally { player.close() }
  })

  it('queues a completed native response without leaking audio while the microphone is active', async () => {
    let resolve!: (value: unknown) => void
    send.mockResolvedValueOnce(ready).mockResolvedValueOnce({ busy: false, total: 1 })
      .mockImplementationOnce(() => new Promise(r => { resolve = r }))
    const player = new ReplyPlayback(() => {})
    try {
      void player.open('Pending PCM.', false, 'in-flight')
      await flushPromises()
      expect(setLinkedReplyListening('in-flight', true)).toBe(true)
      resolve(threeSeconds)
      await flushPromises()
      expect(audible).toHaveLength(0)
      expect(setLinkedReplyListening('in-flight', false)).toBe(true)
      expect(audible).toHaveLength(1)
      expect(send.mock.calls.filter(c => c[1].request.kind === 'next')).toHaveLength(1)
    } finally { player.close() }
  })

  it('does not trap the manual pause button or touch an unrelated unbound preview', async () => {
    const player = new ReplyPlayback(() => {})
    try {
      await player.open('Preview without a subtitle.')
      await flushPromises()
      expect(setLinkedReplyListening('pre-listen', true)).toBe(false)
      expect(contexts[0].gain.linearRampToValueAtTime).not.toHaveBeenCalled()
    } finally { player.close() }
    const linked = new ReplyPlayback(() => {})
    try {
      await linked.open('Linked but already manually paused.', false, 'manual')
      await flushPromises()
      await linked.pause()
      setLinkedReplyListening('manual', true)
      setLinkedReplyListening('manual', false)
      expect(contexts[1].state).toBe('suspended')
      expect(linked.state.mode).toBe('paused')
      await linked.pause()
      expect(contexts[1].state).toBe('running')
    } finally { linked.close() }
  })
})

describe('ordered realtime audio on the existing reader', () => {
  it('prepares the next reply before the first finishes playing, without a second audio clock', async () => {
    const rows = [{ playbackId: 'realtime-' + 'a'.repeat(32), text: 'First full reply.' },
                  { playbackId: 'realtime-' + 'b'.repeat(32), text: 'Next full reply.' }]
    const appended: typeof rows = []
    const progress = vi.fn()
    send.mockImplementation(async (_name, { request }) => {
      if (request.kind === 'stream_start') return { busy: false, total: 0 }
      if (request.kind === 'stream_append') {
        appended.push({playbackId: request.playbackId, text: request.text})
        return { busy: false, total: appended.length }
      }
      if (request.kind === 'next') {
        const row = appended[request.seq]
        return { ...frame, speechCue: {...row, clause: request.seq, replyEnded: true} }
      }
      return ready
    })
    const player = new ReplyPlayback(() => {})
    try {
      await player.openRealtime(rows, progress)
      await flushPromises()
      expect(appended).toEqual(rows)
      expect(audible).toHaveLength(2)
      expect(contexts).toHaveLength(1)
      expect(progress).not.toHaveBeenCalled()
      const first = audible[0].start.mock.calls[0][0]
      const second = audible[1].start.mock.calls[0][0]
      expect(second - first).toBeCloseTo(.1)
      audible[0].onended?.()
      expect(progress).toHaveBeenCalledWith({action:'completed', playbackId: rows[0].playbackId, at: expect.any(Number)})
      expect(progress.mock.calls.some(([e]) => e.playbackId === rows[1].playbackId)).toBe(false)
      audible[1].onended?.()
      expect(progress).toHaveBeenLastCalledWith({action:'completed', playbackId: rows[1].playbackId, at: expect.any(Number)})
    } finally {
      player.close()
    }
  })
})


it('uses the desktop entry for audio-clock captions and rotates the existing player on an explicit stop', async () => {
  vi.useFakeTimers()
  const rows = [{ playbackId: 'realtime-' + 'a'.repeat(32), text: 'First sentence.' },
                { playbackId: 'realtime-' + 'b'.repeat(32), text: 'Next sentence.' }]
  const posted: Record<string, unknown>[] = []
  let paused = false
  let generation = 7
  let count = 0
  vi.stubGlobal('fetch', vi.fn(async (url, options) => {
    expect(new URL(url).hostname).toBe('127.0.0.1')
    const body = JSON.parse(options.body)
    if (new URL(url).pathname.endsWith('/subtitle-voice')) {
      return {ok:true, json:async () => ({caption:null, realtime:{
        generation, stopped:paused, items:paused ? [] : rows,
      }})}
    }
    posted.push(body)
    return {ok:true, json:async () => ({accepted:true})}
  }))
  send.mockImplementation(async (_name, {request}) => {
    if (request.kind === 'stream_start') return {busy:false, total:0}
    if (request.kind === 'stream_append') return {busy:false, total:++count}
    if (request.kind === 'next') {
      const row = rows[request.seq]
      return {...frame, speechCue:{...row, text:row.text, clause:request.seq, replyEnded:true}}
    }
    return ready
  })
  setDesktopSubtitlesSpeak(true)
  const dispose = installDesktopSubtitleLink('http://127.0.0.1:9730/')
  try {
    await flushPromises()
    expect(posted).toEqual([]) // Queued PCM isn't evidence it has started.
    expect(audible).toHaveLength(2)
    const oldSecondEnd = audible[1].onended
    contexts[0].currentTime = .06
    await vi.advanceTimersByTimeAsync(20)
    expect(posted).toContainEqual(expect.objectContaining({
      action:'cue', generation, playbackId:rows[0].playbackId, text:rows[0].text,
    }))
    expect(posted.some(event => event.playbackId === rows[1].playbackId)).toBe(false)
    audible[0].onended?.()
    await flushPromises()
    expect(posted).toContainEqual(expect.objectContaining({
      action:'completed', generation, playbackId:rows[0].playbackId,
    }))
    paused = true
    generation++
    await vi.advanceTimersByTimeAsync(460)
    expect(audible[1].stop).toHaveBeenCalledOnce()
    oldSecondEnd?.() // Late audio callbacks must not confirm playback after stop.
    await flushPromises()
    expect(posted.some(event => event.playbackId === rows[1].playbackId)).toBe(false)
  } finally {
    dispose()
    setDesktopSubtitlesSpeak(false)
  }
})


it('keeps the selected imported voice in the ordinary reader and installs only shared playback on approval', async () => {
  const id = 'user_' + 'e'.repeat(32)
  localStorage.setItem('sunday.reply-reader.v1', JSON.stringify({ voice: id }))
  let installed = false
  const shared = () => ({ available: true, ready: installed, bytes: installed ? 0 : 2_300_000_000,
    runtimeReady: installed, baseReady: installed, codecReady: installed,
    missing: installed ? [] : ['runtime', 'base', 'codec'], voiceIds: [id] })
  send.mockImplementation(async (_name, { request }) => {
    if (request.kind === 'install') {
      expect(request.pack).toBe('shared-base')
      installed = true
    }
    if (request.kind === 'start') { expect(request.voice).toBe(id); return { busy: false, total: 1 } }
    if (request.kind === 'next') return frame
    return { ...ready, sharedPlayback: shared() }
  })
  const w = render()
  await w.get('[data-reader-play]').trigger('click')
  await flushPromises()
  expect(w.find('[data-reader-pack], [data-reader-voice], [data-reader-style], [data-reader-rate]').exists()).toBe(false)
  expect(w.text()).toContain('共享底模')
  expect(installed).toBe(false)
  expect(send.mock.calls.some(([, args]) => args.request.kind === 'start')).toBe(false)
  await w.get('[data-reader-install]').trigger('click')
  await flushPromises()
  expect(installed).toBe(true)
  expect(audible).toHaveLength(1)
  expect(JSON.parse(localStorage.getItem('sunday.reply-reader.v1')!).voice).toBe(id)
  await w.get('[data-reader-close]').trigger('click')
  await w.get('[data-reader-play]').trigger('click')
  await flushPromises()
  expect(send.mock.calls.filter(([, args]) => args.request.kind === 'install')).toHaveLength(1)
})

it('reports an absent imported voice through Core without asking to download shared resources', async () => {
  const id = 'user_' + 'a'.repeat(32)
  localStorage.setItem('sunday.reply-reader.v1', JSON.stringify({ voice: id }))
  send.mockImplementation(async (_name, { request }) => request.kind === 'start'
    ? { busy: false, issue: 'missing' }
    : { ...ready, sharedPlayback: { available: true, ready: false, bytes: 2_300_000_000, missing: ['base'], voiceIds: [] } })
  const w = render()
  await w.get('[data-reader-play]').trigger('click')
  await flushPromises()
  expect(w.text()).toContain('本机未找到此音色')
  expect(w.find('[data-reader-install]').exists()).toBe(false)
  expect(send.mock.calls.some(([, args]) => args.request.kind === 'install')).toBe(false)
})

it('checks the same shared resources for realtime playback without downloading without approval', async () => {
  const id = 'user_' + 'f'.repeat(32)
  localStorage.setItem('sunday.reply-reader.v1', JSON.stringify({ voice: id }))
  send.mockResolvedValue({ ...ready, sharedPlayback: { available: true, ready: false, bytes: 2_300_000_000,
    missing: ['base'], voiceIds: [id] } })
  const player = new ReplyPlayback(() => {})
  try {
    await player.openRealtime([{ playbackId: 'fixture', text: 'Synthetic test phrase.' }], () => {})
    expect(player.state.mode).toBe('ask')
    expect(player.state.prefs.voice).toBe(id)
    expect(send.mock.calls.some(([, args]) => ['install', 'stream_start'].includes(args.request.kind))).toBe(false)
  } finally { player.close() }
})


it('freezes realtime playback before the first packet and resumes the exact audio clock mid-packet', async () => {
  vi.useFakeTimers()
  const row = { playbackId: 'realtime-' + 'c'.repeat(32), text: 'First full reply.' }
  const progress = vi.fn()
  send.mockImplementation(async (_name, { request }) => {
    if (request.kind === 'stream_start') return { busy: false, total: 0 }
    if (request.kind === 'stream_append') return { busy: false, total: 1 }
    if (request.kind === 'next') return { ...frame, speechCue: {...row, clause: 0, replyEnded: true} }
    return ready
  })
  const player = new ReplyPlayback(() => {})
  try {
    player.setRealtimeCaptionDuck(true)
    await player.openRealtime([row], progress)
    await flushPromises()
    expect(contexts[0].state).toBe('suspended')
    expect(audible).toHaveLength(1)
    expect(audible[0].start).toHaveBeenCalledWith(.012)
    await vi.advanceTimersByTimeAsync(400)
    expect(progress).not.toHaveBeenCalled()
    expect(contexts[0].currentTime).toBe(0)
    player.setRealtimeCaptionDuck(false)
    await flushPromises()
    expect(contexts[0].state).toBe('running')
    contexts[0].currentTime = .04
    await vi.advanceTimersByTimeAsync(20)
    expect(progress).toHaveBeenCalledWith(expect.objectContaining({action:'cue',playbackId:row.playbackId}))
    player.setRealtimeCaptionDuck(true)
    await flushPromises()
    expect(contexts[0].state).toBe('suspended')
    await vi.advanceTimersByTimeAsync(500)
    expect(contexts[0].currentTime).toBe(.04)
    expect(progress).toHaveBeenCalledTimes(1)
    player.setRealtimeCaptionDuck(false)
    await flushPromises()
    expect(contexts[0].state).toBe('running')
    expect(audible[0].stop).not.toHaveBeenCalled()
    expect(audible[0].start).toHaveBeenCalledTimes(1)
    audible[0].onended?.()
    expect(progress).toHaveBeenLastCalledWith(expect.objectContaining({action:'completed',playbackId:row.playbackId}))
  } finally { player.close() }
})
