// user:“做一个最好的 TTS，最有情感，最快，性能最好”+(一个窗口共用一个朗读器；分句预取，音频时钟无缝排队；停止、切换与卸载随时打断)。
import { reactive } from 'vue'
import { splitNative } from '@/split/native'
import { spokenAnswer, StreamingReplyText } from './spokenAnswer'
import { previousSpeechPause, type SpeechSpan } from './speechReplayPoint'

// user:“名字改成 “sunday”就行，作为默认音色”+(沿用 star 引擎；无偏好时默认使用，不覆盖已保存选择)。
export const voices = { star: 'sunday' } as const
const retiredVoiceIds = ['luna', 'iris', 'kai', 'river'] as const
type RetiredVoiceId = (typeof retiredVoiceIds)[number]
export function isRetiredReadingVoice(value: unknown): value is RetiredVoiceId {
  return retiredVoiceIds.some(id => id === value)
}
export const styles = {
  auto: '随文变调', natural: '自然', soft: '轻柔', bright: '明快', serious: '沉稳', curious: '好奇',
} as const
export const rates = [0.75, 0.9, 1, 1.1, 1.25, 1.5]
const key = 'sunday.reply-reader.v1'
export const trainedVoiceId = 'sunday-trained-v1' as const
export const trainedVoices = {
  [trainedVoiceId]: { label: 'sunday', tone: '高保真' },
  'sunday-he-yin-v1': { label: '和音', tone: '自然温柔' },
  'sunday-qing-ling-v1': { label: '晴铃', tone: '清亮俏皮' },
} as const
export type TrainedVoiceId = keyof typeof trainedVoices
export type TrainedVoiceStatus = {
  available: boolean; ready: boolean; default: boolean; bytes: number
  runtimeBytes: number; modelBytes: number; runtimeReady: boolean
}
export type TrainedVoiceCatalog = Partial<Record<TrainedVoiceId, TrainedVoiceStatus>>
export type SharedPlaybackAsset = 'runtime' | 'base' | 'codec'
export type SharedPlaybackStatus = {
  available: boolean; ready: boolean; bytes: number; runtimeReady: boolean; baseReady: boolean; codecReady: boolean
  missing: SharedPlaybackAsset[]; issue?: string; voiceIds: string[]; runtimeBytes?: number; modelBytes?: number
}
export function sharedPlaybackMissing(assets: SharedPlaybackAsset[]) {
  const labels: Record<SharedPlaybackAsset, string> = {
    runtime: '本地播放组件', base: '共享底模', codec: '音频编码模型',
  }
  return assets.map(asset => labels[asset]).filter(Boolean).join('、')
}
export function isTrainedReadingVoice(voice: unknown): voice is TrainedVoiceId {
  return typeof voice === 'string' && Object.hasOwn(trainedVoices, voice)
}
export function trainedVoiceStatus(status: { trained?: TrainedVoiceStatus; trainedVoices?: TrainedVoiceCatalog } | undefined, voice: TrainedVoiceId) {
  return status?.trainedVoices?.[voice] ?? (voice === trainedVoiceId ? status?.trained : undefined)
}
export function recommendPrimaryReadingVoice(status: Pick<Reply, 'studio' | 'trained' | 'trainedVoices' | 'pack'>, saved = storedReadingVoice()) {
  if (saved || status.pack === 'shared-base') return false
  const primary = trainedVoiceStatus(status, trainedVoiceId)
  return Boolean(primary?.available && (
    primary.ready ? primary.default : !status.studio?.ready
  ))
}
export function availableTrainedVoices(status: { trained?: TrainedVoiceStatus; trainedVoices?: TrainedVoiceCatalog } | undefined) {
  return (Object.keys(trainedVoices) as TrainedVoiceId[]).filter(id => trainedVoiceStatus(status, id)?.available)
}
type WorkshopVoiceId = `user_${string}`
export function isWorkshopVoice(value: unknown): value is WorkshopVoiceId {
  return typeof value === 'string' && /^user_[0-9a-f]{32}$/.test(value)
}
interface Preferences { voice: keyof typeof voices | WorkshopVoiceId | TrainedVoiceId | RetiredVoiceId; style: keyof typeof styles; rate: number }
export function storedReadingVoice() {
  try {
    const { voice } = JSON.parse(localStorage.getItem(key) ?? '{}')
    if (Object.hasOwn(voices, voice) || isRetiredReadingVoice(voice) || isWorkshopVoice(voice) || isTrainedReadingVoice(voice)) return voice as Preferences['voice']
  } catch { /* An ephemeral profile does not have a saved preference. */ }
}
export function preferences(): Preferences {
  const data: Preferences = { voice: 'star', style: 'auto', rate: 1 }
  try {
    const value = JSON.parse(localStorage.getItem(key) ?? '{}')
    data.voice = storedReadingVoice() ?? data.voice
    if (Object.hasOwn(styles, value.style)) data.style = value.style
    if (rates.includes(value.rate)) data.rate = value.rate
  } catch { /* Reading is also available in ephemeral profiles. */ }
  if (data.voice === 'star' || isTrainedReadingVoice(data.voice) || isWorkshopVoice(data.voice)) data.rate = Math.max(.9, Math.min(1.1, data.rate))
  return data
}

