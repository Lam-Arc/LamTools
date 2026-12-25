import { invoke } from '@tauri-apps/api/core'
import { listen } from '@tauri-apps/api/event'
import './desktop-text.css'
import { createListeningMotion, type SubtitleListening } from './subtitle-listening-motion'
import { paintRealtimeEntrance, type RealtimeEntranceState } from './realtime-entrance-motion'
import { createHoverSpace } from './subtitle-hover-space'
import { createRealtimeSubtitleBackdrop } from './subtitle-backdrop'
import { createRealtimeSubtitleWidth } from './subtitle-width'
import { captionMarkdown } from '../../ui/src/speech/captionMarkdown'

interface Timed { text: string; starts_at: number; ends_at: number }
interface SubtitlePage extends Timed { full_at: number; fade_at: number; entrance: boolean; awaiting_playback?: boolean; realtime_latest?: boolean }
interface Shape {
  tag: string
  attrs: Record<string, string>
  text?: string
  children?: Shape[]
}
interface Projection {
  left: number; top: number; width: number; height: number; image_width: number; image_height: number
}
interface State {
  realtime_sharing?: { subtitle_divider?: boolean; subtitle_session?: string; subtitle_backdrop?: boolean; tool_busy?: boolean }
  realtime_caption_revision?: number
  realtime_intro?: RealtimeEntranceState
  subtitle: { pages: SubtitlePage[]; listening?: SubtitleListening } | null
  canvas: { id: string; shapes: Shape[]; expires_at: number; projection?: Projection } | null
  danmaku: { items: (Timed & { lane: number })[] } | null
}
const subtitle = document.querySelector<HTMLElement>('#subtitle')!
const divider = document.querySelector<HTMLElement>('#subtitle-divider')!
const paintListening = createListeningMotion(subtitle, divider)
const setBackdropActive = createRealtimeSubtitleBackdrop(subtitle, divider)
const sizeRealtimeDivider = createRealtimeSubtitleWidth(subtitle)
let watchSubtitleSpace: ReturnType<typeof createHoverSpace> | undefined
const paintEntrance = paintRealtimeEntrance(document.querySelector<HTMLElement>('#realtime-intro')!)
const words = document.querySelector<HTMLElement>('#subtitle-text')!
const sea = document.querySelector<HTMLElement>('#danmaku')!
const drawing = document.querySelector<SVGSVGElement>('#drawing')!
const svgNamespace = 'http://www.w3.org/2000/svg'
const tags = new Set(['g', 'path', 'rect', 'circle', 'ellipse', 'line', 'polyline', 'polygon', 'text'])
const attributes = new Set(['fill', 'stroke', 'stroke-width', 'opacity', 'fill-opacity', 'stroke-opacity', 'stroke-linecap', 'stroke-linejoin', 'fill-rule', 'd', 'x', 'y', 'width', 'height', 'rx', 'ry', 'cx', 'cy', 'r', 'x1', 'y1', 'x2', 'y2', 'points', 'font-size', 'font-family', 'font-weight', 'font-style', 'text-anchor', 'dominant-baseline'])
let renderedId = ''
let layerEndpoint: URL | null = null
let dismissed = ''
let state: State = { subtitle: null, danmaku: null, canvas: null }
let captionRevision = -1
let pushedCaption: SubtitlePage | null | undefined
function acceptCaption(revision: number, page: SubtitlePage | null): void {
  if (!Number.isSafeInteger(revision) || revision < captionRevision) return
  captionRevision = revision
  pushedCaption = page
}
const nodes = new Map<string, HTMLElement>()
const reduced = matchMedia('(prefers-reduced-motion: reduce)')
let previousPage: Timed | undefined
let pageGlyphs: string[] = []
let renderedText = ''
let renderedMarkdown = false
function paintWords(text: string, markdown: boolean): void {
  if (renderedText === text && renderedMarkdown === markdown) return
  renderedText = text
  renderedMarkdown = markdown
  if (markdown) words.replaceChildren(captionMarkdown(text))
  else words.textContent = text
}

