import type { YieldInsets } from './compute'

const SIDES = ['left', 'right', 'top', 'bottom'] as const
export const ZERO_YIELD: YieldInsets = { left: 0, right: 0, top: 0, bottom: 0 }
const OMEGA = 28 // critically damped; 95% travel in ~170ms, 99% in ~240ms

export interface YieldMotion { position: YieldInsets; velocity: YieldInsets }
export function stillYield(position: YieldInsets = ZERO_YIELD): YieldMotion {
  return { position: { ...position }, velocity: { ...ZERO_YIELD } }
}

// Exact critically damped solution for a constant target over dt. Retargeting
// preserves both position and velocity (including direction during reversals).
export function advanceYield(state: YieldMotion, target: YieldInsets, dt: number): YieldMotion {
  const next = stillYield()
  const decay = Math.exp(-OMEGA * dt)
  for (const side of SIDES) {
    const offset = state.position[side] - target[side]
    const v = state.velocity[side]
    const b = v + OMEGA * offset
    next.position[side] = target[side] + (offset + b * dt) * decay
    next.velocity[side] = (v - OMEGA * b * dt) * decay
  }
  return next
}

export function yieldSettled(state: YieldMotion, target: YieldInsets) {
  return SIDES.every(side => Math.abs(state.position[side] - target[side]) < .05 && Math.abs(state.velocity[side]) < .5)
}
