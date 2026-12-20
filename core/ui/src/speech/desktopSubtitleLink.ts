
import { watch } from 'vue'
import { REALTIME_VOICE_ACTIVITY } from './realtimeVoiceDuck'
import { desktopSubtitlesSpeak, SUBTITLE_VOICE_PREFERENCE } from './subtitleVoicePreference'
import { ReplyPlayback, replyPlaybackEvents, setLinkedReplyListening, unlinkedReplyPlaybackActive, type ReplyPlaybackEnd } from './replyPlayback'
import { STT_PRESENTATION_EVENT, type STTPresentationDetail as DictationFrame } from '@/composer/dictationPresentation'

type Caption = { playbackId: string; text: string }
type Result = { accepted?: boolean; playbackId?: string | null; caption?: Caption | null }
type Post = (action: 'subtitle-listening' | 'subtitle-playback' | 'subtitle-voice', body: object) => Promise<Result>
type Voice = {
  paused(id: string, listening: boolean): boolean
  open(caption: Caption, paused: boolean, ducked?: boolean): { close: () => void; duck?: (value: boolean) => void }
  readonly events: EventTarget
}
type Listen = {
  session: string
  accepted: boolean
  playbackId?: string | null
  end?: Extract<DictationFrame, {kind: 'end'}>
  latest?: Extract<DictationFrame, {kind: 'frame'}>
  submissions: Extract<DictationFrame, {kind: 'submit'}>[]
  endSent?: boolean
  realtime: boolean
  sending?: Promise<void>
  started: Promise<void>
  watchdog?: ReturnType<typeof setTimeout>
}

const trySend = (task: Promise<Result>): Promise<Result> => task.catch(() => ({}))
const playable = /^[A-Za-z0-9_-]{1,96}$/

export function connectDesktopSubtitles({ eventTarget, post, voice, client, enabled: initial }: {
  eventTarget: EventTarget; post: Post; voice: Voice; client: string; enabled: boolean
}) {
  let active: Listen | undefined, retiring: Listen | undefined
  let current: { id: string; close: () => void; duck?: (value: boolean) => void } | undefined
  let realtimeSpeaking = false
  const onRealtimeActivity = (event: Event) => {
    realtimeSpeaking = (event as CustomEvent<boolean>).detail === true
    current?.duck?.(realtimeSpeaking)
  }
  let disposed = false, enabled = initial, epoch = 0
  let seen: string | undefined
  let timer: ReturnType<typeof setTimeout> | undefined
  let polling: Promise<Result> | undefined

  function stopped(at: number, playbackId: string, reason: ReplyPlaybackEnd['reason']) {
    return trySend(post('subtitle-playback', { action: 'ended', playbackId, reason, at }))
  }

  function closeCurrent() {
    const r = current
    current = undefined
    if (r) {
      r.close()
      // No AudioContext can mean no player event, e.g. when a pack is missing.
      void stopped(Date.now(), r.id, 'cancelled')
    }
  }

  function drain(row: Listen): void {
    if (row.sending || !row.accepted) return
    const next = row.submissions.shift() ?? (row.endSent ? undefined : row.end ?? row.latest)
    if (!next) return
    if (next.kind === 'frame') row.latest = undefined
    if (next.kind === 'end') row.endSent = true
    row.sending = trySend(post('subtitle-listening', next)).then(() => {
      row.sending = undefined
      drain(row)
    })
  }

  function finish(row: Listen, data: Extract<DictationFrame, {kind: 'end'}>): void {
    if (row.end) return
    row.end = data
    clearTimeout(row.watchdog)
    if (row.playbackId) voice.paused(row.playbackId, false)
    if (active === row) active = undefined
    if (row.realtime && data.reason === 'completed') retiring = row
    drain(row)
  }

  function armWatchdog(row: Listen) {
    clearTimeout(row.watchdog)
    row.watchdog = setTimeout(() => finish(row, {
      kind: 'end', session: row.session, reason: 'cancelled', text: '',
    }), 4400)
  }

  function onFrame(raw: Event) {
    const frame = (raw as CustomEvent<DictationFrame>).detail
    if (!frame || !playable.test(frame.session) || disposed) return
    if (frame.kind === 'start') {
      if (active?.session === frame.session) return
      if (active) finish(active, { kind: 'end', session: active.session, reason: 'cancelled', text: '' })
      retiring = undefined
      const row = { session: frame.session, accepted: false, realtime: frame.source === 'realtime', submissions: [] } as Listen
      active = row
      armWatchdog(row)
      row.started = trySend(post('subtitle-listening', { kind: 'start', session: row.session,
        ...(frame.source === 'realtime' ? { source: 'realtime' } : {}) })).then(result => {
        row.accepted = result.accepted === true
        row.playbackId = typeof result.playbackId === 'string' && playable.test(result.playbackId) ? result.playbackId : null
        if (active === row && !row.realtime && !row.end && row.accepted && row.playbackId) voice.paused(row.playbackId, true)
        drain(row)
      })
    } else if (frame.kind === 'submit') {
      const row = active?.session === frame.session ? active : retiring?.session === frame.session ? retiring : undefined
      if (!row?.realtime) return
      row.latest = undefined // This event already carries the fresh, shortened preview.
      if (row.end && !row.endSent) row.end = {...row.end, text: frame.text}
      if (row.submissions.length >= 8) row.submissions.shift()
      row.submissions.push(frame)
      drain(row)
    } else if (active?.session === frame.session) {
      const row = active
      if (frame.kind === 'end') finish(row, frame)
      else if (frame.kind === 'frame') {
        armWatchdog(row)
        row.latest = frame
        drain(row)
      }
    }
  }

  function onEnded(raw: Event) {
    const end = (raw as CustomEvent<ReplyPlaybackEnd>).detail
    if (!end || current?.id !== end.playbackId) return
    current = undefined
    void stopped(end.at, end.playbackId, end.reason)
  }

  async function poll(version: number) {
    if (!enabled || disposed || version !== epoch) return
    const reading = trySend(post('subtitle-voice', { client, enabled: true }))
    polling = reading
    const result = await reading
    if (polling === reading) polling = undefined
    const caption = result.caption
    if (!enabled || disposed || version !== epoch) return
    if (caption && typeof caption.text === 'string' && playable.test(caption.playbackId)
        && seen !== caption.playbackId) {
      if (active && !active.realtime) await active.started
      if (!enabled || disposed || version !== epoch) return
      if (!active || active.realtime || active.playbackId === caption.playbackId) {
        seen = caption.playbackId
        if (current) closeCurrent()
        try {
          const id = caption.playbackId
          const slot: { id: string; close: () => void; duck?: (value: boolean) => void } = { id, close: () => {} }
          current = slot
          const paused = !active?.realtime && active?.playbackId === id
          const player = realtimeSpeaking ? voice.open(caption, paused, true) : voice.open(caption, paused)
          slot.close = player.close
          slot.duck = player.duck
        } catch {
          current = undefined
          void stopped(Date.now(), caption.playbackId, 'cancelled')
        }
      }
    }
    if (!disposed && enabled && version === epoch) timer = setTimeout(() => void poll(version), 460)
  }

  function setEnabled(value: boolean) {
    if (enabled === value || disposed) return
    enabled = value
    ++epoch
    clearTimeout(timer)
    if (value) void poll(epoch)
    else {
      closeCurrent()
      const turn = epoch
      void (polling ?? Promise.resolve({})).then(() => {
        if (!enabled && epoch === turn) return trySend(post('subtitle-voice', { client, enabled: false }))
      })
    }
  }
  function onPref(event: Event) {
    setEnabled((event as CustomEvent<boolean>).detail === true)
  }
  eventTarget.addEventListener(REALTIME_VOICE_ACTIVITY, onRealtimeActivity)
  eventTarget.addEventListener(STT_PRESENTATION_EVENT, onFrame)
  eventTarget.addEventListener(SUBTITLE_VOICE_PREFERENCE, onPref)
  voice.events.addEventListener('ended', onEnded)
  if (enabled) void poll(epoch)

  return () => {
    if (disposed) return
    setEnabled(false)
    disposed = true
    clearTimeout(timer)
    if (active) finish(active, { kind: 'end', session: active.session, reason: 'cancelled', text: '' })
    eventTarget.removeEventListener(REALTIME_VOICE_ACTIVITY, onRealtimeActivity)
    eventTarget.removeEventListener(STT_PRESENTATION_EVENT, onFrame)
    eventTarget.removeEventListener(SUBTITLE_VOICE_PREFERENCE, onPref)
    voice.events.removeEventListener('ended', onEnded)
  }
}

