// user:“本地轻量语音识别功能”+(只在用户点击时拿麦克风，用应用自己的工作模块采集；绝不回退到云识别)。
// Tauri CSP permits self, not data:/blob: scripts. Keep a real local asset.
import processorUrl from './dictationProcessor.js?url&no-inline'

// The Composer and realtime mode share one native STT instance and one microphone.
let micOwner: symbol | undefined

export interface PcmCapture {
  stop: (flush?: boolean) => Promise<void>
  setMuted: (muted: boolean) => void
  // Requested constraints may be ignored by a device. Expose the actual track
  // setting when the host reports it, without gating capture on AEC support.
  echoCancellation?: boolean
}

export async function capturePcm(
  onFrame: (samples: Int16Array, rate: number) => void,
  interrupted: () => void,
  signal: AbortSignal,
  { echoCancellation = true }: { echoCancellation?: boolean } = {},
): Promise<PcmCapture> {
  if (!navigator.mediaDevices?.getUserMedia || !window.AudioContext || !window.AudioWorkletNode) {
    throw new DOMException('', 'NotSupportedError')
  }
  if (micOwner) throw new DOMException('Sunday 已有一个麦克风会话。', 'InvalidStateError')
  const owner = Symbol()
  micOwner = owner
  let stream: MediaStream
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation, noiseSuppression: true, autoGainControl: true },
      video: false,
    })
  } catch (error) {
    if (micOwner === owner) micOwner = undefined
    throw error
  }
  let context: AudioContext | undefined
  let node: AudioWorkletNode | undefined
  let source: MediaStreamAudioSourceNode | undefined
  let closed = false
  let muted = false
  let flushed: (() => void) | undefined
  const aborted = () => { void stop() }
  async function stop(flush = false) {
    if (closed) return
    closed = true
    signal.removeEventListener('abort', aborted)
    for (const track of stream.getTracks()) {
      track.removeEventListener('ended', interrupted)
      track.stop()
    }
    if (node && flush) {
      // An explicit finish keeps the last fraction of a sentence. Cancellation
      // stops immediately, even while getUserMedia / addModule is still pending.
      const done = new Promise<void>(resolve => {
        const timer = window.setTimeout(resolve, 350)
        flushed = () => { clearTimeout(timer); resolve() }
      })
      node.port.postMessage('finish')
      await done
    }
    if (node) {
      node.port.close()
      node.disconnect()
    }
    source?.disconnect()
    try { await context?.close().catch(() => {}) }
    finally { if (micOwner === owner) micOwner = undefined }
  }
  signal.addEventListener('abort', aborted, { once: true })
  try {
    signal.throwIfAborted()
    for (const track of stream.getAudioTracks()) track.addEventListener('ended', interrupted, { once: true })
    try { context = new AudioContext({ sampleRate: 16_000 }) }
    catch { context = new AudioContext() }
    await context.audioWorklet.addModule(processorUrl)
    signal.throwIfAborted()
    source = context.createMediaStreamSource(stream)
    node = new AudioWorkletNode(context, 'sunday-microphone', { numberOfInputs: 1, numberOfOutputs: 0 })
    const rate = context.sampleRate
    node.port.onmessage = ({ data }: MessageEvent<Int16Array | null>) => {
      if (data === null) flushed?.()
      else if (!signal.aborted) onFrame(muted ? new Int16Array(data.length) : data, rate)
    }
    node.onprocessorerror = interrupted
    source.connect(node)
    if (context.state !== 'running') await context.resume()
    signal.throwIfAborted()
    const actualEchoCancellation = stream.getAudioTracks()[0]?.getSettings?.().echoCancellation
    return { stop, echoCancellation: typeof actualEchoCancellation === 'boolean' ? actualEchoCancellation : undefined, setMuted(value) {
      if (closed || muted === value) return
      muted = value
      for (const track of stream.getAudioTracks()) track.enabled = !value
    } }
  } catch (error) {
    await stop()
    throw error
  }
}