type ReadingDefaults = { configured: boolean; preferences: { voice: Preferences['voice'] | null; style: Preferences['style']; rate: number } }
let preferenceWrites: Promise<unknown> = Promise.resolve()
let preferenceRevision = 0
let pendingPreferencePatch: Partial<ReadingDefaults['preferences']> | undefined
const realDesktop = () => typeof window !== 'undefined' && !/Android/i.test(navigator.userAgent) && Boolean((window as unknown as Record<string, unknown>).__TAURI_INTERNALS__)
function rememberReadingDefaults(value: ReadingDefaults) {
  if (!value?.configured || !value.preferences) return
  try { localStorage.setItem(key, JSON.stringify(value.preferences)) } catch { /* session only */ }
}
async function readReadingDefaults() {
  return splitNative<ReadingDefaults>('native_read_aloud', { request: { kind: 'preferences_get' } })
}
async function writeReadingDefaults(patch: Partial<ReadingDefaults['preferences']>, ifEmpty = false) {
  return splitNative<ReadingDefaults>('native_read_aloud', { request: { kind: 'preferences_set', preferences: patch, if_empty: ifEmpty } })
}
function localDefaults(): ReadingDefaults['preferences'] {
  return { ...preferences(), voice: storedReadingVoice() ?? null }
}
async function migrateReadingDefaults(value: ReadingDefaults) {
  if (value?.configured === false && localStorage.getItem(key) !== null) {
    return writeReadingDefaults(localDefaults(), true)
  }
  return value
}
async function flushReadingDefaults() {
  const patch = pendingPreferencePatch
  if (!patch) return
  const revision = preferenceRevision
  try {
    await migrateReadingDefaults(await readReadingDefaults())
    const result = await writeReadingDefaults(patch)
    if (!result?.configured) throw Error('Reading preferences were not saved')
    if (pendingPreferencePatch === patch) pendingPreferencePatch = undefined
    if (revision === preferenceRevision) rememberReadingDefaults(result)
  } catch { /* Keep the explicit pending edit and retry when Core returns. */ }
}
// The Core is authoritative. Local storage is a compatibility mirror, including
// legacy profiles with style/rate but no explicit voice and offline windows.
export async function loadReadingPreferences(): Promise<Preferences> {
  if (!realDesktop()) return preferences()
  const revision = preferenceRevision
  try {
    await preferenceWrites
    if (pendingPreferencePatch) {
      preferenceWrites = preferenceWrites.then(flushReadingDefaults)
      await preferenceWrites
      if (pendingPreferencePatch) return preferences()
    }
    const result = await migrateReadingDefaults(await readReadingDefaults())
    if (revision === preferenceRevision && result?.configured && result.preferences) {
      rememberReadingDefaults(result)
      return { ...result.preferences, voice: result.preferences.voice ?? 'star' }
    }
  } catch { /* Existing local choice remains usable if Core is starting. */ }
  return preferences()
}
export function saveReadingPreferences(prefs: Preferences, saveVoice = true) {
  const { voice, ...rest } = prefs
  try { localStorage.setItem(key, JSON.stringify(saveVoice ? { ...rest, voice } : { ...rest, voice: storedReadingVoice() })) } catch { /* session only */ }
  if (!realDesktop()) return
  ++preferenceRevision
  const patch = saveVoice ? { ...rest, voice } : rest
  pendingPreferencePatch = { ...pendingPreferencePatch, ...patch }
  preferenceWrites = preferenceWrites.catch(() => {}).then(flushReadingDefaults)
}

export function saveWorkshopVoice(voice: string) {
  if (!isWorkshopVoice(voice)) return
  saveReadingPreferences({ ...preferences(), voice })
}

