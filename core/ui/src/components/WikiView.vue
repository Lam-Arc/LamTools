<template>
  <!-- user:“wiki中的UI并没有良好的表现层级关系，建议以左侧以窄栏显示文件层级”+
       左窄栏放 README 的两级目录，正文居中，目录与进度悬浮在右侧。 -->
  <div class="wiki-view library-surface full-area-view" :class="{ 'wiki-view--with-toc': tocItems.length }" data-wiki-view>
    <div v-if="railOpen" class="wiki-scrim" data-wiki-scrim @click="railOpen = false" />

    <!-- ── 左：文件层级（README 分类 → 文章） ── -->
    <aside class="wiki-rail" :class="{ 'wiki-rail--open': railOpen }" data-wiki-rail :aria-label="t('文档导航')">
      <div class="wiki-rail-head">
        <input
          v-model="filter"
          class="wiki-filter"
          type="search"
          :placeholder="t('筛选文档')"
          :aria-label="t('筛选文档')"
          data-wiki-filter
        >
      </div>
      <nav class="wiki-rail-tree">
        <button
          v-if="navigation.index"
          type="button"
          class="wiki-rail-home"
          :class="{ active: activeSlug === navigation.index }"
          :aria-current="activeSlug === navigation.index ? 'page' : undefined"
          data-wiki-index
          @click="go(navigation.index)"
        >
          <BookOpen :size="13" :stroke-width="1.9" aria-hidden="true" />
          <span>{{ t('Wiki 目录') }}</span>
        </button>
        <section v-for="group in visibleGroups" :key="group.id" class="wiki-rail-group" data-wiki-group>
          <button
            type="button"
            class="wiki-rail-group-head"
            :aria-expanded="isExpanded(group.id)"
            data-wiki-group-title
            @click="toggleGroup(group.id)"
          >
            <ChevronRight
              class="wiki-caret"
              :class="{ 'wiki-caret--open': isExpanded(group.id) }"
              :size="13"
              :stroke-width="2"
              aria-hidden="true"
            />
            <span class="wiki-rail-group-name">{{ group.title }}</span>
            <span class="wiki-rail-count">{{ group.entries.length }}</span>
          </button>
          <ul v-show="isExpanded(group.id)" class="wiki-rail-list">
            <li v-for="entry in group.entries" :key="entry.slug">
              <button
                type="button"
                class="wiki-row"
                :class="{ active: entry.slug === activeSlug }"
                :aria-current="entry.slug === activeSlug ? 'page' : undefined"
                :data-wiki-article-item="entry.slug"
                :title="entry.title"
                @click="go(entry.slug)"
              >{{ entry.title }}</button>
            </li>
          </ul>
        </section>
        <!-- user:“桌面端的通用 UI 也公式化过一遍”+(失败和重试集中在正文区，左栏只说明筛选结果)。 -->
        <p v-if="!visibleGroups.length && listLoaded && !navError" class="wiki-rail-empty"><SundayStatus kind="empty">{{ railEmptyText }}</SundayStatus></p>
      </nav>
    </aside>

    <!-- ── 中：正文 ── -->
    <section class="wiki-main">
      <header class="wiki-main-head">
        <button
          v-if="canBack"
          type="button"
          class="wiki-head-btn"
          :title="t('返回')"
          :aria-label="t('返回')"
          data-wiki-back
          @click="back()"
        >
          <ArrowLeft :size="15" :stroke-width="1.8" aria-hidden="true" />
        </button>
        <button
          type="button"
          class="wiki-head-btn wiki-rail-toggle"
          :class="{ active: railOpen }"
          :title="t('文档导航')"
          :aria-label="t('文档导航')"
          :aria-expanded="railOpen"
          data-wiki-rail-toggle
          @click="railOpen = !railOpen"
        >
          <PanelLeft :size="15" :stroke-width="1.8" aria-hidden="true" />
        </button>
        <nav class="wiki-crumb" data-wiki-crumb>
          <button v-if="navigation.index" type="button" class="wiki-crumb-link" @click="go(navigation.index)">Wiki</button>
          <span v-else>Wiki</span>
          <template v-if="activeGroupTitle">
            <span class="wiki-crumb-sep">/</span>
            <span class="wiki-crumb-group">{{ activeGroupTitle }}</span>
          </template>
          <template v-if="activeTitle">
            <span class="wiki-crumb-sep">/</span>
            <span class="wiki-crumb-current" data-wiki-active-title>{{ activeTitle }}</span>
          </template>
        </nav>
      </header>

      <div ref="scrollEl" class="wiki-scroll" data-wiki-scroll @scroll.passive="onScroll">
        <article ref="articleEl" class="wiki-article" data-wiki-article @click.capture="onArticleClick">
          <MarkdownRenderer v-if="content" :content="content" :file-references="false" />
          <!-- user:“去找四个库中用户体验最差的点，处理掉”+(读取失败与“没有文档”分开说：
               失败给重试，空文档说明它随安装包分发，不再是一句没有出口的提示)。 -->
          <div v-else-if="navError" class="wiki-recover" data-wiki-error>
            <p class="wiki-error"><SundayStatus kind="error">{{ navError }}</SundayStatus></p>
            <button class="library-button" type="button" data-wiki-retry @click="reload">{{ t('重试') }}</button>
          </div>
          <div v-else-if="errorText" class="wiki-recover" data-wiki-error>
            <p class="wiki-error"><SundayStatus kind="error">{{ errorText }}</SundayStatus></p>
            <button class="library-button" type="button" data-wiki-retry @click="retryArticle">{{ t('重试') }}</button>
          </div>
          <div v-else-if="listLoaded && !articles.length" class="wiki-recover" data-wiki-empty>
            <p class="wiki-loading"><SundayStatus kind="empty">{{ t('这个版本没有随包文档。') }}</SundayStatus></p>
            <p class="wiki-loading">{{ t('Wiki 是随安装包分发的只读文档；重装或更新后再看。') }}</p>
            <button class="library-button" type="button" data-wiki-retry @click="reload">{{ t('重试') }}</button>
          </div>
          <p v-else class="wiki-loading"><SundayStatus kind="loading">{{ t('读取中…') }}</SundayStatus></p>
        </article>
      </div>
    </section>

    <!-- ── 右：悬浮目录 + 阅读进度 ── -->
    <aside
      v-if="tocItems.length"
      class="wiki-toc optical-glass optical-glass--low-trans"
      data-wiki-toc
      :aria-label="t('目录')"
    >
      <div class="wiki-toc-head">
        <span>{{ t('目录') }}</span>
        <span class="wiki-toc-percent" data-wiki-progress>{{ percent }}%</span>
      </div>
      <div class="wiki-toc-meter" aria-hidden="true">
        <span :style="{ transform: `scaleX(${progress})` }" />
      </div>
      <nav ref="tocListEl" class="wiki-toc-list">
        <button
          v-for="heading in tocItems"
          :key="heading.id"
          type="button"
          class="wiki-toc-item"
          :class="[`wiki-toc-item--level-${heading.level}`, { active: heading.id === activeHeading }]"
          :data-wiki-toc-item="heading.id"
          :title="heading.text"
          @click="scrollToHeading(heading.id)"
        >{{ heading.text }}</button>
      </nav>
    </aside>
  </div>