export function installDesktopSubtitleLink(base: string): () => void {
  const url = new URL(base)
  if (url.protocol !== 'http:' || (url.hostname !== '127.0.0.1' && url.hostname !== '[::1]')) {
    throw new Error('Desktop audio requires the native loopback Core')
  }
  const post: Post = async (action, body) => {
    const result = await fetch(new URL('/api/core/overlay/presets/' + action, url), {
      method: 'POST', body: JSON.stringify(body), cache: 'no-store', keepalive: true,
      signal: AbortSignal.timeout(2000), headers: { 'Content-Type': 'application/json' },
    })
    return result.ok ? await result.json() : {}
  }
  const voice: Voice = {
    paused: setLinkedReplyListening,
    events: replyPlaybackEvents,
    open(caption, listening, ducked = false) {
      if (unlinkedReplyPlaybackActive()) throw new Error('The manually opened player keeps priority')
      let cancelled = false
      let unwatch: (() => void) | undefined
      const cancelNoAudio = () => {
        if (cancelled) return
        cancelled = true; unwatch?.()
        replyPlaybackEvents.dispatchEvent(new CustomEvent<ReplyPlaybackEnd>('ended', {
          detail: { playbackId: caption.playbackId, at: Date.now(), reason: 'cancelled' },
        }))
      }
      const player = new ReplyPlayback(() => { unwatch?.() })
      player.setListening(listening)
      player.setRealtimeCaptionDuck(ducked)
      unwatch = watch(() => player.state.mode, value => {
        if (value === 'ask' || value === 'error') {
          // Turning on captions is not consent to download another model.
          cancelNoAudio()
          player.close()
        }
      })
      void player.open(caption.text, false, caption.playbackId).catch(cancelNoAudio)
      return { close: () => { unwatch?.(); player.close() }, duck: value => player.setRealtimeCaptionDuck(value) }
    },
  }
  return connectDesktopSubtitles({ eventTarget: window, post, voice,
    client: crypto.randomUUID(), enabled: desktopSubtitlesSpeak() })
}