type Reply = {
  busy: boolean; checking?: boolean; waitingForWorkshop?: boolean; issue?: string; progress?: number; phase?: string; ready?: boolean; bytes?: number
  total?: number; sampleRate?: number; pcm?: string; continues?: boolean; waiting?: boolean; finished?: boolean
  studio?: { available: boolean; ready: boolean; bytes: number }; pack?: string
  trained?: TrainedVoiceStatus; trainedVoices?: TrainedVoiceCatalog
  sharedPlayback?: SharedPlaybackStatus
  speechCue?: SpeechCue
}
function call(kind: string, fields: Record<string, unknown> = {}) {
  return splitNative<Reply>('native_read_aloud', { request: { kind, ...fields } })
}
function decode(context: AudioContext, data: Reply) {
  if (data.sampleRate !== 24000 || !data.pcm) throw new Error('engine')
  const raw = atob(data.pcm)
  if (!raw.length || raw.length % 2 || raw.length > 24000 * 2 * 45) throw new Error('engine')
  const buffer = context.createBuffer(1, raw.length / 2, data.sampleRate)
  const samples = buffer.getChannelData(0)
  for (let i = 0; i < raw.length; i += 2) {
    const x = raw.charCodeAt(i) | (raw.charCodeAt(i + 1) << 8)
    samples[i / 2] = (x >= 32768 ? x - 65536 : x) / 32768
  }
  return buffer
}

export type ReplyPlaybackStart = { playbackId: string; at: number }
export type ReplyPlaybackEnd = ReplyPlaybackStart & { reason: 'completed' | 'cancelled' }

export type RealtimeVoiceReply = { playbackId: string; text: string }
type SpeechCue = RealtimeVoiceReply & { clause: number; replyEnded: boolean }
export type RealtimeAudioProgress = { playbackId: string; at: number } &
  ({ action: 'cue'; text: string } | { action: 'completed' })
type RealtimeSpeechInput = {
  items: readonly RealtimeVoiceReply[]
  sent: Set<string>
  progress(event: RealtimeAudioProgress): void
}

export const replyPlaybackEvents = new EventTarget()

let current: ReplyPlayback | undefined

// This is for an explicitly bound subtitle/reader pair, not every audio preview.
export function setLinkedReplyListening(playbackId: string, listening: boolean): boolean {
  return current?.setListeningFor(playbackId, listening) ?? false
}

export function unlinkedReplyPlaybackActive(): boolean {
  return current !== undefined && !current.isLinkedToSubtitle
}

const LISTEN_FADE_MS = 500
const RETURN_FADE_SECONDS = .12
type Packet = Pick<SpeechSpan, 'buffer' | 'offset' | 'sentence'> & { continues: boolean; cue?: SpeechCue }
type ScheduledSpeech = SpeechSpan & Pick<Packet, 'continues' | 'cue'>
type ListeningHold = {
  replay?: Packet[]
  timer?: ReturnType<typeof setTimeout>
  silenced: boolean
}

interface Run {
  id: string
  playbackId: string
  startReported?: boolean
  firstStartTimer?: ReturnType<typeof setTimeout>
  lastNaturalEndAt?: number
  lastCaptionClause?: number
  captionTimers: Map<AudioBufferSourceNode, ReturnType<typeof setTimeout>>
  context: AudioContext
  gain: GainNode
  queue: Set<AudioBufferSourceNode>
  recent: ScheduledSpeech[]
  backlog: Packet[]
  hold?: ListeningHold
  clockChange?: Promise<void>
  next: number
  packet: number
  cursor: number
  outstanding: boolean
  voice: Preferences["voice"]
  opened: boolean
  ended: boolean
  input?: {
    parser: StreamingReplyText; seq: number; revision: number; syncing: boolean; finalized: boolean
  }
}
interface Input { markdown: string; active: boolean; revision: number }

export class ReplyPlayback {
  readonly state = reactive({
    mode: 'checking' as 'checking' | 'ask' | 'download' | 'verify' | 'extract' | 'loading' | 'waiting' | 'playing' | 'paused' | 'error',
    issue: '', prefs: preferences(), bytes: 0, runtimeBytes: 0, modelBytes: 0, progress: 0, index: 0, total: 0,
    missingAssets: [] as SharedPlaybackAsset[],
    studio: false, trained: [] as TrainedVoiceId[], rich: false, streaming: false,
  })
  private run?: Run
  private timer?: ReturnType<typeof setTimeout>
  private text = ''
  private stream?: Input
  private realtime?: RealtimeSpeechInput
  private correlationId?: string
  private listening = false
  private captionDuck = false
  private prepareOnAsk = false