</template>

<script setup lang="ts">
import SundayStatus from '@/components/SundayStatus.vue'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ArrowLeft, BookOpen, ChevronRight, PanelLeft  } from 'lucide-vue-next'

import { t } from '@/i18n/index.ts'
import MarkdownRenderer from './MarkdownRenderer.vue'
import {
  collectWikiHeadings,
  isTocHeading,
  normalizeWikiNavigation,
  resolveWikiHref,
  wikiHeadingId,
  wikiScrollProgress,
  type WikiArticleMeta,
  type WikiHeadingEntry,
  type WikiNavigation,
} from './wikiNavigation'

/**
 * Wiki 阅读界面：左栏层级、中间正文、右侧悬浮目录与进度。
 *
 * user:“wiki中的各类链接点击后无法跳转与返回”+文内的 .md 链接与 #小节
 * 锚点都在本界面内解析：链接跳文章、锚点滚到小节、返回键按访问栈回退；
 * 指向仓库源码的链接不是 wiki 内容，拦下导航但不整页跳走。
 */
const props = defineProps<{
  requestRpc: (method: string, params?: Record<string, unknown>) => Promise<Record<string, unknown>>
}>()

const emit = defineEmits<{
  /** 顶部条标题跟随当前文章。 */
  heading: [payload: { title: string; subtitle: string }]
}>()

