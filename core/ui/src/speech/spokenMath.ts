import katex from 'katex'
import { Marked, type TokenizerExtension } from 'marked'
import { uiLanguage } from '@/i18n'

const operators: Record<string, [string, string, string]> = {
  '+': ['加', 'plus', '足す'], '-': ['减', 'minus', '引く'], '−': ['减', 'minus', '引く'],
  '=': ['等于', 'equals', 'イコール'], '≠': ['不等于', 'not equal to', '等しくない'],
  '×': ['乘以', 'times', '掛ける'], '⋅': ['乘以', 'times', '掛ける'], '·': ['乘以', 'times', '掛ける'],
  '÷': ['除以', 'divided by', '割る'], '/': ['除以', 'divided by', '割る'],
  '<': ['小于', 'less than', 'より小さい'], '>': ['大于', 'greater than', 'より大きい'],
  '≤': ['小于等于', 'less than or equal to', '以下'], '≥': ['大于等于', 'greater than or equal to', '以上'],
  '±': ['正负', 'plus or minus', 'プラスマイナス'], '≈': ['约等于', 'approximately equals', 'ほぼ等しい'],
  '(': ['左括号', 'open parenthesis', 'かっこ開く'], ')': ['右括号', 'close parenthesis', 'かっこ閉じる'],
  '[': ['左方括号', 'open bracket', '角かっこ開く'], ']': ['右方括号', 'close bracket', '角かっこ閉じる'],
  ',': ['逗号', 'comma', 'コンマ'], '%': ['百分比', 'percent', 'パーセント'],
  '∑': ['求和', 'sum', '総和'], '∫': ['积分', 'integral', '積分'],
  '⁡': ['', '', ''], '⁢': ['乘以', 'times', '掛ける'],
}
const symbols: Record<string, [string, string, string]> = {
  α: ['阿尔法', 'alpha', 'アルファ'], β: ['贝塔', 'beta', 'ベータ'], γ: ['伽马', 'gamma', 'ガンマ'],
  θ: ['西塔', 'theta', 'シータ'], π: ['派', 'pi', 'パイ'], λ: ['兰姆达', 'lambda', 'ラムダ'],
  μ: ['缪', 'mu', 'ミュー'], σ: ['西格玛', 'sigma', 'シグマ'], Δ: ['德尔塔', 'delta', 'デルタ'],
  sin: ['正弦', 'sine', 'サイン'], cos: ['余弦', 'cosine', 'コサイン'], tan: ['正切', 'tangent', 'タンジェント'],
  log: ['对数', 'log', 'ログ'], ln: ['自然对数', 'natural log', '自然対数'],
  '∞': ['无穷大', 'infinity', '無限大'],
}

function mathFallback() {
  return uiLanguage.value === 'en' ? 'See the formula in the text'
    : uiLanguage.value === 'ja' ? '数式は本文をご覧ください' : '公式请见正文'
}

