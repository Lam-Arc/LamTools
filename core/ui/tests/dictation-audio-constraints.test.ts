import { afterEach, expect, it, vi } from 'vitest'
import { capturePcm } from '@/composer/dictationAudio'

afterEach(() => {
  Reflect.deleteProperty(navigator, 'mediaDevices')
  vi.unstubAllGlobals()
})

it.each([
  { mode: 'ordinary dictation', options: undefined, echoCancellation: true },
  { mode: 'realtime duplex', options: { echoCancellation: false }, echoCancellation: false },
])('keeps only the echo setting different for $mode', async ({ options, echoCancellation }) => {
  const audioTrack = { addEventListener: vi.fn(), removeEventListener: vi.fn(), stop: vi.fn() }
  const getUserMedia = vi.fn(async () => ({
    getAudioTracks: () => [audioTrack], getTracks: () => [audioTrack],
  }))
  Object.defineProperty(navigator, 'mediaDevices', { value: { getUserMedia }, configurable: true })
  const port = { onmessage: (_: MessageEvent) => {}, close: vi.fn() }
  vi.stubGlobal('AudioWorkletNode', class {
    port = port
    disconnect() {}
  })
  vi.stubGlobal('AudioContext', class {
    state = 'running'
    sampleRate = 16_000
    audioWorklet = { addModule: vi.fn(async () => {}) }
    createMediaStreamSource() { return { connect() {}, disconnect() {} } }
    async close() {}
  })
  const audio = vi.fn()
  const capture = await capturePcm(audio, vi.fn(), new AbortController().signal, options)
  try {
    expect(getUserMedia).toHaveBeenCalledExactlyOnceWith({
      audio: { channelCount: 1, echoCancellation, noiseSuppression: true, autoGainControl: true },
      video: false,
    })
    const pcm = Int16Array.of(1050, 2000, -1755)
    port.onmessage(new MessageEvent('message', { data: pcm }))
    expect(audio).toHaveBeenCalledExactlyOnceWith(pcm, 16_000)
  } finally {
    await capture.stop()
  }
  expect(audioTrack.stop).toHaveBeenCalledOnce()
})
