import type { NativeVideoObserver } from './native-video'

// Stable diagnostic vocabulary. No codes are derived from exception messages,
// device identifiers, transport handles, PTS, or authorization receipts.
export const videoTraceCode = {
  unknown: 0, start: 1, ok: 2, timeout: 3, unsupported: 4, invalid: 5,
  aborted: 6, transport: 7, stale: 8, decode: 9, receive: 10, closed: 11,
  fallback: 12, repair: 13, reconnect: 14, manual: 15, proof: 16, display: 17,
  remoteEnded: 18, denied: 19, statePending: 20, stateMismatch: 21,
  stateMediaMismatch: 22, skipped: 23, queue: 24, stalePaint: 25, hidden: 26,
  pending: 27, ready: 28, rejected: 29,
} as const

export type ViewerDiagnosticReason = 'closed' | 'frame_lag' | 'failed' | 'remote_ended'

type Frame = { submitted?: number; decoded?: number }
type Window = ReturnType<typeof emptyWindow>
export type RemoteVideoWindow = {
  sequence: number; windowMs: number; received: number; decoded: number; drawn: number; bytes: number
  arrivalLagP95Ms?: number; decodeP95Ms?: number; drawP95Ms?: number
  frameLagP95Ms?: number; roundTripMs?: number
}
const MAX_SAMPLES = 400

function emptyWindow(now: number) {
  return {
    started: now, received: 0, decoded: 0, drawn: 0, bytes: 0,
    arrival: [] as number[], decode: [] as number[], draw: [] as number[], lag: [] as number[],
  }
}

function duration(value: number) { return Math.min(60_000, Math.max(0, Math.round(value))) }
function sample(samples: number[], value: number) {
  if (samples.length < MAX_SAMPLES) samples.push(duration(value))
}
function p95(samples: number[]) {
  samples.sort((a, b) => a - b)
  return samples[Math.ceil(samples.length * .95) - 1]
}

// user:“断连或结束时向电脑更新日志”+(按窗口统计收帧、解码和绘制，仅同步最近的汇总)。
export class RemoteVideoDiagnostics {
  private generation = ''
  private frames = new Map<number, Frame>()
  private arrivalBase = Infinity
  private drawBase = Infinity
  private sequence = 0
  private current = emptyWindow(performance.now())
  private recent: RemoteVideoWindow[] = []
  private traceStream = 0
  private traceActive = false

  constructor(private readonly onWindow?: (window: RemoteVideoWindow, stream: number) => void) {}

  beginStream(stream: number) {
    if (!this.onWindow) return
    const moment = performance.now()
    this.capture(moment, undefined, true)
    this.traceStream = stream
    this.traceActive = true
  }

  readonly observe: NativeVideoObserver = (generation, stage, ptsUs, timeUs, bytes) => {
    const time = timeUs / 1000
    if (generation !== this.generation) {
      if (this.generation) this.capture(time)
      this.generation = generation
      this.frames.clear()
      this.arrivalBase = this.drawBase = Infinity
    }
    const window: Window = this.current
    const offset = time - ptsUs / 1000
    switch (stage) {
      case 'web_received':
        window.received++
        window.bytes += bytes ?? 0
        this.arrivalBase = Math.min(offset, this.arrivalBase)
        sample(window.arrival, offset - this.arrivalBase)
        break
      case 'decode_submitted':
        if (this.frames.size >= 32) {
          const eldest = this.frames.keys().next()
          if (!eldest.done) this.frames.delete(eldest.value)
        }
        this.frames.set(ptsUs, { submitted: time })
        break
      case 'decoded': {
        window.decoded++
        const frame = this.frames.get(ptsUs)
        if (frame?.submitted !== undefined) {
          sample(window.decode, time - frame.submitted)
          frame.decoded = time
        }
        this.drawBase = Math.min(offset, this.drawBase)
        sample(window.lag, offset - this.drawBase)
        break
      }
      case 'canvas_drawn': {
        window.drawn++
        const frame = this.frames.get(ptsUs)
        if (frame?.decoded !== undefined) sample(window.draw, time - frame.decoded)
        this.frames.delete(ptsUs)
      }
    }
  }

  private summarize(now: number, roundTrip?: number): RemoteVideoWindow {
    const window = this.current
    return {
      sequence: ++this.sequence,
      windowMs: Math.max(1, duration(now - window.started)),
      received: Math.min(window.received, 6000),
      decoded: Math.min(window.decoded, 6000),
      drawn: Math.min(window.drawn, 6000),
      bytes: Math.min(window.bytes, 1_000_000_000),
      arrivalLagP95Ms: p95(window.arrival),
      decodeP95Ms: p95(window.decode),
      drawP95Ms: p95(window.draw),
      frameLagP95Ms: p95(window.lag),
      roundTripMs: roundTrip === undefined ? undefined : duration(roundTrip),
    }
  }

  private capture(now: number, roundTrip?: number, includeEmpty = false) {
    const hasFrames = this.current.received + this.current.decoded + this.current.drawn > 0
    // A negotiated session with a running (or retrying) media path can truly
    // have zero frames. An untouched viewer or pending authorization cannot.
    const emptyInterval = includeEmpty && this.traceActive && now - this.current.started >= 1
    if (hasFrames || emptyInterval) {
      const value = this.summarize(now, roundTrip)
      if (hasFrames) {
        this.recent.push(value)
        if (this.recent.length > 3) this.recent.shift()
      }
      try { this.onWindow?.(value, this.traceStream) } catch { /* No diagnostic may interrupt playback. */ }
    }
    this.current = emptyWindow(now)
  }

  report(reason?: ViewerDiagnosticReason, roundTrip?: number) {
    this.capture(performance.now(), roundTrip, true)
    return { reason, windows: this.recent.slice() }
  }
}
