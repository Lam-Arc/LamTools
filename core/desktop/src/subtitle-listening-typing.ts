const segmenter = typeof Intl.Segmenter === 'function' ? new Intl.Segmenter(undefined,{granularity:'grapheme'}) : null
const graphemes = (text: string): string[] => segmenter ? Array.from(segmenter.segment(text), item => item.segment) : Array.from(text)

/** Visual-only typewriter: recognition, acceptance and delivery never wait for animation. */
export function createListeningTypewriter() {
  let input = ''
  let target: string[] = []
  let shown = 0
  let next = -Infinity
  function reset() { input = ''; target = []; shown = 0; next = -Infinity }
  return {
    reset,
    paint(text: string, now: number, reduced: boolean, submitted = false) {
      if (text !== input) {
        input = text
        const updated = graphemes(text).slice(-120)
        const limit = Math.min(target.length, updated.length)
        if (submitted) {
          // Submission removes a head, not the unchanged characters already painted at its tail.
          let retained = limit
          while (retained > 0 && updated.slice(0, retained).some((g, i) => g !== target[target.length - retained + i])) retained--
          shown = Math.max(0, shown - (target.length - retained))
        } else {
          let prefix = 0
          while (prefix < limit && target[prefix] === updated[prefix]) prefix++
          shown = Math.min(shown, prefix)
        }
        if (shown === target.length || next === -Infinity || submitted) next = now
        target = updated
      }
      if (reduced) shown = target.length
      for (let burst = 0; !reduced && burst < 4 && shown < target.length && now >= next; burst++) {
        const glyph = target[shown++]
        const step = target.length - shown > 7 ? .016 : /[。！？.!?，,]/u.test(glyph) ? .052 : .031
        next = Math.max(now - .04, next) + step
      }
      return target.slice(0, shown).join('')
    },
  }
}
