import { SubtitleWidthMotion } from "./subtitle-width"

/** Two line-integrated G2 shadow fields, rendered as fixed edges and a stretchable center. */
const steps = 512
const smooth = (value: number) => {
  const t = Math.max(0, Math.min(1, value))
  return t*t*t*(10+t*(-15+6*t))
}

function integrateRow(height: number, out: Float64Array): void {
  out[0] = 0
  if (height >= 1) { out.fill(0); return }
  for (let i = 1; i <= steps; i++) {
    const x = -1 + (i-.5)*2/steps
    out[i] = out[i-1] + smooth(1-Math.hypot(x,height))*2/steps
  }
}

function sample(at: number, row: Float64Array): number {
  const p = Math.min(steps,Math.max(0,(at+1)*steps/2))
  const i = Math.floor(p)
  return i === steps ? row[i] : row[i]+(row[i+1]-row[i])*(p-i)
}

function ink(data: Uint8ClampedArray, i: number, a: number, b: number): void {
  data[i] = 14
  data[i+1] = 19
  data[i+2] = 29
  data[i+3] = Math.round(255*(a+b-a*b))
}

function paintStrips(edge: ImageData, middle: ImageData, height: number, top: number, bottom: number): void {
  const inner = (bottom-top)*1.065
  const outsideTop = Math.min(5,top-.03)
  const outsideBottom = Math.min(5,height-bottom-.03)
  const distance = (d: number, outer: number) =>
    Math.abs(d)/inner + (Math.max(0,-d)/outer)**3*(1-outer/inner)
  const topRow = new Float64Array(steps+1)
  const bottomRow = new Float64Array(steps+1)
  integrateRow(0,topRow)
  const strength = .62/topRow[steps]
  for (let y=0; y<edge.height; y++) {
    const offset = (y+.5)*height/edge.height
    integrateRow(distance(offset-top,outsideTop),topRow)
    integrateRow(distance(bottom-offset,outsideBottom),bottomRow)
    for (let x=0; x<edge.width; x++) {
      // The left end is a half-line integral from -radius to +radius. Its inner
      // edge exactly joins a full-line integral, regardless of the line's width.
      const along = 2*(x+.5)/edge.width-1
      ink(edge.data,(y*edge.width+x)*4,strength*sample(along,topRow),strength*sample(along,bottomRow))
    }
    ink(middle.data,y*4,strength*topRow[steps],strength*bottomRow[steps])
  }
}