function drawShape(shape: Shape, parent: SVGElement, depth = 0): void {
  if (depth > 6 || !shape || !tags.has(shape.tag)) return
  const el = document.createElementNS(svgNamespace, shape.tag)
  for (const [name, value] of Object.entries(shape.attrs ?? {})) {
    if (attributes.has(name) && typeof value === 'string' && !/url\s*\(/i.test(value)) el.setAttribute(name, value)
  }
  if (shape.tag === 'text') el.textContent = shape.text ?? ''
  if (shape.tag === 'g') for (const child of shape.children ?? []) drawShape(child, el, depth + 1)
  parent.append(el)
}

function configureCanvas(p?: Projection): boolean {
  drawing.style.cssText = ''
  drawing.setAttribute('viewBox', '0 0 1000 600')
  drawing.setAttribute('preserveAspectRatio', 'xMidYMid meet')
  if (!p) return true
  if (![p.left, p.top, p.width, p.height].every(x => Number.isFinite(x) && x >= 0 && x <= 1)
      || p.width <= 0 || p.height <= 0 || p.left + p.width > 1.00001 || p.top + p.height > 1.00001
      || ![p.image_width, p.image_height].every(x => Number.isInteger(x) && x > 0 && x <= 10000)) return false
  drawing.style.inset = 'auto'
  drawing.style.left = `${p.left * 100}%`
  drawing.style.top = `${p.top * 100}%`
  drawing.style.width = `${p.width * 100}%`
  drawing.style.height = `${p.height * 100}%`
  drawing.setAttribute('viewBox', `0 0 ${p.image_width} ${p.image_height}`)
  drawing.setAttribute('preserveAspectRatio', 'none')
  return true
}

// user:“直接合成就行，不需要等待标注显示动画结束”+(从同一组受控图形生成最终透明图层，独立于窗口显示、动画和系统合成)
async function sendLayer(id: string, projection: Projection): Promise<void> {
  const { image_width: width, image_height: height } = projection
  const isCurrent = () => renderedId === id && id !== dismissed && state.canvas?.id === id
  if (!layerEndpoint || !isCurrent() || width * height > 28_000_000) return
  const url = new URL(id, layerEndpoint)
  // Clone only the sanitized shapes. Do not rasterize the desktop positioning,
  // transient entrance effects, subtitles, or any other overlay on the monitor.
  const svg = drawing.cloneNode(true) as SVGSVGElement
  svg.removeAttribute('id')
  svg.removeAttribute('style')
  svg.setAttribute('width', String(width))
  svg.setAttribute('height', String(height))
  svg.setAttribute('lang', 'zh-CN')
  const style = getComputedStyle(drawing)
  for (const key of ['fill', 'color', 'font-family', 'font-size']) svg.setAttribute(key, style.getPropertyValue(key))
  const image = new Image()
  image.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(new XMLSerializer().serializeToString(svg))
  await image.decode()
  if (!isCurrent()) return
  const surface = document.createElement('canvas')
  surface.width = width
  surface.height = height
  const ctx = surface.getContext('2d')
  if (!ctx) return
  ctx.drawImage(image, 0, 0, width, height)
  const png = await new Promise<Blob | null>(resolve => surface.toBlob(resolve, 'image/png'))
  surface.width = surface.height = 0
  if (!png || !isCurrent()) return
  await fetch(url, { method: 'POST', body: png, signal: AbortSignal.timeout(1800) })
}

function updateDrawing(now: number): void {
  const canvas = state.canvas && state.canvas.id !== dismissed && now < state.canvas.expires_at ? state.canvas : null
  const next = canvas?.id ?? ''
  if (renderedId !== next) {
    drawing.replaceChildren()
    const ready = configureCanvas(canvas?.projection)
    if (ready) {
      for (const shape of canvas?.shapes ?? []) drawShape(shape, drawing)
    }
    renderedId = next
    if (ready && next && canvas?.projection && drawing.childElementCount) {
      void sendLayer(next, canvas.projection).catch(() => undefined)
    }
  }
}

function render(): void {
  const now = Date.now() / 1000
  updateDrawing(now)
  const timed = (item: Timed) => now >= item.starts_at && now < item.ends_at
  // user:“TTS 完成后，字幕再关闭 time=max（音频，长度补偿时间）”+(音频尚未结束时即使本机轮询有延迟，也不提前淡出)
  const listening = state.subtitle?.listening
  const captionNow = listening && !listening.realtime ? listening.frozen_at : now
  const polledPage = state.subtitle?.pages.find(p => captionNow >= p.starts_at && (p.realtime_latest || p.awaiting_playback || captionNow < p.ends_at))
  const page = pushedCaption === undefined ? polledPage :
    pushedCaption ?? (polledPage?.realtime_latest ? undefined : polledPage)
  const entering = paintEntrance(state.realtime_intro, now, reduced.matches, Boolean(page || listening))
  // user:“只要有中间那个横线 就代表现在是实时模式”+(删除左上共享标签；原生层仍按原共享、开场和字幕状态显示。)
  const persistentDivider = state.realtime_sharing?.subtitle_divider === true
  divider.toggleAttribute('data-realtime', persistentDivider)
  divider.toggleAttribute('data-tool-busy', !entering && persistentDivider &&
    !listening && state.realtime_sharing?.tool_busy === true)
  subtitle.hidden = entering || (!page && !listening && !persistentDivider)
  watchSubtitleSpace?.(!entering && persistentDivider ? state.realtime_sharing?.subtitle_session : undefined)
  const spoken = paintListening(listening, now, reduced.matches)
  sizeRealtimeDivider(!entering && persistentDivider, page?.text ?? '', spoken, reduced.matches, page?.realtime_latest === true)
  if (!page) {
    paintWords('', false)
    words.style.opacity = ''
    subtitle.style.opacity = '1'
    subtitle.style.setProperty('--rise-offset', '0px')
    subtitle.style.setProperty('--clover-opacity', '1')
    subtitle.style.setProperty('--line-expand', '1')
  } else {
    if (previousPage !== page) pageGlyphs = Array.from(page.text)
    const age = captionNow - page.starts_at
    const entrance = page.entrance && !reduced.matches
    const ease = (x: number) => 1 - (1 - Math.min(1, Math.max(0, x))) ** 3
    const animateDivider = entrance && !persistentDivider
    const rise = animateDivider ? ease(age / .29) : 1
    const lines = animateDivider ? ease((age - .19) / .33) : 1
    subtitle.style.setProperty('--rise-offset', String((1 - rise) * 14) + 'px')
    subtitle.style.setProperty('--clover-opacity', String(rise))
    subtitle.style.setProperty('--line-expand', String(lines))
    const fadeOpacity = page.awaiting_playback || captionNow < page.fade_at ? 1 : (page.ends_at - captionNow) / (page.ends_at - page.fade_at)
    const captionOpacity = String(reduced.matches || page.realtime_latest ? 1 : Math.min(age / .24, fadeOpacity, 1))
    // Keep the existing text fade without fading the realtime divider with it.
    const keepDivider = Boolean(listening) || persistentDivider
    subtitle.style.opacity = keepDivider ? '1' : captionOpacity
    words.style.opacity = keepDivider ? captionOpacity : ''
    const count = reduced.matches || captionNow >= page.full_at ? pageGlyphs.length
      : Math.min(pageGlyphs.length - 1, Math.ceil(Math.max(0, age - (entrance ? .52 : 0)) * 35))
    const text = pageGlyphs.slice(0, count).join('')
    paintWords(text, page.realtime_latest === true)
  }
  setBackdropActive(!entering && persistentDivider && state.realtime_sharing?.subtitle_backdrop === true,
    Boolean(words.textContent?.trim() || spoken?.trim()), reduced.matches)
  previousPage = page
  const used = new Set<string>()
  for (const item of state.danmaku?.items.filter(timed) ?? []) {
    const key = String(item.starts_at) + ':' + item.lane
    used.add(key)
    let node = nodes.get(key)
    if (!node) {
      node = document.createElement('span')
      node.textContent = item.text
      node.className = 'danmaku-line'
      node.dataset.lane = String(item.lane)
      sea.append(node)
      nodes.set(key, node)
    }
    node.style.top = String(3 + item.lane * 4.9) + 'vh'
    if (reduced.matches) {
      node.style.transform = 'translateX(5vw)'
    } else {
      const fraction = (now - item.starts_at) / (item.ends_at - item.starts_at)
      // CSS combines viewport and own-element units; no DOM measurements or layout reads each frame.
      node.style.transform = 'translateX(calc(' + (1 - fraction) * 100 + 'vw - ' + fraction * 100 + '%))'
    }
  }
  for (const [key, node] of nodes) {
    if (!used.has(key)) { node.remove(); nodes.delete(key) }
  }
  requestAnimationFrame(render)
}

async function initialize(): Promise<void> {
  const base = new URL(await invoke<string>('get_api_base'))
  if (base.protocol !== 'http:' || base.hostname !== '127.0.0.1') return
  void listen<string>('desktop-presets://dismiss-canvas', ({ payload }) => { dismissed = payload }).catch(() => undefined)
  const url = new URL('/api/core/overlay/presets', base)
  // Push the real model's latest accumulated text through an open local SSE
  // connection. The next animation frame paints it; polling remains a recovery
  // path for older Cores and all unrelated desktop-overlay state.
  const captionEvents = new EventSource(new URL('/api/core/overlay/presets/realtime-captions', base))
  captionEvents.onmessage = ({data}) => {
    try {
      const event = JSON.parse(data) as { revision: number; page: SubtitlePage | null }
      acceptCaption(event.revision, event.page)
    } catch { /* Keep the last confirmed caption; polling reconciles. */ }
  }
  window.addEventListener('pagehide', () => captionEvents.close(), {once:true})
  const realtime = new URL('/api/core/realtime', base)
  watchSubtitleSpace = createHoverSpace(() => {
    const box = divider.getBoundingClientRect()
    return invoke<boolean | null>('desktop_text_space_sample', {
      rect: [box.left, box.top - 3, box.right, box.bottom + 3],
    })
  }, id => fetch(realtime, {method: 'POST', cache: 'no-store',
    headers: {'content-type': 'application/json'}, signal: AbortSignal.timeout(650), redirect: 'error',
    body: JSON.stringify({id, action: 'speech', command: 'skip'}),
  }))
  layerEndpoint = new URL('/api/core/overlay/presets/layer/', base)
  async function poll(): Promise<void> {
    try {
      const response = await fetch(url, { cache: 'no-store', signal: AbortSignal.timeout(650) })
      if (!response.ok) throw new Error('Desktop text state unavailable')
      const next = await response.json() as State
      if (typeof next.realtime_caption_revision === 'number' && next.realtime_caption_revision > captionRevision) {
        acceptCaption(next.realtime_caption_revision, next.subtitle?.pages.find(p => p.realtime_latest) ?? null)
      }
      state = next
      updateDrawing(Date.now() / 1000) // No frame clock or animation-end event required for a receipt.
    } catch {
      // A failed fetch is not a realtime session exit. Preserve the confirmed
      // overlay state until a successful response announces its disappearance.
      if (!state.realtime_sharing?.subtitle_divider && !state.realtime_intro) {
        state = { subtitle: null, danmaku: null, canvas: null }
      }
    }
    setTimeout(() => void poll(), 230)
  }
  void poll()
}
requestAnimationFrame(render)
void initialize().catch(() => undefined)
