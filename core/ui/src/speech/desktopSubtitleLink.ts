
import { watch } from 'vue'
import { REALTIME_VOICE_ACTIVITY } from './realtimeVoiceDuck'
import { desktopSubtitlesSpeak, SUBTITLE_VOICE_PREFERENCE } from './subtitleVoicePreference'
import { ReplyPlayback, replyPlaybackEvents, setLinkedReplyListening, unlinkedReplyPlaybackActive,
  type RealtimeAudioProgress, type RealtimeVoiceReply, type ReplyPlaybackEnd } from './replyPlayback'
import { STT_PRESENTATION_EVENT, type STTPresentationDetail as DictationFrame } from '@/composer/dictationPresentation'

type Caption = { playbackId: string; text: string }
type RealtimeFeed = { generation: number; stopped: boolean; items: RealtimeVoiceReply[] }
type Result = { accepted?: boolean; playbackId?: string | null; caption?: Caption | null; realtime?: RealtimeFeed }
type RealtimePlayer = { update(items: RealtimeVoiceReply[]): void; close(): void; duck(value: boolean): void }
type RealtimeSlot = { generation: number; player?: RealtimePlayer;
  receipts: RealtimeAudioProgress[]; flushing: boolean; lastCue?: string }
type Post = (action: 'subtitle-listening' | 'subtitle-playback' | 'subtitle-voice', body: object) => Promise<Result>
type Voice = {
  paused(id: string, listening: boolean): boolean
  open(caption: Caption, paused: boolean, ducked?: boolean): { close: () => void; duck?: (value: boolean) => void }
  ordered?(items: RealtimeVoiceReply[], progress: (event: RealtimeAudioProgress) => void,
    ducked: boolean, lost: () => void): RealtimePlayer | undefined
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
  terminal: Promise<void>
  settleTerminal: () => void
  watchdog?: ReturnType<typeof setTimeout>
}

const trySend = (task: Promise<Result>): Promise<Result> => task.catch(() => ({}))
const playable = /^[A-Za-z0-9_-]{1,96}$/

