import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { paintRealtimeEntrance, realtimeEntranceFrame } from '../../desktop/src/realtime-entrance-motion'

describe('live entrance animation', () => {
  it('reveals one through four leaves before waiting, and opens lines only after actual readiness', () => {
    const seeds = [.25, .80, 1.40, 2.15].map(age => realtimeEntranceFrame(age, null, false))
    expect(seeds.map(frame => frame.petals.filter(alpha => alpha > 0).length)).toEqual([1,2,3,4])
    expect(seeds.every(frame => frame.lines === 0 && frame.glyphs === 0 && frame.loading === 0)).toBe(true)
    expect(realtimeEntranceFrame(2.17,null,false).frame).toBe(0)
    expect(realtimeEntranceFrame(2.48,null,false)).toMatchObject({frame:1,loading:0})
    expect(realtimeEntranceFrame(3.4,null,false)).toMatchObject({stage:'loading',loading:1,lines:0,glyphs:0})
    expect(realtimeEntranceFrame(3.62,.62,false)).toMatchObject({stage:'ready',loading:0,lines:1})
  })

  it('does not visit the waiting treatment on a fast activation or animate reduced motion', () => {
    expect(realtimeEntranceFrame(.22,.12,false).loading).toBe(0)
    expect(realtimeEntranceFrame(.82,.72,false)).toMatchObject({stage:'ready',lines:1,loading:0})
    expect(realtimeEntranceFrame(0,0,true)).toMatchObject({lines:1,normalize:1,glyphs:Infinity,lift:1})
  })

  it('makes two leaves opposite, three evenly spaced, and four a cardinal cross', () => {
    const directions = (age: number) => {
      const frame = realtimeEntranceFrame(age,null,false)
      return frame.petalAngles.map((offset,i) => offset+i*90).filter((_,i) => frame.petals[i] === 1)
    }
    expect(directions(.44)).toEqual([0])
    expect(directions(1.05)).toEqual([0,180])
    expect(directions(1.66)).toEqual([0,120,240])
    expect(directions(2.18)).toEqual([0,90,180,270])
    expect(realtimeEntranceFrame(1.27,null,false).petalAngles[1]).toBeLessThan(90)
    expect(realtimeEntranceFrame(1.27,null,false).petalAngles[1]).toBeGreaterThan(30)
    expect(realtimeEntranceFrame(2.17,null,false).frame).toBe(0)
    expect(realtimeEntranceFrame(2.48,null,false)).toMatchObject({petalAngles:[0,0,0,0],frame:1})
    expect(realtimeEntranceFrame(0,null,true).petalAngles).toEqual([0,0,0,0])
  })

  it('reveals the fixed cardinal diamond only after the four leaves have settled', () => {
    const markup = readFileSync(resolve(process.cwd(), '../desktop/desktop-text.html'), 'utf8')
    const dom = new DOMParser().parseFromString(markup, 'text/html')
    const intro = dom.querySelector<HTMLElement>('#realtime-intro')!
    const path = intro.querySelector<SVGPathElement>('[data-role=entrance-ring]')!
    const geometry = path.getAttribute('d')!
    expect(geometry).toBe('M12 .90 23.10 12 12 23.10 .90 12Z')
    expect(dom.querySelector('#subtitle-divider path')?.getAttribute('d')).toContain(geometry)
    const paint = paintRealtimeEntrance(intro)
    const state = {session:'frame',locale:'zh-CN'}
    paint(state,0,false,false)
    paint(state,2.17,false,false)
    expect(path.style.opacity).toBe('0')
    paint(state,2.31,false,false)
    expect(Number(path.style.opacity)).toBeGreaterThan(0)
    expect(path.style.transform).toBe('')
    paint(state,2.48,false,false)
    expect(path.style.opacity).toBe('1')
    expect(path.style.transform).toBe('')
    expect(path.getAttribute('d')).toBe(geometry)
  })

  it('keeps one localized greeting and yields to the real subtitle and listening layer', () => {
    const host = document.createElement('div')
    host.innerHTML = '<svg data-role="entrance-clover"><path data-role="entrance-ring"/><path data-leaf/></svg><svg data-role="entrance-loading"><path/></svg><span id="realtime-intro-words"></span>'
    const paint = paintRealtimeEntrance(host)
    const start = {session:'one',locale:'en'}
    expect(paint(start, 0, false, false)).toBe(true)
    expect(host.textContent).toBe('')
    expect(paint({...start,ready_at:3},3,false,false)).toBe(true)
    expect(paint({...start,ready_at:3},3.8,false,true)).toBe(true)
    expect(host.textContent).toBe("I'm ready")
    expect(paint({...start,ready_at:3},3.9,false,true)).toBe(false)
    expect(host.hidden).toBe(true)
    expect(paint({...start,ready_at:3},4,false,false)).toBe(false)
    expect(paint({session:'two',locale:'zh-CN',ready_at:4},4,true,false)).toBe(true)
    expect(host.textContent).toBe('我准备好了')
    expect(paint(undefined, 4.1, false, false)).toBe(false)
  })
})
