// user:“存在字幕时进行 stt…输入文字悬浮在音频图形上方”+
// (主窗口只报告真实录音生命周期、归一化音量和转写；字幕层决定是否呈现。)
export const STT_PRESENTATION_EVENT = 'sunday:stt-frame'
const FRAME_INTERVAL_MS = 50
const LEVEL_COUNT = 7
const TEXT_LIMIT = 240

export type STTPresentationDetail = { session: string } & (
  { kind: 'start'; source?: 'realtime' }
  | { kind: 'frame'; levels: number[]; text: string }
  | { kind: 'submit'; submitted: string; text: string }
  | { kind: 'end'; reason: 'completed' | 'cancelled'; text: string }
)

function bounded(text: string): string {
  // Measure code points rather than splitting a multibyte or surrogate symbol.
  if (text.length <= TEXT_LIMIT) return text
  return Array.from(text).slice(-TEXT_LIMIT).join('')
}

export function overlayTranscript(completed: readonly string[], stable: string, preview: string): string {
  // Do not duplicate a stable prefix already in the draft or replace it if
  // a subsequent mutable ASR snapshot corrected already confirmed text.
  const partial = preview.startsWith(stable) ? preview : stable
  return boundTail(completed, partial)
}

function boundTail(completed: readonly string[], current: string): string {
  return bounded([...completed.slice(-8), current].filter(Boolean).join('\n'))
}

/** RMS of seven consecutive sample windows; nothing contains reconstructible PCM. */
export function sttWaveform(pcm: Int16Array): number[] {
  const levels = Array<number>(LEVEL_COUNT).fill(0)
  for (let i = 0; i < LEVEL_COUNT; i++) {
    const start = Math.floor(i * pcm.length / LEVEL_COUNT)
    const stop = Math.floor((i + 1) * pcm.length / LEVEL_COUNT)
    if (stop <= start) continue
    let energy = 0
    for (let n = start; n < stop; n++) energy += (pcm[n] / 32768) ** 2
    const rms = Math.sqrt(energy / (stop - start))
    levels[i] = Math.min(1, Math.sqrt(Math.max(0, (rms - .003) / .25)))
  }
  return levels
}

export class DictationPresentation {
  private state: 'armed' | 'live' | 'ended' = 'armed'
  private levels = Array<number>(LEVEL_COUNT).fill(0)
  private text = ''
  private cancelled = false
  private lastAt = -Infinity
  private timer: ReturnType<typeof setTimeout> | undefined

  constructor(private session: string, private source?: 'realtime') {}

  private emit(detail: STTPresentationDetail) {
    if (typeof window !== 'undefined') {
      window.dispatchEvent(new CustomEvent(STT_PRESENTATION_EVENT, { detail }))
    }
  }

  start() {
    if (this.state !== 'armed') return
    this.state = 'live'
    this.emit({ kind: 'start', session: this.session, ...(this.source ? { source: this.source } : {}) })
  }

  private flush() {
    this.timer = undefined
    if (this.state !== 'live') return
    this.lastAt = performance.now()
    this.emit({ kind: 'frame', session: this.session, levels: this.levels.slice(), text: this.text })
  }

  private schedule() {
    if (this.state !== 'live' || this.timer !== undefined) return
    const dueIn = FRAME_INTERVAL_MS - (performance.now() - this.lastAt)
    if (dueIn <= 0) this.flush()
    else this.timer = setTimeout(() => this.flush(), Math.ceil(dueIn))
  }

  audio(pcm: Int16Array) {
    if (this.state !== 'live' || pcm.length === 0) return
    this.levels = sttWaveform(pcm)
    this.schedule()
  }

  transcript(text: string) {
    if (this.state !== 'live') return
    const next = bounded(text)
    if (next === this.text) return
    this.text = next
    this.schedule()
  }

  submitted(text: string, remaining: string) {
    if (this.source !== 'realtime' || this.state === 'armed' || this.cancelled || !text.trim()) return
    this.text = bounded(remaining)
    this.emit({kind: 'submit', session: this.session, submitted: bounded(text.trim()), text: this.text})
  }

  end(reason: 'completed' | 'cancelled', text = '') {
    if (this.state === 'ended') return
    const wasLive = this.state === 'live'
    this.state = 'ended'
    this.cancelled = reason === 'cancelled'
    clearTimeout(this.timer)
    this.timer = undefined
    if (wasLive) this.emit({ kind: 'end', session: this.session, reason, text: bounded(text) })
  }
}
