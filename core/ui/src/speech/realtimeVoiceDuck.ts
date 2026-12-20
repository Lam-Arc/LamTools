export const REALTIME_VOICE_ACTIVITY = 'sunday:realtime-voice-activity'

const duration = .1
const step = .001
function steady(t: number) {
  return t <= 0 ? 0 : t >= 1 ? 1 : t * t * t * (10 + t * (-15 + 6 * t))
}

// A causal Beta(3,3) smoothing kernel. Each edge contributes its own quintic
// step response. Overlapping steps are a positive weighted average of the
// binary gate, bounded in [0,1]; position, velocity and acceleration join.
export function createCaptionDucker(gain: AudioParam, context: BaseAudioContext, initial = false) {
  let base = initial ? 0 : 1
  let target = base
  let edges: { at: number; delta: number }[] = []
  let closed = false
  gain.setValueAtTime(base, context.currentTime)
  function valueAt(t: number) {
    return base + edges.reduce((sum, edge) => sum + edge.delta * steady((t - edge.at) / duration), 0)
  }
  return {
    duck(value: boolean) {
      const next = value ? 0 : 1
      if (closed || next === target) return
      const at = context.currentTime
      while (edges.length && at - edges[0].at >= duration) base += edges.shift()!.delta
      const current = valueAt(at)
      const last = edges.at(-1)
      if (last?.at === at) {
        last.delta += next - target
        if (!last.delta) edges.pop()
      } else edges.push({ at, delta: next - target })
      target = next
      // Use millisecond linear automation rather than overlapping
      // setValueCurveAtTime ranges (the Web Audio API rejects overlap).
      if (typeof gain.cancelAndHoldAtTime === 'function') gain.cancelAndHoldAtTime(at)
      else {
        gain.cancelScheduledValues(at)
        gain.setValueAtTime(current, at)
      }
      for (let n = 1; n < 100; n++) {
        const t = at + n * step
        gain.linearRampToValueAtTime(valueAt(t), t)
      }
      gain.linearRampToValueAtTime(target, at + duration)
    },
    close() { closed = true },
  }
}
