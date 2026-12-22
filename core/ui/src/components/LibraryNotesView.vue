<template>
  <section ref="surface" class="library-notes" :class="{ 'library-notes--focus': focusMode }"
    :popover="focusMode ? 'manual' : undefined" data-ui-id="library.notes" :aria-label="t('笔记')" @keydown.esc="leaveFocus">
    <p v-if="error" class="full-area-note full-area-note--error" role="alert"><SundayStatusMark kind="error" :size="18" /> {{ error }}</p>
    <p v-else-if="externallyChanged" class="full-area-note" role="status"><SundayStatusMark kind="notice" :size="18" /> {{ t('原笔记已更新，当前草稿仍保留。') }}</p>
    <!-- user:“笔记的UI应该与wiki几乎保持一致”+(与 Wiki 共用左侧文档层级、页眉、正文和悬浮目录的布局)。 -->
    <div ref="workspace" class="wiki-view notes-workspace"
      :class="{ 'wiki-view--with-toc': inspectorVisible, 'notes-workspace--list-hidden': !listVisible }">
      <div v-if="compact && listVisible" class="wiki-scrim notes-scrim" @click="listDrawerOpen = false" />
      <aside v-show="listVisible" class="wiki-rail notes-list" :aria-label="t('笔记列表')" :aria-busy="listing || adding">
        <!-- user:“首行：搜索框与选择文件夹（右侧小按钮）”+(第一行只放搜索和系统文件夹选择入口)。 -->
        <div class="wiki-rail-head notes-rail-head">
          <input v-model="query" type="search" class="wiki-filter" :placeholder="t('筛选文档')" :aria-label="t('搜索笔记')">
          <button class="wiki-head-btn" type="button" :title="t('添加笔记文件夹')" :aria-label="t('添加笔记文件夹')"
            :disabled="adding || initializing" @click="chooseRoot"><FolderPlus :size="15" aria-hidden="true" /></button>
        </div>
        <nav class="wiki-rail-tree">
          <section v-for="group in noteGroups" :key="group.root" class="wiki-rail-group" :data-notes-library="group.root">
            <div class="notes-group-head">
              <button class="wiki-rail-group-head" type="button" :title="group.root" :aria-expanded="groupExpanded(group.root)"
                :disabled="Boolean(query.trim())" @click="toggleGroup(group.root)">
                <ChevronRight class="wiki-caret" :class="{ 'wiki-caret--open': groupExpanded(group.root) }" :size="13" aria-hidden="true" />
                <Folder :size="13" aria-hidden="true" />
                <span class="wiki-rail-group-name">{{ groupName(group.root) }}</span>
              </button>
              <button class="wiki-head-btn notes-new-note" type="button" :title="t('新建笔记')" :aria-label="t('新建笔记')"
                :disabled="dirty || saving" @click="showCreate(group.root)"><FilePlus2 :size="14" aria-hidden="true" /></button>
            </div>
            <div v-if="groupExpanded(group.root)" class="wiki-rail-list">
              <section v-for="folder in group.sections" :key="folder.path" class="wiki-rail-group" :data-notes-folder="folder.path">
                <button v-if="folder.path" class="wiki-rail-group-head" type="button" :title="folder.path" :aria-label="folder.path"
                  :aria-expanded="groupExpanded(group.root, folder.path)" :disabled="Boolean(query.trim())" @click="toggleGroup(group.root, folder.path)">
                  <ChevronRight class="wiki-caret" :class="{ 'wiki-caret--open': groupExpanded(group.root, folder.path) }" :size="13" aria-hidden="true" />
                  <span class="wiki-rail-group-name">{{ folder.path }}</span>
                  <span class="wiki-rail-count" aria-hidden="true">{{ folder.notes.length }}</span>
                </button>
                <ul v-if="!folder.path || groupExpanded(group.root, folder.path)" :class="folder.path ? 'wiki-rail-list' : 'notes-root-list'">
                  <li v-for="note in folder.notes" :key="note.path">
                    <button class="wiki-row" :class="{ active: group.root === root && note.path === active?.path }" type="button"
                      :aria-current="group.root === root && note.path === active?.path ? 'page' : undefined" :title="note.name"
                      :disabled="dirty || saving" :data-library-note="note.path" @click="openNote(note.path, { root: group.root })">{{ note.name }}</button>
                  </li>
                </ul>
              </section>
              <p v-if="!group.sections.length" class="wiki-rail-empty">{{ t(group.unavailable ? '无法读取这个目录' : '这个目录还没有笔记') }}</p>
            </div>
          </section>
          <p v-if="listing && !noteGroups.length" class="wiki-rail-empty" role="status"><SundayStatus kind="loading">{{ t('正在打开…') }}</SundayStatus></p>
          <p v-else-if="query.trim() && !noteGroups.length" class="wiki-rail-empty"><SundayStatus kind="empty">{{ t('没有匹配的笔记') }}</SundayStatus></p>
        </nav>
      </aside>
      <section class="wiki-main" :aria-busy="reading">
        <header class="wiki-main-head notes-document-head">
          <!-- user:“检查反链能否正常跳转/返回”+(返回上篇并恢复阅读位置)。 -->
          <button v-if="history.length" data-note-back class="wiki-head-btn" type="button"
            :title="t('返回上篇笔记')" :aria-label="t('返回上篇笔记')" :disabled="dirty || saving" @click="goBack"><ArrowLeft :size="15" aria-hidden="true" /></button>
          <!-- user:“笔记内右侧目录和左侧目录记得可收起奥，内容可全屏化”+(切换布局时保留选中的笔记与草稿)。 -->
          <button v-if="!focusMode" class="wiki-head-btn" type="button" :title="t('笔记列表')" :aria-label="t('笔记列表')"
            :aria-expanded="listVisible" @click="toggleList"><PanelLeft :size="15" aria-hidden="true" /></button>
          <nav class="wiki-crumb" :aria-label="t('笔记路径')">
            <span>{{ t('笔记') }}</span>
            <template v-if="active && groups.length > 1">
              <span class="wiki-crumb-sep" aria-hidden="true">/</span>
              <span class="wiki-crumb-group" :title="root">{{ groupName(root) }}</span>
            </template>
            <template v-if="active && folderName(active.path)">
              <span class="wiki-crumb-sep" aria-hidden="true">/</span>
              <span class="wiki-crumb-group" :title="folderName(active.path)">{{ folderName(active.path) }}</span>
            </template>
            <template v-if="active">
              <span class="wiki-crumb-sep" aria-hidden="true">/</span>
              <span class="wiki-crumb-current" :title="title" aria-current="page">{{ title }}</span>
            </template>
          </nav>
          <div v-if="active" class="notes-controls">
            <template v-if="editing">
              <span v-if="dirty" class="notes-unsaved" role="status">{{ t('未保存') }}</span>
              <button class="library-button" type="button" :disabled="saving" @click="discard">{{ t('放弃编辑') }}</button>
              <button class="library-button library-button--primary" data-note-save type="button" :disabled="!dirty || saving" @click="save">{{ t('保存') }}</button>
            </template>
            <button v-else class="wiki-head-btn" data-note-edit type="button" :title="t('编辑')" :aria-label="t('编辑')" @click="editing = true"><Pencil :size="15" aria-hidden="true" /></button>
            <template v-if="noteAgentAvailable && !editing">
              <button class="wiki-head-btn" type="button" data-note-agent="ask" :title="t('问 Agent')" :aria-label="t('问 Agent')" @click="openAgent('ask')"><MessageSquare :size="15" aria-hidden="true" /></button>
              <button class="wiki-head-btn" type="button" data-note-agent="edit" :title="t('让 Agent 编辑')" :aria-label="t('让 Agent 编辑')" @click="openAgent('edit')"><Sparkles :size="15" aria-hidden="true" /></button>
            </template>
            <button v-if="!focusMode && !editing && outline.length" class="wiki-head-btn" type="button" :title="t('文档目录')" :aria-label="t('文档目录')"
              :aria-expanded="outlineVisible" @click="toggleOutline"><ListTree :size="15" aria-hidden="true" /></button>
            <button v-if="!focusMode && !editing" class="wiki-head-btn" type="button" :title="t('笔记关联')" :aria-label="t('笔记关联')"
              :aria-expanded="relationsOpen" @click="toggleRelations"><Link2 :size="15" aria-hidden="true" /></button>
            <button class="wiki-head-btn" type="button" :title="focusMode ? t('退出全屏') : t('全屏')"
              :aria-label="focusMode ? t('退出全屏') : t('全屏')" @click="focusMode = !focusMode">
              <component :is="focusMode ? Shrink : Expand" :size="15" aria-hidden="true" />
            </button>
          </div>
        </header>
        <div ref="scroller" class="wiki-scroll notes-document" @scroll.passive="updateReadingProgress">
          <p v-if="reading" class="wiki-loading" role="status"><SundayStatus kind="loading">{{ t('正在打开…') }}</SundayStatus></p>
          <template v-else-if="active">
            <DocumentEditor v-if="editing" ref="editor" v-model="draft" :key="active.path" id-prefix="library-note" :title="title" :inert="saving" live-preview note-tools @keydown.ctrl.s.prevent="save" @keydown.meta.s.prevent="save">
              <template #preview="{ content }">
                <MarkdownRenderer :content="content" :file-references="false" wikilinks @click.capture="openInlineLink" />
              </template>
            </DocumentEditor>
            <article v-else ref="reader" class="wiki-article notes-reader" @mouseup="captureSelection" @keyup="captureSelection">
              <h1 v-if="!hasArticleTitle" class="notes-fallback-title">{{ title }}</h1>
              <MarkdownRenderer :content="active.content" :file-references="false" wikilinks @click.capture="openInlineLink" />
            </article>
          </template>
          <div v-else class="full-area-empty notes-reader-empty">
            <SundayStatusMark class="full-area-empty-icon" kind="empty" />
            <h2 class="full-area-empty-title">{{ t(groups.length ? '从列表打开一篇笔记' : '添加文件夹，开始整理笔记') }}</h2>
          </div>
        </div>
      </section>
      <aside v-if="outlineVisible" class="wiki-toc optical-glass optical-glass--low-trans" :aria-label="t('文档目录')">
        <div class="wiki-toc-head">
          <span>{{ t('目录') }}</span>
          <span class="wiki-toc-percent">{{ readingPercent }}%</span>
        </div>
        <div class="wiki-toc-meter" aria-hidden="true"><span :style="{ transform: 'scaleX(' + readingPercent / 100 + ')' }" /></div>
        <nav ref="outlineList" class="wiki-toc-list" :aria-label="t('目录')">
          <button v-for="heading in outline" :key="heading.id" type="button" class="wiki-toc-item"
            :class="['wiki-toc-item--level-' + heading.level, { active: currentHeading === heading.id }]"
            :title="heading.text" :aria-current="currentHeading === heading.id ? 'location' : undefined"
            @click="scrollToOutline(heading)">{{ heading.text }}</button>
        </nav>
      </aside>
      <aside v-else-if="inspectorVisible && active" class="wiki-toc optical-glass optical-glass--low-trans notes-relations" :aria-label="t('笔记关联')">
        <header class="wiki-toc-head">
          <span>{{ t('笔记关联') }}</span>
          <button class="wiki-head-btn" type="button" :aria-label="t('关闭')" :title="t('关闭')" @click="relationsOpen = false"><X :size="15" aria-hidden="true" /></button>
        </header>
        <div class="wiki-toc-list notes-relations-body">
          <h3><Link2 :size="15" aria-hidden="true" />{{ t('反向链接') }}</h3>
          <p v-if="!active.backlinks.length" class="full-area-note">{{ t('暂无反向链接') }}</p>
          <button v-for="note in active.backlinks" :key="note.path" class="library-row" type="button"
            :title="note.path" :data-note-backlink="note.path" :disabled="dirty || saving" @click="openNote(note.path)">{{ note.name }}</button>
          <template v-if="active.links.length">
            <h3><CornerUpRight :size="15" aria-hidden="true" />{{ t('链接到') }}</h3>
            <button v-for="(link, index) in active.links" :key="index" class="library-row" type="button"
              :title="link.path || link.target" :disabled="dirty || saving" @click="openLink(link)">
              {{ link.label }} <small v-if="link.kind === 'unresolved'">{{ t('未解析') }}</small>
            </button>
          </template>
          <details v-if="active.graph.edges.length">
            <summary>{{ t('关系图') }}</summary>
            <StudyNoteRelationGraph :graph="active.graph" :active-id="active.path" :on-open-note="path => { void openNote(path) }" />
          </details>
        </div>
      </aside>
    </div>
    <LibraryNameDialog v-if="dialog" v-model="dialogText" :title="t('新建笔记')"
      :field-label="t('文件名')" :submit-label="t('创建')"
      :busy="saving" :error="dialogError" @submit="submitDialog" @cancel="dialog = false">
      <template #extra>
        <div class="dialog-field">
          <span>{{ t('所属文件夹') }}</span>
          <UiSelect v-model="createFolder" :options="folderOptions" :aria-label="t('所属文件夹')" :menu-min-width="190" :disabled="saving" />
        </div>
        <div class="dialog-field">
          <span>{{ t('笔记模板') }}</span>
          <UiSelect v-model="createTemplate" :options="templateOptions" :aria-label="t('笔记模板')" :menu-min-width="190" :disabled="saving" />
        </div>
      </template>
    </LibraryNameDialog>
  </section>