  get isLinkedToSubtitle() { return Boolean(this.correlationId) }

  constructor(private readonly dismiss: () => void) {
    current?.close()
    current = this
  }

  async open(markdown: string, live = false, correlationId?: string, prepare = false, useSavedPreferences = true) {
    this.correlationId = correlationId
    this.prepareOnAsk = prepare
    try {
      if (useSavedPreferences && realDesktop()) {
        const saved = await loadReadingPreferences()
        if (current !== this) return
        Object.assign(this.state.prefs, saved)
      }
      if (markdown.length > 256 * 1024) throw new Error('long')
      if (live) {
        this.stream = { markdown, active: true, revision: 0 }
        this.state.streaming = true
      } else {
        this.text = spokenAnswer(markdown)
        if (!this.text || !/[a-z0-9\u3400-\u9fff]/i.test(this.text)) throw new Error('empty')
        if (this.text.length > 32768) throw new Error('long')
      }
      this.state.mode = 'checking'
      await this.check()
    } catch (e) { this.fail(e) }
  }

  // user:「后续回复提前合成」+(把相邻回复送进同一个原生 Reader 和 AudioContext。)
  async openRealtime(items: readonly RealtimeVoiceReply[], progress: RealtimeSpeechInput['progress']) {
    if (!items.length) return
    this.correlationId = items[0].playbackId
    this.realtime = { items, sent: new Set(), progress }
    this.state.streaming = true
    if (realDesktop()) {
      const saved = await loadReadingPreferences()
      if (current !== this) return
      Object.assign(this.state.prefs, saved)
    }
    await this.check()
  }

  updateRealtime(items: readonly RealtimeVoiceReply[]) {
    const source = this.realtime
    if (!source) return
    source.items = items
    for (const id of source.sent) {
      if (!items.some(item => item.playbackId === id)) source.sent.delete(id)
    }
    if (this.run?.opened) void this.syncInput(this.run)
  }

  private async syncRealtimeInput(run: Run, source: RealtimeSpeechInput) {
    const input = run.input
    if (this.run !== run || !run.opened || !input || input.syncing) return
    input.syncing = true
    try {
      for (let row = source.items.find(item => !source.sent.has(item.playbackId)); row;
           row = source.items.find(item => !source.sent.has(item.playbackId))) {
        // This is a transport chunk size, not a reply or queue length limit.
        const words = Array.from(spokenAnswer(row.text) || row.text)
        for (let start = 0; start < words.length; start += 4096) {
          const text = words.slice(start, start + 4096).join('')
          const result = await call('stream_append', { id: run.id, seq: input.seq++, text,
            playbackId: row.playbackId, replyEnded: start + 4096 >= words.length })
          if (this.run !== run) return
          if (result.issue || typeof result.total !== 'number') throw new Error(result.issue || 'engine')
          this.state.total = result.total
          void this.pump(run)
        }
        source.sent.add(row.playbackId)
      }
    } catch (error) {
      if (this.run === run) this.fail(error)
    } finally {
      input.syncing = false
      if (this.run === run) {
        this.waiting(run)
        void this.pump(run)
      }
    }
  }

  update(markdown: string, active: boolean, interrupted = false) {
    const stream = this.stream
    if (!stream) return
    if (interrupted) { this.close(); return }
    if (stream.markdown === markdown && stream.active === active) return
    stream.markdown = markdown
    stream.active = active
    stream.revision++
    if (this.run?.opened) void this.syncInput(this.run)
  }

  // user:“做流式 TTS”+(已经点了朗读时，正文和音频分别推进；等待输入时不重复请求合成)。
  private async syncInput(run: Run) {
    if (this.realtime) return await this.syncRealtimeInput(run, this.realtime)
    const input = run.input
    const stream = this.stream
    if (this.run !== run || !run.opened || !input || !stream || input.syncing || input.finalized) return
    input.syncing = true
    try {
      while (this.run === run && input.revision !== stream.revision && !input.finalized) {
        const { markdown, active, revision } = stream
        const text = input.parser.take(markdown, !active)
        if (text && /[a-z0-9\u3400-\u9fff]/i.test(text)) {
          const result = await call('stream_append', { id: run.id, seq: input.seq++, text })
          if (this.run !== run) return
          if (result.issue || typeof result.total !== 'number') throw new Error(result.issue || 'engine')
          this.state.total = result.total
          void this.pump(run)
        }
        if (!active) {
          const result = await call('stream_finish', { id: run.id })
          if (this.run !== run) return
          if (result.issue) throw new Error(result.issue)
          input.finalized = true
        }
        input.revision = revision
      }
    } catch (e) {
      if (this.run === run) this.fail(e)
    } finally {
      input.syncing = false
      if (this.run === run) {
        this.waiting(run)
        void this.pump(run)
      }
    }
  }