interface RailEntry {
  slug: string
  title: string
}

interface RailGroup {
  id: string
  title: string
  entries: RailEntry[]
}

const articles = ref<WikiArticleMeta[]>([])
const navigation = ref<WikiNavigation>({ index: '', groups: [] })
const filter = ref('')
const activeSlug = ref('')
const activeTitle = ref('')
const activeSummary = ref('')
const content = ref('')
const errorText = ref('')
const navError = ref('')
const listLoaded = ref(false)
const headings = ref<WikiHeadingEntry[]>([])
const activeHeading = ref('')
const progress = ref(0)
const expanded = ref(new Set<string>())
const history = ref<string[]>([])
const pendingHash = ref('')
let articleRead: { pendingScroll: boolean } | null = null
const railOpen = ref(false)
const articleEl = ref<HTMLElement | null>(null)
const scrollEl = ref<HTMLElement | null>(null)
const tocListEl = ref<HTMLElement | null>(null)

const bySlug = computed(() => new Map(articles.value.map(article => [article.slug, article])))

function titleOf(slug: string): string {
  return bySlug.value.get(slug)?.title || slug.split('/').pop() || slug
}

const railGroups = computed<RailGroup[]>(() => navigation.value.groups
  .map(group => ({
    id: group.id,
    title: group.title,
    entries: group.articles
      .filter(slug => bySlug.value.has(slug))
      .map(slug => ({ slug, title: titleOf(slug) })),
  }))
  .filter(group => group.entries.length))

const visibleGroups = computed<RailGroup[]>(() => {
  const needle = filter.value.trim().toLowerCase()
  if (!needle) return railGroups.value
  return railGroups.value
    .map(group => ({
      ...group,
      entries: group.entries.filter((entry) => {
        const meta = bySlug.value.get(entry.slug)
        return entry.title.toLowerCase().includes(needle)
          || entry.slug.toLowerCase().includes(needle)
          || (meta?.summary ?? '').toLowerCase().includes(needle)
      }),
    }))
    .filter(group => group.entries.length)
})

const activeGroup = computed(() => navigation.value.groups.find(group => group.articles.includes(activeSlug.value)) ?? null)
const activeGroupTitle = computed(() => activeGroup.value?.title ?? '')
const canBack = computed(() => history.value.length > 0)
const tocItems = computed(() => headings.value.filter(isTocHeading))
const percent = computed(() => Math.round(progress.value * 100))

function isExpanded(groupId: string): boolean {
  return Boolean(filter.value.trim()) || expanded.value.has(groupId)
}

function toggleGroup(groupId: string): void {
  const next = new Set(expanded.value)
  if (next.has(groupId)) next.delete(groupId)
  else next.add(groupId)
  expanded.value = next
}

/* ── 正文滚动：进度条与当前小节 ── */

let headingTops: Array<{ id: string; top: number }> = []
let headingObserver: MutationObserver | null = null
let sizeObserver: ResizeObserver | null = null

/** 标题相对正文起点的位置；只在这里测量，滚动时不再触发布局。 */
function measureHeadingTops(): void {
  const scroller = scrollEl.value
  if (!scroller) {
    headingTops = []
    return
  }
  const base = scroller.getBoundingClientRect().top - scroller.scrollTop
  headingTops = headings.value.map(heading => ({
    id: heading.id,
    top: heading.element.getBoundingClientRect().top - base,
  }))
}

function updateScrollState(): void {
  const scroller = scrollEl.value
  if (!scroller) return
  progress.value = wikiScrollProgress(scroller.scrollTop, scroller.clientHeight, scroller.scrollHeight)
  if (!headings.value.length) {
    activeHeading.value = ''
    return
  }
  const threshold = scroller.scrollTop + 96
  let current = ''
  for (const item of headingTops) {
    if (item.top <= threshold) current = item.id
    else break
  }
  activeHeading.value = current || headings.value[0]?.id || ''
}

