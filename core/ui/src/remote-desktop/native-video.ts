/** Within the existing Sunday viewer; no device discovery, credentials or fallback. */

import { NativeFrameFreshness, NativeVideoFreshnessStall } from './native-video-freshness.ts'
import type { CrossDeskNativePort } from './crossdesk-original'
import { VideoPressureMonitor, type VideoPressure } from './video-pressure.ts'
import { DeepFifoGuard, NativeRepairBudget } from './repair-budget.ts'
import { NativeVideoDelivery, type VideoDeliverySample } from './video-delivery.ts'

import { videoTraceCode } from './viewer-diagnostics.ts'
import { FrameFlag, type FrameStage, type NativeFrameDrain } from './frame-stage'

export type VideoTraceKind = 'stream-open' | 'stream-close' | 'first-frame-decoded'
  | 'first-frame-drawn' | 'draw-ack' | 'pressure' | 'stale-frame-drop'
  | 'refresh-keyframe-drawn' | 'decode-error' | 'transport-error' | 'recovery-wait'
export type VideoTrace = (kind: VideoTraceKind,
  detail?: { code?: number; ms?: number; value?: number; aux?: number }) => void

type BinaryReply = ArrayBuffer | Uint8Array | number[]
type Unit = { data: Uint8Array; timestamp: number; key: boolean; receipt?: string }
export type MediaScope = Readonly<{ peer: string; session: string }>
export type MediaHandle = Readonly<MediaScope & { generation: string; handle: number }>

export interface NativeMediaPort {
  readonly crossDesk?: CrossDeskNativePort
  open(scope: MediaScope, signal: AbortSignal, traceEnabled?: boolean): Promise<MediaHandle>
  next(handle: MediaHandle, signal: AbortSignal): Promise<BinaryReply | null>
  drawn(handle: MediaHandle, receipt: string, signal: AbortSignal): Promise<boolean>
  close(handle: MediaHandle): Promise<void>
  traceConfigure?(handle: MediaHandle, enabled: boolean): Promise<void>
  traceDrain?(handle: MediaHandle): Promise<NativeFrameDrain>
}

const MAX_FRAME = 2 * 1024 * 1024
const HEADER = 33
const MAX_PENDING_DECODE = 2
const DECODE_CAPACITY_DEADLINE_MS = 250
const MAX_RECOVERED_ADDED_LAG_MS = 360
const RECOVERY_COOLDOWN_MS = 4000
const toHex = (bytes: Uint8Array) => [...bytes].map(value => value.toString(16).padStart(2, '0')).join('')
function inputToken(receipt: string): string {
  const bytes = receipt.match(/../g)!.map(byte => Number.parseInt(byte, 16))
  return btoa(String.fromCharCode(...bytes)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}

export function parseVideoUnit(input: BinaryReply): Unit {
  const bytes = input instanceof Uint8Array ? input : new Uint8Array(input)
  if (bytes.byteLength < HEADER || bytes[0] !== 83 || bytes[1] !== 67 || bytes[2] !== 86 || bytes[3] !== 50) {
    throw new Error('invalid video framing')
  }
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength)
  const size = view.getUint32(4)
  const timestamp = Number(view.getBigUint64(8))
  const key = bytes[16] === 1
  const proof = bytes.subarray(17, HEADER)
  const hasReceipt = proof.some(value => value !== 0)
  if (size > MAX_FRAME || !size || size !== bytes.byteLength - HEADER || bytes[16]! > 1
      || !Number.isSafeInteger(timestamp) || (hasReceipt && !key)) {
    throw new Error('invalid video framing')
  }
  return { timestamp, key, receipt: hasReceipt ? toHex(proof) : undefined, data: bytes.subarray(HEADER) }
}

function annexBCodec(first: Unit): string | undefined {
  if (!first.key) return
  let sps: string | undefined
  let pps = false
  let idr = false
  for (let i = 0; i + 3 < first.data.length; i++) {
    if (first.data[i] !== 0 || first.data[i + 1] !== 0 || first.data[i + 2] !== 1) continue
    const type = first.data[i + 3]! & 31
    if (type === 7 && i + 6 < first.data.length) sps = 'avc1.' + toHex(first.data.subarray(i + 4, i + 7))
    pps ||= type === 8
    idr ||= type === 5
  }
  return pps && idr ? sps : undefined
}