  async check(install = false) {
    if (current !== this) return
    if (install) {
      this.prepareOnAsk = false
      this.state.mode = 'download'
    }
    try {
      if (isRetiredReadingVoice(this.state.prefs.voice)) {
        this.fail(new Error('voice_retired'))
        return
      }
      const choice = this.state.prefs.voice
      const pack = isWorkshopVoice(choice) ? 'shared-base' : isTrainedReadingVoice(choice) ? choice : 'star'
      const data = install ? await call('install', { pack }) : await call('status')
      if (current !== this || this.state.prefs.voice !== choice) return
      if (data.busy) {
        this.state.mode = data.phase === 'extract' || data.phase === 'verify' ? data.phase : 'download'
        this.state.progress = data.progress ?? 0
        this.timer = setTimeout(() => this.check(), 450)
        return
      }
      if (data.checking || data.waitingForWorkshop) {
        this.state.mode = 'checking'
        this.timer = setTimeout(() => this.check(), 450)
        return
      }
      this.state.studio = data.studio?.available === true
      this.state.trained = availableTrainedVoices(data)
      this.state.missingAssets = []
      if (isWorkshopVoice(choice)) {
        const info = data.sharedPlayback
        // The Core catalog contains only validated shared LoRA voices. For a
        // legacy/removed/damaged voice let the normal start report its real result.
        if (!info?.voiceIds?.includes(choice)) {
          this.prepareOnAsk = false
          this.state.rich = true
          await this.start()
          return
        }
        this.state.rich = info.ready === true
        if (!info.available) { this.prepareOnAsk = false; this.fail(new Error(info.issue || 'unsupported')); return }
        if (this.state.rich) { this.prepareOnAsk = false; await this.start(); return }
        this.state.bytes = info.bytes ?? 0
        this.state.runtimeBytes = info.runtimeBytes ?? 0
        this.state.modelBytes = info.modelBytes ?? 0
        this.state.missingAssets = info.missing ?? []
        this.state.issue = (data.pack === pack ? data.issue : '') || info.issue || ''
        this.state.mode = 'ask'
        if (this.prepareOnAsk) {
          this.prepareOnAsk = false
          await this.check(true)
        }
        return
      }
      // A fresh install can recommend the supported pack in the explicit download
      // prompt. Only a ready, approved pack can switch directly to playback.
      if (!install && choice === 'star' && recommendPrimaryReadingVoice(data)) {
        this.state.prefs.voice = trainedVoiceId
      }
      if (isTrainedReadingVoice(this.state.prefs.voice)) {
        const selected = this.state.prefs.voice
        const info = trainedVoiceStatus(data, selected)
        this.state.rich = info?.ready === true
        if (!info?.available) { this.fail(new Error('unsupported')); return }
        if (this.state.rich) { this.start(); return }
        this.state.bytes = info.bytes ?? 0
        this.state.runtimeBytes = info.runtimeBytes ?? 0
        this.state.modelBytes = info.modelBytes ?? 0
        this.state.issue = data.pack === selected ? data.issue ?? '' : ''
        this.state.mode = 'ask'
        return
      }
      this.state.rich = data.studio?.ready === true
      if (this.state.rich) this.start()
      else if (!this.state.studio || data.issue === 'unsupported') this.fail(new Error('unsupported'))
      else {
        this.state.bytes = data.studio?.bytes ?? 0
        this.state.runtimeBytes = this.state.modelBytes = 0
        this.state.issue = data.pack === 'star' ? data.issue ?? '' : ''
        this.state.mode = 'ask'
      }
    } catch (e) { this.fail(e) }
  }

  private release(reason: ReplyPlaybackEnd['reason'] = 'cancelled') {
    const run = this.run
    if (!run) return
    this.run = undefined
    clearTimeout(run.hold?.timer)
    this.stopNodes(run)
    run.recent = []
    run.backlog = []
    run.gain.disconnect()
    void run.context.close().catch(() => {})
    void call('stop', { id: run.id }).catch(() => {})
    return { playbackId: run.playbackId, reason, at: reason === 'completed' ? run.lastNaturalEndAt! : Date.now() } satisfies ReplyPlaybackEnd
  }

