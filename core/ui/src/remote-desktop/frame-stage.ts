import type { NativeFrameRow, RemoteSessionTrace, TraceClock, TraceFrameRow } from './session-trace'

export const enum FrameFlag {
  Key = 1, Recovery = 2, Stale = 4, Replaced = 8, TooOld = 16, DecodeError = 32, Incomplete = 64,
}
export type FrameStage = 'web_received' | 'decode_submitted' | 'decoded' | 'canvas_drawn' | 'frame_dropped'
export type MediaRoute = 'unknown' | 'direct' | 'relay' | 'mixed'
export type NativeFrameDrain = {
  rows: NativeFrameRow[]; dropped: number; nativeNowUs: number; flowTag?: string; mediaRoute?: MediaRoute
  quicRttUs?: number | null
}
const DOMAIN = 'sunday-trace-flow-v1:'
const FLAG_MAX = 0x7f
const MAX_PENDING = 256
const MAX_BATCH_ROWS = 16
const RETAIN_US = 1_750_000
const MAX_UNSEALED_FLOWS = 4
const us = () => Math.max(0, Math.round(performance.now() * 1000))
const isInt = (v: unknown): v is number => typeof v === 'number' && Number.isSafeInteger(v) && v >= 0
const TAG = /^[a-f0-9]{24}$/

export async function mediaFlowTag(wireGeneration: string): Promise<string | undefined> {
  if (!/^[A-Za-z0-9_-]{22}$/.test(wireGeneration) || !globalThis.crypto?.subtle) return
  try {
    const tagged = new TextEncoder().encode(DOMAIN + wireGeneration)
    const hash = new Uint8Array(await globalThis.crypto.subtle.digest('SHA-256', tagged))
    return Array.from(hash.slice(0, 12), x => x.toString(16).padStart(2, '0')).join('')
  } catch { return undefined }
}

type Frame = { row: TraceFrameRow; lastUs: number; final: boolean }
type Flow = { stream: number; tag?: string; hash: Promise<void>; frames: Map<number, Frame>; sealed: boolean; loss: number }

export class RemoteFrameTrace {
  private flows = new Map<string, Flow>() // ephemeral wire handle; the raw key is never sent/persisted
  private active?: Flow
  private generation?: string
  private dropped = 0
  private nativeWatermarks = new Map<string, { lastPath?: number; lastRtt?: number }>()

  constructor(private readonly trace: RemoteSessionTrace, private readonly nowUs = us,
    private readonly deriveTag = mediaFlowTag) {}

  // This does not send, log or touch disk. Maps/counts cover a couple seconds of display work.
  frame(generation: string, stream: number, stage: FrameStage, seq: number, at: number,
    bytes?: number | null, flags = 0) {
    if (!isInt(seq) || !isInt(at) || !isInt(stream)) return
    let flow = this.active
    if (!flow || this.generation !== generation) {
      if (flow) flow.sealed = true
      this.generation = generation
      flow = this.flows.get(generation)
      if (!flow) {
        const created: Flow = { stream, frames: new Map(), sealed: false, loss: 0, hash: Promise.resolve() }
        created.hash = this.deriveTag(generation).then(tag => { if (tag && TAG.test(tag)) created.tag = tag }).catch(() => {})
        this.flows.set(generation, created)
        while (this.flows.size > MAX_UNSEALED_FLOWS) {
          const first = this.flows.entries().next().value as [string, Flow] | undefined
          if (!first) break
          this.dropped += first[1].frames.size + first[1].loss
          this.flows.delete(first[0])
        }
        flow = created
      }
      this.active = flow
    }
    if (flow.sealed) return
    let item = flow.frames.get(seq)
    if (!item) {
      if (flow.frames.size >= MAX_PENDING) {
        const earliest = flow.frames.keys().next()
        if (!earliest.done) flow.frames.delete(earliest.value)
        flow.loss++
      }
      item = { row: [seq, null, null, null, null, null, 0], lastUs: at, final: false }
      flow.frames.set(seq, item)
    }
    const row = item.row
    if (stage === 'web_received') { row[1] = at; row[5] = isInt(bytes) && bytes <= 2_097_152 ? bytes : null }
    if (stage === 'decode_submitted') row[2] = at
    if (stage === 'decoded') row[3] = at
    if (stage === 'canvas_drawn') { row[4] = at; item.final = true }
    if (stage === 'frame_dropped') item.final = true
    if (isInt(flags)) row[6] |= flags & FLAG_MAX
    item.lastUs = Math.max(item.lastUs, at)
  }

