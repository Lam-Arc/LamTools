
import { capturePcm, type PcmCapture } from '@/composer/dictationAudio'
import { preferredInstalledDictationPack, type DictationPack } from '@/composer/dictationPreferences'
import { DictationPresentation } from '@/composer/dictationPresentation'
import { uiLanguage } from '@/i18n'
import { splitNative } from '@/split/native'
import type { RealtimeModeController, RealtimeModeEvent, RealtimeModelSelection, RealtimeModeState } from '@/speech/realtimeModeController'
import { beginWindowsScreen, nextScreenSample, screenThumbnail, type NativeScreenSource } from './realtimeScreen'
import { visibleUnsentSpeech, type SpeechOffset, type SpeechPreview } from './realtimeSpeechPreview'

type SpeechEvent = { seq: number; turn: number } &
  ({ kind: 'stt_commit'; text: string } | { kind: 'stt_turn_end'; reason: 'pause' | 'stop' })
type ShortPause = { turn: number; audio_ms: number; quiet_ms: number }
type AlignedBreak = { turn: number; audio_ms: number; offset: number }
type SpeechNode = { turn: number; reason: 'aligned_pause' | 'turn_end'; offset: number;
  text: string; speaking: boolean; pause?: ShortPause; presentation?: DictationPresentation }
type GatedTurn = { stable: string; sent: number; pauses: Map<number, ShortPause> }
type DictationReply = {
  ready?: DictationPack[]; turns_ready?: boolean; busy?: boolean; issue?: string
  speaking?: boolean; text?: string; turn_done?: string; speech_events?: SpeechEvent[]; short_pause?: ShortPause; display_breaks?: number[]; aligned_breaks?: AlignedBreak[]
}
type LiveReply = {
  ok?: boolean; state?: string; watching?: boolean; reply?: string; replySeq?: number
  firstStableAt?: number; watchArmedAt?: number; watchRevision?: number; frameSeq?: number; frameCapturedAt?: number
  frameSentAt?: number; firstReplyAt?: number; lastReplyAt?: number; error?: string; detail?: string
  supportsShortPauses?: boolean; speechReceipt?: SpeechOffset
  source?: 'local' | 'opencode-go'; modelLabel?: string
}
type Frame = { frame: string; capturedAt: number }
type Run = {
  id: string; micId: string; abort: AbortController; requestedCore: boolean; core: boolean
  microphone?: PcmCapture; display?: MediaStream; video?: HTMLVideoElement; nativeScreen?: NativeScreenSource
  screenTimer?: number; statusTimer?: number; watchdog?: number; lastAudio: number
  audioQueue: Promise<void>; audioSeconds: number; audioSeq: number; lastSpeech: number
  lastSpeaking: boolean | undefined; speaking: boolean; presentation?: DictationPresentation
  presentationText: string; lastLoud: number; lastTranscript: string
  previewTurn: number; preview?: SpeechPreview; accepted?: SpeechOffset
  supportsShortPauses: boolean; speechQueue: SpeechNode[]; turnSpeech: Map<number, GatedTurn>
  sending: boolean; seq: number; frame?: Frame; watching: boolean; replySeq?: number
  armedAt?: number; watchRevision?: number; lastFrameAt: number; reportedFirstFrame: boolean
  reference?: Uint8Array; inputFailures: number
  visualEntrance?: Promise<void>
}

const bufferSize = 1600
const maxLongSide = 896
const maximumAudioDelay = 12
const timeout = 5500

function errorText(error: unknown) {
  if (error instanceof DOMException) {
    if (error.name === 'NotAllowedError') return '没有打开屏幕或麦克风权限。可以重新选择想共享的屏幕。'
    if (error.name === 'NotFoundError') return '没有找到可用的屏幕或麦克风。'
    if (error.name === 'InvalidStateError') return error.message.includes('麦克风会话') ? error.message : '请在 Sunday 正常窗口中直接点击「实时模式」后选择屏幕。'
    if (error.name === 'SecurityError') return '当前窗口不能打开屏幕共享。'
  }
  return error instanceof Error && error.message ? error.message : '实时模式已断开，请重新进入。'
}

