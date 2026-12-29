import { describe, expect, it } from 'vitest'
import { spokenAnswer, StreamingReplyText } from '../src/speech/spokenAnswer'

describe('spoken mathematical notation', () => {
  it('reads structured Chinese formulas, not LaTeX commands', () => {
    expect(spokenAnswer('结果是 $x^2+1=3$。')).toContain('x 的平方 加 1 等于 3')
    expect(spokenAnswer('计算 \\(\\frac{a+b}{c}\\)。')).toContain('分子 a 加 b，分母 c')
    expect(spokenAnswer('$$\\sqrt[3]{x}$$')).toContain('x 的 3 次方根')
  })
  it('never reads fenced math source or interprets escaped currency', () => {
    const text = spokenAnswer(['价格为 $20 和 $30。', '转义 \\$x\\$', '~~~tex', '$x^2$', '~~~', '结束。'].join('\n'))
    expect(text).toContain('$20')
    expect(text).toContain('$30')
    expect(text).toContain('$x$')
    expect(text).not.toContain('平方')
  })
  it('never commits half of a formula and reads each completed clause once', () => {
    const f = new StreamingReplyText()
    expect(f.take('先说明。公式是 $x^2+')).toBe('先说明。')
    expect(f.take('先说明。公式是 $x^2+1=3$。')).toBe('公式是 x 的平方 加 1 等于 3。')
    expect(f.take('先说明。公式是 $x^2+1=3$。结束。', true)).toBe('结束。')
  })
  it('does not fabricate a reading for unsupported formula structures', () => {
    expect(spokenAnswer('$$\\begin{matrix}a&b\\\\c&d\\end{matrix}$$')).toBe('公式请见正文')
    expect(spokenAnswer('$$\\unknown{x}$$')).toBe('公式请见正文')
  })

  it('keeps code spans, links and escaped dollars out of the math lexer', () => {
    const source = '代码 \u0060$x^2$\u0060，[链接](https://example.org/?q=$x^2$)。实际公式 \\(a+b\\)。'
    const text = spokenAnswer(source)
    expect(text).toContain('$x^2$')
    expect(text).not.toContain('平方')
    expect(text).not.toContain('https')
    expect(text).toContain('a 加 b')
  })
  it('reads multiline display formula and preserves following prose', () => {
    expect(spokenAnswer('公式：\n\n\\[\n\\frac{1}{2}\n\\]\n\n后续。')).toContain('分子 1，分母 2，分数结束\n后续。')
    const f = new StreamingReplyText()
    expect(f.take('先说明。\n\n$$\n\\frac{1}{')).toBe('先说明。')
    expect(f.take('先说明。\n\n$$\n\\frac{1}{2}\n$$\n\n结束。')).toContain('分子 1，分母 2，分数结束\n结束。')
  })
  it('retains currency when a finished or streaming sentence is not math', () => {
    expect(spokenAnswer('价格 $20，明天送达。')).toBe('价格 $20，明天送达。')
    const f = new StreamingReplyText()
    expect(f.take('价格 $20，明天送达。', true)).toBe('价格 $20，明天送达。')
  })
  it('does not pass an unfinished explicit LaTeX fragment to final speech', () => {
    expect(spokenAnswer('公式 \\(\\frac{1}{')).toContain('公式请见正文')
    expect(spokenAnswer('公式 \\(\\frac{1}{')).not.toContain('\\frac')
  })
  it('reads bounded integrals and sums in the right order', () => {
    expect(spokenAnswer('$$\\int_0^1 x\\,dx$$')).toContain('积分，下限 0，上限 1，被运算式为 x d x')
    expect(spokenAnswer('$$\\sum_{i=1}^{n}i$$')).toContain('求和，下限 i 等于 1，上限 n，被运算式为 i')
    expect(spokenAnswer('$ x+1 $')).toBe('x 加 1')
  })
  it('does not release spaced incomplete formulas into streaming speech', () => {
    const f = new StreamingReplyText()
    expect(f.take('说明。$ x+1;')).toBe('说明。')
    expect(f.take('说明。$ x+1 = 2 $。', true)).toBe('x 加 1 等于 2。')
  })
})