// Do not guess the semantics of unmapped MathML nodes (integrals, matrices,
// accents, piecewise functions, etc.). A readable fallback is safer than a
// plausible but false mathematical statement.
function readFormula(source: string): string {
  const language = uiLanguage.value
  const lang = language === 'en' ? 1 : language === 'ja' ? 2 : 0
  const say = (zh: string, en: string, ja: string) => [zh, en, ja][lang]
  const fallback = mathFallback()
  if (source.length > 2048) return fallback
  try {
    const html = katex.renderToString(source, {
      output: 'mathml', throwOnError: true, trust: false, maxExpand: 500, maxSize: 20,
    })
    const doc = new DOMParser().parseFromString(html, 'text/html')
    const math = doc.querySelector('math > semantics')
    if (!math?.firstElementChild) return fallback
    let count = 0
    function read(node: Element, depth = 0): string {
      if (++count > 300 || depth > 30) throw new Error('complex')
      const kind = node.localName
      const value = node.textContent?.trim() || ''
      const children = Array.from(node.children)
      const at = (index: number) => {
        if (!children[index]) throw new Error('missing operand')
        return read(children[index], depth + 1)
      }
      if (kind === 'mrow') return children.map(child => read(child, depth + 1)).filter(Boolean).join(' ')
      if (kind === 'mn' && /^\d+(?:\.\d+)?$/.test(value)) return value
      if (kind === 'mi' && symbols[value]) return symbols[value][lang]
      if (kind === 'mi' && /^[A-Za-z]$/.test(value) && !node.getAttribute('mathvariant')) return value
      if (kind === 'mo' && operators[value]) return operators[value][lang]
      if ((kind === 'mi' || kind === 'mo') && value === '∞') return symbols[value][lang]
      if ((kind === 'mtext' && !value) || kind === 'mspace') return ''
      if (kind === 'mfrac' && children.length === 2 && !node.hasAttribute('linethickness')) {
        const numerator = at(0), denominator = at(1)
        return say('分子 ' + numerator + '，分母 ' + denominator + '，分数结束', 'fraction, numerator ' + numerator + ', denominator ' + denominator + ', end fraction', '分子 ' + numerator + '、分母 ' + denominator + '、分数終わり')
      }
      if (kind === 'msup' && children.length === 2) {
        const base = at(0), exponent = at(1)
        const operand = children[0].localName === 'mrow'
          ? say('左括号 ' + base + ' 右括号', 'open parenthesis ' + base + ' close parenthesis', 'かっこ開く ' + base + ' かっこ閉じる') : base
        if (exponent === '2') return say(operand + ' 的平方', operand + ' squared', operand + ' の二乗')
        if (exponent === '3') return say(operand + ' 的立方', operand + ' cubed', operand + ' の三乗')
        return say(operand + ' 的指数为 ' + exponent + '，指数结束', operand + ' to the power ' + exponent + ', end exponent', operand + ' の指数 ' + exponent + '、指数終わり')
      }
      if ((kind === 'msubsup' || kind === 'munderover') && children.length === 3 &&
          ['∑', '∫'].includes(children[0].textContent?.trim() || '')) {
        const operation = at(0), lower = at(1), upper = at(2)
        return say(operation + '，下限 ' + lower + '，上限 ' + upper + '，被运算式为',
          operation + ' from ' + lower + ' to ' + upper + ' of',
          operation + '、下限 ' + lower + '、上限 ' + upper + '、対象は')
      }
      if (kind === 'msub' && children.length === 2) {
        const base = at(0), index = at(1)
        return say(base + ' 下标 ' + index + '，下标结束', base + ' subscript ' + index + ', end subscript', base + ' 下付き ' + index + '、下付き終わり')
      }
      if (kind === 'msqrt' && children.length) {
        const radicand = children.map((_, i) => at(i)).join(' ')
        return say('根号下 ' + radicand + '，根号结束', 'square root of ' + radicand + ', end root', '平方根 ' + radicand + '、根号終わり')
      }
      if (kind === 'mroot' && children.length === 2) {
        const radicand = at(0), degree = at(1)
        return say(radicand + ' 的 ' + degree + ' 次方根', 'root of ' + radicand + ' of degree ' + degree, radicand + ' の ' + degree + ' 乗根')
      }
      throw new Error('unsupported math')
    }
    const result = read(math.firstElementChild).trim()
    return result || fallback
  } catch {
    return fallback
  }
}

// The Markdown lexer recognizes code spans, fenced code, links and escapes
// itself. Only actual math tokens enter the math reader.
function extension(provisional: boolean, block: boolean): TokenizerExtension {
  return {
    name: block ? 'spokenMathBlock' : 'spokenMath',
    level: block ? 'block' : 'inline',
    ...(block ? {} : { start: (src: string) => { const i = src.search(/\$|\\[[(]/); return i >= 0 ? i : undefined } }),
    tokenizer(src) {
      const opener = /^(?:\$\$|\\\[|\\\(|\$)/.exec(src)?.[0]
      if (!opener || (block && opener !== '$$' && opener !== '\\[')) return
      const display = opener === '$$' || opener === '\\['
      const close = opener === '\\[' ? '\\]' : opener === '\\(' ? '\\)' : opener
      const tail = src.slice(opener.length)
      const spaced = opener === '$' && /^[ \t]/.test(tail)
      for (let i = 0; i < tail.length; i++) {
        if (!display && tail[i] === '\n') return
        if (!tail.startsWith(close, i)) continue
        if (close[0] === '$' && i > 0 && tail[i-1] === '\\') continue
        if (opener === '$' && (!tail.slice(0, i).trim() || (!spaced && /\s/.test(tail[i-1])) || /[\d$]/.test(tail[i+1] || ''))) continue
        const raw = src.slice(0, opener.length + i + close.length)
        const expression = tail.slice(0, i)
        return { type: block ? 'spokenMathBlock' : 'spokenMath', raw, text: readFormula(expression) }
      }
      // An unfinished formula must not enter the committed speech stream.
      const type = block ? 'spokenMathBlock' : 'spokenMath'
      if (provisional && (display || !tail.includes('\n'))) {
        return { type, raw: src, text: '', pending: true }
      }
      if (!provisional && opener !== '$') return { type, raw: src, text: mathFallback() }
    },
  }
}
export function spokenMathLexer(provisional: boolean) {
  return new Marked({ gfm: true, extensions: [extension(provisional, false), extension(provisional, true)] })
}