</template>

<script setup lang="ts">
import SundayStatusMark from '@/components/SundayStatusMark.vue'
import SundayStatus from '@/components/SundayStatus.vue'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ArrowLeft, ChevronRight, CornerUpRight, Expand, FilePlus2, Folder, FolderPlus, Link2, ListTree, MessageSquare, PanelLeft, Pencil, Shrink, Sparkles, X  } from 'lucide-vue-next'
import DocumentEditor from '@/components/DocumentEditor.vue'
import LibraryNameDialog from '@/components/LibraryNameDialog.vue'
import MarkdownRenderer from '@/components/MarkdownRenderer.vue'
import UiSelect from '@/components/UiSelect.vue'
import { collectWikiHeadings, isTocHeading, resolveWikiHref, wikiHeadingId, wikiScrollProgress, type WikiHeadingEntry } from '@/components/wikiNavigation'
import type { NoteAgentLaunch } from '@/app/noteAgentLaunch'
import StudyNoteRelationGraph from '@/study/StudyNoteRelationGraph.vue'
import type { StudyNoteGraph } from '@/study/types'
import { t } from '@/i18n'
import { pickDirectory } from '@/split/native'

interface NoteEntry { path: string; name: string }
interface NoteGroup { root: string; notes: NoteEntry[]; folders?: string[]; unavailable?: boolean }
interface NoteLink { target: string; label: string; kind: 'note' | 'file' | 'unresolved'; path: string }
interface NoteDocument {
  path: string
  content: string
  revision: string
  links: NoteLink[]
  backlinks: NoteEntry[]
  graph: StudyNoteGraph
}

