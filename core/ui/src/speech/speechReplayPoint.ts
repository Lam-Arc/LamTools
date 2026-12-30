/**
 * Position a replay in already-synthesized mono PCM, not in an estimated text position.
 * The synthesis sentence is the fallback if the recent PCM has no meaningful pause.
 */
export interface SpeechSpan {
  buffer: AudioBuffer
  when: number
  offset: number
  sentence: number
}

const WINDOW = 0.01
const MIN_PAUSE = 0.14
const LOOKBACK = 10
const LEAD_IN = 0.06

function rmsAround(data: Float32Array, center: number, width: number) {
  let energy = 0, count = 0
  const start = Math.max(0, Math.round(center - width / 2))
  const stop = Math.min(data.length, Math.round(center + width / 2))
  for (let i = start; i < stop; i += 4) {
    energy += data[i] * data[i]
    count++
  }
  return count ? Math.sqrt(energy / count) : 0
}

export function previousSpeechPause(spans: readonly SpeechSpan[], at: number) {
  let i = spans.length - 1
  while (i >= 0 && spans[i].when > at) i--
  // No packet had begun when the microphone opened.
  if (i < 0) return spans.length ? { index: 0, offset: spans[0].offset } : undefined
  const first = i
  const firstTime = Math.max(spans[0].when, at - LOOKBACK)
  const map = new Map<AudioBuffer, Float32Array>()
  const measure = (time: number) => {
    while (i > 0 && time < spans[i].when) i--
    const span = spans[i]
    let left = map.get(span.buffer)
    if (!left) { left = span.buffer.getChannelData(0); map.set(span.buffer, left) }
    const sample = span.offset + time - span.when
    if (sample < span.offset || sample >= span.buffer.duration) return 0
    return rmsAround(left, sample * span.buffer.sampleRate, span.buffer.sampleRate * WINDOW)
  }

  // Calibrate against nearby narration, but keep a hard silence ceiling so a
  // soft syllable does not masquerade as a pause after a loud syllable.
  let peak = 0
  for (let time = at; time >= Math.max(firstTime, at - .8); time -= .025) peak = Math.max(peak, measure(time))
  const quiet = Math.min(.012, Math.max(.003, peak * .10))
  i = first
  let quietUntil = -1
  for (let time = at - WINDOW / 2; time >= firstTime; time -= WINDOW) {
    if (measure(time) <= quiet) {
      if (quietUntil < 0) quietUntil = time + WINDOW / 2
      if (quietUntil - time + WINDOW / 2 >= MIN_PAUSE - 1e-6) {
        const target = quietUntil - LEAD_IN
        let index = i
        while (index + 1 < spans.length && spans[index + 1].when <= target) index++
        const span = spans[index]
        const offset = span.offset + Math.max(0, target - span.when)
        if (offset >= span.buffer.duration && index + 1 < spans.length) {
          return { index: index + 1, offset: spans[index + 1].offset }
        }
        // Include a short part of silence so the first syllable is not clipped.
        return { index, offset: Math.min(span.buffer.duration, offset) }
      }
    } else {
      quietUntil = -1
    }
  }

  // When there is no reliable acoustic breakpoint, restart the latest sentence.
  let index = first
  while (index > 0 && spans[index - 1].sentence === spans[first].sentence) index--
  return { index, offset: spans[index].offset }
}
