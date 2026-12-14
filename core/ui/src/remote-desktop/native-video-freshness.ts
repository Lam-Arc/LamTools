/**
 * Observe RELATIVE frame lateness within one owned video generation.
 * Sender PTS is microseconds since its own monotonic generation origin; the
 * viewer uses its own monotonic performance clock. No wall-clock sync needed.
 */
const DELAY_GROWTH_BUDGET_MS = 1250 // same outer budget as the transport's complete-unit read
const PERSIST_FOR_MS = 750
export class NativeVideoFreshnessStall extends Error {
  constructor(readonly waitedForInPlace = false) { super('native video frame delay keeps growing') }
}
export class NativeFrameFreshness {
  private bestOffset?: number
  private aboveSince?: number

  addedLag(senderPtsUs: number, viewerTimeMs: number): number {
    const offset = viewerTimeMs - senderPtsUs / 1000
    return this.bestOffset === undefined ? Infinity : Math.max(0, offset - this.bestOffset)
  }

  observePaint(senderPtsUs: number, viewerTimeMs: number): boolean {
    const offset = viewerTimeMs - senderPtsUs / 1000
    if (this.bestOffset === undefined || offset < this.bestOffset) this.bestOffset = offset
    // A packet can be old on arrival at first paint; this relative observation
    // cannot certify absolute frame age. It reports persistent added lag only.
    if (offset - this.bestOffset <= DELAY_GROWTH_BUDGET_MS) {
      this.aboveSince = undefined
      return false
    }
    if (this.aboveSince === undefined) {
      this.aboveSince = viewerTimeMs
      return false
    }
    return viewerTimeMs - this.aboveSince >= PERSIST_FOR_MS
  }
}
