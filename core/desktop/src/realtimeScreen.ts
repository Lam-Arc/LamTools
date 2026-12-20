/** Tiny screen change detector: do not repeatedly encode an idle desktop. */
export function screenThumbnail(rgba: Uint8ClampedArray): Uint8Array {
  const luma = new Uint8Array(rgba.length / 4)
  for (let i = 0; i < luma.length; i++) {
    const j = i * 4
    luma[i] = (77 * rgba[j] + 150 * rgba[j + 1] + 29 * rgba[j + 2]) >>> 8
  }
  return luma
}
export function screenDifference(before: Uint8Array | undefined, after: Uint8Array) {
  if (!before || before.length !== after.length || !after.length) return { mean: 255, changed: 1 }
  let changed = 0, total = 0
  for (let i = 0; i < after.length; i++) {
    const diff = Math.abs(before[i] - after[i])
    total += diff
    if (diff >= 12) changed++
  }
  return { mean: total / after.length, changed: changed / after.length }
}
export function nextScreenSample(before: Uint8Array | undefined, after: Uint8Array, sinceMs: number) {
  if (!before) return true
  if (sinceMs < 1000) return false
  const d = screenDifference(before, after)
  return d.mean >= 3.1 || d.changed >= .038 || sinceMs >= 5000
}
