import { describe, expect, it } from 'vitest'
import { createListeningTypewriter } from '../../desktop/src/subtitle-listening-typing'

describe('realtime subtitle typewriter', () => {
  it('reveals graphemes in place, does not replay a stable prefix, and corrects only the draft', () => {
    const live = createListeningTypewriter()
    expect(live.paint('听我👩‍💻说', 1, false)).toBe('听')
    expect(live.paint('听我👩‍💻说', 1.04, false)).toBe('听我')
    expect(live.paint('听我👩‍💻讲', 1.08, false)).toBe('听我👩‍💻')
    expect(live.paint('听我👩‍💻讲', 1.13, false)).toBe('听我👩‍💻讲')
  })

  it('keeps a still-visible unsent tail on acknowledgement without flashing the sent head back', () => {
    const live = createListeningTypewriter()
    expect(live.paint('发送这一截，下一截还没发', 1, true)).toBe('发送这一截，下一截还没发')
    expect(live.paint('下一截还没发完', 1.2, false, true)).toBe('下一截还没发完')
    expect(live.paint('', 1.45, false, true)).toBe('')
    expect(live.paint('明天继续', 1.6, false)).toBe('明')
  })

  it('never delays complete text with reduced motion and clears a prior listen on reset', () => {
    const live = createListeningTypewriter()
    expect(live.paint('第一句', 2, true)).toBe('第一句')
    live.reset()
    expect(live.paint('第二句', 8, false)).toBe('第')
  })
})
