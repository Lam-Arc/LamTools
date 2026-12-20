import { expect, it, vi } from 'vitest'
import { createCaptionDucker } from '@/speech/realtimeVoiceDuck'

it('smooths reversals immediately with a bounded gain and preserves the existing trajectory', () => {
  const param = { setValueAtTime: vi.fn(), cancelAndHoldAtTime: vi.fn(), linearRampToValueAtTime: vi.fn() }
  const other = { setValueAtTime: vi.fn(), linearRampToValueAtTime: vi.fn() }
  const ctx = { currentTime: 0 }
  const d = createCaptionDucker(param as unknown as AudioParam, ctx as BaseAudioContext)
  d.duck(true)
  const fade = param.linearRampToValueAtTime.mock.calls
  expect(fade[49][0]).toBe(.5)
  expect(fade[99]).toEqual([0, .1])
  ctx.currentTime = .03
  d.duck(false)
  expect(param.cancelAndHoldAtTime.mock.calls).toEqual([[0], [.03]])
  // The overlapping return starts at the previous ramp's instantaneous value
  // and only has a small contribution at first (zero start slope/curvature).
  expect(fade[100][0]).toBeCloseTo(fade[30][0], 4)
  expect(fade[100][1]).toBe(.031)
  expect(fade[149][0]).toBeLessThan(1)
  expect(fade[199]).toEqual([1, .13])
  expect(fade.every(([v]) => v >= -1e-14 && v <= 1 + 1e-14)).toBe(true)
  expect(other.setValueAtTime).not.toHaveBeenCalled()
  expect(other.linearRampToValueAtTime).not.toHaveBeenCalled()
  d.close()
  d.duck(true)
  expect(fade).toHaveLength(200)
})
