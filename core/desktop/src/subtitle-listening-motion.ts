import { createSubmissionMotion, type SubmissionNotice } from './subtitle-submit-motion'
import { createListeningTypewriter } from './subtitle-listening-typing'

export interface SubtitleListening {
  session: string; started_at: number; frozen_at: number; ended_at?: number
  levels: number[]; text: string; reason?: 'completed' | 'cancelled'
  realtime?: boolean; submitted?: SubmissionNotice[]
}

const ns = 'http://www.w3.org/2000/svg'
const clamp = (x: number) => Math.max(0, Math.min(1, x))
const ease = (x: number) => 1 - (1 - clamp(x)) ** 3
const mix = (a: number, b: number, t: number) => a + (b - a) * t
const running = [
  'M20 .4 37.62 10.57 20 20.74 2.38 10.57Z',
  'M0 14.7 17.62 24.87 17.62 45.21 0 35.04Z',
  'M40 14.7 22.38 24.87 22.38 45.21 40 35.04Z',
]
const done = [
  'M20 .4 39.32 11.56 20 22.72 .68 11.56Z',
  'M0 12.72 19.32 23.88 19.32 45.98 0 35.03Z',
  'M40 12.72 20.68 23.88 20.68 45.98 40 35.03Z',
]
const points = (path: string) => path.match(/-?[\d.]+/g)!.map(Number)
const runningPoints = running.map(points)
const donePoints = done.map(points)
// The four off-axis pieces start where the four clover leaves actually sit.
const leafSeeds = [
  [-4,0,-2,-2,0,0,-2,2], [-3.9,-.8,-2,-2.9,-.3,-1.1,-2.1,.6],
  [-2.6,-1.9,-.9,-4,1.1,-2.1,-.3,0], [-1.2,-.8,0,-1.9,1.2,-.8,0,.7],
  [-1,.2,.7,-1.3,2.6,1.1,.9,3.4], [.1,1,2.1,-.5,3.5,1.6,1.7,3.2],
  [0,0,2,-2,4,0,2,2],
]
const quad = (a: number, b: number, h1: number, h2: number) =>
  [a,-h1,b,-h2,b,h2,a,h1]
const hex = [0,-12,10.4,-6,10.4,6,0,12,-10.4,6,-10.4,-6]

function svg<T extends keyof SVGElementTagNameMap>(tag: T) {
  return document.createElementNS(ns, tag)
}