/** Cache the two edge/center rasters by height and DPI; composite them without fractional seams. */
export function createRealtimeSubtitleBackdrop(subtitle: HTMLElement, divider: HTMLElement): (active: boolean, hasText: boolean, reduced: boolean) => void {
  let canvas: HTMLCanvasElement | undefined
  let edge: HTMLCanvasElement | undefined
  let middle: HTMLCanvasElement | undefined
  let observer: ResizeObserver | undefined
  let resolution: MediaQueryList | undefined
  let stripKey = '', outputKey = ''
  let enabled = false
  const motion = new SubtitleWidthMotion()
  let last = 0, target = 0, previousSplit = -1, previousShade = -1
  let visible = false

  function paint(): void {
    if (!enabled || !visible || !canvas || !edge || !middle) return
    const surface = canvas.getBoundingClientRect()
    const anchor = divider.getBoundingClientRect()
    const font = parseFloat(getComputedStyle(subtitle).fontSize)
    const lowerInset = parseFloat(getComputedStyle(subtitle,'::after').bottom)
    const top = anchor.top + anchor.height/2 - surface.top
    const bottom = subtitle.getBoundingClientRect().bottom - lowerInset - 1 - surface.top
    if (!(surface.width > 0 && surface.height > bottom+.03 && bottom > top && top > .03)) return
    const scale = Math.min(2,window.devicePixelRatio || 1)
    const radius = Math.min(Math.min(bottom-top,2.63*font)*1.065*.92*.88,window.innerWidth*.3)
    const key = [surface.height,top,bottom,radius,scale].map(n=>n.toFixed(3)).join('/')
    const width = Math.max(1,Math.round(surface.width*scale))
    const height = Math.max(1,Math.round(surface.height*scale))
    const line = Math.round(anchor.width*scale)
    const fullKey = `${key}/${width}/${line}`
    if (fullKey===outputKey) return
    const target = canvas.getContext('2d')
    if (!target) return
    if (key!==stripKey) {
      const ctx = edge.getContext('2d'), fill = middle.getContext('2d')
      if (!ctx || !fill) return
      edge.height = middle.height = height
      edge.width = Math.max(1,Math.round(2*radius*scale))
      middle.width = 1
      const end = ctx.createImageData(edge.width,height)
      const center = fill.createImageData(1,height)
      paintStrips(end,center,surface.height,top,bottom)
      ctx.putImageData(end,0,0)
      fill.putImageData(center,0,0)
      stripKey = key
    }

    if (canvas.width!==width || canvas.height!==height) {
      canvas.width = width
      canvas.height = height
    }
    const innerWidth = Math.max(0,line-edge.width)
    const start = Math.round((width-innerWidth-2*edge.width)/2)
    const right = start + 2*edge.width + innerWidth
    target.clearRect(0,0,width,height)
    // One native pixel grid keeps the touching edges seamless at every fraction of a CSS pixel.
    target.drawImage(edge,start,0)
    if (innerWidth) target.drawImage(middle,start+edge.width,0,innerWidth,height)
    target.save()
    target.translate(right,0)
    target.scale(-1,1)
    target.drawImage(edge,0,0)
    target.restore()
    outputKey = fullKey
  }

  function watchResolution(): void {
    resolution?.removeEventListener('change',watchResolution)
    resolution = matchMedia(`(resolution: ${window.devicePixelRatio || 1}dppx)`)
    resolution.addEventListener('change',watchResolution)
    paint()
  }

  return (active, hasText, reduced) => {
    const now = performance.now()
    if (active && !enabled) {
      enabled = true
      subtitle.toggleAttribute('data-subtitle-backdrop', true)
      motion.reset(0)
      target = 0
      last = now
      previousSplit = previousShade = -1
      canvas = document.createElement('canvas')
      canvas.className = 'subtitle-backdrop'
      canvas.setAttribute('aria-hidden','true')
      canvas.width = canvas.height = 0
      edge = document.createElement('canvas')
      middle = document.createElement('canvas')
      middle.className = 'subtitle-backdrop-middle'
      subtitle.prepend(canvas)
      // ResizeObserver runs after the animated line has been laid out, before the next paint.
      observer = new ResizeObserver(paint)
      observer.observe(subtitle)
      observer.observe(divider)
      window.addEventListener('resize',paint)
      watchResolution()
    } else if (!active && enabled) {
      enabled = visible = false
      subtitle.toggleAttribute('data-subtitle-backdrop', false)
      for (const key of ['--subtitle-split-offset', '--subtitle-split-opacity', '--subtitle-shade-opacity']) subtitle.style.removeProperty(key)
      stripKey = outputKey = ''
      observer?.disconnect()
      observer = undefined
      window.removeEventListener('resize',paint)
      resolution?.removeEventListener('change',watchResolution)
      resolution = undefined
      canvas?.remove()
      canvas = edge = middle = undefined
    }
    if (!enabled) return
    // Advance the already-moving trajectory, then retarget without resetting
    // velocity or acceleration. Tokens in the same reply never restart it.
    let value = motion.advance(Math.max(0, (now-last)/1000))
    last = now
    const next = hasText ? 1000 : 0
    if (target !== next) { target = next; motion.aim(target) }
    if (reduced) { motion.reset(target); value = target }
    const progress = value/1000
    const split = smooth(progress/.62)
    const shade = smooth((progress-.62)/.38)
    // The lower line starts exactly on the original divider and moves to its
    // normal bottom anchor. Shade appears only after the two lines separate.
    if (split > 0 && split < 1) {
      const anchor = divider.getBoundingClientRect()
      const lowerInset = parseFloat(getComputedStyle(subtitle,'::after').bottom)
      const distance = subtitle.getBoundingClientRect().bottom - lowerInset - 1 - (anchor.top+anchor.height/2)
      subtitle.style.setProperty('--subtitle-split-offset', `${-(1-split)*Math.max(0,distance)}px`)
    } else if (split !== previousSplit) subtitle.style.setProperty('--subtitle-split-offset', '0px')
    if (split !== previousSplit) subtitle.style.setProperty('--subtitle-split-opacity', String(split))
    if (shade !== previousShade) subtitle.style.setProperty('--subtitle-shade-opacity', String(.9*shade))
    previousSplit = split
    previousShade = shade
    if (!visible && (hasText || progress > 0)) { visible = true; paint() }
    else if (visible && !hasText && progress === 0) visible = false
  }
}
