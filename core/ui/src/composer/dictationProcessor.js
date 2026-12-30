// user:“本地轻量语音识别功能”+(音频线程每 160ms 只传一小段单声道 PCM；不回放、不累积整段录音)。
class SundayMicrophone extends AudioWorkletProcessor {
  constructor() {
    super()
    this.packet = new Int16Array(Math.round(sampleRate * 0.16))
    this.index = 0
    this.ended = false
    this.port.onmessage = () => {
      this.ended = true
      if (this.index) this.flush()
      this.port.postMessage(null)
    }
  }
  flush() {
    const samples = this.packet.slice(0, this.index)
    this.index = 0
    this.port.postMessage(samples, [samples.buffer])
  }
  process(inputs) {
    if (this.ended) return false
    const sound = inputs[0]?.[0]
    if (sound) for (let i = 0; i < sound.length; i++) {
      const value = Math.min(1, Math.max(-1, sound[i]))
      this.packet[this.index++] = Math.round(value * (value < 0 ? 32768 : 32767))
      if (this.index === this.packet.length) this.flush()
    }
    return true
  }
}
registerProcessor('sunday-microphone', SundayMicrophone)