export type FreshFrameRequestResult = boolean | 'revoked'
export type NativeVideoObserver = (generation: string,
  stage: 'web_received' | 'decode_submitted' | 'decoded' | 'canvas_drawn',
  ptsUs: number, monotonicUs: number, payloadBytes: number | null,
) => void

export type FrameStageObserver = {
  frame(generation: string, stage: FrameStage, ptsUs: number, viewerUs: number, bytes: number | null, flags?: number): void
  handleOpened(port: NativeMediaPort, handle: MediaHandle): void
  handleClosing(port: NativeMediaPort, handle: MediaHandle): void
}
/** The viewer clears control on end/abort, and supplies a synchronous canvas paint. */
export async function playNativeVideo(
  port: NativeMediaPort,
  scope: MediaScope,
  signal: AbortSignal,
  paint: (frame: VideoFrame) => boolean,
  onInputReady: (controlProof: string, proofPtsUs: number) => void,
  onPayloadReceived?: (videoBytes: number) => void,
  qaObserve?: NativeVideoObserver,
  onRoundTrip?: (elapsedMs: number) => void,
  shouldResync?: () => boolean,
  onPressure?: (pressure: VideoPressure, addedReceiveLagMs: number) => void,
  requestFreshFrame?: () => Promise<FreshFrameRequestResult>,
  trace?: VideoTrace,
  terminalHold?: () => Promise<void> | undefined,
  frameTrace?: FrameStageObserver,
  onDelivery?: (sample: VideoDeliverySample) => void,
): Promise<void> {
  const note: VideoTrace = (kind, detail) => {
    try { trace?.(kind, detail) } catch { /* Diagnostics cannot change media behavior. */ }
  }
  const codes = videoTraceCode
  const opening = trace ? performance.now() : 0
  if (trace) note('stream-open', { code: codes.start })
  if (!globalThis.isSecureContext || typeof globalThis.VideoDecoder !== 'function') {
    if (trace) note('stream-open', { code: codes.unsupported, ms: performance.now() - opening })
    throw new Error('H.264 decoding unavailable')
  }
  if (signal.aborted) {
    if (trace) note('stream-open', { code: codes.aborted, ms: performance.now() - opening })
    return
  }
  let handle: MediaHandle
  try {
    handle = await port.open(scope, signal, frameTrace ? true : undefined)
  } catch (cause) {
    if (trace) note('stream-open', { code: signal.aborted ? codes.aborted : codes.transport,
      ms: performance.now() - opening })
    throw cause
  }
  if (handle.peer !== scope.peer || handle.session !== scope.session || !/^[A-Za-z0-9_-]{22}$/.test(handle.generation)) {
    // A malformed bridge result is not evidence we own any other peer's stream.
    if (trace) note('stream-open', { code: codes.invalid, ms: performance.now() - opening })
    throw new Error('Video belongs to another session')
  }
  const opened = trace ? performance.now() : 0
  if (trace) note('stream-open', { code: codes.ok, ms: opened - opening })
  let closing: Promise<void> | undefined
  const close = () => closing ??= port.close(handle).catch(() => {})
  try { frameTrace?.handleOpened(port, handle) } catch { /* Diagnostic hooks may not block playback. */ }
  const abort = () => { void close() }
  signal.addEventListener('abort', abort, { once: true })
  if (signal.aborted) abort()
  const observe = (stage: FrameStage, ptsUs: number, payloadBytes: number | null = null, monotonicUs?: number, flags = 0) => {
    if ((!qaObserve && !frameTrace) || !current()) return
    const at = monotonicUs ?? Math.floor(performance.now() * 1000)
    try {
      if (stage !== 'frame_dropped') qaObserve?.(handle.generation, stage, ptsUs, at, payloadBytes)
      frameTrace?.frame(handle.generation, stage, ptsUs, at, payloadBytes, flags)
    } catch { /* A QA counter must never fail playback. */ }
  }
  let decoder: VideoDecoder | undefined
  let failure: Error | undefined
  let first: { timestamp: number; receipt: string } | undefined
  let ack: Promise<void> | undefined
  let heartbeat: ReturnType<typeof setInterval> | undefined
  let proofInFlight: { epoch: number; sent: Promise<boolean> } | undefined
  let proofEpoch = 0
  let repair: {
    deadline: number
    paintAckMs: number
    candidate: boolean
    fifo: DeepFifoGuard
    expires: ReturnType<typeof setTimeout>
  } | undefined
  let lastRepairMs = -Infinity
  // Random receipts stay local to this already-authorized media handle.
  // A previous successful IDR must never be reinterpreted as a replacement.
  const confirmedReceipts = new Set<string>()
  const freshness = new NativeFrameFreshness()
  const repairBudget = new NativeRepairBudget()
  let firstConfirmed = false
  let previous = -1
  let ended = false
  const current = () => !signal.aborted && !ended
  const pressure = new VideoPressureMonitor()
  const delivery = onDelivery ? new NativeVideoDelivery() : undefined
  let decoderPressureUntil = -Infinity
  const submissions = new Map<number, number>()
  let pendingFrame: VideoFrame | undefined
  let paintFrameId: number | undefined
  let lastPainted = -1
  let mediaEndCode: number = codes.closed
  let initialDecodedNoted = false
  let repairDrops = 0
  let repairKeyDrops = 0

  function noteRepairDrops() {
    if (trace && (repairDrops || repairKeyDrops)) {
      note('stale-frame-drop', { code: codes.proof, value: repairDrops, aux: repairKeyDrops })
      repairDrops = repairKeyDrops = 0
    }
  }

  function repairExpired(stage: 1 | 2, budget: number) {
    if (trace) note('recovery-wait', { code: codes.repair, ms: budget, aux: stage })
    return setTimeout(() => {
      // 1 waits for a new authorized picture; 2 for decode, real paint and ACK.
      // A time limit here doesn't determine which part of the media path failed.
      if (trace) note('recovery-wait', { code: codes.timeout, ms: budget, aux: stage })
      fail(new NativeVideoFreshnessStall(true), codes.timeout)
    }, budget)
  }

  function render(frame: VideoFrame) {
    try {
      if (!current() || failure || terminalHold?.() || frame.timestamp <= lastPainted) return
      const start = performance.now()
      if (repair && frame.timestamp === first?.timestamp
          && freshness.addedLag(frame.timestamp, start) > MAX_RECOVERED_ADDED_LAG_MS) {
        mediaEndCode = codes.stalePaint
        observe('frame_dropped', frame.timestamp, null, undefined, FrameFlag.TooOld)
        if (trace) note('stale-frame-drop', { code: codes.stalePaint, ms: freshness.addedLag(frame.timestamp, start), value: 1 })
        throw new NativeVideoFreshnessStall(true)
      }
      if (!paint(frame)) {
        observe('frame_dropped', frame.timestamp, null, undefined, FrameFlag.Incomplete)
        throw new Error('Video was not drawn')
      }
      const finished = performance.now()
      pressure.draw(finished, finished - start)
      lastPainted = frame.timestamp
      observe('canvas_drawn', frame.timestamp, null, Math.floor(finished * 1000))
      const proof = first
      if (!ack && proof && frame.timestamp === proof.timestamp) {
        if (trace) note(repair ? 'refresh-keyframe-drawn' : 'first-frame-drawn',
          { code: codes.ok, ms: finished - opened })
        freshness.observePaint(frame.timestamp, finished)
        ack = acknowledge(proof.receipt, frame.timestamp)
      }
    } catch (cause) {
      fail(cause)
    } finally { frame.close() }
  }

  // user:“手机始终优先画最新帧”+(等屏幕刷新时只留一张已解码画面，及时释放被替换的帧)。
  function present(frame: VideoFrame) {
    if (!ack && first?.timestamp === frame.timestamp) {
      render(frame) // The first proof must correspond to a real draw.
      if (ack && pendingFrame && paintFrameId === undefined) paintFrameId = requestAnimationFrame(drawPending)
      return
    }
    if (frame.timestamp <= Math.max(lastPainted, pendingFrame?.timestamp ?? -1)) {
      observe('frame_dropped', frame.timestamp, null, undefined, FrameFlag.Replaced)
      frame.close()
      return
    }
    if (pendingFrame) observe('frame_dropped', pendingFrame.timestamp, null, undefined, FrameFlag.Replaced)
    pendingFrame?.close()
    pendingFrame = frame
    if (ack && paintFrameId === undefined) paintFrameId = requestAnimationFrame(drawPending)
  }

  function drawPending() {
    paintFrameId = undefined
    const frame = pendingFrame
    pendingFrame = undefined
    if (frame) render(frame)
  }

  function reportPressure(cause: VideoPressure | undefined, decodeMs?: number) {
    if (!firstConfirmed || !cause) return
    if (trace) note('pressure', { code: cause === 'receive' ? codes.receive : codes.decode,
      ms: cause === 'receive' ? pressure.addedReceiveLagMs : decodeMs })
    if (delivery && cause === 'decode') decoderPressureUntil = performance.now() + 750
    onPressure?.(cause, pressure.addedReceiveLagMs)
  }

  let wakeDecoderWait: (() => void) | undefined
  const fail = (cause: unknown, code?: number) => {
    if (!current() || failure) return
    if (code !== undefined) mediaEndCode = code
    failure = cause instanceof Error ? cause : new Error(String(cause))
    wakeDecoderWait?.()
    // Release a pending read on this handle; no other decoder/generation is owned here.
    void close()
  }

  function beginRepair(trigger: number): boolean {
    if (!requestFreshFrame || !firstConfirmed || repair) return false
    const now = performance.now()
    if (now - lastRepairMs < RECOVERY_COOLDOWN_MS) return false
    lastRepairMs = now
    const activeEpoch = ++proofEpoch
    firstConfirmed = false
    clearInterval(heartbeat)
    heartbeat = undefined
    first = undefined
    ack = undefined
    wakeDecoderWait?.()
    if (decoder && decoder.state !== 'closed') decoder.close()
    decoder = undefined
    submissions.clear()
    if (paintFrameId !== undefined) cancelAnimationFrame(paintFrameId)
    paintFrameId = undefined
    const pendingWasDiscarded = pendingFrame ? 1 : 0
    if (pendingFrame) observe('frame_dropped', pendingFrame.timestamp, null, undefined, FrameFlag.Replaced)
    pendingFrame?.close()
    pendingFrame = undefined
    // A new receipt can only be produced after Core accepts refresh and
    // issues its next epoch's keyframe. The HTTP response can arrive later
    // than that picture; neither a delayed reply nor a failed transport RPC
    // should prevent rendering it and asking Core to prove the current paint.
    const arrivalLag = pressure.addedReceiveLagMs
    const budget = repairBudget.deadlines(arrivalLag)
    // Keep the trigger, liveness result, and eventual paint proof separate.
    if (trace) {
      note('stale-frame-drop', { code: trigger, value: pendingWasDiscarded })
      note('recovery-wait', { code: codes.repair, ms: budget.keyframeMs, aux: 1 })
    }
    const timeout = (code: number = codes.timeout) => {
      if (trace) note('recovery-wait', { code, ms: performance.now() - now, aux: 1 })
      fail(new NativeVideoFreshnessStall(true), code)
    }
    const attempt = {
      deadline: now + budget.keyframeMs, paintAckMs: budget.paintAckMs, candidate: false,
      fifo: new DeepFifoGuard(arrivalLag),
      expires: setTimeout(() => {
        if (repair !== attempt || attempt.candidate || !current() || failure) return
        const moment = performance.now()
        // The old wait length still applies to known blocked queues. A noisy
        // pause, a queue demonstrably catching up or absent data is not proof
        // of deep FIFO. Reuse one timer for the remaining bounded allowance.
        const left = attempt.deadline - moment
        if (left <= 0) timeout()
        else if (attempt.fifo.shouldReopen(moment)) timeout(codes.stale)
        else attempt.expires = setTimeout(timeout, left)
      }, DeepFifoGuard.checkAfterMs),
    }
    repair = attempt
    void Promise.resolve().then(requestFreshFrame).then(result => {
      if (!current() || proofEpoch !== activeEpoch) return
      if (result === 'revoked') { timeout(codes.denied); return }
      if (repair !== attempt) return
      if (result || attempt.candidate) return
      // A definite negative reply reduces the no-picture wait, but never
      // invalidates an actual candidate already queued or in the decoder.
      const left = attempt.deadline - performance.now()
      if (left > 180) {
        clearTimeout(attempt.expires)
        attempt.expires = setTimeout(() => timeout(codes.rejected), 180)
      }
    }).catch(() => {
      // An RPC transport rejection is not a Core verdict. The bounded media
      // wait and the fresh paint acknowledgement are still authoritative.
    })
    return true
  }

  function waitForDecoderCapacity(active: VideoDecoder): Promise<void> {
    return new Promise(resolve => {
      const deadline = performance.now() + DECODE_CAPACITY_DEADLINE_MS
      const eventSupported = 'ondequeue' in active
      let timer: ReturnType<typeof setTimeout> | undefined
      function done() {
        if (timer !== undefined) clearTimeout(timer)
        if (eventSupported) active.removeEventListener('dequeue', check)
        signal.removeEventListener('abort', done)
        if (wakeDecoderWait === done) wakeDecoderWait = undefined
        resolve()
      }
      function check(): boolean {
        if (!current() || failure || active.decodeQueueSize < MAX_PENDING_DECODE
            || performance.now() >= deadline) {
          done()
          return true
        }
        return false
      }
      function pollCompatibility() {
        if (!check()) timer = setTimeout(pollCompatibility, Math.min(6, Math.max(0, deadline - performance.now())))
      }
      // A dequeue is just a hint; it can be coalesced or occur during reset.
      // Register before rechecking and always bound the wait.
      if (eventSupported) active.addEventListener('dequeue', check)
      signal.addEventListener('abort', done, { once: true })
      wakeDecoderWait = done
      if (check()) return
      if (eventSupported) timer = setTimeout(done, Math.max(0, deadline - performance.now()))
      else pollCompatibility()
    })
  }
  async function acknowledge(receipt: string, proofPtsUs?: number) {
    const initial = proofPtsUs !== undefined
    const epoch = proofEpoch
    if (!current() || failure || terminalHold?.()) return
    const pending = proofInFlight
    if (pending?.epoch === epoch) {
      if (!initial) return
      await pending.sent.catch(() => false)
    }
    // Older periodic acknowledgements own their own proof/epoch and can finish
    // late without blocking or counting as this replacement's confirmation.
    if (!current() || failure || terminalHold?.() || epoch !== proofEpoch) return
    const started = performance.now()
    const sent = Promise.resolve().then(() => port.drawn(handle, receipt, signal))
    const pendingProof = { epoch, sent }
    proofInFlight = pendingProof
    try {
      if (!await sent) {
        if (trace && epoch === proofEpoch && current()) note('draw-ack',
          { code: codes.denied, ms: performance.now() - started, aux: initial ? (repair ? 2 : 1) : 0 })
        if (epoch === proofEpoch) mediaEndCode = codes.denied
        throw new Error('Video session ended')
      }
      if (!current() || failure || terminalHold?.() || epoch !== proofEpoch) return
      if (trace && initial) note('draw-ack', { code: codes.ok, ms: performance.now() - started, aux: repair ? 2 : 1 })
      // user:“网络状态简化显示，小字FPS/延迟/网速”+(复用现有画面确认计时，不增加探测请求)。
      if (current() && !failure) {
        const elapsed = performance.now() - started
        repairBudget.samplePaintRoundTrip(elapsed)
        onRoundTrip?.(elapsed)
      }
      if (proofPtsUs !== undefined && current() && !failure) {
        firstConfirmed = true
        confirmedReceipts.add(receipt)
        const proof = repair ? inputToken(receipt) : handle.generation
        if (repair) {
          clearTimeout(repair.expires)
          repair = undefined
        }
        onInputReady(proof, proofPtsUs)
        heartbeat = setInterval(() => { void acknowledge(receipt) }, 5000)
      }
    } catch (cause) {
      if (epoch === proofEpoch) {
        if (trace && current() && mediaEndCode !== codes.denied) note('draw-ack',
          { code: codes.transport, ms: performance.now() - started, aux: initial ? (repair ? 2 : 1) : 0 })
        fail(cause, mediaEndCode === codes.denied ? codes.denied : codes.transport)
      }
    } finally {
      if (proofInFlight === pendingProof) proofInFlight = undefined
    }
  }
  try {
    while (current()) {
      if (failure) throw failure
      const beforeRead = terminalHold?.()
      if (beforeRead) { await beforeRead; return }
      const raw = await port.next(handle, signal).catch(cause => {
        if (!signal.aborted && !failure) {
          mediaEndCode = codes.transport
          if (trace) note('transport-error', { code: codes.transport })
        }
        throw failure ?? cause
      })
      if (!current()) return
      const afterRead = terminalHold?.()
      if (afterRead) { await afterRead; return }
      if (failure) throw failure
      if (raw === null) break
      let unit: Unit
      try {
        unit = parseVideoUnit(raw)
        if (unit.timestamp <= previous) throw new Error('out-of-order video')
      } catch (cause) {
        mediaEndCode = codes.invalid
        if (trace) note('transport-error', { code: codes.invalid })
        throw cause
      }
      if (previous >= 0) repairBudget.sampleFrameInterval((unit.timestamp - previous) / 1000)
      previous = unit.timestamp
      onPayloadReceived?.(unit.data.byteLength)
      const arrived = performance.now()
      observe('web_received', unit.timestamp, unit.data.byteLength, Math.floor(arrived * 1000),
        (unit.key ? FrameFlag.Key : 0) | (unit.receipt && repair ? FrameFlag.Recovery : 0))
      reportPressure(pressure.arrival(unit.timestamp, arrived, Boolean(requestFreshFrame)))
      if (delivery && current()) {
        const lag = arrived < decoderPressureUntil || pressure.drawingIsSlow(arrived)
          ? null : pressure.addedReceiveLagMs
        const sample = delivery.observe(unit.timestamp, unit.data.byteLength, arrived, lag)
        if (sample) {
          try { onDelivery?.(sample) } catch { /* Feedback cannot interrupt video. */ }
        }
      }
      if (!current()) return
      if (!decoder) {
        if (repair) {
          // Once we reset our decoder, old deltas cannot be used. A plain
          // periodic key frame can also be stale: only the new host receipt
          // identifies the post-request independently decodable picture.
          if (!unit.receipt || confirmedReceipts.has(unit.receipt)) {
            observe('frame_dropped', unit.timestamp, null, undefined, FrameFlag.Stale)
            if (trace) {
              if (unit.key) repairKeyDrops++
              else repairDrops++
            }
            repair.fifo.observeOldPicture(arrived, pressure.addedReceiveLagMs)
            continue
          }
          noteRepairDrops()
          const addedLag = freshness.addedLag(unit.timestamp, performance.now())
          if (addedLag > MAX_RECOVERED_ADDED_LAG_MS) {
            mediaEndCode = codes.stale
            observe('frame_dropped', unit.timestamp, null, undefined, FrameFlag.TooOld)
            if (trace) note('stale-frame-drop', { code: codes.stale, ms: addedLag, value: 1 })
            throw new NativeVideoFreshnessStall(true)
          }
        }
        const codec = annexBCodec(unit)
        if (!codec || !unit.receipt) {
          mediaEndCode = codes.invalid
          observe('frame_dropped', unit.timestamp, null, undefined, FrameFlag.DecodeError)
          if (trace) note('decode-error', { code: codes.invalid })
          throw new Error('expected independent first video frame')
        }
        if (repair) {
          // Only a fresh independent picture with a new receipt consumes the
          // IDR timer. Its real paint and acknowledgement have their own budget.
          repair.candidate = true
          clearTimeout(repair.expires)
          repair.expires = repairExpired(2, repair.paintAckMs)
        }
        const config: VideoDecoderConfig = { codec, optimizeForLatency: true }
        if (!(await VideoDecoder.isConfigSupported(config)).supported) {
          mediaEndCode = codes.unsupported
          observe('frame_dropped', unit.timestamp, null, undefined, FrameFlag.DecodeError)
          if (trace) note('decode-error', { code: codes.unsupported })
          throw new Error('H.264 decoding unavailable')
        }
        if (!current()) return
        if (failure) throw failure
        first = { timestamp: unit.timestamp, receipt: unit.receipt }
        const decoderEpoch = proofEpoch
        decoder = new VideoDecoder({
          error: cause => {
            if (decoderEpoch !== proofEpoch) return
            if (trace && current()) note('decode-error', { code: codes.decode })
            fail(cause, codes.decode)
          },
          output: frame => {
            if (!current() || failure || terminalHold?.() || decoderEpoch !== proofEpoch) { frame.close(); return }
            try {
              const at = performance.now()
              if (trace && !initialDecodedNoted) {
                initialDecodedNoted = true
                note('first-frame-decoded', { code: codes.ok, ms: at - opened })
              }
              observe('decoded', frame.timestamp, null, Math.floor(at * 1000))
              const submitted = submissions.get(frame.timestamp)
              submissions.delete(frame.timestamp)
              if (submitted !== undefined) {
                const decodeMs = at - submitted
                reportPressure(pressure.decode(at, decodeMs), decodeMs)
              }
              if (!current() || failure) { frame.close(); return }
              if (firstConfirmed && freshness.observePaint(frame.timestamp, at)
                  && !pressure.drawingIsSlow(at)) {
                if (requestFreshFrame) {
                  if (!beginRepair(codes.stale)) {
                    mediaEndCode = codes.stale
                    throw new NativeVideoFreshnessStall()
                  }
                  frame.close()
                  return
                }
                if (shouldResync?.()) {
                  mediaEndCode = codes.stale
                  throw new NativeVideoFreshnessStall()
                }
              }
              present(frame)
            } catch (cause) {
              frame.close()
              fail(cause)
            }
          },
        })
        decoder.configure(config)
      } else if (unit.receipt) {
        mediaEndCode = codes.invalid
        observe('frame_dropped', unit.timestamp, null, undefined, FrameFlag.Incomplete)
        if (trace) note('transport-error', { code: codes.invalid })
        throw new Error('unexpected video proof')
      }
      const submitted = performance.now()
      if (submissions.size >= 32) {
        const oldest = submissions.keys().next()
        if (!oldest.done) submissions.delete(oldest.value)
      }
      submissions.set(unit.timestamp, submitted)
      observe('decode_submitted', unit.timestamp, null, Math.floor(submitted * 1000))
      decoder.decode(new EncodedVideoChunk({
        type: unit.key ? 'key' : 'delta',
        timestamp: unit.timestamp,
        data: unit.data,
      }))
      const activeDecoder: VideoDecoder = decoder
      if (activeDecoder.decodeQueueSize >= MAX_PENDING_DECODE && current() && !failure) {
        const started = delivery ? performance.now() : 0
        await waitForDecoderCapacity(activeDecoder)
        if (delivery) {
          const resumed = performance.now()
          if (resumed - started >= 35) decoderPressureUntil = resumed + 750
        }
      }
      if (!current()) return
      if (failure) throw failure
      if (activeDecoder !== decoder) continue // reset concurrently by a stale output callback
      if (activeDecoder.decodeQueueSize >= MAX_PENDING_DECODE) {
        if (!pressure.drawingIsSlow(performance.now())) reportPressure('decode')
        if (beginRepair(codes.queue)) continue
        mediaEndCode = codes.queue
        if (trace) note('decode-error', { code: codes.queue })
        throw new Error('decoder is overloaded')
      }
    }
    if (!current()) return
    if (decoder && !failure) await decoder.flush()
    if (paintFrameId !== undefined) cancelAnimationFrame(paintFrameId)
    if (ack) drawPending()
    if (ack) await ack
    if (failure) throw failure
  } catch (cause) {
    if (mediaEndCode === codes.closed) mediaEndCode = cause instanceof NativeVideoFreshnessStall ? codes.stale : codes.unknown
    throw cause
  } finally {
    noteRepairDrops()
    if (trace) note('stream-close', { code: signal.aborted ? codes.aborted : mediaEndCode,
      ms: performance.now() - opened })
    ended = true
    if (paintFrameId !== undefined) cancelAnimationFrame(paintFrameId)
    if (pendingFrame) observe('frame_dropped', pendingFrame.timestamp, null, undefined, FrameFlag.Replaced)
    pendingFrame?.close()
    signal.removeEventListener('abort', abort)
    if (heartbeat !== undefined) clearInterval(heartbeat)
    if (repair) clearTimeout(repair.expires)
    if (decoder && decoder.state !== 'closed') decoder.close()
    try { frameTrace?.handleClosing(port, handle) } catch { /* Never delay native close for diagnostics. */ }
    await close()
  }
}
