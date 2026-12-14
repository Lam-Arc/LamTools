import type { DirectiveBinding } from 'vue'

/**
 * 运行态标题流光（工具行 / sub-agent 行通用）：v-beam 挂在标题元素上，
 * 给 running 态文字添加「文字本身渐变流动」效果。
 * WebView2 下纯 CSS animation（left/transform/background-position 均无效）不触发重绘，
 * 只有每帧直接写内联样式才可靠。
 */
const flowEls = new Set<HTMLElement>()
let flowRaf = 0
let flowPos = 200
let flowLast = 0
let flowSkip = 0
const FLOW_SPEED = 0.036 // %/毫秒：background-size 200%，一次循环 200/0.036 ≈ 5.6s

function parseColorToRgb(color: string): [number, number, number] {
  // 用临时元素让浏览器把任意颜色格式归一化为 rgb/rgba
  const probe = document.createElement('div')
  probe.style.color = color
  document.body.appendChild(probe)
  const computed = window.getComputedStyle(probe).color
  probe.remove()
  const m = computed.match(/rgba?\((\d+),\s*(\d+),\s*(\d+)/)
  return m ? [parseInt(m[1], 10), parseInt(m[2], 10), parseInt(m[3], 10)] : [242, 239, 235]
}

function flowTick(ts: number) {
  // Re-arm unconditionally so the rAF chain can never stall; only the style
  // write is throttled (~20fps = every 3rd frame). Conditional re-arming
  // (skip this frame unless counter % 3 === 0) deadlocks on the first tick
  // because frame 1 never re-arms frame 2.
  flowRaf = requestAnimationFrame(flowTick)
  flowSkip += 1
  if (flowSkip % 3 !== 0) return
  if (flowLast) flowPos -= (ts - flowLast) * FLOW_SPEED
  flowLast = ts
  if (flowPos < 0) flowPos = 200
  for (const el of flowEls) el.style.backgroundPositionX = `${flowPos}%`
}
function mountFlowText(el: HTMLElement): void {
    if (flowEls.has(el)) return
    // prefers-reduced-motion：不注入流光，标题保持静态（无动效回退）
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
    // 避免 color-mix（旧版 WebView2/Chromium<111 不支持），用 JS 算出主题文字色的 RGB
    const themeText = window.getComputedStyle(el).getPropertyValue('--theme-main-text').trim() || '#f2efeb'
    const [r, g, b] = parseColorToRgb(themeText)
    el.style.setProperty('--flow-r', String(r))
    el.style.setProperty('--flow-g', String(g))
    el.style.setProperty('--flow-b', String(b))
    el.classList.add('flow-text')
    el.style.backgroundPositionX = '200%'
    flowEls.add(el)
    if (flowEls.size === 1) flowRaf = requestAnimationFrame(flowTick)
}

function unmountFlowText(el: HTMLElement): void {
    el.classList.remove('flow-text')
    el.style.backgroundPositionX = ''
    el.style.removeProperty('--flow-r')
    el.style.removeProperty('--flow-g')
    el.style.removeProperty('--flow-b')
    flowEls.delete(el)
    if (flowEls.size === 0 && flowRaf) {
      cancelAnimationFrame(flowRaf)
      flowRaf = 0
      flowLast = 0
      flowPos = 200
      flowSkip = 0
    }
}

export const runningTitleBeam = {
  mounted(el: HTMLElement, binding: DirectiveBinding<boolean | undefined>) {
    if (binding.value !== false) mountFlowText(el)
  },
  updated(el: HTMLElement, binding: DirectiveBinding<boolean | undefined>) {
    if (binding.value === false) unmountFlowText(el)
    else mountFlowText(el)
  },
  unmounted(el: HTMLElement) {
    unmountFlowText(el)
  },
}
