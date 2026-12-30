// user:“最有情感”+(只读用户看到的答复正文。链接读名字，不读地址；跳过代码块、删除线、图片和控制标签)。
import { marked, type MarkedToken, type Token } from 'marked'
import { spokenMathLexer } from './spokenMath'

function speak(tokens: Token[] = [], tail?: { blocked: boolean }): string {
  return tokens.map(raw => {
    if (tail?.blocked) return ''
    if (raw.type === 'spokenMath' || raw.type === 'spokenMathBlock') {
      if (tail && raw.pending) tail.blocked = true
      return raw.pending ? '' : ' ' + raw.text + (raw.type === 'spokenMathBlock' ? '\n' : '')
    }
    const token = raw as MarkedToken
    switch (token.type) {
      case 'space':
      case 'br':
      case 'hr':
        return '\n'
      case 'text':
        if (token.tokens?.length) return speak(token.tokens, tail)
        if (tail) {
          const mutable = token.text.search(/[\u0060\[<*_]|~~/)
          if (mutable >= 0) {
            tail.blocked = true
            return token.text.slice(0, mutable)
          }
        }
        return token.text
      case 'escape':
        return token.text
      case 'codespan':
        return token.text.length <= 48 && !/[\\/{}<>]/.test(token.text) ? token.text : ''
      case 'heading':
      case 'paragraph':
      case 'blockquote':
      case 'list_item':
        return speak(token.tokens, tail) + '\n'
      case 'link':
        return token.text === token.href ? '' : speak(token.tokens, tail)
      case 'em':
      case 'strong':
        return speak(token.tokens, tail)
      case 'list':
        return speak(token.items, tail)
      case 'table':
        return [token.header, ...token.rows].map(row =>
          row.map(cell => speak(cell.tokens, tail)).filter(Boolean).join('，')
        ).join('\n') + '\n'
      default:
        return ''
    }
  }).join('')
}

export function spokenAnswer(markdown: string, provisional = false): string {
  const blocks = /\$|\\[\[(]/.test(markdown) ? spokenMathLexer(provisional).lexer(markdown) : marked.lexer(markdown, { gfm: true })
  // Only the last non-space Markdown block is still being typed. An unfinished
  // link, code span or inline decoration in it is not yet stable spoken text.
  const last = blocks.findLastIndex(block => block.type !== 'space')
  const speech = provisional && last >= 0
    ? speak(blocks.slice(0, last)) + speak(blocks.slice(last), { blocked: false })
    : speak(blocks)
  return speech
    .replace(/(?:https?|file|blob|asset|sunday):[^\s，。！？]+/gi, '')
    .replace(/&(?:amp|lt|gt|nbsp|quot|#39);/gi, ' ')
    .replace(/[ \t]+/g, ' ')
    .replace(/ *\n(?: *\n)* */g, '\n')
    .trim()
}

// user:“做流式 TTS”+(只提交已足够确定的正文，不把文本更新或整段回复重复念一遍)。
export class StreamingReplyText {
  private committed = ''
  private scanned = ''

  take(markdown: string, final = false) {
    if (markdown.length > 256 * 1024) throw new Error('long')
    if (!final && markdown.startsWith(this.scanned)) {
      const delta = markdown.slice(this.scanned.length)
      // Most model deltas cannot complete a sentence or close markup. Avoid
      // re-lexing the growing reply for each token while retaining forced cuts.
      if (delta.length < 32 && !/[.。！？!?；;\n)\]>*_~\u0060]/u.test(delta)) return ''
    }
    this.scanned = markdown
    const text = spokenAnswer(markdown, !final)
    if (text.length > 32768) throw new Error('long')
    if (!text.startsWith(this.committed)) {
      // An incomplete formatting token can temporarily hide a matching prefix.
      // Wait if it is only a shorter view, but never read a real rewrite twice.
      if (!final && this.committed.startsWith(text)) return ''
      throw new Error('changed')
    }
    const draft = text.slice(this.committed.length)
    let cut = final ? draft.length : 0
    if (!final) {
      for (const m of draft.matchAll(/[。！？!?；;]+[））》」』”’"']*|\.[））》」』”’"']*(?=\s)|\n/g)) {
        cut = m.index + m[0].length
      }
      // Long unpunctuated text shouldn't postpone speech until the whole reply.
      // Cut only at a word boundary and keep a following word as evidence.
      if ([...draft.slice(cut)].length > 80) {
        const span = draft.slice(cut)
        const max = [...span].slice(0, 64).join('').length
        let boundary = 0
        for (const item of new Intl.Segmenter(undefined, { granularity: 'word' }).segment(span)) {
          const end = item.index + item.segment.length
          if (end > max || end === span.length) break
          if (item.isWordLike) boundary = end
        }
        cut += boundary
      }
    }
    if (!cut) return ''
    this.committed = text.slice(0, this.committed.length + cut).trimEnd()
    return draft.slice(0, cut).trim()
  }
}