  private publishEnd(detail: ReplyPlaybackEnd | undefined) {
    if (detail) replyPlaybackEvents.dispatchEvent(new CustomEvent<ReplyPlaybackEnd>('ended', { detail }))
  }

  private finish(run: Run) {
    if (this.run !== run || !run.ended || run.queue.size || run.backlog.length || run.hold) return
    this.closeWithReason(run.lastNaturalEndAt !== undefined ? 'completed' : 'cancelled')
  }

  close() { this.closeWithReason('cancelled') }

  private closeWithReason(reason: ReplyPlaybackEnd['reason']) {
    if (current !== this) return
    current = undefined
    clearTimeout(this.timer)
    // Stopping playback only detaches this consumer. Asset installs belong to Core.
    const outcome = this.release(reason)
    this.text = ''
    this.stream = undefined
    this.realtime = undefined
    this.dismiss()
    this.publishEnd(outcome)
  }

  private fail(e: unknown) {
    if (current !== this) return
    const outcome = this.release()
    this.state.issue = e instanceof Error ? e.message : 'engine'
    this.state.mode = 'error'
    this.publishEnd(outcome)
  }

  selectLegacyHighFidelity() {
    this.state.prefs.voice = 'star'
    this.change()
  }

  change() {
    this.prepareOnAsk = false
    const prefs = this.state.prefs
    if (prefs.voice === 'star' || isTrainedReadingVoice(prefs.voice) || isWorkshopVoice(prefs.voice)) prefs.rate = Math.max(.9, Math.min(1.1, prefs.rate))
    saveReadingPreferences(this.state.prefs)
    if (this.run?.voice === prefs.voice && this.state.rich) {
      this.start(this.state.index)
    } else {
      const outcome = this.release()
      this.state.mode = 'checking'
      this.publishEnd(outcome)
      void this.check()
    }
  }

  async start(offset = 0) {
    if (current !== this) return
    const outcome = this.release()
    this.state.mode = 'loading'
    this.state.issue = ''
    this.state.index = offset
    this.state.total = 0
    let run: Run | undefined
    try {
      const id = crypto.randomUUID().replaceAll('-', '')
      const context = new AudioContext()
      const gain = context.createGain()
      gain.connect(context.destination)
      run = { id, playbackId: this.correlationId ?? id, context, gain, queue: new Set(), recent: [], backlog: [],
        next: offset, packet: offset, cursor: 0, outstanding: false,
        voice: this.state.prefs.voice, opened: false, ended: false, captionTimers: new Map(),
        input: (this.stream || this.realtime) ? { parser: new StreamingReplyText(), seq: 0, revision: -1, syncing: false, finalized: false }
          : undefined }
      this.run = run
      this.publishEnd(outcome)
      if (this.run !== run) return
      if (this.listening) this.beginListeningHold(run)
      await this.syncCaptionClock(run)
      if (this.run !== run) return
      const data = run.input ? await call('stream_start', { id, ...this.state.prefs })
        : await call('start', { id, ...this.state.prefs, offset, text: this.text })
      if (this.run !== run) {
        // Stop may have reached the backend before a slow start did.
        void call('stop', { id }).catch(() => {})
        return
      }
      if (data.issue || typeof data.total !== 'number' || (!run.input && !data.total)) throw new Error(data.issue || 'engine')
      this.state.total = data.total
      run.opened = true
      if (run.input) await this.syncInput(run)
      else await this.pump(run)
    } catch (e) {
      if (!run) this.publishEnd(outcome)
      if (this.run === run) this.fail(e)
    }
  }

  async pause() {
    const run = this.run
    if (!run) return
    try {
      if (this.state.mode === 'paused') {
        this.state.mode = 'playing'
        await this.syncCaptionClock(run)
        if (this.run !== run) return
        this.waiting(run)
        void this.pump(run)
      } else {
        this.state.mode = 'paused'
        await this.syncCaptionClock(run)
      }
    } catch (e) { if (this.run === run) this.fail(e) }
  }

  // Synchronous gate: push to this before open() when the microphone is already active.
  setListening(listening: boolean) {
    if (current !== this || this.listening === listening) return
    this.listening = listening
    const run = this.run
    if (!run) return
    try {
      if (listening && !run.hold) this.beginListeningHold(run)
      else if (!listening && run.hold?.silenced) this.endListeningHold(run, run.hold)
    } catch (error) { if (this.run === run) this.fail(error) }
  }

  setRealtimeCaptionDuck(duck: boolean) {
    if (this.captionDuck === duck) return
    this.captionDuck = duck
    if (this.run) void this.syncCaptionClock(this.run)
  }

