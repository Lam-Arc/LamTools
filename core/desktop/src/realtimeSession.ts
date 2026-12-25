import { speechLabel as speechSettingLabel } from '@/composer/dictationSettingsLabels'

import { capturePcm, type PcmCapture } from '@/composer/dictationAudio'
import { DICTATION_MODULE } from '@/composer/dictationPreferences'
import { DictationPresentation } from '@/composer/dictationPresentation'
import { t, uiLanguage } from '@/i18n'
import { splitNative } from '@/split/native'
import type { RealtimeModeController, RealtimeModeEvent, RealtimeModelSelection, RealtimeModeState } from '@/speech/realtimeModeController'
import { nextScreenSample, screenThumbnail } from './realtimeScreen'
import { visibleUnsentSpeech, type SpeechOffset, type SpeechPreview } from './realtimeSpeechPreview'
import { REALTIME_VOICE_ACTIVITY } from '@/speech/realtimeVoiceDuck'

type SpeechEvent = { seq: number; turn: number } &
  ({ kind: 'stt_commit'; text: string } | { kind: 'stt_turn_end'; reason: 'pause' | 'stop' })
const realtimeBoundarySource = 'stt_native_punctuation'
type SpeechNode = { turn: number; offset: number; text: string; presentation?: DictationPresentation }
type GatedTurn = { stable: string }
type PcmChunk = { samples: Int16Array; rate: number }
type DictationReply = {
  issue?: string
  replies?: DictationReply[]; transcript_issue?: string
  speaking?: boolean; text?: string; turn_done?: string; speech_events?: SpeechEvent[]
  display_breaks?: number[]
}
type LiveReply = {
  ok?: boolean; state?: string; reply?: string; replySeq?: number
  firstFrameReceivedAt?: number; firstReplyAt?: number; lastReplyAt?: number; error?: string; detail?: string
  supportsIndependentFrames?: boolean; speechReceipt?: SpeechOffset; speechStopped?: boolean
  source?: 'local' | 'opencode-go'; modelLabel?: string
}
type Frame = { frame: string; capturedAt: number }
type Run = {
  id: string; micId: string; abort: AbortController; requestedCore: boolean; core: boolean
  requestedSpeech?: boolean; microphone?: PcmCapture; display?: MediaStream; video?: HTMLVideoElement
  screenTimer?: number; statusTimer?: number; watchdog?: number; firstScreenTimer?: number; lastAudio: number
  audioQueue: PcmChunk[]; audioSending: boolean; audioSeconds: number; audioSeq: number; lastSpeech: number
  micClosing: boolean; micFinished: boolean; micFailed: boolean; transcriptWarning: boolean
  lastSpeaking: boolean | undefined; speaking: boolean; presentation?: DictationPresentation
  presentationText: string; lastLoud: number; lastTranscript: string
  voiceDucked?: boolean
  previewTurn: number; preview?: SpeechPreview; accepted?: SpeechOffset
  speechQueue: SpeechNode[]; turnSpeech: Map<number, GatedTurn>
  supportsIndependentFrames?: boolean; frameSending?: boolean; frameSeq?: number; frameFailures?: number
  sending: boolean; seq: number; frame?: Frame; replySeq?: number
  lastFrameAt: number
  reference?: Uint8Array; inputFailures: number
  micHasPcm: boolean; screenAccepted: boolean
}

const bufferSize = 1600
const maxLongSide = 896
const maximumAudioDelay = 12
const nativePcmSamples = 32768 // existing 65,536-byte native PCM payload
const timeout = 5500
const firstScreenTimeout = 11000
const transcriptWarning = '文字记录写入失败，不影响实时操作。'

function errorText(error: unknown) {
  if (error instanceof DOMException) {
    if (error.name === 'TimeoutError') return '等待系统响应超时，未能确认操作结果。'
    if (error.name === 'AbortError') return '操作已取消。'
    if (error.name === 'NotAllowedError') return '没有打开屏幕或麦克风权限。可以重新选择想共享的屏幕。'
    if (error.name === 'NotFoundError') return '没有找到可用的屏幕或麦克风。'
    if (error.name === 'InvalidStateError') return error.message.includes('麦克风会话') ? error.message : '请在 Sunday 正常窗口中直接点击「实时模式」后选择屏幕。'
    if (error.name === 'SecurityError') return '当前窗口不能打开屏幕共享。'
  }
  // Tauri IPC rejects with a string, not necessarily an Error instance.
  if (typeof error === 'string' && error.trim()) return error.trim()
  return error instanceof Error && error.message ? error.message : '实时模式已断开，请重新进入。'
}

