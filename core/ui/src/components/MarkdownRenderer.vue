<template>
  <!-- One stable DOM shell for both modes. Streaming only changes how the
       content node is filled; it never swaps the root or content container. -->
  <div class="markdown-renderer" :class="{ 'markdown-renderer--streaming': streaming }">
    <div ref="contentRoot" class="markdown-renderer__content markdown-body" />
    <Teleport v-for="block in replyBlocks" :key="block.id" :to="block.target">
      <InlineVisualization v-if="block.kind === 'interactive'" :source="block.source" />
      <CoreChart v-else-if="block.kind === 'chart'" :source="block.source" />
      <WritingBlock v-else :source="block.source" :title="block.title || ''" :variant="block.variant || 'standard'">
        <template #default="{ content }"><MarkdownRenderer :content="content" :interactive="false" /></template>
      </WritingBlock>
    </Teleport>
  </div>
</template>

<script setup lang="ts">
import { linkifyTextNodes } from '@/helpers/webLinks'
import { renderFileReferenceNodes, isAutoFileReferenceCandidate, isLocalFileReference } from '@/helpers/fileReferenceRendering'
import { partitionMosaicRows, rowItemWidths } from '@/helpers/mosaicLayout'
import { useReferenceActions } from '@/helpers/referenceActions'

import { t, uiLanguage } from '@/i18n/index.ts'

import { ref, shallowRef, computed, watch, onMounted, onBeforeUnmount, nextTick, defineAsyncComponent } from 'vue'
import InlineVisualization from './InlineVisualization.vue'
// user:“总的来说就是样式块”+(成稿组件按需加载，预览由插槽提供以保持模块依赖单向)。
const WritingBlock = defineAsyncComponent(() => import('./WritingBlock.vue'))
// 组件本身很小，静态导入；echarts 由 CoreChart 在首次真正绘制时才加载。
import CoreChart from './CoreChart.vue'
import { messageStyleExtension, addAlertRenderer } from './messageStyleBlocks'
import { marked, Marked, type Renderer } from 'marked'
import DOMPurify from 'dompurify'
import katex from 'katex'
// user:“还是坏的，我刚才说正常了指的是你那会开的 dev 内正常了。我现在打包版更新到 36 依旧无法正常显示”+
// (dev 版走 vite 的 http，打包版主窗口走 Tauri 内嵌协议；后者里这份独立的 KaTeX 样式表请求没有送达，
// 于是 KaTeX 的 HTML 与 MathML 备份同时可见、上下标和分数叠成一行。改成把样式随模块内联带过来，
// 公式排版不再依赖单独的一次样式表请求，dev 与打包版走同一条注入路径。)
import katexStylesSource from 'katex/dist/katex.min.css?raw'
import { isExternalUrl, openExternalUrl } from '@/helpers/openUrl.ts'
// user:“Ctrl/Cmd + 点击链接直接进内置浏览器”+(分类与可用性判定统一在 browser/entry，这里只决定落点)。
import { classifyLink, wantsInternalBrowser } from '@/browser/linkRouting'
import { openInBrowser } from '@/browser/entry'
import { showToast } from '@/composables/useCoreToast'
import { renderAutoMathPlot } from '@/components/mathAutoPlot.ts'
import { getCachedMarkdown, setCachedMarkdown } from '@/components/markdownRenderCache.ts'
import { lastNewlineFrom, markBlockEnter } from '@/components/streamBlocks.ts'
// user:“调查所有样式”+(Mermaid 原来写死深色主题，浅色主题下图表仍是深色；改为跟随当前主题)
import { relativeLuminance } from '@/helpers/theme.ts'

const referenceActions = useReferenceActions()
defineOptions({ name: 'MarkdownRenderer' })

