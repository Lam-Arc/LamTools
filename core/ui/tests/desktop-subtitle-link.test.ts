
import { afterEach, describe, expect, it, vi } from 'vitest'
import { REALTIME_VOICE_ACTIVITY } from '@/speech/realtimeVoiceDuck'
import { connectDesktopSubtitles } from '@/speech/desktopSubtitleLink'
import { STT_PRESENTATION_EVENT } from '@/composer/dictationPresentation'
import { SUBTITLE_VOICE_PREFERENCE } from '@/speech/subtitleVoicePreference'

function setup(post = vi.fn(async (_endpoint: string, _data: any): Promise<any> => ({})), enabled = false) {
  const target = new EventTarget()
  const events = new EventTarget()
  const close = vi.fn()
  const duck = vi.fn()
  const open = vi.fn((_data: any, _pause: boolean, _duck?: boolean) => ({ close, duck }))
  const paused = vi.fn((_id: string, _paused: boolean) => true)
  const stop = connectDesktopSubtitles({ eventTarget: target, post, client: 'native-window', enabled,
    voice: { paused, open, events } })
  function mic(kind: string, session = 'mic-first', details: object = {}) {
    target.dispatchEvent(new CustomEvent(STT_PRESENTATION_EVENT, { detail: { kind, session, ...details } }))
  }
  const opt = (value: boolean) =>
    target.dispatchEvent(new CustomEvent(SUBTITLE_VOICE_PREFERENCE, { detail: value }))
  const activity = (value: boolean) => target.dispatchEvent(new CustomEvent(REALTIME_VOICE_ACTIVITY, { detail: value }))
  return { post, mic, opt, open, close, paused, stop, events, duck, activity }
}
const flush = async () => { for (let i = 0; i < 9; i++) await Promise.resolve() }

afterEach(() => vi.useRealTimers())
describe('native desktop speech link', () => {
  it('never starts hidden narration unless explicitly selected', async () => {
    const ui = setup()
    await flush()
    expect(ui.post).not.toHaveBeenCalled()
    ui.mic('start')
    await flush()
    ui.mic('frame', undefined, { levels: [.4], text: '随便一句' })
    ui.mic('end', undefined, { reason: 'completed', text: '随便一句' })
    expect(ui.post.mock.calls).toEqual([['subtitle-listening', {kind:'start',session:'mic-first'}]])
    expect(ui.open).not.toHaveBeenCalled()
    expect(ui.paused).not.toHaveBeenCalled()
    ui.stop()
  })

  it('uses only the playback bound to a visible subtitle and resumes on matching end', async () => {
    const ui = setup(vi.fn(async () => ({ accepted: true, playbackId: 'caption-1' })))
    ui.mic('start')
    await flush()
    ui.mic('end', 'ignored-session', { reason: 'cancelled', text: '' })
    expect(ui.paused.mock.calls).toEqual([['caption-1', true]])
    ui.mic('frame', undefined, { levels: [.1,.9], text: '听到这里' })
    ui.mic('end', undefined, { reason: 'completed', text: '完成听写' })
    await flush()
    expect(ui.paused.mock.calls).toEqual([['caption-1', true], ['caption-1', false]])
    expect(ui.post).toHaveBeenLastCalledWith('subtitle-listening',
      { kind:'end',session:'mic-first',reason:'completed',text:'完成听写' })
    ui.stop()
  })

  it('does not late-duck when mic ends before the acknowledgement', async () => {
    let ack!: (value: unknown) => void
    const ui = setup(vi.fn((_, data) => data.kind === 'start'
      ? new Promise(resolve => {ack = resolve}) : Promise.resolve({accepted: true})))
    ui.mic('start')
    ui.mic('end', undefined, { reason:'cancelled', text:'' })
    ack({accepted:true,playbackId:'caption-1'})
    await flush()
    expect(ui.paused).not.toHaveBeenCalled()
    expect(ui.post).toHaveBeenLastCalledWith('subtitle-listening',
      {kind:'end',session:'mic-first',reason:'cancelled',text:''})
    ui.stop()
  })

  it('opens a cue once and forwards only the actual end of that player', async () => {
    vi.useFakeTimers()
    const cue = { playbackId:'caption-1', text:'原字幕文字。' }
    const ui = setup(vi.fn(async (endpoint) => endpoint === 'subtitle-voice' ? { caption: cue } : {}))
    ui.opt(true)
    await flush()
    vi.advanceTimersByTime(460); await flush()
    expect(ui.open).toHaveBeenCalledExactlyOnceWith(cue,false)
    ui.events.dispatchEvent(new CustomEvent('ended', {detail:{playbackId:'unrelated',reason:'completed',at: 123}}))
    expect(ui.post.mock.calls.filter(([action])=>action==='subtitle-playback')).toEqual([])
    ui.events.dispatchEvent(new CustomEvent('ended', {detail:{playbackId:cue.playbackId,reason:'completed',at: 4321}}))
    await flush()
    expect(ui.post).toHaveBeenLastCalledWith('subtitle-playback',
      {action:'ended',playbackId:cue.playbackId,reason:'completed',at:4321})
    ui.stop()
  })

  it('defers narration of a new unbound caption until the current mic turn ends', async () => {
    vi.useFakeTimers()
    const cue = { playbackId:'live-rabbit-caption', text:'看见两只长耳朵。' }
    const ui = setup(vi.fn(async (endpoint) => endpoint === 'subtitle-voice'
      ? { caption: cue } : { accepted: false }))
    ui.mic('start')
    ui.opt(true)
    await flush()
    vi.advanceTimersByTime(460)
    await flush()
    expect(ui.open).not.toHaveBeenCalled()
    ui.mic('end', undefined, { reason:'completed', text:'我说完了。' })
    vi.advanceTimersByTime(460)
    await flush()
    expect(ui.open).toHaveBeenCalledExactlyOnceWith(cue,false)
    ui.stop()
  })

  it('creates a not-yet-started player already silent if matching STT is active', async () => {
    const cue = { playbackId:'caption-1', text:'原字幕。' }
    const ui = setup(vi.fn(async (endpoint) => endpoint === 'subtitle-voice'
      ? { caption: cue } : {accepted:true,playbackId:cue.playbackId}))
    ui.mic('start')
    ui.opt(true)
    await flush()
    expect(ui.open).toHaveBeenCalledExactlyOnceWith(cue,true)
    ui.stop()
  })
})



