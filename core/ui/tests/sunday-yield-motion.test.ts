import { describe, expect, it } from 'vitest'
import { advanceYield, stillYield, yieldSettled, ZERO_YIELD } from '@/workspace/yieldMotion'

const target = { ...ZERO_YIELD, right: 480 }
describe('personal workspace continuous yield motion', () => {
  it('starts at zero speed and moves monotonically without overshoot', () => {
    let state = stillYield()
    let previous = 0
    for (let i = 0; i < 60; i++) {
      state = advanceYield(state, target, 1 / 120)
      expect(state.position.right).toBeGreaterThan(previous)
      expect(state.position.right).toBeLessThan(480)
      previous = state.position.right
    }
    expect(yieldSettled(state, target)).toBe(true)
  })
  it('retains instantaneous velocity on a close while opening', () => {
    const state = advanceYield(stillYield(), target, .08)
    expect(state.velocity.right).toBeGreaterThan(0)
    const reversed = advanceYield(state, ZERO_YIELD, .000001)
    expect(reversed.position.right).toBeGreaterThan(state.position.right)
    expect(reversed.velocity.right).toBeCloseTo(state.velocity.right, 0)
    const towardZero = advanceYield(reversed, ZERO_YIELD, .08)
    expect(towardZero.velocity.right).toBeLessThan(0)
    expect(yieldSettled(advanceYield(towardZero, ZERO_YIELD, .6), ZERO_YIELD)).toBe(true)
  })
  it('has frame-rate-independent results and moves all four insets on one time base', () => {
    const all = { left: 90, right: 120, top: 50, bottom: 82 }
    const once = advanceYield(stillYield(), all, .1)
    let many = stillYield()
    for (let i = 0; i < 10; i++) many = advanceYield(many, all, .01)
    for (const key of Object.keys(all) as Array<keyof typeof all>) {
      expect(once.position[key]).toBeCloseTo(many.position[key], 8)
      expect(once.velocity[key]).toBeCloseTo(many.velocity[key], 8)
      expect(once.position[key] / all[key]).toBeCloseTo(once.position.right / all.right, 8)
    }
  })
})