const props = defineProps<{
  requestRpc: (method: string, params?: Record<string, unknown>) => Promise<Record<string, unknown>>
  initialRoot?: string
  requestedFile?: string
  noteAgentAvailable?: boolean
  refreshSignal?: number
}>()
const emit = defineEmits<{ 'open-file': [path: string]; 'open-note': [path: string]; 'note-agent': [note: NoteAgentLaunch] }>()
const root = ref('')
const groups = ref<NoteGroup[]>([])
const searchResults = ref<Map<string, NoteEntry[]> | null>(null)
const collapsedFolders = ref(new Set<string>())
const noteGroups = computed(() => groups.value.flatMap(group => {
  const results = searchResults.value
  const notes = results ? results.get(pathKey(group.root)) ?? [] : group.notes
  if (results && !notes.length) return []
  const sections = new Map<string, NoteEntry[]>()
  for (const note of notes) {
    const path = folderName(note.path)
    const items = sections.get(path)
    if (items) items.push(note)
    else sections.set(path, [note])
  }
  return [{ root: group.root, unavailable: group.unavailable, sections: [...sections].map(([path, notes]) => ({ path, notes })) }]
}))
const active = ref<NoteDocument | null>(null)
const history = ref<Array<{ root: string; path: string; scrollTop: number }>>([])
let pendingHeading = ''
let pendingScroll: number | undefined
let noteSelection = ''
const query = ref('')
const error = ref('')
const externallyChanged = ref(false)
const initializing = ref(true)
const listing = ref(false)
const reading = ref(false)
const saving = ref(false)
const editing = ref(false)
const draft = ref('')
const adding = ref(false)
const dialog = ref(false)
const dialogText = ref('')
const dialogError = ref('')
const createRoot = ref('')
const createFolder = ref('')
const createTemplate = ref('')
const folderOptions = computed(() => {
  const group = groups.value.find(item => item.root === createRoot.value)
  const folders = group?.folders ?? [...new Set(group?.notes.map(note => folderName(note.path)).filter(Boolean))]
  return [{ value: '', label: t('根目录') }, ...folders.map(value => ({ value, label: value }))]
})
const NOTE_TEMPLATES = [
  { value: 'idea', label: '灵感卡', sections: ['灵感', '为什么值得试', '下一步'] },
  { value: 'reading', label: '阅读摘记', sections: ['摘录', '我的理解', '关联与问题'] },
  { value: 'decision', label: '决策记录', sections: ['背景', '决定', '后续行动'] },
]
const templateOptions = computed(() => [
  { value: '', label: t('空白笔记') },
  ...NOTE_TEMPLATES.map(({ value, label }) => ({ value, label: t(label) })),
])
const dirty = computed(() => editing.value && active.value !== null && draft.value !== active.value.content)
const title = computed(() => active.value?.path.split('/').at(-1)?.replace(/\.(md|markdown)$/i, '') || '')
const hasArticleTitle = computed(() => /^(?:#[ \t]+[^\r\n]+|[^\r\n]+\r?\n=+[ \t]*(?:\r?\n|$))/.test(active.value?.content.trimStart() || ''))
const relationsOpen = ref(false)
const outlinePreference = ref<boolean | null>(null)
const surface = ref<HTMLElement | null>(null)
const workspace = ref<HTMLElement | null>(null)
const workspaceWidth = ref(0)
const listCollapsed = ref(false)
const listDrawerOpen = ref(false)
const focusMode = ref(false)
const reader = ref<HTMLElement | null>(null)
const scroller = ref<HTMLElement | null>(null)
const outlineList = ref<HTMLElement | null>(null)
const outline = ref<WikiHeadingEntry[]>([])
const readingPercent = ref(0)
const currentHeading = ref('')
const compact = computed(() => workspaceWidth.value > 0 && workspaceWidth.value <= 580)
const listVisible = computed(() => !focusMode.value && (compact.value ? listDrawerOpen.value : !listCollapsed.value))
const outlineVisible = computed(() => !focusMode.value && !editing.value && !reading.value && outline.value.length > 0
  && !relationsOpen.value && (outlinePreference.value ?? workspaceWidth.value > 1100))
const inspectorVisible = computed(() => outlineVisible.value || Boolean(active.value && !focusMode.value && !editing.value && !reading.value && relationsOpen.value))
let outlineObserver: MutationObserver | undefined
let workspaceObserver: ResizeObserver | undefined
let articleSizeObserver: ResizeObserver | undefined
let outlineTops: Array<{ id: string; top: number }> = []
const editor = ref<InstanceType<typeof DocumentEditor> | null>(null)
watch(editing, async value => {
  if (value) {
    await nextTick()
    editor.value?.focus()
  }
})
let listingId = 0
let readingId = 0
let timer: ReturnType<typeof setTimeout> | undefined
const legacyStorageKey = 'sunday.library.notes-directory'
const storageKey = 'sunday.library.notes-directories'
const demoRoot = import.meta.env.DEV ? import.meta.env.VITE_LIBRARY_WIKI_NOTES as string | undefined : undefined

function folderName(path: string): string {
  return path.slice(0, Math.max(0, path.lastIndexOf('/')))
}

function leaveFocus(event: KeyboardEvent): void {
  if (!focusMode.value || dialog.value) return
  event.stopPropagation()
  focusMode.value = false
}

// user:“内容可全屏化”+(全屏跨过桌面分屏的裁切边界，正文和编辑器保留原实例)。
watch(focusMode, enabled => {
  if (enabled) surface.value?.showPopover()
}, { flush: 'post' })

function pathKey(path: string): string {
  const normalized = path.replace(/\\/g, '/').replace(/\/+$/, '')
  return /^(?:[a-z]:|\/\/)/i.test(normalized) ? normalized.toLowerCase() : normalized
}

function groupName(path: string): string {
  return path.split(/[\\/]+/).filter(Boolean).at(-1) || path
}

function folderKey(directory: string, path = ''): string {
  return pathKey(directory) + '|' + path
}

function groupExpanded(directory: string, path = ''): boolean {
  return Boolean(query.value.trim()) || !collapsedFolders.value.has(folderKey(directory, path))
}

function toggleGroup(directory: string, path = ''): void {
  const key = folderKey(directory, path)
  if (collapsedFolders.value.has(key)) collapsedFolders.value.delete(key)
  else collapsedFolders.value.add(key)
}

function toggleList(): void {
  if (compact.value) listDrawerOpen.value = !listDrawerOpen.value
  else listCollapsed.value = !listCollapsed.value
}

function toggleOutline(): void {
  outlinePreference.value = !outlineVisible.value
  relationsOpen.value = false
}

function toggleRelations(): void { relationsOpen.value = !relationsOpen.value }

function measureOutline(): void {
  const pane = scroller.value
  if (!pane) return
  const top = pane.getBoundingClientRect().top - pane.scrollTop
  outlineTops = outline.value.map(heading => ({ id: heading.id, top: heading.element.getBoundingClientRect().top - top }))
  updateReadingProgress()
}

function updateReadingProgress(): void {
  const pane = scroller.value
  if (!pane || !outlineVisible.value) return
  readingPercent.value = Math.round(wikiScrollProgress(pane.scrollTop, pane.clientHeight, pane.scrollHeight) * 100)
  currentHeading.value = outlineTops.findLast(heading => heading.top <= pane.scrollTop + 96)?.id || outline.value[0]?.id || ''
}

function scrollToOutline(heading: WikiHeadingEntry): void {
  const pane = scroller.value
  if (!pane) return
  pane.scrollTop += heading.element.getBoundingClientRect().top - pane.getBoundingClientRect().top - 16
  updateReadingProgress()
  currentHeading.value = heading.id
}

watch(workspace, element => {
  workspaceObserver?.disconnect()
  workspaceWidth.value = element?.clientWidth ?? 0
  if (!element || typeof ResizeObserver === 'undefined') return
  workspaceObserver = new ResizeObserver(([entry]) => { workspaceWidth.value = entry.contentRect.width })
  workspaceObserver.observe(element)
})

watch(reader, element => {
  outlineObserver?.disconnect()
  articleSizeObserver?.disconnect()
  outline.value = []
  if (!element) return
  const refreshOutline = () => {
    const headings = collectWikiHeadings(element)
    outline.value = headings.filter(isTocHeading)
    const target = pendingHeading && headings.find(heading => heading.id === wikiHeadingId(pendingHeading))
    if (target) {
      pendingHeading = ''
      scrollToOutline(target)
    }
    if (pendingScroll !== undefined && scroller.value) {
      const pane = scroller.value
      const max = pane.scrollHeight - pane.clientHeight
      if (max >= pendingScroll) {
        pane.scrollTop = pendingScroll
        pendingScroll = undefined
      }
    }
    measureOutline()
  }
  refreshOutline()
  outlineObserver = new MutationObserver(refreshOutline)
  outlineObserver.observe(element, { childList: true, subtree: true, characterData: true })
  if (typeof ResizeObserver !== 'undefined') {
    articleSizeObserver = new ResizeObserver(measureOutline)
    articleSizeObserver.observe(element)
  }
})
watch(outlineVisible, () => nextTick(measureOutline))
watch(currentHeading, () => {
  const list = outlineList.value
  const item = list?.querySelector('.active')
  if (!list || !item) return
  const listRect = list.getBoundingClientRect()
  const itemRect = item.getBoundingClientRect()
  if (itemRect.top < listRect.top) list.scrollTop += itemRect.top - listRect.top
  else if (itemRect.bottom > listRect.bottom) list.scrollTop += itemRect.bottom - listRect.bottom
}, { flush: 'post' })

async function rpc<T>(method: string, params: Record<string, unknown>): Promise<T> {
  const data = await props.requestRpc(`libraryfs.notes.${method}`, params)
  if (data.error) throw new Error(String(data.error))
  return data as T
}

function loadGroup(directory: string, keyword = ''): Promise<NoteGroup> {
  return rpc<NoteGroup>('list', { root: directory, query: keyword })
}

function updateGroup(group: NoteGroup): void {
  const index = groups.value.findIndex(item => pathKey(item.root) === pathKey(group.root))
  if (index < 0) groups.value.push(group)
  else groups.value[index] = group
}

async function searchGroups(keyword = query.value.trim()): Promise<void> {
  const id = ++listingId
  listing.value = Boolean(keyword)
  if (!keyword) {
    searchResults.value = null
    return
  }
  try {
    const results = await Promise.allSettled(groups.value.map(async group => {
      const { notes } = await loadGroup(group.root, keyword)
      return [pathKey(group.root), notes] as const
    }))
    if (id !== listingId || keyword !== query.value.trim()) return
    searchResults.value = new Map(results.flatMap(result => result.status === 'fulfilled' ? [result.value] : []))
  } finally {
    if (id === listingId) listing.value = false
  }
}

async function openNote(path: string, options: { root?: string; back?: boolean; heading?: string; scrollTop?: number } = {}): Promise<boolean> {
  if (dirty.value || saving.value) return false
  const directory = options.root ?? root.value
  const previous = active.value && { root: root.value, path: active.value.path, scrollTop: scroller.value?.scrollTop || 0 }
  if (previous?.root === directory && previous.path === path && options.heading) {
    const target = reader.value && collectWikiHeadings(reader.value).find(heading => heading.id === wikiHeadingId(options.heading!))
    if (target) scrollToOutline(target)
    return Boolean(target)
  }
  const id = ++readingId
  reading.value = true
  error.value = ''
  try {
    const note = await rpc<NoteDocument>('read', { root: directory, path })
    if (id !== readingId) return false
    if (previous && (previous.root !== directory || previous.path !== note.path) && !options.back) history.value.push(previous)
    pendingHeading = options.heading || ''
    pendingScroll = options.scrollTop
    noteSelection = ''
    root.value = directory
    active.value = note
    externallyChanged.value = false
    collapsedFolders.value.delete(folderKey(directory))
    collapsedFolders.value.delete(folderKey(directory, folderName(note.path)))
    listDrawerOpen.value = false
    draft.value = note.content
    editing.value = false
    emit('open-note', root.value.replace(/[\\/]$/, '') + '/' + note.path)
    return true
  } catch (err) {
    if (id === readingId) error.value = String(err)
    return false
  } finally {
    if (id === readingId) reading.value = false
  }
}

async function goBack(): Promise<void> {
  const previous = history.value.at(-1)
  if (!previous || reading.value || !await openNote(previous.path, { root: previous.root, back: true, scrollTop: previous.scrollTop })) return
  history.value.pop()
  await nextTick()
  if (scroller.value) scroller.value.scrollTop = previous.scrollTop
}

function handleBack(): boolean {
  if (!history.value.length || dirty.value || saving.value) return false
  void goBack()
  return true
}

function openAgent(action: NoteAgentLaunch['action']): void {
  if (!active.value || dirty.value || saving.value) return
  focusMode.value = false
  emit('note-agent', { root: root.value, path: active.value.path, title: title.value, action, ...(noteSelection ? { selection: noteSelection } : {}) })
}

function captureSelection(): void {
  const selection = document.getSelection()
  noteSelection = selection && reader.value?.contains(selection.anchorNode) && reader.value.contains(selection.focusNode)
    ? selection.toString().trim().slice(0, 4_000) : ''
}

function discard(): void {
  draft.value = active.value?.content || ''
  editing.value = false
  if (externallyChanged.value && active.value) void openNote(active.value.path, { back: true })
}

// user:“AI辅助询问/编辑”+(Agent 保存后读回原件，已有手写草稿继续保留)。
watch(() => props.refreshSignal, async (signal, previous) => {
  const note = active.value
  if (signal === undefined || previous === undefined || !note || reading.value || saving.value) return
  const id = readingId
  try {
    const updated = await rpc<NoteDocument>('read', { root: root.value, path: note.path })
    if (id !== readingId || active.value !== note || saving.value || note.revision === updated.revision) return
    if (dirty.value) externallyChanged.value = true
    else {
      active.value = updated
      draft.value = updated.content
      externallyChanged.value = false
    }
  } catch { /* An in-place refresh must leave the existing document and draft usable. */ }
})

async function save(): Promise<boolean> {
  if (!active.value || !dirty.value || saving.value) return !dirty.value
  const { path, revision } = active.value
  const content = draft.value
  saving.value = true
  error.value = ''
  try {
    const data = await rpc<{ revision: string }>('save', { root: root.value, path, content, revision })
    active.value = { ...active.value, content, revision: data.revision }
    editing.value = false
  } catch (err) {
    error.value = String(err)
    return false
  } finally {
    saving.value = false
  }
  await openNote(path)
  return true
}

function openLink(link: NoteLink): void {
  if (dirty.value || saving.value) return
  if (link.kind === 'file') emit('open-file', link.path)
  else if (link.kind === 'note') void openNote(link.path, { heading: link.target.split('#', 2)[1] })
  else error.value = t('找不到链接目标 {0}', { 0: link.target })
}

function openInlineLink(event: MouseEvent): void {
  const href = (event.target as Element)?.closest('a')?.getAttribute('href') || ''
  const prefix = '#library-note='
  if (!href.startsWith(prefix)) {
    // user:“直接把wiki搬进去做个测试”+(保留普通 Markdown 引用，跳转仍留在笔记库)。
    if (!active.value) return
    const extension = href.match(/\.(md|markdown)(?=[?#]|$)/i)?.[0]
    const link = resolveWikiHref(href.replace(/\.markdown(?=[?#]|$)/i, '.md'), active.value.path.replace(/\.(md|markdown)$/i, ''))
    if (!link) return
    event.preventDefault()
    event.stopPropagation()
    void openNote(href.startsWith('#') ? active.value.path : link.slug + (extension ?? '.md'), { heading: link.hash })
    return
  }
  event.preventDefault()
  event.stopPropagation()
  let target: string
  try { target = decodeURIComponent(href.slice(prefix.length)) } catch { return }
  const link = active.value?.links.find(entry => entry.target === target)
  if (link) openLink(link)
}

// user:“我说的是选文件路径经常用的那个浏览”+(调用 Windows 原生选择文件夹，确认后加入组列表，不改动当前笔记)。
async function chooseRoot(): Promise<void> {
  if (adding.value) return
  adding.value = true
  try {
    const directory = await pickDirectory()
    if (!directory) return
    error.value = ''
    const existing = groups.value.find(group => pathKey(group.root) === pathKey(directory))
    const group = existing && !existing.unavailable ? existing : await loadGroup(directory)
    if (group !== existing) updateGroup(group)
    collapsedFolders.value.delete(folderKey(group.root))
    if (query.value) query.value = ''
    try {
      localStorage.setItem(storageKey, JSON.stringify(groups.value.map(item => item.root)))
    } catch { /* Directory remains available for this visit. */ }
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    adding.value = false
  }
}

function showCreate(directory: string): void {
  dialogText.value = ''
  dialogError.value = ''
  createRoot.value = directory
  createFolder.value = active.value && directory === root.value ? folderName(active.value.path) : ''
  createTemplate.value = ''
  dialog.value = true
}

async function submitDialog(): Promise<void> {
  const value = dialogText.value.trim()
  if (!value || saving.value) return
  if (/[\\/:*?"<>|]/.test(value) || /^\./.test(value)) {
    dialogError.value = t('请输入有效的笔记文件名')
    return
  }
  saving.value = true
  const directory = createRoot.value
  let created = ''
  try {
    const name = /\.(md|markdown)$/i.test(value) ? value : `${value}.md`
    const path = createFolder.value ? `${createFolder.value}/${name}` : name
    const template = NOTE_TEMPLATES.find(item => item.value === createTemplate.value)
    const content = template ? `# ${name.replace(/\.(md|markdown)$/i, '')}\n\n${template.sections.map(section => `## ${t(section)}\n\n`).join('')}` : ''
    const result = await rpc<{ path: string }>('save', { root: directory, path, content, revision: '' })
    created = result.path
    dialog.value = false
  } catch (err) {
    dialogError.value = err instanceof Error ? err.message : String(err)
  } finally {
    saving.value = false
  }
  if (created) {
    if (query.value) query.value = ''
    try { updateGroup(await loadGroup(directory)) } catch { /* The saved file can still be opened by path. */ }
    if (await openNote(created, { root: directory })) editing.value = true
  }
}

watch(query, () => {
  clearTimeout(timer)
  if (!query.value.trim()) void searchGroups()
  else timer = setTimeout(() => { void searchGroups() }, 200)
})

// user:“文件预览/编辑什么的你一起完善一下”+(从本机文件直接进入同一编辑器，目录内使用相对路径)。
onMounted(async () => {
  let saved: string[] = []
  try {
    const roots = JSON.parse(localStorage.getItem(storageKey) ?? 'null')
    const legacy = localStorage.getItem(legacyStorageKey)
    if (Array.isArray(roots)) saved = roots.filter((path): path is string => typeof path === 'string' && Boolean(path))
    else if (legacy) saved = [legacy]
  } catch { /* Storage is optional. */ }
  if (!saved.length && props.initialRoot) saved = [props.initialRoot]
  listing.value = true
  const directories = [...new Map(saved.map(path => [pathKey(path), path])).values()]
  const loaded = await Promise.allSettled(directories.map(path => loadGroup(path)))
  for (const [index, result] of loaded.entries()) {
    if (result.status === 'fulfilled') updateGroup(result.value)
    else {
      updateGroup({ root: directories[index], notes: [], unavailable: true })
      error.value = String(result.reason)
    }
  }
  listing.value = false
  if (query.value.trim()) void searchGroups()
  const requested = props.requestedFile?.replace(/\\/g, '/')
  if (requested) {
    const directory = groups.value.map(group => group.root)
      .filter(path => pathKey(requested).startsWith(pathKey(path) + '/'))
      .sort((a, b) => b.length - a.length)[0]
    const prefix = directory ? directory.replace(/\\/g, '/').replace(/\/$/, '') + '/' : requested.slice(0, requested.lastIndexOf('/') + 1)
    if (directory) await openNote(requested.slice(prefix.length), { root: directory })
    else {
      try {
        const group = await loadGroup(prefix)
        updateGroup(group)
        await openNote(requested.slice(prefix.length), { root: group.root })
      } catch (err) { error.value = String(err) }
    }
  } else if (demoRoot && !saved.length) {
    // user:“像DEV内内置一个笔记啊”+(首次进入开发版笔记直接打开真实 Wiki 的可编辑副本)。
    try {
      const group = await loadGroup(demoRoot)
      updateGroup(group)
      await openNote('README.md', { root: group.root })
    } catch (err) { error.value = String(err) }
  }
  initializing.value = false
})
onBeforeUnmount(() => {
  outlineObserver?.disconnect()
  articleSizeObserver?.disconnect()
  workspaceObserver?.disconnect()
  clearTimeout(timer)
  ++readingId
  ++listingId
})
defineExpose({ handleBack, isEditing: () => dirty.value, hasUnsavedChanges: () => dirty.value, savePendingChanges: save, discardPendingChanges: discard })
</script>

<style src="../styles/library-reader.css"></style>

<style scoped>
.library-notes { display: flex; flex: 1; flex-direction: column; min-height: 0; container: notes-workspace / inline-size; }
.notes-workspace { flex: 1; height: auto; }
.notes-workspace--list-hidden { grid-template-columns: minmax(0, 1fr); }
.notes-workspace--list-hidden.wiki-view--with-toc { grid-template-columns: minmax(0, 1fr) var(--library-reader-toc, 196px); }
.library-notes--focus {
  position: fixed;
  inset: max(var(--titlebar-offset, 0px), var(--window-corner-height, 0px)) 0 var(--shell-bottom-inset, 0px);
  width: auto;
  height: auto;
  max-width: none;
  max-height: none;
  margin: 0;
  border: 0;
  padding: var(--space-3);
  background: var(--theme-main-solid);
  color: var(--theme-main-text);
}
.notes-rail-head, .notes-group-head, .notes-controls {
  display: flex;
  align-items: center;
  gap: var(--space-1);
}
.notes-rail-head .wiki-filter, .notes-group-head .wiki-rail-group-head { flex: 1; min-width: 0; }
.notes-rail-head .wiki-head-btn { align-self: stretch; height: auto; }
.notes-group-head .notes-new-note { height: 24px; border-color: transparent; }
.notes-root-list { list-style: none; padding: 0; margin: 0; }
.notes-controls { margin-inline-start: auto; flex-shrink: 0; }
.notes-controls .library-button { min-height: 26px; }
.notes-unsaved { font-size: 11.5px; white-space: nowrap; color: color-mix(in srgb, var(--text) 65%, transparent); }
.notes-fallback-title { margin: 0 0 var(--space-1); font-size: 19.6px; line-height: 1.2; font-weight: 650; overflow-wrap: anywhere; }
.notes-document :deep(.doc-editor) { width: min(100%, 78ch); max-width: none; margin-inline: auto; }
.notes-document :deep(.doc-editor--live) { width: 100%; }
.notes-document :deep(.markdown-body mark) {
  padding-inline: 2px;
  border-bottom: 2px solid var(--library-selection-edge);
  border-radius: var(--radius-sm);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: var(--library-selection-fill);
  color: inherit;
}
.notes-reader-empty { display: flex; min-height: 100%; justify-content: center; text-align: center; }
.notes-relations-body .library-row { width: 100%; text-align: left; overflow-wrap: anywhere; }
.notes-relations h3 { display: flex; align-items: center; gap: var(--space-2); margin: var(--space-2) 0 var(--space-1); font-size: .8rem; }
.notes-relations details { margin-top: var(--space-2); }
.notes-relations summary { cursor: pointer; }

@container notes-workspace (max-width: 1100px) {
  /* user:“开了右侧目录后为什么没有像wiki一样让位？”+(显示文档目录时沿用 Wiki 的独立右栏，分屏时缩窄右栏)。 */
  .notes-workspace { --library-reader-rail: 200px; --library-reader-toc: min(196px, 38%); }
  .notes-workspace.wiki-view--with-toc:has(> .notes-relations) { grid-template-columns: var(--library-reader-rail) minmax(0, 1fr); }
  .notes-workspace--list-hidden.wiki-view--with-toc:has(> .notes-relations) { grid-template-columns: minmax(0, 1fr); }
  .notes-relations {
    position: absolute;
    inset: var(--library-reader-header-height) 0 auto auto;
    z-index: var(--z-edge-trigger);
    width: min(196px, 50%);
    max-height: calc(100% - var(--library-reader-header-height) - var(--space-4));
  }
}
@container notes-workspace (max-width: 840px) {
  .notes-workspace { --library-reader-rail: clamp(8.5rem, 27%, 12.5rem); }
  .notes-document { padding: var(--space-3) var(--space-3) var(--space-5); }
  .notes-document-head { padding-inline: var(--space-2); }
}
@container notes-workspace (max-width: 580px) {
  .notes-workspace { --library-reader-rail: 0px; }
  .notes-list { position: absolute; inset: 0 auto 0 0; z-index: var(--z-popover); width: min(268px, 84%); background: var(--theme-main-solid); box-shadow: var(--shadow-md); }
  .notes-scrim { display: block; position: absolute; inset: 0; z-index: var(--z-edge-trigger); background: color-mix(in srgb, var(--theme-backdrop-text) 20%, transparent); }
  .notes-workspace:not(.notes-workspace--list-hidden) .wiki-main { grid-column: 2; }
}
@container notes-workspace (max-width: 350px) {
  .notes-unsaved { display: none; }
}
</style>
