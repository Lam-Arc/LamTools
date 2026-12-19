import { describe, expect, it, vi } from 'vitest'
import { visibleUnsentSpeech } from '../../desktop/src/realtimeSpeechPreview'
import { createSubmissionMotion, SUBMISSION_DURATION_MS } from '../../desktop/src/subtitle-submit-motion'

describe('visible speech submission', () => {
  it('keeps the current tail, trims only acknowledged Unicode glyphs, and never trims the next turn', () => {
    const preview = {turn: 3, raw: 'A😀B CDE', breaks: [3, 5]}
    expect(visibleUnsentSpeech(preview)).toBe('A😀B C DE')
    expect(visibleUnsentSpeech(preview, {turn: 3, offset: 3})).toBe('C DE')
    expect(visibleUnsentSpeech(preview, {turn: 3, offset: 5})).toBe('DE')
    expect(visibleUnsentSpeech(preview, {turn: 3, offset: 7})).toBe('')
    expect(visibleUnsentSpeech({...preview, turn: 4}, {turn: 3, offset: 3})).toBe('A😀B C DE')
  })

  it('lifts exactly the new acknowledged words once for 400ms and does not animate in reduced motion', () => {
    const host = document.createElement('div')
    const animation = {cancel: vi.fn(), onfinish: undefined, oncancel: undefined}
    const animate = vi.fn(() => animation)
    host.animate = animate as unknown as HTMLElement['animate']
    const installed = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'animate')
    Object.defineProperty(HTMLElement.prototype, 'animate', {value: animate, configurable:true})
    try {
      const motion = createSubmissionMotion(host)
      const ack = [{id:1, text:'submitted only'}]
      expect(motion.paint('single', ack, false)).toBe(true)
      expect(host.textContent).toBe('submitted only')
      expect(animate.mock.calls.length).toBe(1)
      const [frames, timing] = (animate.mock.calls as unknown as [Keyframe[], KeyframeAnimationOptions][])[0]
      expect(timing.duration).toBe(SUBMISSION_DURATION_MS)
      expect(timing.duration).toBe(400)
      expect(frames.map(frame=>frame.opacity)).toEqual([.96,.83,0])
      expect(frames.at(-1)?.transform).toContain('-2.52em')
      expect(motion.paint('single', ack, false)).toBe(false)
      expect(motion.paint('single', [{id:2,text:'do not move'}], true)).toBe(false)
      expect(animate).toHaveBeenCalledTimes(1)
    } finally {
      if (installed) Object.defineProperty(HTMLElement.prototype, 'animate', installed)
      else Reflect.deleteProperty(HTMLElement.prototype, 'animate')
    }
  })
})