  // Mute-by-gain used to consume PCM while the user was talking. Freeze the
  // playback clock itself: scheduled audio resumes at the same sample, even
  // when speech starts before the first packet or during a gap.
  private syncCaptionClock(run: Run): Promise<void> {
    const change = (run.clockChange ?? Promise.resolve()).then(async () => {
      if (this.run !== run || run.context.state === 'closed') return
      const pause = this.captionDuck || this.state.mode === 'paused'
      if (pause && run.context.state === 'running') await run.context.suspend()
      else if (!pause && run.context.state === 'suspended') await run.context.resume()
    }).catch(error => { if (this.run === run) this.fail(error) })
    run.clockChange = change
    return change
  }

  setListeningFor(playbackId: string, listening: boolean): boolean {
    if (!playbackId || current !== this || this.correlationId !== playbackId) return false
    this.setListening(listening)
    return true
  }

  private stopNodes(run: Run) {
    clearTimeout(run.firstStartTimer)
    run.firstStartTimer = undefined
    for (const timer of run.captionTimers.values()) clearTimeout(timer)
    run.captionTimers.clear()
    for (const source of run.queue) {
      source.onended = null
      try { source.stop() } catch { /* source was never started */ }
      source.disconnect()
    }
    run.queue.clear()
  }

  private beginListeningHold(run: Run) {
    const at = run.context.currentTime
    const nodeGain = run.gain.gain
    const manuallyPaused = this.state.mode === 'paused'
    // Snapshot the interruption point immediately. Audio continuing to fade
    // for the next 500 ms must not move that point forward.
    const mark = !manuallyPaused && previousSpeechPause(run.recent, at)
    const replay = mark ? run.recent.slice(mark.index).map(({ buffer, offset, sentence, continues, cue }, i) => ({
      buffer, offset: i === 0 ? mark.offset : offset, sentence, continues, cue,
    })).filter(p => p.offset < p.buffer.duration - .001) : undefined
    const audible = !manuallyPaused && run.context.state === 'running' && run.recent.some(p =>
      p.when <= at && p.when + p.buffer.duration - p.offset > at)
    const hold: ListeningHold = { silenced: false, replay }
    run.hold = hold

    const finishFade = () => {
      if (this.run !== run || run.hold !== hold) return
      try {
        const now = run.context.currentTime
        nodeGain.cancelScheduledValues(now)
        nodeGain.setValueAtTime(0, now)
        if (hold.replay) {
          this.stopNodes(run)
          run.recent = []
          run.cursor = now
          run.backlog.unshift(...hold.replay)
        }
        hold.silenced = true
        if (!this.listening) this.endListeningHold(run, hold)
      } catch (error) { if (this.run === run) this.fail(error) }
    }

    if (audible) {
      if (typeof nodeGain.cancelAndHoldAtTime === 'function') nodeGain.cancelAndHoldAtTime(at)
      else {
        const currentGain = nodeGain.value
        nodeGain.cancelScheduledValues(at)
        nodeGain.setValueAtTime(currentGain, at)
      }
      nodeGain.linearRampToValueAtTime(0, at + LISTEN_FADE_MS / 1000)
      hold.timer = setTimeout(finishFade, LISTEN_FADE_MS)
    } else finishFade()
  }

  private endListeningHold(run: Run, hold: ListeningHold) {
    if (this.run !== run || run.hold !== hold) return
    const now = run.context.currentTime
    const nodeGain = run.gain.gain
    nodeGain.cancelScheduledValues(now)
    nodeGain.setValueAtTime(0, now)
    nodeGain.linearRampToValueAtTime(1, now + RETURN_FADE_SECONDS)
    run.hold = undefined
    this.waiting(run)
    this.finish(run)
    void this.pump(run)
  }

  private reportStart(run: Run, when: number) {
    if (run.startReported) return
    run.startReported = true
    clearTimeout(run.firstStartTimer)
    const at = Date.now() - Math.max(0, Math.round((run.context.currentTime - when) * 1000))
    replyPlaybackEvents.dispatchEvent(new CustomEvent<ReplyPlaybackStart>('started', {
      detail: { playbackId: run.playbackId, at },
    }))
  }

  private watchFirstStart(run: Run, when: number) {
    const remaining = (when - run.context.currentTime) * 1000
    run.firstStartTimer = setTimeout(() => {
      if (this.run !== run || run.startReported) return
      if (run.context.state === 'running' && run.context.currentTime >= when) this.reportStart(run, when)
      else this.watchFirstStart(run, when)
    }, Math.max(16, Math.ceil(remaining)))
  }