function dictationIssue(issue: string, starting = false) {
  switch (issue) {
    case 'missing': return speechSettingLabel('installInSettings')
    case 'turns_missing': return speechSettingLabel('continuousUnavailable')
    case 'timeout': return starting ? '语音识别引擎启动等待超时。' : '语音识别引擎未及时返回识别结果。'
    case 'integrity': return '语音识别组件完整性校验失败，请在设置中检查组件。'
    case 'engine': return '语音识别引擎运行异常，请重新启动语音识别。'
    case 'busy': return '语音识别组件正在安装或更新，请稍后重试。'
    case 'stale': return '语音识别会话已经失效，请重新进入实时模式。'
    case 'invalid': return '语音识别请求或音频数据无效。'
    default: return '语音识别失败：' + issue
  }
}

function encodeSamples(samples: Int16Array) {
  const bytes = new Uint8Array(samples.buffer, samples.byteOffset, samples.byteLength)
  let chars = ''
  for (let i = 0; i < bytes.length; i += bufferSize)
    chars += String.fromCharCode(...bytes.subarray(i, i + bufferSize))
  return btoa(chars)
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
  let visualEntrance = Promise.resolve(), speechLifecycle = Promise.resolve()
  const listeners = new Set<(state: RealtimeModeState) => void>()
  const dictation = (request: object) => splitNative<DictationReply>('native_dictation', { request })
  // The worker owns a single stream. Keep startup and retirement ordered across UI runs,
  // without blocking screen capture or the user-facing stop while cold startup is pending.
  function speechOperation(action: () => Promise<void>) {
    const job = speechLifecycle.then(action)
    speechLifecycle = job.catch(() => {})
    return job
  }
  function update(patch: Partial<RealtimeModeState>) {
    view = { ...view, ...patch }
    for (const fn of listeners) fn(view)
  }
  function announce(kind: RealtimeModeEvent['kind'], label: string, at = Date.now()) {
    const event: RealtimeModeEvent = { id: String(++nextId), kind, label, at }
    update({ timeline: [...(view.timeline ?? []).slice(-14), event] })
  }
  const actionLabels = {
    start: '建立实时会话', input: '发送实时输入', status: '读取实时会话状态',
    stop: '结束实时会话', frame: '上传共享画面', speech: '控制语音播报',
    model_options: '读取实时模式模型',
  } as const
  type LocalAction = keyof typeof actionLabels
  async function request(action: LocalAction, id: string, payload: object, waitMs: number, cancel?: AbortSignal) {
    const deadline = AbortSignal.timeout(waitMs)
    const signal = cancel ? AbortSignal.any([deadline, cancel]) : deadline
    const label = actionLabels[action]
    try {
      const resp = await fetch(endpoint, {
        method: 'POST', cache: 'no-store', keepalive: action === 'stop', redirect: 'error',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ action, id, ...payload }), signal,
      })
      let data: LiveReply & { models?: RealtimeModelSelection[] }
      try {
        data = await resp.json()
      } catch (error) {
        if (signal.aborted) throw error
        if (!resp.ok) throw Error(`${label}失败：本机服务返回 HTTP ${resp.status}，未提供错误详情。`)
        throw Error(`${label}失败：本机服务返回无法解析的响应。`)
      }
      if (!data || typeof data !== 'object' || Array.isArray(data)) {
        throw Error(`${label}失败：本机服务返回无效响应（HTTP ${resp.status}）。`)
      }
      if (!resp.ok || data.ok === false) {
        const detail = [data.error, data.detail].find(x => typeof x === 'string' && x.trim())
        throw Error(`${label}失败：${detail || (resp.ok ? '本机服务拒绝该操作，未提供错误详情。' : `HTTP ${resp.status}，未提供错误详情。`)}`)
      }
      return data
    } catch (error) {
      if (cancel?.aborted) throw cancel.reason
      if (deadline.aborted || (error instanceof DOMException && error.name === 'TimeoutError'))
        throw Error(`${label}：本机服务在 ${waitMs / 1000} 秒内未返回响应，操作结果未确认。`)
      if (error instanceof TypeError)
        throw Error(`${label}失败：无法与本机服务通信，请检查 Sunday 后台服务是否正常运行。`)
      throw error
    }
  }
  async function local(action: Exclude<LocalAction, 'model_options'>, r: Run, payload: object = {}) {
    return request(action, r.id, payload, timeout, action === 'stop' ? undefined : r.abort.signal)
  }
  function entrance(r: Run, kind: 'start' | 'ready' | 'cancel') {
    if (!nativeWindows) return
    const body = JSON.stringify({ kind, session: r.id, ...(kind === 'cancel' ? {} : {locale: uiLanguage.value}) })
    // Serialize local visual messages across runs as well, so an older
    // entrance cannot replace the new one. Never block the audio path on it.
    visualEntrance = visualEntrance.then(async () => {
      if (kind !== 'cancel' && active !== r) return
      await fetch(entranceEndpoint, {method:'POST', body, headers:{'content-type':'application/json'},
        cache:'no-store', keepalive:kind === 'cancel', redirect:'error', signal:AbortSignal.timeout(1200)})
    }).catch(() => undefined)
  }
  function setVoiceDucked(r: Run, value: boolean) {
    if ((r.voiceDucked ?? false) === value) return
    r.voiceDucked = value
    window.dispatchEvent(new CustomEvent(REALTIME_VOICE_ACTIVITY, { detail: value }))
  }
  function stopMedia(r: Run) {
    setVoiceDucked(r, false)
    r.abort.abort()
    clearInterval(r.screenTimer); clearInterval(r.statusTimer); clearInterval(r.watchdog)
    clearTimeout(r.firstScreenTimer)
    r.presentation?.end('cancelled')
    r.presentation = undefined
    for (const t of r.display?.getTracks() ?? []) t.stop()
    r.video?.pause()
    if (r.video) { r.video.srcObject = null; r.video.remove() }
    void r.microphone?.stop().catch(() => {})
    r.reference = undefined; r.frame = undefined; r.presentationText = ''; r.lastTranscript = ''
    r.audioQueue = []; r.speechQueue = []; r.turnSpeech.clear(); r.preview = undefined
    void speechOperation(async () => {
      if (r.requestedSpeech) observeTranscript(r, await dictation({ kind: 'abort', id: r.micId }))
    }).catch(() => {})
  }
  async function stop(reason?: string) {
    const r = active
    if (!r) return
    active = undefined
    entrance(r, 'cancel')
    stopMedia(r)
    update({ phase: reason ? 'error' : 'stopping', status: undefined, error: reason })
    if (r.requestedCore) await local('stop', r).catch(() => {})
    if (!active && !reason) update({ phase: 'idle', status: r.transcriptWarning ? transcriptWarning : undefined,
      source: undefined, modelLabel: undefined })
  }
  function observeTranscript(r: Run, reply: DictationReply) {
    if (!reply.transcript_issue || r.transcriptWarning || (active && active !== r)) return
    r.transcriptWarning = true
    update({ status: transcriptWarning })
  }
  function fail(r: Run, error: unknown) {
    if (active !== r || r.abort.signal.aborted) return
    void stop(errorText(error))
  }
  // user:「做 1-8，最优秀的标准，最高质量，全力以赴」+(首帧与首个真实音频块分别确认，两个都就绪才显示已就绪。)
  function confirmReadiness(r: Run) {
    if (active !== r || r.abort.signal.aborted || view.phase !== 'starting') return
    const mic = !!r.microphone && r.micHasPcm
    if (mic && r.screenAccepted) {
      update({ phase: 'active', status: t('听得到，也看得到共享画面。') })
      entrance(r, 'ready')
      return
    }
    const status = mic ? t('麦克风就绪，正在等待共享画面。')
      : r.screenAccepted ? t('已收到共享画面，正在准备麦克风。')
      : t('正在准备麦克风和共享画面。')
    if (view.status !== status) update({ status })
  }
  function observeStatus(r: Run, d: LiveReply) {
    if (active !== r) return
    if (d.state === 'stopped') {
      fail(r, Error(d.error || '实时会话已经结束，请重开。'))
      return
    }
    if (!r.screenAccepted && typeof d.firstFrameReceivedAt === 'number' && d.firstFrameReceivedAt > 0) {
      // A capture handle or a thumbnail is not proof. Only this run's Core
      // receipt confirms a valid full frame is available.
      r.screenAccepted = true
      clearTimeout(r.firstScreenTimer)
      announce('screen', '已收到共享屏幕的第一帧', d.firstFrameReceivedAt)
      confirmReadiness(r)
      if (active !== r) return
    }
    if (view.phase !== 'active') return
    if (typeof d.speechStopped === 'boolean' && d.speechStopped !== view.speechStopped)
      update({ speechStopped: d.speechStopped })
    if (d.reply && r.replySeq !== d.replySeq) {
      r.replySeq = d.replySeq
      if (!r.micClosing && !r.transcriptWarning) update({ status: '已在桌面回应，仍可继续说话' })
      announce('respond', '已发出桌面字幕', d.lastReplyAt ?? d.firstReplyAt)
    }
  }
  function drainFrame(r: Run) {
    if (active !== r || !r.core || !r.supportsIndependentFrames || r.frameSending || !r.frame) return
    const frame = r.frame
    r.frame = undefined
    r.frameSending = true
    r.frameSeq = (r.frameSeq ?? 0) + 1
    void local('frame', r, { seq: r.frameSeq, ...frame })
      .then(data => {
        r.frameFailures = 0
        if (active === r) observeStatus(r, data)
      }).catch(error => {
        if (active !== r) return
        r.frameFailures = (r.frameFailures ?? 0) + 1
        // Retry capture, never resend stale pixels or interrupt committed speech.
        r.reference = undefined
        if (r.frameFailures >= 3) update({ status: errorText(error) })
      }).finally(() => {
        r.frameSending = false
        if (active === r) drainFrame(r)
      })
  }
  function drain(r: Run) {
    if (r.supportsIndependentFrames) drainFrame(r)
    const frame = r.supportsIndependentFrames ? undefined : r.frame
    if (active !== r || !r.core || r.sending ||
        !(r.speechQueue.length || frame || r.speaking !== r.lastSpeaking)) return
    const node = r.speechQueue.shift()
    const speaking = !node && r.speaking
    const previousSpeaking = r.lastSpeaking
    if (!r.supportsIndependentFrames) r.frame = undefined
    r.lastSpeaking = speaking
    r.sending = true
    // Keep exactly one pending frame and never reorder stable speech behind media.
    // A strict sequence plus at most one input in flight disambiguates retries.
    const speech = node ? {
      text: node.text,
      speechNode: { turn: node.turn, reason: 'turn_end', offset: node.offset },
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
      turn = { stable: '' }
      r.turnSpeech.set(id, turn)
    }
    if (r.turnSpeech.size > 8) throw Error('Unsealed speech turn queue is full')
    return turn
  }
  const contents = /[\p{L}\p{N}]/u
  function enqueueSpeech(r: Run, turn: number, text: string) {
    if (!contents.test(text)) return
    if (text.length > 1400 || r.speechQueue.length >= 32) throw Error('Stable speech queue is full')
    r.speechQueue.push({ turn, offset: Array.from(text).length, text, presentation: r.presentation })
  }
  function onPcm(r: Run, samples: Int16Array, rate: number) {
    if (active !== r || r.abort.signal.aborted || r.micFailed || !samples.length || !Number.isFinite(rate) || rate <= 0) return
    r.lastAudio = performance.now()
    if (!r.micHasPcm) {
      r.micHasPcm = true
      announce('listen', '本地麦克风已收到音频')
      confirmReadiness(r)
      if (active !== r) return
    }
    let energy = 0
    for (const s of samples) energy += (s / 32768) ** 2
    if (Math.sqrt(energy / samples.length) > .012) {
      r.lastLoud = r.lastAudio
      // Raw microphone energy is not evidence of user speech: speaker echo
      // or room noise must not silence playback or interrupt the agent.
    }
    r.presentation?.audio(samples)
    r.audioQueue.push({ samples, rate })
    r.audioSeconds += samples.length / rate
    if (r.audioSeconds > maximumAudioDelay && !r.micClosing) {
      r.micClosing = true
      clearInterval(r.watchdog)
      update({ micMuted: true, status: '听写积压，已暂停麦克风。已采集的语音继续识别，屏幕和当前任务不会停止。' })
      // This was already the audio buffer limit. Keep all accepted audio,
      // including the Worklet's last partial block, without stopping Core.
      void (r.microphone?.stop(true) ?? Promise.resolve()).then(() => {
        if (active !== r || r.micFailed) return
        setVoiceDucked(r, false)
        r.micFinished = true
        drainAudio(r)
      }).catch(error => audioFailure(r, error))
    }
    drainAudio(r)
  }
  function audioFailure(r: Run, error: unknown) {
    if (active !== r || r.micFailed || r.abort.signal.aborted) return
    r.micClosing = r.micFailed = true
    setVoiceDucked(r, false)
    clearInterval(r.watchdog)
    r.audioQueue = []
    update({ micMuted: true,
      status: '本机听写中断，尚未处理的语音未送出。共享与当前任务继续。' + errorText(error) })
    void r.microphone?.stop().catch(() => {})
    void dictation({ kind: 'abort', id: r.micId }).catch(() => {})
  }
  function drainAudio(r: Run) {
    if (active !== r || r.audioSending || r.micFailed || (!r.audioQueue.length && !r.micFinished)) return
    r.audioSending = true
    const first = r.audioQueue.shift()
    let request: object
    let seconds = 0
    if (first) {
      const chunks = [first.samples]
      let size = first.samples.length
      while (r.audioQueue.length && r.audioQueue[0].rate === first.rate &&
             size + r.audioQueue[0].samples.length <= nativePcmSamples) {
        const { samples } = r.audioQueue.shift()!
        chunks.push(samples)
        size += samples.length
      }
      let pcm = first.samples
      if (chunks.length > 1) {
        pcm = new Int16Array(size)
        let offset = 0
        for (const chunk of chunks) { pcm.set(chunk, offset); offset += chunk.length }
      }
      seconds = size / first.rate
      request = { kind: 'feed', id: r.micId, seq: r.audioSeq++, rate: first.rate, pcm: encodeSamples(pcm),
        ...(chunks.length > 1 ? { chunks: chunks.map(chunk => chunk.length) } : {}) }
    } else {
      r.micFinished = false
      request = { kind: 'finish', id: r.micId, seq: r.audioSeq }
    }
    void dictation(request).then(reply => {
      if (active !== r) return
      r.audioSeconds -= seconds
      observeTranscript(r, reply)
      for (const piece of reply.replies ?? [reply]) {
        if (piece.issue) throw Error(dictationIssue(piece.issue))
        acceptAudioReply(r, piece)
      }
    }).catch(error => audioFailure(r, error)).finally(() => {
      r.audioSending = false
      drainAudio(r)
    })
  }
  function acceptAudioReply(r: Run, reply: DictationReply) {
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
      // Interrupt audio only when STT actually finds speech, not when a
      // single PCM block exceeds an amplitude threshold. Keep feeding STT.
      if (endings.length || reply.speaking === false || view.micMuted) setVoiceDucked(r, false)
      else if (reply.speaking === true && contents.test(draft)) setVoiceDucked(r, true)
      if (draft) r.preview = { turn: previewTurn, raw: draft.startsWith(stable) ? draft : stable,
        breaks: reply.display_breaks ?? [] }
      r.presentation?.transcript(visibleUnsentSpeech(r.preview, r.accepted))
      // Stable text and punctuation may update the preview. Only an STT endpoint commits a model input.
      for (const end of endings) {
        const turn = r.turnSpeech.get(end.turn)
        if (turn) enqueueSpeech(r, end.turn, turn.stable)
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
  }
  function publishScreenFrame(r: Run, canvas: HTMLCanvasElement, capturedAt: number) {
    const frame = canvas.toDataURL('image/jpeg', .73).split(',', 2)[1]
    if (!frame || frame.length > 500_000) throw Error('无法编码共享画面。')
    r.frame = { frame, capturedAt }
    drain(r)
  }

  // The non-Windows chooser already owns a stream. These frames can be
  // observed but never translated to Windows desktop coordinates.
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
    r.screenTimer = window.setInterval(() => {
      if (active !== r || !r.core || r.abort.signal.aborted) return
      if (video.readyState < 2 || !video.videoWidth || !video.videoHeight) return
      try {
        sample.drawImage(video, 0, 0, small.width, small.height)
        const thumbnail = screenThumbnail(sample.getImageData(0, 0, small.width, small.height).data)
        const capturedAt = Date.now()
        if (!nextScreenSample(r.reference, thumbnail, capturedAt - r.lastFrameAt)) return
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
      audioQueue: [], audioSending: false, audioSeconds: 0, audioSeq: 0, lastSpeech: -1,
      micClosing: false, micFinished: false, micFailed: false, transcriptWarning: false,
      speaking: false, presentationText: '', lastLoud: 0, lastTranscript: '', previewTurn: 0,
      speechQueue: [], turnSpeech: new Map(),
      lastSpeaking: false, sending: false, seq: 0,
      lastFrameAt: 0, inputFailures: 0, micHasPcm: false, screenAccepted: false,
    }
    active = r
    entrance(r, 'start')
    update({ phase: 'starting', error: undefined, timeline: [], micMuted: false, modelLabel: selection.label,
      status: nativeWindows ? '正在启动本地整屏共享' : '请在系统弹窗选择整个屏幕' })
    try {
      let stream: MediaStream | undefined
      if (!nativeWindows) {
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
      const opened = (nativeWindows
        ? splitNative<LiveReply>('realtime_screen_start', { id: r.id, modelRecord: selection.id })
        : local('start', r, { modelRecord: selection.id })).then(result => {
        // Stop (or an early microphone failure) can win before the native
        // request arrives. Always retire that late Core session as well.
        if (active !== r) void local('stop', r).catch(() => {})
        return result
      })
      // Mixed is the same module chosen by regular settings. BEGIN checks the
      // prerequisites and the child verifies the pinned assets before loading;
      // a separate status request would hash the same large files again.
      const speech = speechOperation(async () => {
        if (active !== r) return
        r.requestedSpeech = true
        const d = await dictation({ kind: 'begin', id: r.micId, pack: DICTATION_MODULE, turns: true, boundarySource: realtimeBoundarySource })
        if (active !== r) return
        if (d.issue) throw Error(dictationIssue(d.issue, true))
      })
      const screen = opened.then(initial => {
        if (active !== r) return
        update({ source: initial.source, modelLabel: initial.modelLabel || selection.label })
        r.core = true
        r.supportsIndependentFrames = initial.supportsIndependentFrames === true
        let statusPending = false, statusMisses = 0
        r.statusTimer = window.setInterval(async () => {
          if (active !== r || statusPending) return
          statusPending = true
          try { observeStatus(r, await local('status', r)); statusMisses = 0 }
          catch (e) { if (++statusMisses >= 3) fail(r, e) }
          finally { statusPending = false }
        }, 340)
        confirmReadiness(r)
        r.firstScreenTimer = window.setTimeout(() => {
          if (!r.screenAccepted) fail(r, Error(t('未收到共享屏幕的第一帧，实时模式已停止。')))
        }, firstScreenTimeout)
        if (stream) attachScreen(r, stream)
        observeStatus(r, initial)
      })
      // Don't create the microphone producer while the backend cannot drain it.
      await Promise.all([speech, screen])
      if (active !== r) return
      // The linked caption's Web Audio output is also in the microphone's
      // acoustic environment. Feed the browser's echo-cancelled microphone
      // into both STT and the fast interruption detector (not a muted stream).
      // Disabling AEC lets our own TTS both duck itself and become a new turn.
      r.microphone = await capturePcm((pcm, rate) => onPcm(r, pcm, rate),
        () => fail(r, Error('麦克风已中断，已经退出实时模式。')), r.abort.signal, { echoCancellation: true })
      if (active !== r) { await r.microphone?.stop(); return }
      // Do not claim acoustic cancellation merely because the constraint was requested.
      const aec = r.microphone.echoCancellation
      if (aec === false) console.warn('[Sunday realtime] microphone track reports echoCancellation=false')
      else console.info('[Sunday realtime] microphone track echoCancellation:', aec ?? 'unreported')
      r.lastAudio = performance.now()
      confirmReadiness(r)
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
      const result = await request('model_options', crypto.randomUUID().replaceAll('-', ''),
        { modelRecords: keys.slice(offset, offset+100) }, 5000)
      if (!Array.isArray(result.models)) throw Error('读取实时模式模型失败：本机服务未返回有效模型列表。')
      models.push(...result.models.filter((model: RealtimeModelSelection) => nativeWindows || model.external === false))
    }
    return models
  }
  return { getState: () => view, modelOptions,
    subscribe: fn => { listeners.add(fn); return () => { listeners.delete(fn) } },
    start, stop: () => stop(),
    async controlSpeech(command) {
      const run = active
      if (!run?.core || view.phase !== 'active') return
      observeStatus(run, await local('speech', run, { command }))
    },
    setMicMuted(muted) {
      if (!active?.microphone || active.micClosing || view.phase !== 'active' || view.micMuted === muted) return
      active.microphone.setMuted(muted)
      if (muted) setVoiceDucked(active, false)
      update({ micMuted: muted })
    },
  }
}