function onScroll(): void {
  // 标题位置已缓存，滚动时只做算术；不为一次滚动再触发布局。
  updateScrollState()
}

/** 目录比界面高时，让当前小节始终留在目录框内。 */
function keepActiveTocItemVisible(id: string): void {
  const list = tocListEl.value
  if (!list || !id) return
  const item = list.querySelector<HTMLElement>(`[data-wiki-toc-item="${id}"]`)
  if (!item) return
  const listRect = list.getBoundingClientRect()
  const itemRect = item.getBoundingClientRect()
  if (itemRect.top < listRect.top) list.scrollTop += itemRect.top - listRect.top
  else if (itemRect.bottom > listRect.bottom) list.scrollTop += itemRect.bottom - listRect.bottom
}

watch(activeHeading, keepActiveTocItemVisible)

function scrollToHeading(id: string, behavior: ScrollBehavior = prefersReducedMotion() ? 'auto' : 'smooth'): void {
  const target = headings.value.find(heading => heading.id === id)
  if (!target) return
  activeHeading.value = id
  const node = target.element
  if (typeof node.scrollIntoView === 'function') node.scrollIntoView({ block: 'start', behavior })
  else if (scrollEl.value) scrollEl.value.scrollTop = node.offsetTop
}

function prefersReducedMotion(): boolean {
  return window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
}

/** 正文重渲染（或 mermaid/图片改变高度）后重新收集标题与目录。 */
function refreshHeadings(): void {
  const root = articleEl.value?.querySelector<HTMLElement>('.markdown-body')
  headings.value = root ? collectWikiHeadings(root) : []
  measureHeadingTops()
  // The current read first resets the scroller, then resolves its anchor.
  // A mutation observer may run before that nextTick and must not consume it.
  if (!articleRead?.pendingScroll && pendingHash.value) {
    const wanted = pendingHash.value
    // 文内锚点按约定省略了标点：先按原样找，再按标题 id 的规则找一次。
    const normalized = wikiHeadingId(wanted)
    const target = headings.value.find(heading => heading.id === wanted
      || heading.text === wanted
      || heading.id === normalized)
    if (target) {
      pendingHash.value = ''
      scrollToHeading(target.id)
      return
    }
  }
  updateScrollState()
}

function observeArticle(): void {
  headingObserver?.disconnect()
  headingObserver = null
  const element = articleEl.value
  if (!element || typeof MutationObserver === 'undefined') return
  headingObserver = new MutationObserver(() => refreshHeadings())
  // 只观察结构变化；补 id 只改属性，不会反过来触发自己。
  headingObserver.observe(element, { childList: true, subtree: true })
  refreshHeadings()
}

function observeSize(): void {
  sizeObserver?.disconnect()
  sizeObserver = null
  if (typeof ResizeObserver === 'undefined') return
  const target = articleEl.value
  if (!target) return
  sizeObserver = new ResizeObserver(() => {
    measureHeadingTops()
    updateScrollState()
  })
  sizeObserver.observe(target)
}

/* ── 打开文章与链接跳转 ── */

async function open(
  slug: string,
  options: { hash?: string; push?: boolean } = {},
): Promise<void> {
  if (!slug) return
  const { hash = '', push = true } = options
  const same = slug === activeSlug.value
  if (same) {
    if (hash) {
      pendingHash.value = hash
      refreshHeadings()
    }
    return
  }
  if (push && activeSlug.value) history.value = [...history.value.slice(-49), activeSlug.value]

  activeSlug.value = slug
  railOpen.value = false
  const meta = bySlug.value.get(slug)
  activeTitle.value = meta?.title ?? titleOf(slug)
  activeSummary.value = meta?.summary ?? ''
  const group = navigation.value.groups.find(item => item.articles.includes(slug))
  if (group && !expanded.value.has(group.id)) expanded.value = new Set([...expanded.value, group.id])

  await loadArticle(slug, hash)
}

