// Authorized remote video delivery. Measure complete SCV2 access units received
// from the owned native handle, before any decode, skip, or paint decision.
export type VideoDeliveryFeedback = Readonly<{
  seq: number
  windowMs: number
  receivedBytes: number
  latestPtsUs: number
  pressureMs: number | null
}>
export type VideoDeliverySample = Readonly<{ feedback: VideoDeliveryFeedback; measuredAt: number }>

export const DELIVERY_WINDOW_MS = 750
export const MAX_DELIVERY_AGE_MS = 1_500
const MAX_BYTES = 32 * 1024 * 1024
const MAX_SEQUENCE = 0x7fffffff
const BUSY_LAG_MS = 180
const MIN_BUSY_OBSERVATION_MS = 180
const MIN_BUSY_UNITS = 3

export class NativeVideoDelivery {
  private startMs: number | undefined
  private bytes = 0
  private lastPtsUs = -1
  private highStartedMs: number | undefined
  private highUnits = 0
  private nextSeq = 1

  observe(ptsUs: number, payloadBytes: number, at: number, addedArrivalMs: number | null): VideoDeliverySample | undefined {
    if (!Number.isSafeInteger(ptsUs) || ptsUs <= this.lastPtsUs || !Number.isSafeInteger(payloadBytes)
        || payloadBytes <= 0 || payloadBytes > MAX_BYTES || !Number.isFinite(at)) return
    const start = this.startMs
    if (start !== undefined && at < start) return
    this.lastPtsUs = ptsUs
    const late = addedArrivalMs !== null && Number.isFinite(addedArrivalMs) && addedArrivalMs >= BUSY_LAG_MS
    if (start === undefined || at - start > MAX_DELIVERY_AGE_MS) {
      // With no recent start, a partial old window isn't a capacity sample.
      this.startMs = at
      this.bytes = 0
      this.highStartedMs = late ? at : undefined
      this.highUnits = late ? 1 : 0
      return
    }

    this.bytes += payloadBytes
    if (late) {
      this.highStartedMs ??= at
      if (this.highUnits < MIN_BUSY_UNITS) this.highUnits++
    } else {
      this.highStartedMs = undefined
      this.highUnits = 0
    }
    const duration = at - start
    if (duration < DELIVERY_WINDOW_MS) return

    const enoughEvidence = this.highStartedMs !== undefined && this.highUnits >= MIN_BUSY_UNITS
      && at - this.highStartedMs >= MIN_BUSY_OBSERVATION_MS
    const bytes = this.bytes
    this.startMs = at
    this.bytes = 0
    // Do not turn a small healthy frame, idle scene, or local drawing/decoder
    // stall into a network limit. Only sustained complete-frame arrival lag
    // makes the measured service rate useful; no idle heartbeat is required.
    if (!enoughEvidence || addedArrivalMs === null || bytes > MAX_BYTES || this.nextSeq > MAX_SEQUENCE) return
    return {
      measuredAt: at,
      feedback: {
        seq: this.nextSeq++, windowMs: Math.round(duration), receivedBytes: bytes,
        latestPtsUs: ptsUs, pressureMs: Math.min(60_000, Math.round(addedArrivalMs)),
      },
    }
  }
}

export function deliveryMaySend(sample: VideoDeliverySample, now: number, latestPaintProofPtsUs: number | undefined) {
  return latestPaintProofPtsUs !== undefined && Number.isSafeInteger(latestPaintProofPtsUs)
    && sample.feedback.latestPtsUs >= latestPaintProofPtsUs
    && now >= sample.measuredAt && now - sample.measuredAt <= MAX_DELIVERY_AGE_MS
}