  private waiting(run: Run) {
    if (run.input && !run.ended && run.next >= this.state.total
      && !run.queue.size && !run.backlog.length && !run.outstanding && !run.hold
      && this.state.mode !== 'paused') this.state.mode = 'waiting'
  }

  private canSchedule(run: Run) {
    return run.queue.size < 3 && (run.queue.size < 2 || run.cursor - run.context.currentTime <= 8)
  }

  private watchCaption(run: Run, source: AudioBufferSourceNode, cue: SpeechCue,
                       when: number, ends: number) {
    const check = () => {
      run.captionTimers.delete(source)
      if (this.run !== run || !run.queue.has(source) ||
          (run.lastCaptionClause ?? -1) >= cue.clause) return
      const now = run.context.currentTime
      if (run.context.state === 'running' && when <= now && now < ends) {
        run.lastCaptionClause = cue.clause
        this.realtime?.progress({ action: 'cue', playbackId: cue.playbackId,
          text: cue.text, at: Date.now() - Math.round((now - when) * 1000) })
      }
      if (now < when || run.context.state === 'suspended') {
        const delay = Math.max(16, Math.ceil((when - now) * 1000))
        run.captionTimers.set(source, setTimeout(check, delay))
      }
    }
    check()
  }

  private schedule(run: Run, packet: Packet) {
    const context = run.context
    const source = context.createBufferSource()
    source.buffer = packet.buffer
    source.connect(run.gain)
    const when = Math.max(run.cursor, context.currentTime + .012)
    run.cursor = when + packet.buffer.duration - packet.offset
    run.queue.add(source)
    const forgetBefore = context.currentTime - 11
    while (run.recent.length && run.recent[0].when + run.recent[0].buffer.duration - run.recent[0].offset < forgetBefore) {
      run.recent.shift()
    }
    run.recent.push({ ...packet, when })
    source.onended = () => {
      if (this.run !== run || !run.queue.has(source)) return
      this.reportStart(run, when)
      if (this.run !== run) return
      source.disconnect()
      const progressTimer = run.captionTimers.get(source)
      clearTimeout(progressTimer)
      run.captionTimers.delete(source)
      run.queue.delete(source)
      run.lastNaturalEndAt = Date.now()
      if (packet.cue?.replyEnded) {
        this.realtime?.progress({ action: 'completed', playbackId: packet.cue.playbackId, at: run.lastNaturalEndAt })
      }
      this.state.index = packet.sentence + (packet.continues ? 0 : 1)
      this.finish(run)
      this.waiting(run)
      void this.pump(run)
    }
    if (packet.offset) source.start(when, packet.offset)
    else source.start(when)
    if (packet.cue) this.watchCaption(run, source, packet.cue, when, run.cursor)
    if (!run.startReported && !run.firstStartTimer) this.watchFirstStart(run, when)
    if (this.state.mode === 'loading' || this.state.mode === 'waiting') this.state.mode = 'playing'
  }

  private async pump(run: Run) {
    if (this.run !== run || !run.opened || run.hold || this.state.mode === 'paused') return
    try {
      while (run.backlog.length && this.canSchedule(run)) this.schedule(run, run.backlog.shift()!)
    } catch (error) {
      if (this.run === run) this.fail(error)
      return
    }
    if (run.ended || run.outstanding || run.backlog.length || !this.canSchedule(run)) return
    if (run.next >= this.state.total && !run.input?.finalized) return
    run.outstanding = true
    const sentence = run.next
    const seq = run.packet
    try {
      let data: Reply
      do {
        data = await call('next', { id: run.id, seq })
        if (this.run !== run) return
        if (data.busy && run.hold) {
          run.outstanding = false
          return
        }
      } while (data.busy)
      if (data.issue) throw new Error(data.issue)
      run.outstanding = false
      if (data.waiting) {
        this.waiting(run)
        return
      }
      if (data.finished) run.ended = true
      if (!data.pcm && run.ended) {
        this.finish(run)
        return
      }
      run.packet++
      if (!data.continues) {
        run.next++
        if (!run.input && run.next === this.state.total) run.ended = true
      }
      run.backlog.push({ buffer: decode(run.context, data), offset: 0, sentence,
        continues: !!data.continues, cue: this.realtime ? data.speechCue : undefined })
      void this.pump(run)
    } catch (e) {
      if (this.run !== run) return
      if (e instanceof Error && e.message === 'stale') this.close()
      else this.fail(e)
    }
  }
}