export function connectDesktopSubtitles({ eventTarget, post, voice, client, enabled: initial }: {
  eventTarget: EventTarget; post: Post; voice: Voice; client: string; enabled: boolean
}) {
  let active: Listen | undefined, retiring: Listen | undefined, closing: Listen | undefined
  let current: { id: string; close: () => void; duck?: (value: boolean) => void } | undefined
  let ordered: RealtimeSlot | undefined
  let retryAudioAt = 0
  let realtimeSpeaking = false
  const onRealtimeActivity = (event: Event) => {
    realtimeSpeaking = (event as CustomEvent<boolean>).detail === true
    current?.duck?.(realtimeSpeaking)
    ordered?.player?.duck(realtimeSpeaking)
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

  function closeOrdered() {
    const slot = ordered
    ordered = undefined
    slot?.player?.close()
  }

  async function flushAudioProgress(slot: RealtimeSlot) {
    if (slot.flushing) return
    slot.flushing = true
    try {
      while (ordered === slot && slot.receipts.length) {
        const progress = slot.receipts[0]
        const result = await trySend(post('subtitle-playback', { client,
          generation: slot.generation, ...progress }))
        if (typeof result.accepted !== 'boolean') return // Retry on the next normal lease poll.
        slot.receipts.shift()
      }
    } finally {
      slot.flushing = false
    }
  }

  function feedRealtime(state: RealtimeFeed) {
    if (ordered && (ordered.generation !== state.generation || state.stopped || !state.items.length)) {
      closeOrdered()
      retryAudioAt = 0
    }
    if (state.stopped || !state.items.length) return
    if (ordered) {
      ordered.player?.update(state.items)
      void flushAudioProgress(ordered)
      return
    }
    if (!voice.ordered || Date.now() < retryAudioAt) return
    if (current) closeCurrent()
    const slot: RealtimeSlot = { generation: state.generation, receipts: [], flushing: false }
    ordered = slot
    const lost = () => {
      if (ordered !== slot) return
      closeOrdered()
      retryAudioAt = Date.now() + 2000
      if (slot.lastCue) void trySend(post('subtitle-playback', { action: 'detached', client,
        generation: slot.generation, playbackId: slot.lastCue, at: Date.now() }))
    }
    slot.player = voice.ordered(state.items, progress => {
      if (ordered !== slot) return
      if (progress.action === 'cue') slot.lastCue = progress.playbackId
      slot.receipts.push(progress)
      void flushAudioProgress(slot)
    }, realtimeSpeaking, lost)
    if (!slot.player) lost()
  }

  function drain(row: Listen): void {
    if (row.sending || !row.accepted) return
    const next = row.submissions.shift() ?? (row.endSent ? undefined : row.end ?? row.latest)
    if (!next) {
      if (row.endSent) row.settleTerminal()
      return
    }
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
    // Confirmed words survive a cancelled draft. Never forward its withdrawn preview.
    if (data.reason === 'cancelled') {
      row.latest = undefined
      row.submissions = row.submissions.map(sent => ({ ...sent, text: '' }))
    }
    clearTimeout(row.watchdog)
    if (!row.realtime && row.playbackId) voice.paused(row.playbackId, false)
    if (active === row) active = undefined
    if (row.realtime && data.reason === 'completed') retiring = row
    closing = row
    if (row.accepted) drain(row)
    else void row.started.then(() => { if (!row.accepted) row.settleTerminal() })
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
      const previous = closing ?? (retiring?.sending ? retiring : undefined)
      retiring = undefined
      let resolveTerminal!: () => void
      const terminal = new Promise<void>(resolve => { resolveTerminal = resolve })
      const row: Listen = {
        session: frame.session, accepted: false, realtime: frame.source === 'realtime', submissions: [],
        terminal, started: Promise.resolve(),
        settleTerminal: () => {
          resolveTerminal()
          if (closing === row) closing = undefined
        },
      }
      active = row
      armWatchdog(row)
      const start = () => trySend(post('subtitle-listening', { kind: 'start', session: row.session,
        ...(row.realtime ? { source: 'realtime' } : {}) }))
      row.started = (async () => {
        // user:“朋友插话时，它知道那是朋友”+(按顺序释放实时字幕，保留夹在两句之间的已确认回执。)
        const orderedStart = row.realtime && previous?.realtime
        if (previous && orderedStart) {
          await previous.terminal
          // A late Core receipt can arrive after the terminal frame was acknowledged.
          while (previous.sending) await previous.sending
          if (disposed || (active !== row && retiring !== row && !row.submissions.length)) return
        }
        let result = await start()
        // Non-realtime bindings retain the existing fast path and one retry.
        if (!orderedStart && result.accepted === false && previous) {
          await previous.terminal
          if (!disposed && (active === row || retiring === row)) result = await start()
        }
        row.accepted = result.accepted === true
        row.playbackId = typeof result.playbackId === 'string' && playable.test(result.playbackId) ? result.playbackId : null
        if (active === row && !row.realtime && !row.end && row.accepted && row.playbackId) voice.paused(row.playbackId, true)
        drain(row)
      })()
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
    if (result.realtime) feedRealtime(result.realtime)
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
      closeOrdered()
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
    ordered(items, progress, ducked, lost) {
      if (unlinkedReplyPlaybackActive()) return
      let unwatch: (() => void) | undefined
      const player = new ReplyPlayback(() => { unwatch?.(); lost() })
      player.setRealtimeCaptionDuck(ducked)
      unwatch = watch(() => player.state.mode, value => {
        if (value === 'ask' || value === 'error') player.close()
      })
      void player.openRealtime(items, progress).catch(() => player.close())
      return { update: rows => player.updateRealtime(rows),
        close: () => { unwatch?.(); player.close() },
        duck: value => player.setRealtimeCaptionDuck(value) }
    },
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