function encodeSamples(samples: Int16Array) {
  const bytes = new Uint8Array(samples.buffer, samples.byteOffset, samples.byteLength)
  let chars = ''
  for (let i = 0; i < bytes.length; i += bufferSize)
    chars += String.fromCharCode(...bytes.subarray(i, i + bufferSize))
  return btoa(chars)
}

function selectedPack(ready: DictationPack[]) {
  return preferredInstalledDictationPack(ready)
}

export function desktopRealtimeController(apiBase: string): RealtimeModeController {
  const base = new URL(apiBase)
  if (base.protocol !== 'http:' || base.hostname !== '127.0.0.1') throw new Error('实时模式仅可使用 Sunday 本机服务')
  const endpoint = new URL('/api/core/realtime', base)
  const entranceEndpoint = new URL('/api/core/overlay/presets/realtime-intro', base)
  const nativeWindows = /Windows/i.test(navigator.userAgent)
  const enabled = (nativeWindows || typeof navigator.mediaDevices?.getDisplayMedia === 'function')
    && typeof navigator.mediaDevices?.getUserMedia === 'function'
    && typeof window.AudioContext === 'function'
    && typeof window.AudioWorkletNode === 'function'
  let view: RealtimeModeState = { phase: 'idle', enabled,
    disabledReason: enabled ? undefined : '当前系统不提供屏幕共享和本机麦克风。' }
  let active: Run | undefined, nextId = 0
  const listeners = new Set<(state: RealtimeModeState) => void>()
  const dictation = (request: object) => splitNative<DictationReply>('native_dictation', { request })
  function update(patch: Partial<RealtimeModeState>) {
    view = { ...view, ...patch }
    for (const fn of listeners) fn(view)
  }
  function announce(kind: RealtimeModeEvent['kind'], label: string, at = Date.now()) {
    const event: RealtimeModeEvent = { id: String(++nextId), kind, label, at }
    update({ timeline: [...(view.timeline ?? []).slice(-14), event] })
  }
  async function local(action: 'start' | 'input' | 'status' | 'stop', r: Run, payload: object = {}) {
    const signals = [AbortSignal.timeout(timeout)]
    if (action !== 'stop') signals.push(r.abort.signal)
    const resp = await fetch(endpoint, {
      method: 'POST', cache: 'no-store', keepalive: action === 'stop', redirect: 'error',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ action, id: r.id, ...payload }), signal: AbortSignal.any(signals),
    })
    const data: LiveReply = await resp.json().catch(() => ({}))
    if (!resp.ok || data.ok === false)
      throw new Error(data.error || data.detail || '本机实时模式不可用。先在本地模型页启动支持视觉的 Tide。')
    return data
  }
  function entrance(r: Run, kind: 'start' | 'ready' | 'cancel') {
    if (!nativeWindows) return
    const body = JSON.stringify({ kind, session: r.id, ...(kind === 'cancel' ? {} : {locale: uiLanguage.value}) })
    // Preserve visual ordering without putting a request or animation on the audio path.
    r.visualEntrance = (r.visualEntrance ?? Promise.resolve()).then(async () => {
      if (kind === 'ready' && active !== r) return
      await fetch(entranceEndpoint, {method:'POST', body, headers:{'content-type':'application/json'},
        cache:'no-store', keepalive:kind === 'cancel', redirect:'error', signal:AbortSignal.timeout(1200)})
    }).catch(() => undefined)
  }
  function stopMedia(r: Run) {
    r.abort.abort()
    clearInterval(r.screenTimer); clearInterval(r.statusTimer); clearInterval(r.watchdog)
    r.presentation?.end('cancelled')
    r.presentation = undefined
    for (const t of r.display?.getTracks() ?? []) t.stop()
    r.video?.pause()
    if (r.video) { r.video.srcObject = null; r.video.remove() }
    void r.microphone?.stop().catch(() => {})
    void r.nativeScreen?.stop().catch(() => {})
    r.reference = undefined; r.frame = undefined; r.presentationText = ''; r.lastTranscript = ''
    r.speechQueue = []; r.turnSpeech.clear(); r.preview = undefined
    void dictation({ kind: 'abort', id: r.micId }).catch(() => {})
  }
  async function stop(reason?: string) {
    const r = active
    if (!r) return
    active = undefined
    entrance(r, 'cancel')
    stopMedia(r)
    update({ phase: reason ? 'error' : 'stopping', status: undefined, error: reason })
    if (r.requestedCore) await local('stop', r).catch(() => {})
    if (!active && !reason) update({ phase: 'idle', status: undefined, source: undefined, modelLabel: undefined })
  }
  function fail(r: Run, error: unknown) {
    if (active !== r || r.abort.signal.aborted) return
    void stop(errorText(error))
  }
  function observeStatus(r: Run, d: LiveReply) {
    if (active !== r) return
    if (d.state === 'stopped') {
      fail(r, Error(d.error || '实时会话已经结束，请重开。'))
      return
    }
    const watching = d.watching === true
    if (watching && (!r.watching || (d.watchRevision !== undefined && d.watchRevision !== r.watchRevision))) {
      // Static screens still need a fresh frame when the user asks us to watch.
      // Keep the normal one-pending-frame and motion thresholds after this sample.
      r.reference = undefined
    }
    r.watchRevision = d.watchRevision
    r.watching = watching
    if (d.firstStableAt && !r.lastFrameAt) update({ status: '收到语音，正在等共享画面' })
    if (d.watchArmedAt && r.armedAt !== d.watchArmedAt) {
      r.armedAt = d.watchArmedAt
      update({ status: '听懂了，正在观察共享画面' })
      announce('understood', '已建立观察任务', d.watchArmedAt)
    }
    if (d.reply && r.replySeq !== d.replySeq) {
      r.replySeq = d.replySeq
      update({ status: '已在桌面回应，仍可继续说话' })
      announce('respond', '已发出桌面字幕', d.lastReplyAt ?? d.firstReplyAt)
    } else if (view.status === '已在桌面回应，仍可继续说话' && r.watching) {
      update({ status: '继续观察共享画面' })
    }
  }
  function drain(r: Run) {
    if (active !== r || !r.core || r.sending ||
        !(r.speechQueue.length || r.frame || r.speaking !== r.lastSpeaking)) return
    const node = r.speechQueue.shift(), frame = r.frame
    const speaking = node?.speaking ?? r.speaking
    const previousSpeaking = r.lastSpeaking
    r.frame = undefined
    r.lastSpeaking = speaking
    r.sending = true
    // Keep exactly one pending frame and never reorder stable speech behind media.
    // A strict sequence plus at most one input in flight disambiguates retries.
    const speech = node ? {
      text: node.text,
      speechNode: { turn: node.turn, reason: node.reason, offset: node.offset,
        ...(node.pause ? { audio_ms: node.pause.audio_ms } : {}) },
      ...(node.pause && r.supportsShortPauses ? { shortPauses: [node.pause] } : {}),
    } : {}
    void local('input', r, { seq: ++r.seq, ...speech, ...frame, speaking })
      .then(data => {
        r.inputFailures = 0
        if (active === r && node && data.speechReceipt?.turn === node.turn && data.speechReceipt.offset === node.offset) {
          r.accepted = data.speechReceipt
          // This is Core receiving the committed text, not a promise of a model response.
          const sameTurn = r.preview?.turn === node.turn ? r.preview : undefined
          const mark = sameTurn && r.previewTurn === node.turn ? r.presentation ?? node.presentation : node.presentation
          mark?.submitted(node.text, visibleUnsentSpeech(sameTurn, r.accepted))
        }
        observeStatus(r, data)
      }).catch(error => {
        if (active !== r) return
        // If we lost a response after acceptance, replaying confirmed words would
        // duplicate the instruction. Fail visibly on audio loss; discard old pixels.
        if (node || ++r.inputFailures >= 3) fail(r, error)
        else { r.lastSpeaking = previousSpeaking }
      }).finally(() => {
        r.sending = false
        if (active === r) drain(r)
      })
  }
  // user:“或者依旧使用一个空格 停顿采用别的不可见标识，你自行选择”+
  // (一个普通空格只用于呈现；请求正文和听写落盘不添加字符。)
  function endListeningPreview(r: Run, final?: string, expired = false) {
    if (!r.presentation) return
    const pending = visibleUnsentSpeech(r.preview, r.accepted)
    if (!final && !expired && pending) return
    const raw = (final || r.lastTranscript || r.presentationText).trim()
    r.presentation.end(raw ? 'completed' : 'cancelled', pending)
    r.presentation = undefined
    r.presentationText = ''; r.lastTranscript = ''
  }
  function setSpeaking(r: Run, speaking: boolean, final?: string) {
    if (speaking === r.speaking) {
      if (!speaking && final) endListeningPreview(r, final)
      return
    }
    r.speaking = speaking
    if (speaking && !r.presentation) {
      r.presentation = new DictationPresentation(crypto.randomUUID().replaceAll('-', ''), 'realtime')
      r.presentationText = ''
      if (r.preview?.turn !== r.previewTurn) r.preview = undefined
      r.presentation.start()
    } else if (!speaking) {
      // The speech flag still turns off on the old clock. Keep visible pending
      // words until the recognizer actually seals the turn, not just a breath.
      endListeningPreview(r, final)
    }
    drain(r)
  }
  function turnFor(r: Run, id: number) {
    let turn = r.turnSpeech.get(id)
    if (!turn) {
      turn = { stable: '', sent: 0, pauses: new Map() }
      r.turnSpeech.set(id, turn)
    }
    if (r.turnSpeech.size > 8) throw Error('Unsealed speech turn queue is full')
    return turn
  }
  const contents = /[\p{L}\p{N}]/u
  function enqueueSpeech(r: Run, id: number, turn: GatedTurn, offset: number, pause?: ShortPause) {
    const chars = Array.from(turn.stable)
    if (!Number.isSafeInteger(offset) || offset <= turn.sent || offset > chars.length) return false
    const text = chars.slice(turn.sent, offset).join('')
    if (!contents.test(text)) return false
    if (text.length > 1400 || r.speechQueue.length >= 32) throw Error('Stable speech queue is full')
    turn.sent = offset
    r.speechQueue.push({turn: id, reason: pause ? 'aligned_pause' : 'turn_end', offset,
      text, speaking: !!pause, presentation: r.presentation, ...(pause ? {pause} : {})})
    return true
  }
  function onPcm(r: Run, samples: Int16Array, rate: number) {
    if (active !== r || r.abort.signal.aborted || !samples.length) return
    r.lastAudio = performance.now()
    let energy = 0
    for (const s of samples) energy += (s / 32768) ** 2
    if (Math.sqrt(energy / samples.length) > .012) {
      r.lastLoud = r.lastAudio
      setSpeaking(r, true)
    }
    r.presentation?.audio(samples)
    r.audioSeconds += samples.length / rate
    if (r.audioSeconds > maximumAudioDelay) {
      fail(r, Error('本机听写跟不上实时输入。已停止麦克风和屏幕共享。'))
      return
    }
    r.audioQueue = r.audioQueue.then(async () => {
      if (active !== r) return
      const reply = await dictation({ kind: 'feed', id: r.micId, seq: r.audioSeq++, rate, pcm: encodeSamples(samples) })
      r.audioSeconds -= samples.length / rate
      if (active !== r) return
      if (reply.issue) throw Error('本机听写中断：' + reply.issue)
      const endings: SpeechEvent[] = []
      for (const event of reply.speech_events ?? []) {
        if (event.seq <= r.lastSpeech) continue
        r.lastSpeech = event.seq
        if (event.kind === 'stt_commit' && event.text) {
          if (!r.presentationText) announce('listen', 'Received stable speech')
          r.presentationText += event.text
          r.previewTurn = Math.max(r.previewTurn, event.turn)
          const turn = turnFor(r, event.turn)
          turn.stable += event.text
          if (turn.stable.length > 16000) throw Error('Speech turn is too long')
        } else if (event.kind === 'stt_turn_end') {
          endings.push(event)
        }
      }
      const previewTurn = endings.at(-1)?.turn ?? r.previewTurn
      const stable = r.turnSpeech.get(previewTurn)?.stable ?? ''
      const draft = (endings.length ? reply.turn_done : reply.text) || stable
      if (draft) r.preview = { turn: previewTurn, raw: draft.startsWith(stable) ? draft : stable,
        breaks: reply.display_breaks ?? [] }
      r.presentation?.transcript(visibleUnsentSpeech(r.preview, r.accepted))
      const pause = reply.short_pause
      if (pause) turnFor(r, pause.turn).pauses.set(pause.audio_ms, pause)
      for (const aligned of [...(reply.aligned_breaks ?? [])].sort((a,b) =>
        a.turn - b.turn || a.audio_ms - b.audio_ms)) {
        const turn = r.turnSpeech.get(aligned.turn)
        const marker = turn?.pauses.get(aligned.audio_ms)
        // A sent marker is removed; duplicate alignment events cannot dispatch again.
        if (turn && marker && enqueueSpeech(r, aligned.turn, turn, aligned.offset, marker))
          turn.pauses.delete(aligned.audio_ms)
      }
      for (const end of endings) {
        const turn = r.turnSpeech.get(end.turn)
        if (turn) enqueueSpeech(r, end.turn, turn, Array.from(turn.stable).length)
        r.turnSpeech.delete(end.turn)
        setSpeaking(r, false, reply.turn_done)
        r.previewTurn = Math.max(r.previewTurn, end.turn + 1)
      }
      drain(r)
      if (reply.speaking === true) setSpeaking(r, true)
      else if (r.lastAudio - r.lastLoud > 750) {
        setSpeaking(r, false, reply.turn_done)
        if (r.lastAudio - r.lastLoud > 3300) endListeningPreview(r, reply.turn_done, true)
      }
      r.lastTranscript = reply.text ?? r.lastTranscript
      if (r.presentation && r.preview?.turn === r.previewTurn)
        r.presentation.transcript(visibleUnsentSpeech(r.preview, r.accepted))
    }).catch(error => fail(r, error))
  }
  function publishScreenFrame(r: Run, canvas: HTMLCanvasElement, capturedAt: number) {
    const frame = canvas.toDataURL('image/jpeg', .73).split(',', 2)[1]
    if (!frame || frame.length > 500_000) throw Error('无法编码共享画面。')
    r.frame = { frame, capturedAt }
    if (!r.reportedFirstFrame) {
      r.reportedFirstFrame = true
      announce('screen', '已收到整个屏幕的第一帧', capturedAt)
    }
    drain(r)
  }

  // user:不需要这些，进入实时模式直接共享屏幕，不是共享窗口
  // Use a tiny native sample for change detection. Only take/encode a model
  // frame when one can be sent. Never stack capture calls if the desktop is busy.
  function attachNativeScreen(r: Run, source: NativeScreenSource) {
    const canvas = document.createElement('canvas')
    const paint = canvas.getContext('2d', { alpha: false })
    if (!paint) throw Error('当前系统无法读取共享画面。')
    let sampling = false
    const tick = async () => {
      if (active !== r || !r.core || r.abort.signal.aborted || sampling) return
      sampling = true
      try {
        const thumbnail = screenThumbnail((await source.capture(true)).rgba)
        if (active !== r || r.abort.signal.aborted) return
        const sampledAt = Date.now()
        if (!nextScreenSample(r.reference, thumbnail, sampledAt - r.lastFrameAt, r.watching)) return
        const capturedAt = Date.now()
        const pixels = await source.capture(false)
        if (active !== r || r.abort.signal.aborted) return
        r.reference = thumbnail; r.lastFrameAt = capturedAt
        if (canvas.width !== pixels.width) canvas.width = pixels.width
        if (canvas.height !== pixels.height) canvas.height = pixels.height
        paint.putImageData(new ImageData(pixels.rgba, pixels.width, pixels.height), 0, 0)
        publishScreenFrame(r, canvas, capturedAt)
      } catch (error) { fail(r, error) }
      finally { sampling = false }
    }
    r.screenTimer = window.setInterval(() => void tick(), 260)
    void tick()
  }

  function attachScreen(r: Run, stream: MediaStream) {
    const track = stream.getVideoTracks()[0]
    if (!track || track.readyState === 'ended') throw Error('没有可读取的共享屏幕。')
    track.addEventListener('ended', () => fail(r, Error('屏幕共享已停止。')), { once: true })
    const video = r.video = document.createElement('video')
    video.muted = true; video.playsInline = true; video.srcObject = stream
    video.setAttribute('aria-hidden', 'true')
    // Keep the video composited enough to update frames even with no on-screen preview.
    Object.assign(video.style, { position: 'fixed', width: '1px', height: '1px', left: '0', bottom: '0',
      opacity: '0.001', pointerEvents: 'none' })
    document.body.appendChild(video)
    void video.play().catch(error => fail(r, error))
    const small = document.createElement('canvas')
    small.width = 48; small.height = 27
    const sample = small.getContext('2d', { willReadFrequently: true })
    const canvas = document.createElement('canvas')
    const paint = canvas.getContext('2d', { alpha: false })
    if (!sample || !paint) throw Error('当前系统不能读取共享画面。')
    const started = Date.now()
    r.screenTimer = window.setInterval(() => {
      if (active !== r || !r.core || r.abort.signal.aborted) return
      if (video.readyState < 2 || !video.videoWidth || !video.videoHeight) {
        if (!r.reportedFirstFrame && Date.now() - started > 11000) fail(r, Error('共享屏幕没有传出图像。'))
        return
      }
      try {
        sample.drawImage(video, 0, 0, small.width, small.height)
        const thumbnail = screenThumbnail(sample.getImageData(0, 0, small.width, small.height).data)
        const capturedAt = Date.now()
        if (!nextScreenSample(r.reference, thumbnail, capturedAt - r.lastFrameAt, r.watching)) return
        r.reference = thumbnail; r.lastFrameAt = capturedAt
        const scale = Math.min(1, maxLongSide / Math.max(video.videoWidth, video.videoHeight))
        const width = Math.round(video.videoWidth * scale), height = Math.round(video.videoHeight * scale)
        if (canvas.width !== width) canvas.width = width
        if (canvas.height !== height) canvas.height = height
        paint.drawImage(video, 0, 0, width, height)
        publishScreenFrame(r, canvas, capturedAt)
      } catch (error) { fail(r, error) }
    }, 260)
  }
  async function start(selection: RealtimeModelSelection) {
    if (!enabled || active || view.phase === 'stopping') return
    if (!selection?.id) throw Error('请在普通模型选择器中选择支持图像的模型。')
    const r: Run = {
      id: crypto.randomUUID().replaceAll('-', ''), micId: crypto.randomUUID().replaceAll('-', ''),
      abort: new AbortController(), requestedCore: false, core: false, lastAudio: performance.now(),
      audioQueue: Promise.resolve(), audioSeconds: 0, audioSeq: 0, lastSpeech: -1,
      speaking: false, presentationText: '', lastLoud: 0, lastTranscript: '', previewTurn: 0,
      speechQueue: [], turnSpeech: new Map(), supportsShortPauses: false,
      lastSpeaking: false, sending: false, seq: 0, watching: false,
      lastFrameAt: 0, reportedFirstFrame: false, inputFailures: 0,
    }
    active = r
    entrance(r, 'start')
    update({ phase: 'starting', error: undefined, timeline: [], micMuted: false, modelLabel: selection.label,
      status: nativeWindows ? '正在启动本地整屏共享' : '请在系统弹窗选择整个屏幕' })
    try {
      let stream: MediaStream | undefined
      if (nativeWindows) {
        const monitor = await beginWindowsScreen(r.id, splitNative)
        if (active !== r) { await monitor.stop().catch(() => {}); return }
        r.nativeScreen = monitor
      } else {
        // For platforms whose OS requires the chooser, invoke in the trusted
        // click and accept only an entire display, never a window or tab.
        stream = await navigator.mediaDevices.getDisplayMedia({
          video: { displaySurface: 'monitor', frameRate: { ideal: 8, max: 12 } }, audio: false,
        })
        if (active !== r || stream.getVideoTracks()[0]?.getSettings().displaySurface !== 'monitor') {
          for (const track of stream.getTracks()) track.stop()
          if (active !== r) return
          throw Error('实时模式需要共享整个屏幕，请重新进入并选择屏幕。')
        }
        r.display = stream
      }
      const provider = selection.label
      update({ status: `正在连接 ${provider}` })
      r.requestedCore = true
      const [asr, initial] = await Promise.all([
        dictation({ kind: 'status' }), local('start', r, { modelRecord: selection.id, ...(r.nativeScreen ? { monitor: r.nativeScreen.monitor } : {}) }),
      ])
      if (active === r) update({ source: initial.source, modelLabel: initial.modelLabel || selection.label })
      if (active !== r) return
      r.core = true
      r.supportsShortPauses = initial.supportsShortPauses === true
      let statusPending = false, statusMisses = 0
      r.statusTimer = window.setInterval(async () => {
        if (active !== r || statusPending) return
        statusPending = true
        try { observeStatus(r, await local('status', r)); statusMisses = 0 }
        catch (e) { if (++statusMisses >= 3) fail(r, e) }
        finally { statusPending = false }
      }, 340)
      const pack = selectedPack(asr.ready ?? [])
      if (!pack || !asr.turns_ready) throw Error('先在设置 → 语音中安装离线识别与连续语音。')
      if (r.nativeScreen) attachNativeScreen(r, r.nativeScreen)
      else if (stream) attachScreen(r, stream)
      else throw Error('无法打开共享屏幕。')
      update({ status: '正在准备本机语音识别。显示麦克风已连接后就能说话。' })
      // BEGIN can spend up to 30 s loading and validating cold offline assets.
      // Do not start the microphone's 160 ms producer while that queue cannot drain.
      const d = await dictation({ kind: 'begin', id: r.micId, pack, turns: true })
      if (active !== r) return
      if (d.issue) throw Error('无法启动本机听写：' + d.issue)
      update({ status: '正在连接麦克风。如系统询问，请回到 Sunday 允许。' })
      r.microphone = await capturePcm((pcm, rate) => onPcm(r, pcm, rate),
        () => fail(r, Error('麦克风已中断，已经退出实时模式。')), r.abort.signal)
      if (active !== r) { await r.microphone?.stop(); return }
      r.lastAudio = performance.now()
      announce('listen', '本机麦克风已连接')
      update({ phase: 'active', status: '听得到，也看得到共享画面' })
      entrance(r, 'ready')
      r.watchdog = window.setInterval(() => {
        if (active === r && performance.now() - r.lastAudio > 5000)
          fail(r, Error('麦克风未继续送入音频，实时模式已停止。'))
      }, 800)
    } catch (error) { fail(r, error) }
  }
  window.addEventListener('pagehide', () => void stop(), { once: true })
  async function modelOptions(ids: readonly string[]): Promise<RealtimeModelSelection[]> {
    const models: RealtimeModelSelection[] = []
    const keys = [...new Set(ids)].filter(id => id && id.length <= 180 && id === id.trim())
    for (let offset = 0; offset < keys.length; offset += 100) {
      const reply = await fetch(endpoint, {
        method: 'POST', cache: 'no-store', redirect: 'error', signal: AbortSignal.timeout(5000),
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ action: 'model_options', id: crypto.randomUUID().replaceAll('-', ''), modelRecords: keys.slice(offset, offset+100) }),
      })
      if (!reply.ok) throw Error('Could not load realtime model choices')
      const result = await reply.json()
      if (!Array.isArray(result.models)) throw Error('Invalid realtime model choices')
      models.push(...result.models.filter((model: RealtimeModelSelection) => nativeWindows || model.external === false))
    }
    return models
  }
  return { getState: () => view, modelOptions,
    subscribe: fn => { listeners.add(fn); return () => { listeners.delete(fn) } },
    start, stop: () => stop(),
    setMicMuted(muted) {
      if (!active?.microphone || view.phase !== 'active' || view.micMuted === muted) return
      active.microphone.setMuted(muted)
      update({ micMuted: muted })
    },
  }
}
