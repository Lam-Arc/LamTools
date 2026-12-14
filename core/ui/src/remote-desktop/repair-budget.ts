/**
 * Local waits are independent of the frame-age gate. More time to receive
 * and prove freshly captured video must never make an old picture eligible.
 * PTS intervals come from the sender, not a burst of buffered arrivals.
 */
const clamp = (value: number, min: number, max: number) => Math.min(max, Math.max(min, value))
const finite = (value: number, fallback: number) => Number.isFinite(value) ? value : fallback

export class NativeRepairBudget {
  private cadenceMs = 1000 / 30
  private paintedRoundTripMs = 0

  sampleFrameInterval(intervalMs: number) {
    if (!Number.isFinite(intervalMs) || intervalMs < 8 || intervalMs > 175) return
    this.cadenceMs += (intervalMs - this.cadenceMs) * .2
  }

  samplePaintRoundTrip(roundTripMs: number) {
    if (!Number.isFinite(roundTripMs) || roundTripMs < 0) return
    const sample = Math.min(roundTripMs, 1_500)
    // Listen promptly to degradation, but don't forget it at one lucky ACK.
    this.paintedRoundTripMs = Math.max(sample, this.paintedRoundTripMs * .7)
  }

  deadlines(addedArrivalMs: number) {
    const cadence = clamp(this.cadenceMs, 12, 150)
    const rtt = clamp(this.paintedRoundTripMs, 0, 410)
    const queue = clamp(finite(addedArrivalMs, 0), 0, 1_500)
    return {
      keyframeMs: Math.round(clamp(390 + 2 * cadence + rtt * .65 + queue * .08, 390, 900)),
      paintAckMs: Math.round(clamp(2 * rtt + 2 * cadence + 120, 750, 1_150)),
    }
  }
}


// Retain the longer IDR budget for sparse or draining links. Only keep the
// old early cutoff when we've positively measured a still-deep ordered queue.
export class DeepFifoGuard {
  static readonly checkAfterMs = 390
  private static readonly deepAgeMs = 900
  private static readonly minSamples = 3
  private static readonly minSampleSpanMs = 140
  private static readonly newestSampleMaxAgeMs = 170
  private static readonly meaningfulProgressMs = 100

  private best = Infinity
  private readonly recent: { at: number; age: number }[] = []

  constructor(private readonly ageAtRefresh: number) {}

  observeOldPicture(at: number, age: number) {
    if (!Number.isFinite(at) || !Number.isFinite(age) || age < 0) return
    const last = this.recent[this.recent.length - 1]
    if (last && at < last.at) return
    this.best = Math.min(this.best, age)
    this.recent.push({ at, age })
    if (this.recent.length > DeepFifoGuard.minSamples) this.recent.shift()
  }

  shouldReopen(at: number) {
    if (!Number.isFinite(at) || !Number.isFinite(this.ageAtRefresh)
        || this.ageAtRefresh < DeepFifoGuard.deepAgeMs
        || this.ageAtRefresh - this.best >= DeepFifoGuard.meaningfulProgressMs
        || this.recent.length < DeepFifoGuard.minSamples) return false
    const first = this.recent[0]!
    const last = this.recent[this.recent.length - 1]!
    return this.recent.every(sample => sample.age >= DeepFifoGuard.deepAgeMs)
      && last.at - first.at >= DeepFifoGuard.minSampleSpanMs
      && at >= last.at && at - last.at <= DeepFifoGuard.newestSampleMaxAgeMs
  }
}