export function createListeningMotion(host: HTMLElement, divider: HTMLElement) {
  const wrap = document.createElement('span')
  wrap.className = 'subtitle-listening-mark'
  wrap.hidden = true
  const transcript = document.createElement('span')
  transcript.className = 'subtitle-listening-transcript'
  const draft = document.createElement('span')
  transcript.append(draft)
  const submissions = createSubmissionMotion(wrap)
  const typewriter = createListeningTypewriter()
  const art = svg('svg')
  art.setAttribute('viewBox', '-30 -14 60 28')
  art.setAttribute('fill','currentColor')
  const petals = Array.from({length: 7}, () => svg('polygon'))
  const seal = svg('polygon')
  seal.setAttribute('points',hex.join(' '))
  const cube = svg('g')
  cube.setAttribute('transform','translate(-8.5 -9.78) scale(.425)')
  const faces = running.map(() => svg('path'))
  cube.append(...faces)
  art.append(...petals, seal, cube)
  wrap.append(transcript,art)
  divider.append(wrap)
  let session = ''
  let previous = 0, submittedAt = -Infinity
  const levels = Array(7).fill(0) as number[]
  return (data: SubtitleListening | undefined, now: number, reduced: boolean) => {
    const tail = data?.ended_at == null ? -1 : Math.max(0, now - data.ended_at)
    const cancelled = data?.reason === 'cancelled'
    const ttl = cancelled ? .24 : 1.55
    if (!data || tail >= ttl) {
      if (!wrap.hidden) {
        wrap.hidden = true
        submissions.reset()
        typewriter.reset()
        delete host.dataset.listeningPhase
        host.style.removeProperty('--listening-gap')
        host.style.removeProperty('--listening-clover')
      }
      return ''
    }
    if (session !== data.session) {
      session = data.session
      levels.fill(0)
      previous = now
      submittedAt = -Infinity
      typewriter.reset()
      transcript.toggleAttribute('data-live-tail', data.realtime === true)
    }
    wrap.hidden = false
    const age = Math.max(0,now-data.started_at)
    const open = reduced ? 1 : ease(age/.38)
    const close = tail < 0 ? 0 : cancelled ? ease(tail/.24) : ease((tail-1.24)/.31)
    host.style.setProperty('--listening-gap', (open*(1-close)*.70).toFixed(4)+'em')
    host.style.setProperty('--listening-clover', String(1-open*(1-close)))
    const phase = tail < 0 ? 'listening' : cancelled ? 'returning'
      : tail < .37 ? 'seal' : tail < .96 ? 'running' : tail < 1.24 ? 'complete' : 'returning'
    host.dataset.listeningPhase = phase
    const justSubmitted = submissions.paint(data.session, data.submitted ?? [], reduced)
    if (justSubmitted) submittedAt = now
    const text = data.realtime === true ? typewriter.paint(data.text, now, reduced, justSubmitted)
      : Array.from(data.text).slice(-120).join('')
    if (draft.textContent !== text) draft.textContent = text
    const drawToSeal = tail < 0 || cancelled ? 0 : ease(tail/.27)
    const revealSeal = tail < 0 || cancelled ? 0 : ease((tail-.24)/.11)*(1-ease((tail-.36)/.20))
    const revealCube = tail < 0 || cancelled ? 0 : ease((tail-.37)/.22)*(1-close)
    const dt = Math.max(0, Math.min(.1,now-previous))
    previous = now
    for (let i=0;i<petals.length;i++) {
      const input = data.levels[i]
      if (tail < 0) levels[i] = mix(levels[i],Number.isFinite(input)?clamp(input):0,1-Math.exp(-dt*24))
      const x = (i-3)*8.2

      const h = 1.0 + (reduced ? [0,.15,.33,.53,.33,.15,0][i] : levels[i])*8.4
      const a = (i/7*2-1)*10.4, b = ((i+1)/7*2-1)*10.4
      const center = leafSeeds[i]
      const sound = quad(x-1.15,x+1.15,h,h)
      const to = quad(a,b,12-Math.abs(a)*6/10.4,12-Math.abs(b)*6/10.4)
      petals[i].setAttribute('points',sound.map((v,j) => mix(mix(center[j],v,open),to[j],drawToSeal).toFixed(2)).join(' '))
      petals[i].style.opacity = String(open*(1-close)*(1-revealSeal)*(1-revealCube))
    }
    const foldWords = tail >= 0 ? ease(tail/.23) : 0
    const refill = reduced ? 1 : mix(.20, 1, ease((now - submittedAt) / .14))
    transcript.style.opacity = String(open*(1-foldWords)*refill)
    transcript.style.transform = reduced ? '' : 'translate(-50%, '+(foldWords*22).toFixed(2)+'px) scale('+mix(1,.36,foldWords)+')'
    seal.style.opacity = String(revealSeal)
    cube.style.opacity = String(revealCube)
    cube.setAttribute('transform', 'scale('+mix(1,.62,close).toFixed(3)+') translate(-8.5 -9.78) scale(.425)')
    const completion = ease((tail-.92)/.17)
    for (let i=0;i<faces.length;i++) {
      const a = runningPoints[i]
      const b = donePoints[i]
      faces[i].setAttribute('d','M'+a.map((v,j) => mix(v,b[j],completion).toFixed(2)).join(' ')+'Z')
      // Top, right, left: clockwise, matching SundayStatusMark.
      const pulse = .18+.82*Math.max(0,Math.cos(2*Math.PI*((tail-.44)/.51+[0,1/3,2/3][i])))**2
      faces[i].style.opacity = String(reduced ? 1 : mix(pulse,1,completion))
    }
    return data.realtime === true && foldWords < 1 ? data.text : ''
  }
}