// KaTeX 自带样式随模块一起到达，只挂一次。样式里的 url() 按文档地址解析，
// 字体统一指向随应用一起发布的 /katex-fonts/（public/katex-fonts，打包后落在 dist 根）。
// user:“装完了，依旧失败”+(打包版窗口的 CSP 里 style-src 带了 nonce，按规范 nonce 一出现
// 'unsafe-inline' 就作废，插入的 <style> 会被静默丢弃——元素在、样式表却为空，
// 公式因此既没有 KaTeX 排版也没有隐藏 MathML。脚本构造的样式表不受这条限制，优先用它，
// 只有在不支持的环境中才回退到 <style>。)
const KATEX_STYLE_ELEMENT_ID = 'sunday-katex-inline-styles'
const KATEX_SHEET_FLAG = '__sundayKatexStyleSheetMounted'
const KATEX_STYLES = String(katexStylesSource).replace(/url\((['"]?)fonts\//g, 'url($1/katex-fonts/')
type KatexMountFlag = { [KATEX_SHEET_FLAG]?: boolean }
if (typeof document !== 'undefined' && !(document as unknown as KatexMountFlag)[KATEX_SHEET_FLAG]) {
  ;(document as unknown as KatexMountFlag)[KATEX_SHEET_FLAG] = true
  let mounted = false
  try {
    const sheet = new CSSStyleSheet()
    sheet.replaceSync(KATEX_STYLES)
    document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet]
    mounted = true
  } catch {
    mounted = false
  }
  if (!mounted) {
    const style = document.createElement('style')
    style.id = KATEX_STYLE_ELEMENT_ID
    style.textContent = KATEX_STYLES
    document.head.appendChild(style)
  }
}

// Force every rendered anchor to open externally with safe rel attributes.
// The click handler below is the primary guard (it intercepts and calls the
// OS browser); this hook covers middle-click / right-click / keyboard
// activation so those never navigate the webview either.
DOMPurify.addHook('afterSanitizeAttributes', (node) => {
  if (node.tagName === 'A' && node instanceof HTMLElement) {
    const anchor = node as HTMLAnchorElement
    anchor.setAttribute('target', '_blank')
    anchor.setAttribute('rel', 'noopener noreferrer')
  }
  if (node.tagName === 'IMG' && node instanceof HTMLElement) {
    const image = node as HTMLImageElement
    const src = image.getAttribute('src')?.trim() ?? ''
    if (/^http:\/\//i.test(src)) {
      image.removeAttribute('src')
      image.setAttribute('data-image-blocked', 'insecure-source')
      return
    }
    if (/^https:\/\//i.test(src)) {
      if (image.dataset.studyRemoteImage !== 'true') {
        image.removeAttribute('src')
        image.setAttribute('data-image-blocked', 'remote-disabled')
        return
      }
      image.setAttribute('loading', 'lazy')
      image.setAttribute('decoding', 'async')
      image.setAttribute('referrerpolicy', 'no-referrer')
      if (!image.getAttribute('alt')?.trim()) image.setAttribute('alt', t("教学配图"))
    }
  }
})

const props = withDefaults(
  defineProps<{
    content: string
    /** Whether to auto-render mermaid diagrams */
    mermaid?: boolean
    /** Render safe deterministic plots after supported display-math formulas. */
    autoPlotMath?: boolean
    /** When true, use lightweight rendering (plain text + soft line breaks) to
     *  avoid jitter from incomplete Markdown during streaming. Full Markdown
     *  rendering is applied when streaming ends. */
    streaming?: boolean
    /** Turn markdown links that look like file paths into file-reference
     *  buttons. Chat wants that; a document reader navigating its own `.md`
     *  links must keep the original anchors. */
    fileReferences?: boolean
    wikilinks?: boolean
    /** Only assistant reply surfaces may run explicit interactive-html fences. */
    interactive?: boolean
  }>(),
  {
    mermaid: true,
    autoPlotMath: false,
    streaming: false,
    fileReferences: true,
    wikilinks: false,
    interactive: false,
  },
)

const contentRoot = ref<HTMLElement | null>(null)
let localImageGeneration = 0
const localImageUrls = new Set<string>()
// user:“图片引用应在会话保存、恢复、重新加载后保持有效”+(本地图片唯一可靠的来源是文件本身，
// 所以每张图记住自己的显示地址，重渲染或重新挂载时一律重新走传输层取字节；
// 换新地址只回收这张图旧的 URL，不牵连其他图片)。
const imageObjectUrls = new WeakMap<HTMLImageElement, string>()
const imageRetryBudget = new WeakMap<HTMLImageElement, number>()
const LOCAL_IMAGE_RETRY_LIMIT = 2

function disposeLocalImages() {
  localImageGeneration += 1
  for (const url of localImageUrls) URL.revokeObjectURL(url)
  localImageUrls.clear()
}

/** 只回收指定图片自己的显示地址，其他图片的 URL 继续有效。 */
function releaseLocalImage(image: HTMLImageElement) {
  const previous = imageObjectUrls.get(image)
  if (!previous) return
  imageObjectUrls.delete(image)
  if (localImageUrls.delete(previous)) URL.revokeObjectURL(previous)
}

function clearImageFallback(image: HTMLImageElement) {
  const sibling = image.nextElementSibling
  if (sibling && sibling.classList.contains('markdown-image-fallback')) sibling.remove()
  image.hidden = false
  delete image.dataset.fallbackShown
}

function showImageFallback(image: HTMLImageElement) {
  if (image.dataset.fallbackShown === 'true') return
  image.dataset.fallbackShown = 'true'
  image.hidden = true
  const fallback = document.createElement('span')
  fallback.className = 'markdown-image-fallback'
  fallback.setAttribute('role', 'status')
  fallback.textContent = t("图片加载失败：{0}", { 0: image.alt || t("教学配图") })
  image.after(fallback)
}

/**
 * 单张本地图片：解析路径 → 走现有传输层读字节 → 生成当前有效的显示地址。
 * 成功返回 true；失败返回 false，由调用方决定重试还是进入错误态。
 */
async function hydrateLocalImage(image: HTMLImageElement, generation: number): Promise<boolean> {
  try {
    const actual = await referenceActions.resolve(image.dataset.localImagePath || '')
    const response = await referenceActions.read(actual)
    if (generation !== localImageGeneration) return false
    const mime = response.headers['content-type'] || ''
    if (!mime.startsWith('image/') || response.body.length > 32 * 1024 * 1024) return false
    releaseLocalImage(image)
    const url = URL.createObjectURL(new Blob([Uint8Array.from(response.body)], { type: mime }))
    localImageUrls.add(url)
    imageObjectUrls.set(image, url)
    clearImageFallback(image)
    image.src = url
    image.dataset.localImagePath = actual
    const anchor = image.closest<HTMLAnchorElement>('a[data-file-path]')
    if (anchor) { anchor.dataset.filePath = actual; anchor.title = actual }
    return true
  } catch {
    return false
  }
}

const TRANSPARENT_PIXEL = 'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7'

/**
 * 净化器的默认 URI 白名单不认识盘符路径（`E:/…` 被当成未知协议），会把 `src` 整个剥掉，
 * 剥掉之后连"这是本地图"都看不出来。这里在默认白名单前补上盘符与几种本地引用方案，
 * 让路径活到净化之后，再由 adoptRawLocalImages 收编成待加载标记。
 * 放行的只是"指到一个本地文件"，不含任何可执行能力。
 */
const SANITIZE_OPTIONS = {
  ALLOWED_URI_REGEXP: /^(?:(?:(?:f|ht)tps?|mailto|tel|callto|sms|cid|xmpp):|[a-z]:[\\/]|workspace:|asset:|blob:|data:|file:|[^a-z]|[a-z+.\-]+(?:[^a-z+.\-:]|$))/i,
}

/**
 * user:“宫格式和 HTML img 就媒体全部加载失败”+(回复里直接写的 <img src="E:/…"> 从来没走过
 * 取图通道：只有 Markdown 的 ![]() 会被改成待加载图片，裸 HTML 图会被浏览器按相对地址
 * 去 404，宫格里的图自然全破。这里把裸 HTML 的本地图统一收编成同一个待加载标记。)
 */
function adoptRawLocalImages(host: HTMLElement): void {
  if (!props.fileReferences) return
  for (const image of Array.from(host.querySelectorAll<HTMLImageElement>('img'))) {
    if (image.hasAttribute('data-local-image-path')) continue
    const src = (image.getAttribute('src') || '').trim()
    if (!src || !isLocalFileReference(src)) continue
    // 先换成透明占位再摘掉原地址：既不留破图图标，也避免浏览器按相对地址白跑一次请求。
    image.setAttribute('data-local-image-path', src)
    image.setAttribute('src', TRANSPARENT_PIXEL)
  }
}

async function hydrateLocalReferences() {
  const root = contentRoot.value
  if (!root || !props.fileReferences) return
  const generation = localImageGeneration
  void referenceActions.canonicalize(root)
  for (const image of root.querySelectorAll<HTMLImageElement>('img[data-local-image-path]')) {
    // user:“图片引用应在会话保存、恢复、重新加载后保持有效”+(一张图解析失败不能中断其余图片，
    // 只有整轮渲染被新一轮渲染取代时才整体停手)。
    if (generation !== localImageGeneration) return
    if (await hydrateLocalImage(image, generation)) continue
    if (generation === localImageGeneration && root.contains(image)) image.dispatchEvent(new Event('error'))
  }
}
type ReplyBlock = { id: number; target: HTMLElement; kind: 'interactive' | 'chart' | 'writing'; source: string; title?: string; variant?: string }
const replyBlocks = shallowRef<ReplyBlock[]>([])
let replyBlockSequence = 0
function disposeInteractiveBlocks() {
  replyBlocks.value = []
}
/**
 * user:“右侧空了一块，并没有铺满”+(half 只在相邻成对时才占一半：落单的块如果也
 * 按 50% 排版，右边就会空出一条。这里在每次静态渲染后把连续的两块标成一对。)
 */
function pairHalfBlocks(): void {
  const root = contentRoot.value
  if (!root) return
  // 先拆掉上一轮的配对行，保证重复调用是幂等的
  for (const row of Array.from(root.querySelectorAll<HTMLElement>('[data-half-row]'))) {
    const parent = row.parentNode
    if (!parent) continue
    while (row.firstChild) parent.insertBefore(row.firstChild, row)
    row.remove()
  }
  const nodes = Array.from(root.querySelectorAll<HTMLElement>('[data-half]'))
  for (const node of nodes) node.classList.remove('is-paired', 'is-pair-start')
  // 连续相邻的 half 块归成一排：两块的、三块的都能成行，具体一行放几个交给网格按宽度算。
  let index = 0
  while (index < nodes.length) {
    const run = [nodes[index]]
    let next = index + 1
    while (next < nodes.length && run[run.length - 1].nextElementSibling === nodes[next]) {
      run.push(nodes[next])
      next += 1
    }
    if (run.length >= 2) {
      const row = document.createElement('div')
      row.className = 'half-row'
      row.setAttribute('data-half-row', '')
      run[0].parentNode?.insertBefore(row, run[0])
      for (const node of run) {
        row.appendChild(node)
        node.classList.add('is-paired')
      }
      run[0].classList.add('is-pair-start')
    }
    index = next
  }
}

function mountInteractiveBlocks() {
  pairHalfBlocks()
  if (props.streaming) return
  const blocks: ReplyBlock[] = []
  // user:“图表落地，柱状，折线，饼图都支持”+(图表是只读可视化，和 mermaid 同级，
  // 不依赖 interactive 开关；源码从复制按钮的隐藏兄弟节点读，避免再维护一份缓存。)
  for (const placeholder of contentRoot.value?.querySelectorAll<HTMLElement>('[data-chart-block]') || []) {
    const source = placeholder.closest('.code-block')?.querySelector('.code-source')?.textContent || ''
    if (!source) continue
    const mount = document.createElement('div')
    placeholder.prepend(mount)
    blocks.push({ id: ++replyBlockSequence, target: mount, kind: 'chart', source })
  }
  if (props.interactive) {
    for (const placeholder of contentRoot.value?.querySelectorAll<HTMLElement>('[data-inline-visualization]') || []) {
      const source = placeholder.querySelector('.code-source')?.textContent || ''
      const mount = document.createElement('div')
      placeholder.prepend(mount)
      blocks.push({ id: ++replyBlockSequence, target: mount, kind: 'interactive', source })
    }
    for (const placeholder of contentRoot.value?.querySelectorAll<HTMLElement>('[data-writing-block]') || []) {
      const mount = document.createElement('div')
      const source = placeholder.querySelector('.writing-source')?.textContent || ''
      placeholder.prepend(mount)
      blocks.push({ id: ++replyBlockSequence, target: mount, kind: 'writing', source, title: placeholder.dataset.writingTitle, variant: placeholder.dataset.writingVariant })
    }
  }
  replyBlocks.value = blocks
}
// Table shell → dispose callback. Keyed by shell so removing a streaming
// segment can dispose exactly the observers of the tables it owned.
const tableCleanup = new Map<Element, () => void>()

// ── Mermaid init ──
let mermaidApi: typeof import('mermaid').default | null = null
let mermaidLoading: Promise<typeof import('mermaid').default | null> | null = null
let mermaidTheme: 'dark' | 'neutral' | null = null
let mermaidRenderSeq = 0
let themeObserver: MutationObserver | null = null

/** 主题文字色偏亮说明是深色底，反之用浅色图表。 */
function detectMermaidTheme(): 'dark' | 'neutral' {
  if (typeof document === 'undefined') return 'dark'
  const raw = getComputedStyle(document.documentElement).getPropertyValue('--theme-main-text').trim()
  if (!/^#[0-9a-f]{3,8}$/i.test(raw)) return 'dark'
  return relativeLuminance(raw) > 0.5 ? 'dark' : 'neutral'
}

function mermaidConfig(theme: 'dark' | 'neutral') {
  return {
    startOnLoad: false,
    theme,
    securityLevel: 'sandbox' as const,
    fontFamily: 'inherit',
  }
}

async function ensureMermaid() {
  if (!props.mermaid) return null
  if (mermaidApi) return mermaidApi
  if (!mermaidLoading) {
    mermaidLoading = import('mermaid')
      .then((module) => {
        const api = module.default
        mermaidTheme = detectMermaidTheme()
        api.initialize(mermaidConfig(mermaidTheme))
        mermaidApi = api
        return api
      })
      .catch(() => null)
  }
  return mermaidLoading
}

// ── Marked setup ──
// Collect mermaid blocks during parsing so we can replace them with
// placeholder divs that get rendered after mount.
const mermaidBlocks: { id: string; code: string }[] = []
let mermaidSeq = 0
const inlineMathPlots: { id: string; html: string }[] = []
let inlineMathPlotSeq = 0
// Content → rendered HTML cache (see renderedHtml for rationale). Entries keep
// the mermaid blocks captured during parsing so cached hits still render
// diagrams. The cache lives at module scope (markdownRenderCache.ts): shared
// across renderer instances and sessions, true LRU with entry + char caps.

// ── Code block copy button ──
// Inline lucide Copy / Check icons (same geometry as the <Copy>/<Check>
// components used elsewhere: 15px, stroke-width 1.8). Buttons live inside
// rendered HTML strings so Vue components are not an option here; the raw
// source travels in a hidden sibling element (see copyButtonHtml) and clicks
// are handled by delegation on the root.
const COPY_ICON =
  '<svg class="code-copy-icon" xmlns="http://www.w3.org/2000/svg" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
  '<rect width="13" height="13" x="9" y="9" rx="2"></rect><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path></svg>'
const DONE_ICON =
  '<svg class="code-copy-icon code-copy-icon--done" xmlns="http://www.w3.org/2000/svg" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
  '<path d="M20 6 9 17l-5-5"></path></svg>'

const STUDY_SVG_MAX_LENGTH = 100_000
const STUDY_SVG_MAX_ELEMENTS = 1_000
const STUDY_SVG_STYLE_PROPERTIES = new Set([
  'dominant-baseline',
  'fill',
  'fill-opacity',
  'font-family',
  'font-size',
  'font-weight',
  'opacity',
  'stroke',
  'stroke-dasharray',
  'stroke-linecap',
  'stroke-linejoin',
  'stroke-opacity',
  'stroke-width',
  'text-anchor',
])

// Diagrams authored for a white page commonly hard-code near-black paint.
// The Study surface is dark by default, so those paths technically render but
// become indistinguishable from the card.  Treat only the conventional black
// foreground spellings as semantic text color; real accent colors are kept.
const STUDY_SVG_THEME_FOREGROUND = /^(?:#0{3}(?:000)?|#1{3}(?:111)?|black|rgb\(\s*(?:0\s*,\s*){2}0\s*\)|rgb\(\s*(?:17\s*,\s*){2}17\s*\))$/i

function adaptStudySvgPaintToTheme(elements: Element[]): void {
  for (const element of elements) {
    for (const name of ['color', 'fill', 'stroke']) {
      const value = element.getAttribute(name)?.trim() ?? ''
      if (STUDY_SVG_THEME_FOREGROUND.test(value)) element.setAttribute(name, 'currentColor')
    }
  }
}

/**
 * user:“矢量乌漆麻黑一大坨，什么什么都看不清”+(模型习惯把样式写在元素的
 * style 属性里，而 style 属性会被清洗掉；一掉就退回 SVG 默认的黑色填充，
 * 于是整块变成黑疙瘩。这里先把 style 里的安全声明转成同名表现属性再清洗。)
 */
function applySafeSvgDeclarations(element: Element, declarations: string[]): void {
  for (const declaration of declarations) {
    const separator = declaration.indexOf(':')
    if (separator < 0) continue
    const property = declaration.slice(0, separator).trim().toLowerCase()
    const value = declaration.slice(separator + 1).trim()
    if (property === 'font') {
      const font = value.match(/^([0-9.]+(?:px|pt|em|rem|%))\s+([\w\s,'"-]+)$/i)
      if (font) {
        if (!element.getAttribute('font-size')) element.setAttribute('font-size', font[1])
        if (!element.getAttribute('font-family')) element.setAttribute('font-family', font[2])
      }
      continue
    }
    if (!STUDY_SVG_STYLE_PROPERTIES.has(property)) continue
    if (!value || /[<>{}]/.test(value)) continue
    if (/(?:url\s*\(|javascript:|data:|https?:|@import|expression\s*\()/i.test(value)) continue
    if (!element.getAttribute(property)) element.setAttribute(property, value)
  }
}

function inlineSafeSvgStyles(source: string): string | null {
  const documentNode = new DOMParser().parseFromString(source, 'image/svg+xml')
  const svg = documentNode.documentElement
  if (svg.localName !== 'svg' || documentNode.querySelector('parsererror')) return null
  for (const style of Array.from(svg.querySelectorAll('style'))) {
    const css = style.textContent ?? ''
    for (const rule of css.split('}')) {
      const separator = rule.indexOf('{')
      if (separator < 0) continue
      const selectors = rule.slice(0, separator).split(',').map((value) => value.trim())
      const declarations = rule.slice(separator + 1).split(';')
      const safeSelectors = selectors.filter((selector) => /^(?:[a-z][\w-]*|\.[\w-]+|#[\w-]+)$/i.test(selector))
      if (safeSelectors.length === 0) continue
      const safeDeclarations: Array<[string, string]> = []
      for (const declaration of declarations) {
        const declarationSeparator = declaration.indexOf(':')
        if (declarationSeparator < 0) continue
        const property = declaration.slice(0, declarationSeparator).trim().toLowerCase()
        const value = declaration.slice(declarationSeparator + 1).trim()
        if (property === 'font') {
          const font = value.match(/^([0-9.]+(?:px|pt|em|rem|%))\s+([\w\s,'"-]+)$/i)
          if (font) safeDeclarations.push(['font-size', font[1]], ['font-family', font[2]])
          continue
        }
        if (
          STUDY_SVG_STYLE_PROPERTIES.has(property)
          && value
          && !/[<>{}]/.test(value)
          && !/(?:url\s*\(|javascript:|data:|https?:|@import|expression\s*\()/i.test(value)
        ) safeDeclarations.push([property, value])
      }
      for (const selector of safeSelectors) {
        const matches = [
          ...(svg.matches(selector) ? [svg] : []),
          ...Array.from(svg.querySelectorAll(selector)),
        ]
        for (const element of matches) {
          for (const [property, value] of safeDeclarations) element.setAttribute(property, value)
        }
      }
    }
    style.remove()
  }
  // 元素级 style 属性：转成表现属性后移除，否则会被清洗器整条丢掉。
  for (const element of [svg, ...Array.from(svg.querySelectorAll('*'))]) {
    const inline = element.getAttribute('style')
    if (!inline) continue
    applySafeSvgDeclarations(element, inline.split(';'))
    element.removeAttribute('style')
  }
  return new XMLSerializer().serializeToString(svg)
}

function sanitizeStudySvg(source: string): string | null {
  // user:“矢量渲染失败”+(放不放行由调用方决定，函数本身不再二次拦截，
  // 否则聊天里即使放行也会被这里判成 null。)
  if (!source.trim() || source.length > STUDY_SVG_MAX_LENGTH) return null
  const normalized = inlineSafeSvgStyles(source)
  if (!normalized) return null
  const sanitized = DOMPurify.sanitize(normalized, {
    USE_PROFILES: { svg: true },
    FORBID_TAGS: [
      'a',
      'animate',
      'animateMotion',
      'animateTransform',
      'foreignObject',
      'image',
      'script',
      'set',
      'style',
      'use',
    ],
    FORBID_ATTR: ['href', 'src', 'style', 'xlink:href'],
  })
  const documentNode = new DOMParser().parseFromString(sanitized, 'image/svg+xml')
  const svg = documentNode.documentElement
  if (svg.localName !== 'svg' || documentNode.querySelector('parsererror')) return null
  const elements = [svg, ...Array.from(svg.querySelectorAll('*'))]
  if (elements.length > STUDY_SVG_MAX_ELEMENTS) return null
  for (const element of elements) {
    for (const attribute of Array.from(element.attributes)) {
      const name = attribute.name.toLowerCase()
      const value = attribute.value.trim()
      if (
        name.startsWith('on')
        || /(?:javascript|data|file|blob|https?):/i.test(value)
        || (/url\s*\(/i.test(value) && !/^url\s*\(\s*#[^)]+\s*\)$/i.test(value))
      ) {
        element.removeAttribute(attribute.name)
      }
    }
  }
  adaptStudySvgPaintToTheme(elements)
  svg.setAttribute('class', `${svg.getAttribute('class') ?? ''} study-inline-svg__graphic`.trim())
  svg.setAttribute('role', 'img')
  if (!svg.getAttribute('aria-label')) {
    const title = svg.querySelector('title')?.textContent?.trim()
    svg.setAttribute('aria-label', title || t("示意图"))
  }
  return new XMLSerializer().serializeToString(svg)
}

function copyButtonHtml(source: string): string {
  // The raw source rides in a hidden sibling element: DOMPurify drops
  // attribute values containing `-->` or closing-tag sequences
  // (SAFE_FOR_XML), so a data attribute is not a reliable carrier for
  // arbitrary code — mermaid edges alone would lose every copy source.
  // A hidden span keeps the escaped text byte-for-byte and is in the
  // default allowlist. (Note: never write a literal closing-script tag in
  // this comment — the SFC parser treats it as the end of the script block.)
  return (
    `<button type="button" class="code-copy" data-code-copy aria-label="${escapeHtml(t('复制代码'))}" title="${escapeHtml(t('复制代码'))}">${COPY_ICON}${DONE_ICON}</button>` +
    `<span class="code-source" hidden data-no-linkify>${escapeHtml(source)}</span>`
  )
}

// ── Shared "whole segment" full render ──
// One pipeline (math protection → marked → sanitize → math restore) serves all
// three consumers: the finished document, every closed streaming segment, and
// the open streaming tail. Nested markdown documents (```markdown) reuse it
// too, so inner formulas/diagrams/code behave identically.
//
// `heavy` is the streaming switch. When false, resource-heavy output — mermaid
// diagrams, Study fenced SVG, automatic math plots — is left out (mermaid and
// svg stay plain code blocks, formulas stay plain formulas). Those appear once,
// in the authoritative end-of-stream render.
function renderWikiLinkNodes(root: HTMLElement): void {
  // user:“吃掉Obsidian 和 everything 以及文件资源管理器它们的能力”+(在可读正文中链接到笔记或附件，代码和示例保留原样)。
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT)
  const textNodes: Text[] = []
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (node.textContent?.includes('[[') && !node.parentElement?.closest('a, code, pre, script, style, [data-no-linkify]')) {
      textNodes.push(node as Text)
    }
  }
  for (const node of textNodes) {
    const value = node.data
    const fragment = document.createDocumentFragment()
    let end = 0
    for (const match of value.matchAll(/\[\[([^\]\r\n]+)\]\]/g)) {
      const [reference, alias] = match[1].split('|', 2)
      const target = reference.trim()
      if (!target) continue
      fragment.append(value.slice(end, match.index))
      const anchor = document.createElement('a')
      anchor.href = `#library-note=${encodeURIComponent(target)}`
      anchor.textContent = alias?.trim() || target
      fragment.append(anchor)
      end = match.index + match[0].length
    }
    if (end) {
      fragment.append(value.slice(end))
      node.replaceWith(fragment)
    }
  }
}

function renderSegmentHtml(source: string, heavy: boolean, progressive = false): string {
  try {
    const math = protectMath(source, heavy)
    const renderer = createMermaidRenderer(heavy, progressive)
    const parser = new Marked({ extensions: [messageStyleExtension(
      body => renderSegmentHtml(body, heavy, progressive), props.interactive && (heavy || progressive),
      body => math.tokens.reduce((value, item) => value.replaceAll(item.token, () => item.source), body),
    )] })
    addAlertRenderer(renderer, body => renderSegmentHtml(body, heavy, progressive))
    const html = parser.parse(math.content, {
      renderer,
      async: false,
      breaks: false,
      gfm: true,
    }) as string
    const clean = DOMPurify.sanitize(restoreMath(html, math.tokens), SANITIZE_OPTIONS)
    const host = document.createElement('div')
    host.innerHTML = clean
    adoptRawLocalImages(host)
    if (props.wikilinks) renderWikiLinkNodes(host)
    linkifyTextNodes(host)
    if (props.fileReferences) renderFileReferenceNodes(host, referenceActions.absolute(''))
    return host.innerHTML
  } catch {
    return `<p>${escapeHtml(source)}</p>`
  }
}

// `progressive` 只提前放出已闭合的交互块/样式块；mermaid、矢量图与公式自动作图仍
// 留给收尾那一次，因为它们依赖解析期收集的队列，缓存命中的分段会拿不到。
function createMermaidRenderer(heavy: boolean, progressive = false): Renderer {
  const renderer = new marked.Renderer()
  // user:“不要出错”+(内部挂载标记仅由专用块产生，原始 HTML 不能伪造可执行内容)。
  renderer.html = ({ text }) => text.replace(/\bdata-(inline-visualization|writing-block)\b/gi, 'data-disabled-$1')
  // user:“E:/LamTools/MyProject/krea_ref01_00001_.png”+(Windows 文件链接先转换成安全引用，避免净化器把盘符当成协议移除)。
  renderer.link = function ({ href, title, tokens }) {
    const label = this.parser.parseInline(tokens)
    if (props.fileReferences && isLocalFileReference(href)) {
      // user:“只渲染两种：从盘符开始的绝对路径且有文件，从项目路径开始的相对路径且有文件”
      // +(裸文件名、Unix 绝对路径等不确定的路径保持原文，不自动变成文件链接；
      // 规则内的路径在 canonicalize 里确认存在后才保留，失败会退回原文)。
      if (!isAutoFileReferenceCandidate(href, referenceActions.absolute(''))) return label
      const path = referenceActions.absolute(href.replace(/:\d+(?::\d+)?$/, ''))
      return `<a href="#" class="file-reference-link" data-file-path="${escapeHtml(path)}" data-file-reference-auto="true" title="${escapeHtml(path)}">${label}</a>`
    }
    return `<a href="${escapeHtml(href)}"${title ? ` title="${escapeHtml(title)}"` : ''}>${label}</a>`
  }

  renderer.image = function ({ href, title, text }: { href: string; title?: string | null; text: string }): string {
    if (props.fileReferences && isLocalFileReference(href)) {
      const path = referenceActions.absolute(href)
      return `<a href="#" data-file-path="${escapeHtml(path)}" title="${escapeHtml(path)}"><img data-local-image-path="${escapeHtml(path)}" alt="${escapeHtml(text)}"></a>`
    }
    const remote = /^https?:\/\//i.test(href)
    if (remote && !props.autoPlotMath) {
      return `<span class="markdown-image-fallback" role="status">${escapeHtml(t('远程图片仅在 Study 中显示：{0}', { 0: text || t('配图') }))}</span>`
    }
    const titleAttr = title ? ` title="${escapeHtml(title)}"` : ''
    const studyAttr = /^https:\/\//i.test(href) ? ' data-study-remote-image="true"' : ''
    return `<img src="${escapeHtml(href)}" alt="${escapeHtml(text)}"${titleAttr}${studyAttr}>`
  }

  renderer.code = function ({ text, lang, raw }: { text: string; lang?: string; raw?: string }): string {
    // user:“每个图表 SVG 或多媒体都要单独一行吗？不能自适应或者并列展示吗？”
    // +(围栏信息串除了语言，还可以带布局标记：```chart half 两块相邻就并排，
    // 窄屏自动退回整宽；语言名取第一个词，其余当标记。)
    const fenceInfo = String(lang || '').trim().toLowerCase()
    const fenceName = fenceInfo.split(/\s+/)[0] || ''
    const fenceHalf = /(^|\s)half(\s|$)/.test(fenceInfo)
    // user:“Sunday也可以实现吗？去实现”+(仅显式交互块在回复完成后启动，原始脚本始终作为转义文本经过净化)。
    const fence = /^ {0,3}(`{3,}|~{3,})/.exec(raw || '')?.[1]
    const closed = fence && new RegExp(`\\n {0,3}${fence[0]}{${fence.length},}[ \\t]*(?:\\r?\\n)?$`).test(raw || '')
    if (props.interactive && (heavy || progressive) && fenceName === 'interactive-html' && closed) {
      return `<div class="code-block" data-inline-visualization>${copyButtonHtml(text)}</div>`
    }
    // user:“图表落地”+(```chart 里是 JSON 规格，由 CoreChart 用 echarts 渲染；
    // 源码仍走复制按钮的隐藏节点，复制出来就是可直接改的 JSON。)
    if (heavy && fenceName === 'chart') {
      const layout = fenceHalf ? ' code-block--half' : ''
      const halfAttr = fenceHalf ? ' data-half="true"' : ''
      return `<div class="code-block code-block--chart${layout}"${halfAttr}><div class="chart-placeholder" data-chart-block></div>${copyButtonHtml(text)}</div>`
    }
    if (props.mermaid && heavy && fenceName === 'mermaid') {
      const id = `mermaid-${mermaidSeq++}`
      mermaidBlocks.push({ id, code: text })
      // The placeholder is later replaced by the rendered diagram (or the
      // error fallback); the copy button is its sibling and survives that.
      return `<div class="code-block"><div class="mermaid-placeholder" data-mermaid-id="${id}"></div>${copyButtonHtml(text)}</div>`
    }
    if (fenceName === 'markdown' || fenceName === 'md') {
      return `<div class="code-block"><div class="nested-markdown">${renderSegmentHtml(text, heavy, progressive)}</div>${copyButtonHtml(text)}</div>`
    }
    // user:“矢量渲染失败”+(svg 围栏不该只在 Study 生效：聊天里同样是只读图形，
    // 清洗后直接内联；autoPlotMath 只负责数学自动绘图，不再兼任这个开关。)
    // user:“SVG 现在还不是流式渲染”+(矢量图不依赖解析期队列，原地清洗就能出图，
    // 所以围栏一闭合就渲染，和交互块同一档；mermaid 仍留给收尾，它要解析期收集的队列。)
    if (fenceName === 'svg' && (heavy || progressive)) {
      const svg = sanitizeStudySvg(text)
      if (svg) {
        const layout = fenceHalf ? ' md-inline-svg--half' : ''
        const halfAttr = fenceHalf ? ' data-half="true"' : ''
        return `<figure class="study-inline-svg md-inline-svg${layout}"${halfAttr}>${svg}</figure>`
      }
    }
    // Default code block
    const langAttr = fenceName ? ` class="language-${fenceName}"` : ''
    return `<div class="code-block"><pre><code${langAttr}>${escapeHtml(text)}</code></pre>${copyButtonHtml(text)}</div>`
  }

  return renderer
}

function escapeHtml(text: string): string {
  // Single pass, byte-identical to the previous four sequential replaces
  // (& < > " only — single quotes are intentionally left untouched).
  return text.replace(/[&<>"]/g, (char) => {
    switch (char) {
      case '&': return '&amp;'
      case '<': return '&lt;'
      case '>': return '&gt;'
      default: return '&quot;'
    }
  })
}

function renderLatex(source: string, displayMode: boolean): string {
  try {
    return katex.renderToString(source, {
      displayMode,
      throwOnError: false,
      strict: false,
      output: 'html',
    })
  } catch {
    return escapeHtml(source)
  }
}

interface MathToken {
  token: string
  html: string
  source: string
}

function splitFencedCode(content: string): Array<{ code: boolean; text: string }> {
  const result: Array<{ code: boolean; text: string }> = []
  let lastIndex = 0, offset = 0, codeStart = 0, fence = ''
  // user:“不要出错”+(反引号和波浪线代码围栏里的源码都不参与公式转换)。
  for (const line of content.match(/[^\n]*(?:\n|$)/g) || []) {
    const marker = /^ {0,3}(`{3,}|~{3,})/.exec(line)?.[1]
    if (!fence && marker) {
      if (offset > lastIndex) result.push({ code: false, text: content.slice(lastIndex, offset) })
      codeStart = offset; fence = marker
    } else if (fence && new RegExp(`^ {0,3}${fence[0]}{${fence.length},}\\s*$`).test(line.trimEnd())) {
      result.push({ code: true, text: content.slice(codeStart, offset + line.length) })
      lastIndex = offset + line.length; fence = ''
    }
    offset += line.length
  }
  if (fence) result.push({ code: true, text: content.slice(codeStart) })
  else if (lastIndex < content.length) result.push({ code: false, text: content.slice(lastIndex) })
  return result
}

function protectMath(content: string, heavy: boolean): { content: string; tokens: MathToken[] } {
  const tokens: MathToken[] = []
  let index = 0
  const protect = (source: string, expression: string, displayMode: boolean) => {
    const token = `@@LAM_MATH_${index++}@@`
    const plot = props.autoPlotMath && heavy ? renderAutoMathPlot(expression, { allowStandalone: displayMode }) : ''
    let plotHtml = plot
    if (plot && !displayMode) {
      const id = `math-inline-plot-${inlineMathPlotSeq++}`
      inlineMathPlots.push({ id, html: plot })
      plotHtml = `<span class="math-auto-plot-anchor" data-math-auto-plot-id="${id}"></span>`
    }
    // user:“总的来说就是样式块”+(成稿保留原始公式源码，避免编辑时丢失公式标记)。
    tokens.push({ token, html: renderLatex(expression, displayMode) + plotHtml, source })
    return token
  }
  const transformed = splitFencedCode(content).map((segment) => {
    if (segment.code) return segment.text
    return segment.text
      .replace(/\\\[([\s\S]+?)\\\]/g, (_match, expression) => protect(_match, expression, true))
      .replace(/\$\$([\s\S]+?)\$\$/g, (_match, expression) => protect(_match, expression, true))
      .replace(/\\\(([\s\S]+?)\\\)/g, (_match, expression) => protect(_match, expression, false))
      .replace(/(^|[^\\$])\$([^\n$]+?)\$/g, (_match, prefix, expression) => `${prefix}${protect(`$${expression}$`, expression, false)}`)
  }).join('')
  return { content: transformed, tokens }
}

function restoreMath(content: string, tokens: MathToken[]): string {
  return tokens.reduce((html, item) => html.replaceAll(item.token, item.html), content)
}

// ── Streaming segment pipeline ──
// A "segment" is a blank-line-delimited block, but the split is scanned rather
// than naive: blank lines inside a fenced code block (``` / ~~~) or a `$$`
// display-math block never close a segment, and an unclosed fence/formula is
// always the open tail — so a half-written code block can never be split and
// can never leak literal backticks.
//
// Every segment, closed or open, goes through the same full render as the
// finished document (renderSegmentHtml with heavy=false), so headings, tables,
// quotes, links, emphasis, ordered/nested lists all take shape while streaming.
// Closed segments keep their exact DOM nodes across ticks (the phase-4
// constraint: per-frame cost stays O(tail segment)).
function splitStreamingSegments(content: string): string[] {
  const segments: string[] = []
  let buffer: string[] = []
  let fence: { char: string; length: number } | null = null
  let inMathBlock = false

  const flush = () => {
    const text = buffer.join('\n').trim()
    if (text) segments.push(text)
    buffer = []
  }

  for (const line of content.replace(/\r\n?/g, '\n').split('\n')) {
    const trimmed = line.trim()
    if (fence) {
      buffer.push(line)
      const closing = trimmed.match(/^(`{3,}|~{3,})\s*$/)
      if (closing && closing[1][0] === fence.char && closing[1].length >= fence.length) fence = null
      continue
    }
    if (inMathBlock) {
      buffer.push(line)
      if (trimmed.endsWith('$$')) inMathBlock = false
      continue
    }
    const opening = trimmed.match(/^(`{3,}|~{3,})/)
    if (opening) {
      fence = { char: opening[1][0], length: opening[1].length }
      buffer.push(line)
      continue
    }
    if (trimmed.startsWith('$$')) {
      // `$$…$$` on one line stays inside its paragraph; only an open-ended
      // `$$` starts a block whose blank lines must not split anything.
      if (trimmed === '$$' || !trimmed.endsWith('$$')) inMathBlock = true
      buffer.push(line)
      continue
    }
    if (!trimmed) {
      flush()
      continue
    }
    buffer.push(line)
  }
  flush()
  return segments
}

// Tail re-parses are rate limited to ~8/s once the tail is big enough to be
// worth throttling. A small tail is re-rendered on every tick: its cost is
// already bounded by the segment size, and the newest text must be visible in
// the same tick (the live-message update contract asserted by
// tests/messageview-update-bench.test.ts).
const TAIL_PARSE_INTERVAL_MS = 120
const EAGER_TAIL_PARSE_LIMIT = 1024
const SEGMENT_CACHE_LIMIT = 200

interface StreamedSegment {
  text: string
  nodes: ChildNode[]
}

let streamedSegments: StreamedSegment[] = []
let tailParseTimer: ReturnType<typeof setTimeout> | null = null
let lastTailParseAt = Number.NEGATIVE_INFINITY
let lastClosedCount = 0
let lastStreamingLength = 0
let streamingInitialized = false
// user:“做C”+(块级落定：animated = 已落过动画的字符数；seen = 上一帧可见到的长度。
//  两者配合保证“只动画这一帧新写完的那一段”，旧文本永远不重放)。
let streamAnimatedChars = 0
let streamSettledSource = 0

// Bumped whenever the streamed DOM is abandoned (unmount, session switch, a
// finished render taking over) so a queued tail timer can never write into a
// container that now belongs to something else.
let streamingGeneration = 0

// Segment text → rendered HTML. Closed segments repeat byte-identically across
// ticks and across message re-mounts (collapse/expand, session re-entry), so
// they are cached. The tail is never cached: its text keeps changing.
const streamedSegmentCache = new Map<string, string>()

const streamingStats = {
  closedParses: 0,
  tailParses: 0,
  segmentCacheHits: 0,
}

// user:“交互式 UI 不要正文完全落定再显示，流式出来了闭合了就显示”+(流式分段也用
// 渐进档渲染：已闭合的围栏当场挂载交互块与本地图片，还没闭合的那截自然没有占位
// 节点，所以一个围栏什么时候闭合，它就在那一刻出现，而不是等整条回复收尾。)
function cachedSegmentHtml(text: string, progressive = true): string {
  const key = `${progressive ? 'p' : 'l'}:${uiLanguage.value}:${props.autoPlotMath ? 'p1' : 'p0'}:${text}`
  const cached = streamedSegmentCache.get(key)
  if (cached !== undefined) {
    streamingStats.segmentCacheHits += 1
    return cached
  }
  const html = renderSegmentHtml(text, false, progressive)
  if (streamedSegmentCache.size >= SEGMENT_CACHE_LIMIT) {
    const oldest = streamedSegmentCache.keys().next().value
    if (oldest !== undefined) streamedSegmentCache.delete(oldest)
  }
  streamedSegmentCache.set(key, html)
  return html
}

function appendSegmentNodes(container: HTMLElement, html: string): ChildNode[] {
  const template = document.createElement('div')
  template.innerHTML = html
  const nodes: ChildNode[] = []
  while (template.firstChild) {
    const child = template.removeChild(template.firstChild)
    container.appendChild(child)
    nodes.push(child)
  }
  // Copy buttons travel inside the HTML; table shells are DOM post-processing
  // that the finished render also applies, so streaming segments get them too.
  for (const node of nodes) enhanceTablesIn(node)
  return nodes
}

function disposeSegment(segment: StreamedSegment): void {
  for (const node of segment.nodes) disposeTableEnhancementsIn(node)
  // 段被替换或回收时，它自己取回的本地图片地址要一起放掉，交互块也要跟着离开。
  for (const node of segment.nodes) {
    if (!(node instanceof Element)) continue
    for (const image of node.querySelectorAll<HTMLImageElement>('img')) releaseLocalImage(image)
  }
  for (const node of segment.nodes) node.remove()
  if (replyBlocks.value.some(block => !block.target.isConnected)) {
    replyBlocks.value = replyBlocks.value.filter(block => block.target.isConnected)
  }
}

/** 已挂过组件的占位节点：闭合段重复追加时不会把同一块挂两遍。 */
const mountedReplyPlaceholders = new WeakSet<Element>()

/**
 * user:“流式出来了闭合了就显示”+(闭合段刚追加进 DOM 就把里面的交互块与样式块挂上，
 * 不等收尾重渲染。)
 */
function mountProgressiveBlocks(nodes: ChildNode[]): void {
  const blocks: ReplyBlock[] = []
  for (const node of nodes) {
    if (!(node instanceof Element)) continue
    const found: HTMLElement[] = []
    if (node.matches('[data-inline-visualization], [data-writing-block]')) found.push(node as HTMLElement)
    found.push(...Array.from(node.querySelectorAll<HTMLElement>('[data-inline-visualization], [data-writing-block]')))
    for (const placeholder of found) {
      if (mountedReplyPlaceholders.has(placeholder)) continue
      mountedReplyPlaceholders.add(placeholder)
      if (placeholder.hasAttribute('data-inline-visualization')) {
        const source = placeholder.querySelector('.code-source')?.textContent || ''
        if (!source) continue
        const mount = document.createElement('div')
        placeholder.prepend(mount)
        blocks.push({ id: ++replyBlockSequence, target: mount, kind: 'interactive', source })
        continue
      }
      const source = placeholder.querySelector('.writing-source')?.textContent || ''
      if (!source) continue
      const mount = document.createElement('div')
      placeholder.prepend(mount)
      blocks.push({
        id: ++replyBlockSequence, target: mount, kind: 'writing', source,
        title: placeholder.dataset.writingTitle, variant: placeholder.dataset.writingVariant,
      })
    }
  }
  if (blocks.length) replyBlocks.value = [...replyBlocks.value, ...blocks]
}

/** 闭合段里的本地图片立刻取字节，不等收尾；失败仍走既有的 error 事件降级。 */
function hydrateImagesInNodes(nodes: ChildNode[], generation: number): void {
  if (!props.fileReferences) return
  for (const node of nodes) {
    if (!(node instanceof Element)) continue
    const images: HTMLImageElement[] = []
    if (node.matches('img[data-local-image-path]')) images.push(node as HTMLImageElement)
    images.push(...Array.from(node.querySelectorAll<HTMLImageElement>('img[data-local-image-path]')))
    for (const image of images) {
      void hydrateLocalImage(image, generation).then((ok) => {
        if (ok || generation !== localImageGeneration || !image.isConnected) return
        image.dispatchEvent(new Event('error'))
      })
    }
  }
}

function cancelTailParse(): void {
  if (tailParseTimer !== null) {
    clearTimeout(tailParseTimer)
    tailParseTimer = null
  }
}

function parseTailSegment(index: number, text: string, container: HTMLElement): void {
  cancelTailParse()
  const existing = streamedSegments[index]
  if (existing) disposeSegment(existing)
  const nodes = appendSegmentNodes(container, cachedSegmentHtml(text))
  mountProgressiveBlocks(nodes)
  hydrateImagesInNodes(nodes, localImageGeneration)
  const segment: StreamedSegment = { text, nodes }
  streamingStats.tailParses += 1
  if (existing) streamedSegments[index] = segment
  else streamedSegments.push(segment)
  lastTailParseAt = Date.now()
}

function scheduleTailParse(): void {
  if (tailParseTimer !== null) return
  const generation = streamingGeneration
  const delay = Math.max(0, TAIL_PARSE_INTERVAL_MS - (Date.now() - lastTailParseAt))
  tailParseTimer = setTimeout(() => {
    tailParseTimer = null
    if (generation !== streamingGeneration) return
    if (!props.streaming || !contentRoot.value) return
    // Read the live prop: a queued parse must never render older content.
    syncStreamingSegments(props.content, true)
  }, delay)
}

// user:“做C”+(源文本出现新换行 = 这一块写完了；这一刻才把新出现的可见文字包一层动画。
//  以源文本判断是因为 markdown 会把段落内的换行吃掉，DOM 里看不到换行)。
function settleBlocks(container: HTMLElement, content: string): void {
  const newline = lastNewlineFrom(content, streamSettledSource)
  if (newline < 0) return
  streamSettledSource = newline + 1
  streamAnimatedChars = markBlockEnter(container, streamAnimatedChars)
}

function clearStreamedSegments(): void {
  cancelTailParse()
  streamAnimatedChars = 0
  streamSettledSource = 0
  streamDirty = false
  if (streamFrame !== null) { cancelAnimationFrame(streamFrame); streamFrame = null }
  streamingGeneration += 1
  for (const segment of [...streamedSegments]) disposeSegment(segment)
  streamedSegments = []
  lastTailParseAt = Number.NEGATIVE_INFINITY
  lastClosedCount = 0
  lastStreamingLength = 0
  streamingInitialized = false
}

function syncStreamingSegments(content: string, forceTail: boolean): void {
  const container = contentRoot.value
  if (!container) return
  const shrunk = content.length < lastStreamingLength
  streamingInitialized = true
  lastStreamingLength = content.length
  const blocks = splitStreamingSegments(content)
  const closedCount = Math.max(blocks.length - 1, 0)

  // 1) Reuse the leading segments whose rendered text is unchanged. The
  //    previously-open tail is reusable too when its text now equals a closed
  //    block: its DOM already is exactly that block's output.
  let reuse = 0
  while (reuse < closedCount && reuse < streamedSegments.length && streamedSegments[reuse].text === blocks[reuse]) {
    reuse += 1
  }

  // 2) Drop the obsolete tail side (disposing each table shell with its nodes).
  //    The one exception is a tail that is still the tail: it is kept in place
  //    as the (up to one window) stale tail so a rate-limited re-parse never
  //    leaves the paragraph blank in between. Keeping it is only safe when
  //    nothing needs to be inserted in front of it.
  const keepStaleTail = reuse === closedCount && streamedSegments.length === closedCount + 1
  // A tail can close and grow in the same tick. Carry its reveal timeline
  // into the closed render rather than fading the whole paragraph again.
  const dropFrom = keepStaleTail ? closedCount + 1 : reuse
  while (streamedSegments.length > dropFrom) disposeSegment(streamedSegments.pop()!)

  // 3) Render the segments that just closed — exactly once each.
  while (streamedSegments.length < closedCount) {
    const text = blocks[streamedSegments.length]
    streamingStats.closedParses += 1
    const nodes = appendSegmentNodes(container, cachedSegmentHtml(text))
    mountProgressiveBlocks(nodes)
    hydrateImagesInNodes(nodes, localImageGeneration)
    streamedSegments.push({ text, nodes })
  }

  const closedChanged = closedCount !== lastClosedCount
  lastClosedCount = closedCount

  const tailText = blocks.length > closedCount ? blocks[blocks.length - 1] : null
  const renderedTail = streamedSegments.length > closedCount ? streamedSegments[closedCount] : null
  if (tailText === null) {
    if (renderedTail) disposeSegment(streamedSegments.pop()!)
    cancelTailParse()
    settleBlocks(container, content)
    return
  }
  if (renderedTail && renderedTail.text === tailText) {
    settleBlocks(container, content)
    return
  }

  const due = forceTail
    || closedChanged
    || reuse < closedCount
    || shrunk
    || tailText.length < EAGER_TAIL_PARSE_LIMIT
    || Date.now() - lastTailParseAt >= TAIL_PARSE_INTERVAL_MS
  if (due) parseTailSegment(closedCount, tailText, container)
  else scheduleTailParse()
  // user:“做C”+(只对刚写完的行落一次动画；未写完的最后一行保持静态)。
  settleBlocks(container, content)
}

const renderedHtml = computed(() => {
  if (!props.content) return ''

  // Streaming mode fills contentRoot segment by segment (see
  // syncStreamingSegments) — the v-html path is not used and must not
  // re-render the whole stream.
  if (props.streaming) return ''

  // Full Markdown render after streaming ends. Cache by content: expand/collapse
  // toggles and re-renders (part auto-collapse, process groups) re-run this
  // computed with unchanged content; re-parsing marked + sanitizing on every
  // toggle made those interactions produce ~60ms long tasks on large messages.
  const cacheKey = `${referenceActions.absolute('')}:${uiLanguage.value}:${props.mermaid ? 'm1' : 'm0'}:${props.autoPlotMath ? 'p1' : 'p0'}:${props.fileReferences ? 'f1' : 'f0'}:${props.interactive ? 'i1' : 'i0'}:${props.wikilinks ? 'w1' : 'w0'}:${props.content}`
  const cached = getCachedMarkdown(cacheKey)
  if (cached) {
    mermaidBlocks.length = 0
    mermaidBlocks.push(...cached.blocks)
    mermaidSeq = cached.seq
    inlineMathPlots.length = 0
    inlineMathPlots.push(...cached.inlinePlots)
    inlineMathPlotSeq = cached.inlinePlotSeq
    return cached.html
  }
  mermaidBlocks.length = 0
  mermaidSeq = 0
  inlineMathPlots.length = 0
  inlineMathPlotSeq = 0
  // renderSegmentHtml never throws: a failed parse falls back to escaped text,
  // exactly like the whole-document path used to.
  const html = renderSegmentHtml(props.content, true)
  setCachedMarkdown(cacheKey, {
    html,
    blocks: [...mermaidBlocks],
    seq: mermaidSeq,
    inlinePlots: [...inlineMathPlots],
    inlinePlotSeq: inlineMathPlotSeq,
  })
  return html
})

/**
 * user:“总而言之，它最后出来的东西一定是一个矩形”+(连续图片按宽高比铺成若干行，
 * 每行宽度正好等于容器，行高由本行比例和反算；所以整块永远是个矩形，不会出现
 * 最后一行只剩一张、右边空一截的参差。)
 */
function layoutImageMosaics(): void {
  const root = contentRoot.value
  if (!root) return
  const GAP = 6
  for (const paragraph of Array.from(root.querySelectorAll<HTMLElement>('p'))) {
    const images = Array.from(paragraph.querySelectorAll<HTMLImageElement>('img'))
    if (images.length < 2) continue
    // 只处理「整段都是图」的段落：图与文字混排时按行内流走，不强行切格
    if ((paragraph.textContent || '').trim()) continue
    if (images.some(image => !image.naturalWidth || !image.naturalHeight)) continue
    const width = paragraph.clientWidth
    if (!width) continue

    const aspects = images.map(image => image.naturalWidth / image.naturalHeight)
    const rows = partitionMosaicRows(aspects, width)
    if (rows.length === 0) continue
    paragraph.classList.add('image-mosaic')

    for (const row of rows) {
      const count = row.end - row.start
      const usable = Math.max(40, width - GAP * (count - 1))
      const widths = rowItemWidths(aspects, row, usable)
      const slice = aspects.slice(row.start, row.end)
      const sumAspect = slice.reduce((sum, value) => sum + Math.min(6, Math.max(0.25, value)), 0) || 1
      const rowHeight = Math.max(96, usable / sumAspect)
      for (let index = row.start; index < row.end; index += 1) {
        const image = images[index]
        const cellWidth = widths[index - row.start]
        image.style.width = `${Math.round(cellWidth)}px`
        image.style.height = `${Math.round(rowHeight)}px`
        image.style.objectFit = 'cover'
      }
    }
  }
}

function renderStaticHtml(html: string): void {
  if (!contentRoot.value) return
  disposeLocalImages()
  clearStreamedSegments()
  disposeTableEnhancements()
  disposeInteractiveBlocks()
  contentRoot.value.innerHTML = html
  mountInteractiveBlocks()
  renderInlineMathPlots()
  enhanceTables()
  layoutImageMosaics()
  void hydrateLocalReferences().then(() => layoutImageMosaics())
}

function renderInlineMathPlots(): void {
  const root = contentRoot.value
  if (!root || inlineMathPlots.length === 0) return
  const lastInserted = new Map<Element, Element>()
  for (const block of inlineMathPlots) {
    const anchor = root.querySelector<HTMLElement>(`[data-math-auto-plot-id="${block.id}"]`)
    if (!anchor) continue
    const container = anchor.closest('li, p, blockquote, td, th')
    const template = document.createElement('template')
    template.innerHTML = DOMPurify.sanitize(block.html)
    const figure = template.content.querySelector<HTMLElement>('.math-auto-plot')
    anchor.remove()
    if (!container || !figure) continue
    if (container.matches('li, td, th, blockquote')) container.appendChild(figure)
    else {
      const previous = lastInserted.get(container)
      if (previous) previous.after(figure)
      else container.after(figure)
      lastInserted.set(container, figure)
    }
  }
}

// Keep a real <table> intact so the browser calculates one shared column grid.
// The surrounding card owns vertical scrolling, while the dedicated scrollbar
// above the header translates wide tables horizontally.
function disposeTableEnhancements(): void {
  for (const dispose of tableCleanup.values()) dispose()
  tableCleanup.clear()
}

function disposeTableEnhancementsIn(scope: Node): void {
  if (!(scope instanceof Element)) return
  const shells = new Set<Element>([
    ...(scope.matches('.markdown-table-shell') ? [scope] : []),
    ...Array.from(scope.querySelectorAll('.markdown-table-shell')),
  ])
  // user:"全出来之后会消失，消失后就正常了"
  // 表格被 enhanceTable 搬进壳里之后，壳是表格的祖先而非子孙；只按子孙搜
  // 会在流式重建分段时漏掉要回收的壳，空壳留在消息里堆成一叠空心圆角条，
  // 直到流结束整体重渲染才消失。这里按每个表格所在的壳（祖先）补齐回收。
  for (const table of scope.matches('table') ? [scope] : Array.from(scope.querySelectorAll('table'))) {
    const shell = table.closest('.markdown-table-shell')
    if (shell) shells.add(shell)
  }
  for (const shell of shells) {
    const dispose = tableCleanup.get(shell)
    if (dispose) {
      dispose()
      tableCleanup.delete(shell)
    }
  }
}

function enhanceTablesIn(scope: Node): void {
  if (!(scope instanceof Element)) return
  const tables: HTMLTableElement[] = []
  if (scope instanceof HTMLTableElement) tables.push(scope)
  tables.push(...Array.from(scope.querySelectorAll<HTMLTableElement>('table')))
  for (const table of tables) {
    if (table.closest('.markdown-table-shell')) continue
    enhanceTable(table)
  }
}

function enhanceTables(): void {
  const root = contentRoot.value
  if (!root) return
  enhanceTablesIn(root)
}

function enhanceTable(table: HTMLTableElement): void {
  const shell = document.createElement('div')
  shell.className = 'markdown-table-shell'

  const scrollbar = document.createElement('div')
  scrollbar.className = 'markdown-table-scrollbar'
  scrollbar.tabIndex = 0
  scrollbar.setAttribute('role', 'region')
  scrollbar.setAttribute('aria-label', t("横向滚动表格"))

  const scrollTrack = document.createElement('div')
  scrollTrack.className = 'markdown-table-scroll-track'
  scrollTrack.setAttribute('aria-hidden', 'true')
  scrollbar.appendChild(scrollTrack)

  const viewport = document.createElement('div')
  viewport.className = 'markdown-table-viewport'

  table.before(shell)
  shell.append(scrollbar, viewport)
  viewport.appendChild(table)

  const syncTablePosition = () => {
    table.style.transform = `translate3d(${-scrollbar.scrollLeft}px, 0, 0)`
  }
  const updateOverflow = () => {
    const viewportWidth = viewport.clientWidth
    const tableWidth = Math.ceil(table.scrollWidth)
    const overflowing = tableWidth > viewportWidth + 1
    shell.classList.toggle('markdown-table-shell--overflowing', overflowing)
    scrollbar.hidden = !overflowing
    scrollTrack.style.width = `${Math.max(tableWidth, viewportWidth)}px`
    if (!overflowing && scrollbar.scrollLeft !== 0) scrollbar.scrollLeft = 0
    syncTablePosition()
  }

  scrollbar.addEventListener('scroll', syncTablePosition, { passive: true })
  let resizeObserver: ResizeObserver | null = null
  if (typeof ResizeObserver !== 'undefined') {
    resizeObserver = new ResizeObserver(updateOverflow)
    resizeObserver.observe(viewport)
    resizeObserver.observe(table)
  } else {
    window.addEventListener('resize', updateOverflow)
  }
  updateOverflow()

  tableCleanup.set(shell, () => {
    scrollbar.removeEventListener('scroll', syncTablePosition)
    resizeObserver?.disconnect()
    if (!resizeObserver) window.removeEventListener('resize', updateOverflow)
    // user:"md自动渲染可能存在bug，会出现被胶囊形边线包裹的空行"
    // 壳不在分段的 nodes 列表里（disposeSegment 删不到它），回收时必须
    // 自己从 DOM 摘掉，否则流式期间每次重建都会留下一个空壳。
    shell.remove()
  })
}

// ── Render mermaid diagrams after DOM update ──
async function renderMermaidDiagrams() {
  if (!contentRoot.value || mermaidBlocks.length === 0) return
  const mermaid = await ensureMermaid()
  if (!mermaid) return

  // 节点保留 data-mermaid-id：换主题时原地重渲染，不必等消息重新挂载
  const hosts = contentRoot.value.querySelectorAll<HTMLElement>('[data-mermaid-id]')
  for (const host of hosts) {
    const id = host.dataset.mermaidId
    const block = mermaidBlocks.find((b) => b.id === id)
    if (!block) continue
    try {
      const { svg } = await mermaid.render(`mermaid-svg-${id}-${++mermaidRenderSeq}`, block.code)
      host.className = 'mermaid-diagram'
      host.innerHTML = svg
    } catch {
      host.className = 'mermaid-error'
      host.innerHTML = `<code>${escapeHtml(block.code)}</code>`
      host.setAttribute('data-mermaid-failed', 'true')
    }
  }
}

/** 根节点主题变量变化时，重设图表主题并重渲染已存在的图。 */
async function syncMermaidTheme(): Promise<void> {
  const next = detectMermaidTheme()
  if (next === mermaidTheme) return
  const api = await ensureMermaid()
  if (!api) return
  mermaidTheme = next
  api.initialize(mermaidConfig(next))
  await renderMermaidDiagrams()
}

watch(renderedHtml, async (html) => {
  await nextTick()
  if (props.streaming) return
  renderStaticHtml(html)
  await renderMermaidDiagrams()
})

// Streaming ticks: render the segments that just closed plus the open tail.
// flush:'post' guarantees contentRoot is mounted/updated before we touch its
// children.
// user:“现在的帧速是完全等于 chunk 速吗？”+
// (不再每个 chunk 都重渲染：chunk 只标脏，画面在下一帧合并成一次，天然不超过 60 次/秒)。
let streamDirty = false
let streamFrame: number | null = null
function scheduleStreamingSync(): void {
  streamDirty = true
  if (streamFrame !== null) return
  streamFrame = requestAnimationFrame(() => {
    streamFrame = null
    if (!streamDirty) return
    streamDirty = false
    if (props.streaming && contentRoot.value) syncStreamingSegments(props.content, false)
  })
}
watch(() => props.content, () => {
  if (props.streaming) scheduleStreamingSync()
}, { flush: 'post' })

watch(uiLanguage, () => {
  if (props.streaming && contentRoot.value) {
    clearStreamedSegments()
    syncStreamingSegments(props.content, true)
  }
}, { flush: 'post' })

// Leaving streaming mode keeps the same content node and replaces only its
// contents with the finished render; entering it (a message going live again)
// starts from a clean segment list.
watch(() => props.streaming, (streaming) => {
  if (streaming) disposeLocalImages()
  if (streaming) disposeInteractiveBlocks()
  clearStreamedSegments()
  if (streaming && contentRoot.value) syncStreamingSegments(props.content, true)
}, { flush: 'post' })

// ── Code block copy (delegated; buttons live inside rendered HTML) ──
let copiedButton: HTMLElement | null = null
let copyResetTimer: ReturnType<typeof setTimeout> | null = null

function fallbackCopyText(text: string): void {
  const textarea = document.createElement('textarea')
  textarea.value = text
  textarea.style.position = 'fixed'
  textarea.style.opacity = '0'
  document.body.appendChild(textarea)
  textarea.select()
  try {
    document.execCommand('copy')
  } catch {
    // ignore — clipboard stays unavailable
  }
  textarea.remove()
}

function handleCodeCopyClick(button: HTMLElement): void {
  if (copiedButton && copiedButton !== button) copiedButton.removeAttribute('data-copied')
  if (copyResetTimer) clearTimeout(copyResetTimer)
  copiedButton = button
  button.setAttribute('data-copied', '')
  copyResetTimer = setTimeout(() => {
    button.removeAttribute('data-copied')
    if (copiedButton === button) copiedButton = null
  }, 1400)
  const source = button.closest('.code-block')?.querySelector('.code-source')?.textContent ?? ''
  if (navigator.clipboard?.writeText) {
    navigator.clipboard.writeText(source).catch(() => fallbackCopyText(source))
  } else {
    fallbackCopyText(source)
  }
}

// ── Intercept link clicks so they open in the system browser ──
// The Tauri webview has no navigation policy; without this, clicking any
// `<a href>` navigates the app window itself. We only hijack external
// http(s) links — relative anchors are left alone.
function onRootClick(event: MouseEvent) {
  const element = event.target as HTMLElement
  const copyButton = element?.closest?.('[data-code-copy]') as HTMLElement | null
  if (copyButton) {
    event.preventDefault()
    event.stopPropagation()
    handleCodeCopyClick(copyButton)
    return
  }
  const target = element?.closest?.('a')
  if (!target) return
  if (target instanceof HTMLElement && target.dataset.filePath) {
    event.preventDefault(); event.stopPropagation(); void referenceActions.open(target.dataset.filePath); return
  }
  const href = target.getAttribute('href') ?? ''
  // user:“Ctrl/Cmd + 点击链接直接进内置浏览器”+(只接管 http(s)；开不出来就说原因并回落系统浏览器，
  // 保证「点了有反应」，本地文件引用仍走预览器/编辑器)。
  if (classifyLink(href).route === 'internal' && wantsInternalBrowser(event)) {
    event.preventDefault()
    event.stopPropagation()
    const opened = openInBrowser(href)
    if (!opened.ok) {
      showToast('notice', t(opened.reason), 5000)
      void openExternalUrl(href)
    }
    return
  }
  if (!isExternalUrl(href)) return
  // Hand off to the OS browser and block the in-app navigation.
  event.preventDefault()
  event.stopPropagation()
  openExternalUrl(href)
}

function onReferenceContextMenu(event: MouseEvent) {
  const target = (event.target as HTMLElement)?.closest('a')
  if (!target) return
  const path = target.dataset.filePath || target.getAttribute('href') || ''
  if (path && (target.dataset.filePath || isExternalUrl(path))) referenceActions.menu(event, path)
}

function onRootImageError(event: Event) {
  const image = event.target
  if (!(image instanceof HTMLImageElement)) return
  // user:“图片引用应在会话保存、恢复、重新加载后保持有效”+(显示地址失效或首轮读字节偶发失败时，
  // 先按原路径重新解析读取一次再判失败；只有重试预算用完才显示错误态，且错误态只作用于这张图)。
  if (image.dataset.localImagePath) {
    const remaining = imageRetryBudget.get(image) ?? LOCAL_IMAGE_RETRY_LIMIT
    if (remaining > 0) {
      imageRetryBudget.set(image, remaining - 1)
      void hydrateLocalImage(image, localImageGeneration).then(ok => {
        if (!ok && image.isConnected) showImageFallback(image)
      })
      return
    }
  }
  showImageFallback(image)
}

// 窗口宽度变了，图片组的行宽要重算：内联宽度是 px，不重算就会溢出或留白。
let mosaicResizeTimer: ReturnType<typeof setTimeout> | undefined
function scheduleMosaicLayout(): void {
  clearTimeout(mosaicResizeTimer)
  mosaicResizeTimer = setTimeout(() => layoutImageMosaics(), 120)
}

onMounted(async () => {
  window.addEventListener('resize', scheduleMosaicLayout)
  contentRoot.value?.addEventListener('click', onRootClick, true)
  contentRoot.value?.addEventListener('contextmenu', onReferenceContextMenu, true)
  contentRoot.value?.addEventListener('error', onRootImageError, true)
  if (props.streaming) syncStreamingSegments(props.content, true)
  else renderStaticHtml(renderedHtml.value)
  await renderMermaidDiagrams()
  if (typeof MutationObserver === 'function') {
    themeObserver = new MutationObserver(() => { void syncMermaidTheme() })
    themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['style'] })
  }
})

onBeforeUnmount(() => {
  if (streamFrame !== null) { cancelAnimationFrame(streamFrame); streamFrame = null }
  clearTimeout(mosaicResizeTimer)
  window.removeEventListener('resize', scheduleMosaicLayout)
  themeObserver?.disconnect()
  themeObserver = null
  disposeLocalImages()
  disposeInteractiveBlocks()
  contentRoot.value?.removeEventListener('click', onRootClick, true)
  contentRoot.value?.removeEventListener('contextmenu', onReferenceContextMenu, true)
  contentRoot.value?.removeEventListener('error', onRootImageError, true)
  clearStreamedSegments()
  disposeTableEnhancements()
})

// The shared full-segment renderer and the scanned segment splitter are the
// reference used by the streaming equivalence tests (heavy=false renders what a
// streaming tick must produce).
defineExpose({ renderSegment: renderSegmentHtml, splitStreamingSegments, streamingStats })
</script>

<style scoped>
/* user:“辅助说明块呢？总的来说就是样式块”+(说明块使用主题语义色和文本标签，详情保留原生键盘操作)。 */
.markdown-body :deep(.message-style-block) {
  --text: var(--theme-main-text);
  margin: var(--space-2) 0;
  padding: var(--space-2);
  color: var(--text);
  background: var(--theme-main-soft-background);
  border-inline-start: 3px solid color-mix(in srgb, var(--text) 45%, transparent);
}
.markdown-body :deep(.message-style-title) { display: block; margin-bottom: var(--space-2); }
.markdown-body :deep([data-style-block="tip"]), .markdown-body :deep([data-style-block="success"]) { border-inline-start-color: var(--green); }
.markdown-body :deep([data-style-block="warning"]) { border-inline-start-color: var(--orange); }
.markdown-body :deep([data-style-block="danger"]) { border-inline-start-color: var(--red); }
.markdown-body :deep([data-style-block="info"]) { border-inline-start-color: var(--blue); }
.markdown-body :deep(.message-style-block > :last-child) { margin-bottom: 0; }
.markdown-body :deep(.message-style-block summary) { color: var(--theme-main-text); }
/* 流式落定动画的唯一视觉来源已抽到 styles/stream-fade.css（本组件底部以 <style src> 引入，
   预览页 .tmp/stream-fade-preview.html 用的也是同一份文件，避免两边漂移）。 */

.markdown-body {
  font-size: 14px;
  /* user:“消息区的内容渲染要更加紧凑，比如md的自动渲染，不要刻意留白或换行”+
     (正文行高收到 1.45；块与块之间只留最小的呼吸位，不再用大段 margin 撑开)。 */
  line-height: 1.45;
  /* user:“感觉markdown间距过大，不方便我阅读了”+(不把生成的 HTML 标签间换行显示成空行；显式换行和代码块仍由各自标签处理)。 */
  white-space: normal;
  color: var(--theme-main-text, #eee);
  word-break: break-word;
}

/* user:“如图所见 latex 渲染存在问题”+(KaTeX 的上下标与分数不是普通上下标：它把每一层做成
   「高度为 0 的行」，再用行内 top 偏移把它们叠回去。行高、display、position、字距这些排版属性
   一旦被公式之外的样式改写，每层就多出或少掉一截，表现就是上下标和分数整体掉到下一行、
   正文里的公式看着像被拆散了。主题、消息流外观和插件样式（plugins/styles.ts 会把插件 CSS
   注入 document.head）都可能命中 .katex 里的 span，所以公式内部这一层只认 KaTeX 自己的值。
   下面写的就是 KaTeX 自带 CSS 的原值：干净环境下观感完全不变，只是不再被外部覆盖。) */
/* KaTeX 的分层声明：@layer 里的 !important 优先于未分层的 !important，
   插件与主题注入的样式因此无法再改写公式内部排版。 */
@layer sunday-katex-isolation {
  .markdown-body :deep(.katex) {
    line-height: 1.2 !important;
    text-indent: 0 !important;
    letter-spacing: normal !important;
    word-spacing: normal !important;
    text-transform: none !important;
  }
  .markdown-body :deep(.katex *) { line-height: 1.2 !important; }
  /* \smash 靠行高 0 把内容从行盒里摘出去，是 KaTeX 里唯一要求行高为 0 的地方。 */
  .markdown-body :deep(.katex .smash),
  .markdown-body :deep(.katex .smash *) { line-height: 0 !important; }
  .markdown-body :deep(.katex .base) {
    display: inline-block !important;
    position: relative !important;
    white-space: nowrap !important;
  }
  .markdown-body :deep(.katex .strut) { display: inline-block !important; }
  .markdown-body :deep(.katex .vlist-t) {
    display: inline-table !important;
    border-collapse: collapse !important;
    table-layout: fixed !important;
  }
  .markdown-body :deep(.katex .vlist-r) { display: table-row !important; }
  .markdown-body :deep(.katex .vlist) {
    display: table-cell !important;
    position: relative !important;
    vertical-align: bottom !important;
  }
  .markdown-body :deep(.katex .vlist > span) {
    display: block !important;
    height: 0 !important;
    position: relative !important;
  }
  .markdown-body :deep(.katex .vlist > span > span) { display: inline-block !important; }
  .markdown-body :deep(.katex .vlist-s) { display: table-cell !important; vertical-align: bottom !important; }
  .markdown-body :deep(.katex .vlist > span > .pstrut) { overflow: hidden !important; width: 0 !important; }
  .markdown-body :deep(.katex .mfrac .frac-line) {
    border-bottom-style: solid !important;
    display: inline-block !important;
    width: 100% !important;
  }
}

/* Keep prose at a comfortable reading measure while allowing code, tables,
   diagrams, and other structured output to use the full response width. */
.markdown-body :deep(p),
.markdown-body :deep(h1),
.markdown-body :deep(h2),
.markdown-body :deep(h3),
.markdown-body :deep(h4),
.markdown-body :deep(ul),
.markdown-body :deep(ol) {
  max-width: 72ch;
}

/* Headings */
.markdown-body :deep(h1),
.markdown-body :deep(h2),
.markdown-body :deep(h3),
.markdown-body :deep(h4) {
  margin: 12px 0 4px;
  line-height: 1.2;
  font-weight: 650;
}
.markdown-body :deep(h1) { font-size: 1.4em; }
.markdown-body :deep(h2) { font-size: 1.2em; }
.markdown-body :deep(h3) { font-size: 1.1em; }
.markdown-body :deep(h4) { font-size: 1em; }

/* Paragraphs */
.markdown-body :deep(p) {
  margin: 0 0 4px;
}
/* 松散列表项里 markdown 会包一层 <p>：别让它再撑一次段距。 */
.markdown-body :deep(li > p) {
  margin: 0;
}
.markdown-body :deep(p:last-child) {
  margin-bottom: 0;
}

/* Inline code */
.markdown-body :deep(code) {
  background: color-mix(in srgb, var(--theme-main-text, #f2efeb) 7%, transparent);
  padding: 2px 6px;
  border-radius: var(--radius-sm);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  font-size: 0.9em;
  font-family: var(--font-mono);
}

/* Code blocks */
.markdown-body :deep(pre) {
  margin: 4px 0;
  padding: 8px 12px;
  border-radius: var(--radius-sm);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: color-mix(in srgb, var(--theme-main-text, #f2efeb) 4%, transparent);
  overflow-x: auto;
}
.markdown-body :deep(pre code) {
  background: transparent;
  padding: 0;
  font-size: 13px;
  line-height: 1.45;
  white-space: pre-wrap;
  word-break: break-word;
}

/* Code block copy button — hover-reveal, same interaction pattern as the
   assistant message action bar. The button overlays the pre's top-right. */
.markdown-body :deep(.code-block) {
  position: relative;
}
/* Hidden carrier for the copy source — never rendered */
.markdown-body :deep(.code-source) {
  display: none;
}

/* 图片组：整段都是图时按比例铺满每一行（宽度/高度由 layoutImageMosaics 计算）。 */
/* user:“分格全部都是居中对齐哦，不要让它左对齐了，否则看着就会很不对称”+(行内居中：
   最后一行不满时居中收口，整块左右对称。) */
.markdown-body :deep(p.image-mosaic) {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 6px;
  margin: 6px 0;
}

/* 单张图也居中，避免独占一行时贴在左边。 */
.markdown-body :deep(p:has(> img:only-child)),
.markdown-body :deep(p:has(> a:only-child > img)) {
  display: flex;
  justify-content: center;
}

.markdown-body :deep(p.image-mosaic img) {
  max-width: none;
  border-radius: var(--radius-sm, 6px);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  border: 1px solid var(--theme-main-border);
}

/* 流式期间图表占位：给一点高度，避免代码块在渲染前塌成一条线。 */
.markdown-body :deep(.chart-placeholder) {
  min-height: 20px;
}

/* user:“对于这个图片的缩略图，我认为有一个最小尺寸…如果满足大于这个最小尺寸，
   那就把它们合成一排”+(不再固定两列：给每块一个最小可用宽度，由容器宽度决定一行
   放几个。1000px 能放三块就放三块，600px 放两块，360px 自然退成一列。) */
.markdown-body :deep(.half-row) {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 280px), 1fr));
  gap: 8px;
  align-items: start;
  /* 行内同样居中收口，和图片组保持同一种对称观感。 */
  justify-content: center;
}

.markdown-body :deep(.half-row > [data-half]) {
  display: block;
  min-width: 0;
  width: auto;
}
.markdown-body :deep(.code-copy) {
  position: absolute;
  top: 6px;
  right: 8px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 24px;
  padding: 0;
  border: 0;
  border-radius: var(--radius-sm);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: transparent;
  color: color-mix(in srgb, var(--theme-main-text, #fff) 46%, transparent);
  cursor: pointer;
  opacity: 0;
  pointer-events: none;
  transition: opacity var(--dur-base) var(--ease-out), background-color var(--dur-base) var(--ease-out), color var(--dur-base) var(--ease-out), transform var(--dur-fast) var(--ease-out);
}
.markdown-body :deep(.code-block:hover .code-copy),
.markdown-body :deep(.code-block:focus-within .code-copy) {
  opacity: 1;
  pointer-events: auto;
}
.markdown-body :deep(.code-copy:hover),
.markdown-body :deep(.code-copy:focus-visible) {
  background: color-mix(in srgb, var(--theme-main-text, #fff) var(--alpha-hover), transparent);
  color: var(--theme-main-text, #fff);
}
.markdown-body :deep(.code-copy:focus-visible) {
  outline: 2px solid var(--blue, #79bcff);
  outline-offset: 1px;
}
.markdown-body :deep(.code-copy svg) {
  width: 15px;
  height: 15px;
}
/* Copy → check swap while the source is on the clipboard */
.markdown-body :deep(.code-copy .code-copy-icon--done) {
  display: none;
}
.markdown-body :deep(.code-copy[data-copied] .code-copy-icon) {
  display: none;
}
.markdown-body :deep(.code-copy[data-copied] .code-copy-icon--done) {
  display: block;
}
.markdown-body :deep(.code-copy[data-copied]) {
  color: var(--green, #32d17d);
}
@media (prefers-reduced-motion: reduce) {
  .markdown-body :deep(.code-copy) {
    transition: none;
  }
}

/* Lists */
.markdown-body :deep(ul),
.markdown-body :deep(ol) {
  margin: 3px 0;
  padding-left: 20px;
}
.markdown-body :deep(li) {
  margin: 1px 0;
}

/* Blockquotes */
.markdown-body :deep(blockquote) {
  margin: 4px 0;
  max-width: 72ch;
  padding: 4px 12px;
  border-left: 3px solid color-mix(in srgb, var(--theme-main-text, var(--text, currentColor)) 22%, transparent);
  color: color-mix(in srgb, var(--theme-main-text, var(--text, currentColor)) 76%, transparent);
}

/* Links */
.markdown-body :deep(a) {
  color: var(--blue);
  text-decoration: none;
}
.markdown-body :deep(a:hover) {
  text-decoration: underline;
}

/* Source-backed instructional images. Remote requests are constrained by the
   sanitizer hook and desktop CSP; source attribution stays as normal prose. */
.markdown-body :deep(img) {
  display: block;
  width: auto;
  max-width: min(100%, 720px);
  max-height: min(62vh, 720px);
  margin: var(--space-2) 0 var(--space-1);
  border: 1px solid var(--theme-main-border);
  border-radius: var(--radius);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  object-fit: contain;
  background: var(--theme-main-soft-background);
}
.markdown-body :deep(img[data-image-blocked]) {
  display: none;
}
.markdown-body :deep(.markdown-image-fallback) {
  display: block;
  margin: var(--space-2) 0;
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--theme-main-border);
  border-radius: var(--radius-sm);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  color: color-mix(in srgb, var(--theme-main-text) 65%, transparent);
  background: var(--theme-main-soft-background);
}

/* Tables render as self-contained cards. The card viewport owns vertical
   scrolling, so its header can stick without interacting with the thread's
   top fade mask. */
.markdown-body :deep(.markdown-table-shell) {
  position: relative;
  width: 100%;
  max-width: 100%;
  min-width: 0;
  margin: var(--space-2) 0;
  padding: var(--space-2);
  border: 1px solid var(--theme-main-border);
  border-radius: var(--radius);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: var(--theme-main-background);
}
.markdown-body :deep(.code-copy:active) {
  background: color-mix(in srgb, var(--theme-main-text, #fff) var(--alpha-active), transparent);
  transform: scale(.96);
}
.markdown-body :deep(.markdown-table-scrollbar) {
  position: relative;
  height: var(--space-3);
  overflow-x: auto;
  overflow-y: hidden;
  background: var(--theme-main-solid, var(--theme-main-background));
}
.markdown-body :deep(.markdown-table-scrollbar[hidden]) {
  display: none;
}
.markdown-body :deep(.markdown-table-scroll-track) {
  height: 1px;
}
.markdown-body :deep(.markdown-table-viewport) {
  width: 100%;
  max-width: 100%;
  max-height: min(60vh, 480px);
  min-width: 0;
  overflow-x: clip;
  overflow-y: auto;
}
.markdown-body :deep(table) {
  border-collapse: collapse;
  width: max-content;
  min-width: 100%;
  max-width: none;
  margin: 0;
  table-layout: auto;
  transform-origin: left top;
}
.markdown-body :deep(thead) {
  position: sticky;
  top: 0;
  z-index: var(--z-background-info);
  background: var(--theme-main-solid, var(--theme-main-background));
}
.markdown-body :deep(.markdown-table-shell--overflowing thead) {
  top: 0;
}
/* Phones cannot grab the 12px scroll strip above the header, and
   `overflow-x: clip` blocks touch panning, so a wide table was unreachable
   content. Below the mobile breakpoint the viewport pans natively and the
   custom strip steps aside; the JS translation stays at 0 because a
   display:none scrollbar reports no scroll offset. */
@media (max-width: 640px) {
  .markdown-body :deep(.markdown-table-viewport) {
    overflow-x: auto;
    overscroll-behavior-x: contain;
  }
  .markdown-body :deep(.markdown-table-scrollbar) {
    display: none;
  }
}
.markdown-body :deep(th),
.markdown-body :deep(td) {
  border: 1px solid color-mix(in srgb, var(--theme-main-text, #f2efeb) 12%, transparent);
  padding: 4px 8px;
  text-align: left;
  font-size: 13px;
}
.markdown-body :deep(th) {
  background: var(--theme-main-soft-background);
  font-weight: 600;
}

/* Horizontal rule */
.markdown-body :deep(hr) {
  border: 0;
  border-top: 1px solid color-mix(in srgb, var(--theme-main-text, #f2efeb) 8%, transparent);
  margin: 10px 0;
}

/* Mermaid diagrams */
.markdown-body :deep(.mermaid-diagram) {
  margin: 8px 0;
  display: flex;
  justify-content: center;
}
.markdown-body :deep(.mermaid-diagram svg) {
  max-width: 100%;
  height: auto;
}

/* Mermaid error fallback */
.markdown-body :deep(.mermaid-error) {
  color: color-mix(in srgb, var(--red) 55%, var(--theme-main-text, #f2efeb));
  background: color-mix(in srgb, var(--red) 8%, transparent);
  border: 1px solid color-mix(in srgb, var(--red) 20%, transparent);
}

/* Study-only fenced SVG diagrams are sanitized before entering the document.
   They reuse the main content surface and remain responsive like Mermaid. */
.markdown-body :deep(.study-inline-svg) {
  width: min(100%, 720px);
  margin: var(--space-2) auto;
  color: var(--theme-main-text, #f2efeb);
}
.markdown-body :deep(.study-inline-svg__graphic) {
  display: block;
  width: 100%;
  height: auto;
  max-height: min(62vh, 720px);
  overflow: hidden;
  border: 1px solid var(--theme-main-border);
  border-radius: var(--radius-sm);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: var(--theme-main-soft-background);
}

/* Deterministic Study plots generated from supported display-math formulas. */
.markdown-body :deep(.math-auto-plot-anchor) { display: none; }
.markdown-body :deep(.math-auto-plot) {
  width: min(100%, 720px);
  margin: var(--space-2) auto;
  color: var(--theme-main-text, #f2efeb);
}
.markdown-body :deep(.math-auto-plot svg) {
  display: block;
  width: 100%;
  height: auto;
  aspect-ratio: 2 / 1;
  overflow: hidden;
  border: 1px solid color-mix(in srgb, var(--theme-main-text, #f2efeb) 10%, transparent);
  border-radius: var(--radius-sm);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: color-mix(in srgb, var(--theme-main-text, #f2efeb) 2%, transparent);
}
.markdown-body :deep(.math-auto-plot-grid) {
  stroke: color-mix(in srgb, var(--theme-main-text, #f2efeb) 10%, transparent);
  stroke-width: 1;
}
.markdown-body :deep(.math-auto-plot-axis) {
  stroke: color-mix(in srgb, var(--theme-main-text, #f2efeb) 45%, transparent);
  stroke-width: 1.2;
}
.markdown-body :deep(.math-auto-plot-limit-guide) {
  stroke: color-mix(in srgb, var(--theme-main-text, #f2efeb) 34%, transparent);
  stroke-width: 1;
  stroke-dasharray: 5 5;
}
.markdown-body :deep(.math-auto-plot-limit-point) {
  fill: var(--theme-main-background, #111);
  stroke: var(--blue);
  stroke-width: 2.2;
  vector-effect: non-scaling-stroke;
}
.markdown-body :deep(.math-auto-plot-limit-label) {
  fill: var(--theme-main-text, #f2efeb);
  font-weight: 650;
}
.markdown-body :deep(.math-auto-plot-label) {
  fill: color-mix(in srgb, var(--theme-main-text, #f2efeb) 62%, transparent);
  font: 10px var(--font-mono);
}
.markdown-body :deep(.math-auto-plot-series) {
  fill: none;
  stroke: var(--blue);
  stroke-width: 2.2;
  stroke-linecap: round;
  stroke-linejoin: round;
  vector-effect: non-scaling-stroke;
}
.markdown-body :deep(.math-auto-plot-series--1) { stroke: var(--orange); }
.markdown-body :deep(.math-auto-plot-series--2) { stroke: var(--green); }
.markdown-body :deep(circle.math-auto-plot-series),
.markdown-body :deep(.math-auto-plot-series circle) {
  fill: currentColor;
  stroke: var(--theme-main-background, #111);
  stroke-width: 1.2;
}
.markdown-body :deep(.math-auto-plot-series--0 circle) { color: var(--blue); }
.markdown-body :deep(.math-auto-plot-series--1 circle) { color: var(--orange); }
.markdown-body :deep(.math-auto-plot-series--2 circle) { color: var(--green); }
.markdown-body :deep(.math-auto-plot figcaption) {
  margin-top: var(--space-1);
  color: color-mix(in srgb, var(--theme-main-text, #f2efeb) 62%, transparent);
  font-size: 11px;
  text-align: center;
}
</style>


<style scoped>
/* user:“都把这个链接标蓝可跳转”+(显式与无协议链接保持统一可见性)。 */
:deep(a[href]) { color: var(--blue); text-decoration-color: color-mix(in srgb, var(--blue) 45%, transparent); text-underline-offset: 3px; }
:deep(a[href]:hover) { text-decoration: underline; }
/* user:“把那个@的符号去掉 换成对应的文件图标”+(图标与文件名同行居中对齐；
   徽标本体样式在全局 layout.css，30% 圆角)。 */
/* user:“可见 txt link 图标错位”+(以前整条链接是 inline-flex：它的基线取第一个子项，
   也就是徽标底部，于是链接文字比周围正文低一截、看起来像图标掉到下一行。改回行内排版，
   徽标自己对齐文字中线；窄屏上长文件名也能正常折行)。 */
:deep(a.file-reference-link) { display: inline; overflow-wrap: anywhere; }
:deep(.file-reference-icon) { display: inline-block; flex: none; margin-right: 3px; vertical-align: -3px; }
</style>

<style src="../styles/stream-fade.css"></style>
