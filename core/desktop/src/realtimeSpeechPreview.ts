export type SpeechOffset = { turn: number; offset: number }
export type SpeechPreview = { turn: number; raw: string; breaks: readonly number[] }

export function visibleUnsentSpeech(preview: SpeechPreview | undefined, accepted?: SpeechOffset): string {
  if (!preview) return ''
  const glyphs = Array.from(preview.raw)
  let from = accepted?.turn === preview.turn ? accepted.offset : 0
  let text = ''
  for (const offset of preview.breaks) {
    if (!Number.isInteger(offset) || offset <= from || offset >= glyphs.length) continue
    text += glyphs.slice(from, offset).join('').trim() + ' '
    from = offset
  }
  return text + glyphs.slice(from).join('').trimStart()
}
