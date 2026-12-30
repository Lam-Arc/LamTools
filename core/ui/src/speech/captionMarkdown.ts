import { marked, type MarkedToken, type Token } from 'marked'

// A caption is passive. Build real text/formatting nodes, never HTML from a
// model response, and never fetch images, navigate links or discard content.
export function captionMarkdown(source: string): DocumentFragment {
  const result = document.createDocumentFragment()
  const line = (parent: Node) => parent.appendChild(document.createElement('br'))
  const text = (parent: Node, value: string) => parent.appendChild(document.createTextNode(value))
  const append = (parent: Node, tokens: Token[] = [], block = false) => {
    let first = true
    for (const raw of tokens) {
      const token = raw as MarkedToken
      if (token.type === 'space') continue
      if (block && !first) line(parent)
      first = false
      switch (token.type) {
        case 'paragraph':
        case 'heading':
        case 'blockquote':
        case 'list_item':
          append(parent, token.tokens, token.type === 'blockquote')
          break
        case 'text':
          if (token.tokens?.length) append(parent, token.tokens)
          else {
            // Incoming markdown is an unfinished document. Hide unresolved
            // formatting delimiters without withholding the words after them.
            text(parent, token.text.replace(/\*\*|__|~~|`+/g, '').replace(/^\*(?=\S)|(?<=\S)\*$/g, ''))
          }
          break
        case 'escape':
          text(parent, token.text)
          break
        case 'strong':
        case 'em':
        case 'del': {
          const node = document.createElement(token.type)
          append(node, token.tokens)
          parent.appendChild(node)
          break
        }
        case 'codespan':
        case 'code': {
          const node = document.createElement('code')
          text(node, token.text)
          parent.appendChild(node)
          break
        }
        case 'link':
          append(parent, token.tokens)
          break
        case 'image':
          text(parent, token.text)
          break
        case 'list':
          token.items.forEach((item, i) => {
            if (i) line(parent)
            text(parent, token.ordered ? String(Number(token.start) + i) + '. ' : '• ')
            append(parent, item.tokens, true)
          })
          break
        case 'table':
          ;[token.header, ...token.rows].forEach((row, i) => {
            if (i) line(parent)
            row.forEach((cell, j) => {
              if (j) text(parent, ' | ')
              append(parent, cell.tokens)
            })
          })
          break
        case 'br':
        case 'hr':
          line(parent)
          break
        default:
          // Unsupported or raw HTML is displayed literally, not executed.
          text(parent, token.raw)
      }
    }
  }
  try { append(result, marked.lexer(source, { gfm: true }), true) }
  catch { result.replaceChildren(document.createTextNode(source)) }
  return result
}