/** 读一篇正文：清空上一页的目录与进度；失败只改 errorText，不把整个列表一起拖垮。 */
async function loadArticle(slug: string, hash = ''): Promise<void> {
  // Returning to the same slug still starts a distinct read.
  const read = { pendingScroll: true }
  articleRead = read
  content.value = ''
  errorText.value = ''
  pendingHash.value = hash
  headings.value = []
  headingTops = []
  progress.value = 0
  activeHeading.value = ''

  try {
    const payload = await props.requestRpc('library.wiki.read', { slug })
    if (articleRead !== read) return
    activeTitle.value = String(payload.title || activeTitle.value)
    content.value = String(payload.content || '')
  } catch {
    if (articleRead !== read) return
    errorText.value = t('读取失败')
  }

  await nextTick()
  if (articleRead !== read) return
  if (scrollEl.value) scrollEl.value.scrollTop = 0
  read.pendingScroll = false
  refreshHeadings()
}

function go(slug: string): void {
  if (!slug) return
  railOpen.value = false
  void open(slug)
}

/** 返回上一篇文章；没有历史时把「返回」交还给资料库（退出到会话）。 */
function back(): boolean {
  const previous = history.value[history.value.length - 1]
  if (!previous) return false
  history.value = history.value.slice(0, -1)
  void open(previous, { push: false })
  return true
}

/** 文内点击：wiki 链接在界面内跳，源码/外部链接保持原行为。 */
function onArticleClick(event: MouseEvent): void {
  const target = (event.target as HTMLElement | null)?.closest?.('a')
  if (!(target instanceof HTMLAnchorElement)) return
  if (target.dataset.filePath) return
  const href = target.getAttribute('href') ?? ''
  if (!href) return

  const resolved = resolveWikiHref(href, activeSlug.value)
  if (resolved) {
    event.preventDefault()
    event.stopPropagation()
    void open(resolved.slug, { hash: resolved.hash })
    return
  }
  // 指向仓库文件或站外的链接：站外交给 MarkdownRenderer 用系统浏览器打开，
  // 其余相对路径（源码引用）拦下，避免整个应用被 webview 导航走。
  if (/^(?:https?:)?\/\//i.test(href) || /^[a-z][a-z0-9+.-]*:/i.test(href)) return
  event.preventDefault()
  event.stopPropagation()
}

/* ── 装载 ── */

async function loadNavigation(): Promise<void> {
  navError.value = ''
  try {
    const payload = await props.requestRpc('library.wiki.list', {})
    articles.value = Array.isArray(payload.articles) ? payload.articles as WikiArticleMeta[] : []
    navigation.value = normalizeWikiNavigation(payload.navigation, articles.value)
  } catch {
    articles.value = []
    navigation.value = { index: '', groups: [] }
    navError.value = t('文档列表读取失败')
  } finally {
    listLoaded.value = true
  }
  const first = navigation.value.groups[0]
  if (!expanded.value.size && first) expanded.value = new Set([first.id])
}

/** 列表读取失败或安装包缺文档时的出口：重新拉列表并打开第一篇。 */
async function reload(): Promise<void> {
  listLoaded.value = false
  navError.value = ''
  await loadNavigation()
  const start = navigation.value.index || articles.value[0]?.slug || ''
  if (start) await open(start, { push: false })
}

/** 正文读取失败后的重试：同一篇再读一次（open 对同 slug 会直接返回，不能复用它）。 */
function retryArticle(): void {
  if (activeSlug.value) void loadArticle(activeSlug.value)
}

/** 左栏区分筛选无结果和安装包未包含文档。 */
const railEmptyText = computed(() => {
  if (listLoaded.value && !articles.value.length) return t('没有随包文档')
  return t('没有匹配的文档')
})

watch([activeTitle, activeSummary], () => {
  emit('heading', { title: activeTitle.value || t('Wiki'), subtitle: activeSummary.value })
}, { immediate: true })

watch(articleEl, () => {
  observeArticle()
  observeSize()
}, { flush: 'post' })

onMounted(async () => {
  await loadNavigation()
  observeArticle()
  observeSize()
  const start = navigation.value.index || articles.value[0]?.slug || ''
  if (start) await open(start, { push: false })
})

onBeforeUnmount(() => {
  articleRead = null
  headingObserver?.disconnect()
  sizeObserver?.disconnect()
})

defineExpose({ handleBack: (): boolean => back() })
</script>

<style src="../styles/library-reader.css"></style>