  endStream(stream: number) {
    if (this.active?.stream === stream) this.active.sealed = true
    this.flushReady()
  }

  // Called from the shared checkpoint, never the decode callback.
  flushReady(end = false) {
    const time = this.nowUs()
    for (const [generation, flow] of this.flows) {
      if (!flow.tag) {
        if (end) { this.dropped += flow.frames.size + flow.loss; this.flows.delete(generation) }
        continue
      }
      const rows: TraceFrameRow[] = []
      for (const [seq, item] of flow.frames) {
        if (!item.final && !end && !flow.sealed && time - item.lastUs < RETAIN_US) continue
        if (!item.final) item.row[6] |= FrameFlag.Incomplete
        rows.push(item.row)
        flow.frames.delete(seq)
      }
      rows.sort((a, b) => a[0] - b[0])
      for (let i = 0; i < rows.length; i += MAX_BATCH_ROWS) {
        this.trace.note('frame-batch', { stream: flow.stream, flowTag: flow.tag, rows: rows.slice(i, i + MAX_BATCH_ROWS) })
      }
      if (flow.loss) {
        this.trace.note('buffer-loss', { stream: flow.stream, code: 2, value: Math.min(flow.loss, 1_000_000_000) })
        flow.loss = 0
      }
      if (flow.sealed || end) { this.flows.delete(generation); this.nativeWatermarks.delete(flow.tag) }
    }
    if (this.dropped) {
      this.trace.note('buffer-loss', { code: 2, value: Math.min(this.dropped, 1_000_000_000) })
      this.dropped = 0
    }
  }

  ingestNative(stream: number, value: NativeFrameDrain, before: number, after: number) {
    const tag = typeof value.flowTag === 'string' && TAG.test(value.flowTag) ? value.flowTag : this.active?.tag
    if (!tag) {
      this.dropped += (Array.isArray(value.rows) ? value.rows.length : 0) + (isInt(value.dropped) ? value.dropped : 0)
      return
    }
    const rows = Array.isArray(value.rows) ? value.rows.slice(0, 64).filter(row =>
      Array.isArray(row) && row.length === 3 && row.every(isInt) && row[2] <= 2_097_152) : []
    for (let i = 0; i < rows.length; i += MAX_BATCH_ROWS) {
      this.trace.note('native-recv-batch', { stream, flowTag: tag, nativeRows: rows.slice(i, i + MAX_BATCH_ROWS) })
    }
    if (isInt(value.dropped) && value.dropped) this.trace.note('buffer-loss', { stream, code: 3, value: Math.min(value.dropped, 1_000_000_000) })
    if (isInt(value.nativeNowUs) && isInt(before) && isInt(after) && before <= after) {
      this.trace.note('native-clock', { stream, flowTag: tag, clock: [before, value.nativeNowUs, value.nativeNowUs, after] })
    }
    const code = value.mediaRoute === 'direct' ? 1 : value.mediaRoute === 'relay' ? 2 : value.mediaRoute === 'mixed' ? 3 : 0
    const rtt = isInt(value.quicRttUs) ? value.quicRttUs : undefined
    const prev = this.nativeWatermarks.get(tag)
    if (!prev || prev.lastPath !== code || prev.lastRtt !== rtt) {
      this.trace.note('media-route', { stream, flowTag: tag, code, value: rtt })
      this.nativeWatermarks.set(tag, { lastPath: code, lastRtt: rtt })
      while (this.nativeWatermarks.size > MAX_UNSEALED_FLOWS) {
        const first = this.nativeWatermarks.keys().next(); if (first.done) break; this.nativeWatermarks.delete(first.value)
      }
    }
  }

  clock(t0: number, t1: number, t2: number, t3: number) {
    const values: TraceClock = [t0, t1, t2, t3]
    if (!values.every(isInt) || t0 > t3 || t1 > t2) return
    this.trace.note('clock-sync', { stream: this.active?.stream ?? 0, flowTag: this.active?.tag, clock: values })
  }
}