it('forwards real-time submission independently of coalescing and even on terminal acknowledgement', async () => {
  let release!: () => void
  const ui = setup(vi.fn((_, data) => data.kind === 'frame'
    ? new Promise(resolve => { release = () => resolve({accepted:true}) })
    : Promise.resolve({accepted:true})))
  ui.mic('start', 'live', {source:'realtime'})
  await flush()
  ui.mic('frame', 'live', {text:'A B C', levels:[]})
  await flush()
  ui.mic('submit', 'live', {submitted:'A', text:'B C'})
  ui.mic('submit', 'live', {submitted:'B', text:'C'})
  ui.mic('end', 'live', {text:'C', reason:'completed'})
  release()
  await flush()
  ui.mic('submit', 'live', {submitted:'C', text:''})
  await flush()
  expect(ui.post.mock.calls.map(([_, body]) => [body.kind, body.submitted ?? body.text])).toEqual([
    ['start', undefined], ['frame', 'A B C'], ['submit', 'A'], ['submit', 'B'], ['end', 'C'], ['submit', 'C'],
  ])
  ui.stop()
})


it('starts live playback silently without waiting for listen acknowledgement, then restores output only', async () => {
  const cue = { playbackId: 'caption-new', text: 'The library is open.' }
  const ui = setup(vi.fn(async (endpoint, body) => {
    if (endpoint === 'subtitle-listening' && body.kind === 'start') return new Promise(() => {})
    if (endpoint === 'subtitle-voice') return { caption: cue }
    return { accepted: true }
  }))
  ui.mic('start', 'live', {source: 'realtime'})
  ui.activity(true)
  ui.opt(true)
  await flush()
  expect(ui.open).toHaveBeenCalledExactlyOnceWith(cue, false, true)
  expect(ui.paused).not.toHaveBeenCalled()
  ui.activity(false)
  ui.activity(true)
  ui.activity(false)
  expect(ui.duck.mock.calls).toEqual([[false], [true], [false]])
  expect(ui.close).not.toHaveBeenCalled()
  ui.events.dispatchEvent(new CustomEvent('ended', { detail: { playbackId: cue.playbackId, at: 123, reason: 'completed' } }))
  await flush()
  expect(ui.post).toHaveBeenCalledWith('subtitle-playback', { action:'ended', playbackId:cue.playbackId, at:123, reason:'completed' })
  ui.stop()
})

it.each([false, true])('retries a new mic binding behind the last frame without pausing realtime output (%s)', async realtime => {
  let owner = ''
  let release!: () => void
  const post = vi.fn(async (_action: string, frame: any) => {
    if (frame.kind === 'start') {
      if (owner) return { accepted: false }
      owner = frame.session
      return { accepted: true, playbackId: 'caption-1' }
    }
    if (frame.kind === 'frame' && frame.session === 'first') {
      await new Promise<void>(resolve => { release = resolve })
    }
    if (frame.kind === 'end' && owner === frame.session) owner = ''
    return { accepted: true }
  })
  const ui = setup(post)
  const source = realtime ? { source: 'realtime' } : {}
  ui.mic('start', 'first', source)
  await flush()
  ui.mic('frame', 'first', { text: 'first', levels: [.2] })
  ui.mic('end', 'first', { reason: 'completed', text: 'first' })
  ui.mic('start', 'second', source)
  await flush()
  expect(ui.paused.mock.calls).toEqual(realtime ? [] : [['caption-1', true], ['caption-1', false]])
  expect(owner).toBe('first')

  release()
  await flush()
  await flush()
  expect(owner).toBe('second')
  expect(ui.paused.mock.calls).toEqual(realtime ? [] : [
    ['caption-1', true], ['caption-1', false], ['caption-1', true],
  ])
  ui.mic('end', 'second', { reason: 'cancelled', text: '' })
  await flush()
  expect(owner).toBe('')
  if (realtime) expect(ui.paused).not.toHaveBeenCalled()
  else expect(ui.paused).toHaveBeenLastCalledWith('caption-1', false)
  ui.stop()
})

it('does not attempt a deferred binding after the follow-up mic was cancelled', async () => {
  let release!: () => void
  const post = vi.fn(async (_action: string, frame: any) => {
    if (frame.kind === 'start') return frame.session === 'first'
      ? { accepted: true, playbackId: 'caption-1' } : { accepted: false }
    if (frame.kind === 'frame') await new Promise<void>(resolve => { release = resolve })
    return { accepted: true }
  })
  const ui = setup(post)
  ui.mic('start', 'first')
  await flush()
  ui.mic('frame', 'first', { text: 'first', levels: [.2] })
  ui.mic('end', 'first', { reason: 'completed', text: 'first' })
  ui.mic('start', 'second')
  await flush()
  ui.mic('end', 'second', { reason: 'cancelled', text: '' })
  release()
  await flush()
  await flush()
  expect(post.mock.calls.filter(([,f]) => f.kind === 'start' && f.session === 'second')).toHaveLength(1)
  expect(ui.paused.mock.calls).toEqual([['caption-1', true], ['caption-1', false]])
  ui.stop()
})
