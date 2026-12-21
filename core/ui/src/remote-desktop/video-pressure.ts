export type VideoPressure = 'receive' | 'decode'

const WINDOW_MS = 750
const ARRIVAL_BUDGET_MS = 180
const URGENT_RECEIVE_LAG_MS = 330
const URGENT_RECEIVE_PERSIST_MS = 180
const GROWING_RECEIVE_LAG_MS = 160
const GROWING_RECEIVE_WINDOW_MS = 110
const DECODE_BUDGET_MS = 80
const DRAW_BUDGET_MS = 18
const DRAW_RECENT_MS = 1200
const BITRATES = [1, 2, 4, 8, 12, 16].map(mbps => mbps * 1_000_000)

// user:“做，做完再电脑上模拟”+(只在收帧或解码持续排队时降低宿主负荷)。
export class VideoPressureMonitor {
  private arrivalBase = Infinity
  private decodeBase = Infinity
  private lastHeavyDraw = -Infinity
  private since: Partial<Record<VideoPressure, number>> = {}

  draw(now: number, elapsed: number) {
    if (elapsed > DRAW_BUDGET_MS) {
      this.lastHeavyDraw = now
      this.since = {}
    }
  }

  drawingIsSlow(now: number) { return now - this.lastHeavyDraw <= DRAW_RECENT_MS }

  addedReceiveLagMs = 0
  private urgentReceiveSince?: number
  private previousArrival?: { now: number; lag: number }
  private growthSince?: number
  private growthSteps = 0

  arrival(ptsUs: number, now: number, liveRateAdjustment = false) {
    const offset = now - ptsUs / 1000
    this.arrivalBase = Math.min(this.arrivalBase, offset)
    this.addedReceiveLagMs = offset - this.arrivalBase
    // Rate can be changed without a blackout on capable hosts. React earlier
    // to a genuinely growing queue without responding to a single jitter spike.
    const lag = this.addedReceiveLagMs
    const old = this.previousArrival
    this.previousArrival = { now, lag }
    const allowed = liveRateAdjustment && !this.drawingIsSlow(now)
    const interval = old ? now - old.now : Infinity
    if (allowed && old && interval > 0 && interval <= 180
        && lag - old.lag >= Math.max(5, interval * 0.18)) {
      this.growthSince ??= old.now
      ++this.growthSteps
      if (this.growthSteps >= 3 && now - this.growthSince >= GROWING_RECEIVE_WINDOW_MS
          && lag >= GROWING_RECEIVE_LAG_MS) {
        this.growthSince = now
        this.growthSteps = 0
        this.since.receive = now
        return 'receive' as const
      }
    } else {
      // A lone stuck packet or a burst of old frames is not sustained growth.
      this.growthSince = undefined
      this.growthSteps = 0
    }
    if (allowed && lag >= URGENT_RECEIVE_LAG_MS) {
      this.urgentReceiveSince ??= now
      if (now - this.urgentReceiveSince >= URGENT_RECEIVE_PERSIST_MS) {
        this.urgentReceiveSince = now
        this.since.receive = now
        return 'receive' as const
      }
    } else {
      this.urgentReceiveSince = undefined
    }
    return this.observe('receive', now, this.addedReceiveLagMs >= ARRIVAL_BUDGET_MS)
  }

  decode(now: number, elapsed: number) {
    this.decodeBase = Math.min(this.decodeBase, elapsed)
    return this.observe('decode', now, elapsed - this.decodeBase >= DECODE_BUDGET_MS)
  }

  private observe(stage: VideoPressure, now: number, congested: boolean): VideoPressure | undefined {
    if (!congested || this.drawingIsSlow(now)) {
      delete this.since[stage]
      return
    }
    const since = this.since[stage] ?? now
    this.since[stage] = since
    if (now - since < WINDOW_MS) return
    // Adjacent samples are treated as one warning window.
    this.since[stage] = now
    return stage
  }
}

export function lowerVideoProfile(pressure: VideoPressure, currentFps: number | undefined, rates: readonly number[], target: number | undefined, addedReceiveLagMs = 0) {
  const lower = currentFps === undefined ? [] : rates.filter(rate => rate < currentFps)
  const fps = lower.length ? Math.max(...lower) : undefined
  // A deep queue needs spare throughput to drain, not merely less growth.
  // Reserve headroom on the first urgent adjustment.
  const bitrate = pressure === 'receive' && target !== undefined
    ? (addedReceiveLagMs >= GROWING_RECEIVE_LAG_MS ? BITRATES.findLast(rate => rate <= target / 4) : undefined)
      ?? BITRATES.findLast(rate => rate < target)
    : undefined
  return fps === undefined && bitrate === undefined ? undefined : { fps, bitrate }
}
