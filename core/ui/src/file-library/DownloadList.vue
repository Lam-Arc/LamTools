<script setup lang="ts">
import { computed, onBeforeUnmount, reactive, ref, shallowRef, watch } from 'vue'
import { ArrowDownToLine, ArrowLeft, Ellipsis, FileImage, FileText, Folder, FolderKanban, ListChecks, Search, SlidersHorizontal, X } from 'lucide-vue-next'
import PreviewImageViewer from '@/preview/PreviewImageViewer.vue'
import type { RemoteLibraryEntry } from '@/remote-desktop/file-transfer'
import type { FileHostInvoke, FileOwner, FileProject, ProjectFileEntry, TransferFileRef } from './client'
import { previewMime, readPairedImage } from './paired-image-preview'

type Row = RemoteLibraryEntry & { project?: FileProject }
type Selection = { file: TransferFileRef; entry: ProjectFileEntry }
const props = defineProps<{
  owner: Extract<FileOwner, { kind: 'paired' }>
  title: string
  rows: Row[]
  screen: string
  depth: number
  projectId?: string
  busy: boolean
  error: string
  hasMore?: boolean
  transferBusy?: boolean
  invoke: FileHostInvoke
  connect: (signal: AbortSignal) => Promise<void>
  transferSelection?: (items: Selection[]) => Promise<string[]>
}>()
const emit = defineEmits<{ back: []; open: [row: Row]; projects: []; refresh: [more: boolean] }>()
const filters = { all: '全部', image: '图片', file: '文件', folder: '文件夹' }
const menu = ref<'filter' | 'more' | ''>('')
const filter = ref<keyof typeof filters>('all')
const keyword = ref('')
const searching = ref(false)
const list = ref<HTMLElement>()
const selecting = ref(false)
const chosen = reactive(new Map<string, Selection>())
const limit = 100
const warning = ref('')
const sending = ref(false)
const locked = computed(() => sending.value || props.transferBusy)
const visible = computed(() => {
  const query = keyword.value.trim().toLowerCase()
  return props.rows.filter(row => row.name.toLowerCase().includes(query) &&
    (filter.value === 'all' || (row.folder ? filter.value === 'folder'
      : filter.value === 'file' || Boolean(previewMime(row.path)))))
})
const suggestions = computed(() => searching.value && keyword.value.trim()
  ? visible.value.filter(row => row.name !== keyword.value).slice(0, 4) : [])
const files = computed(() => visible.value.filter(item => !item.folder))
const showProjects = computed(() => props.screen === 'local' && ['all', 'folder'].includes(filter.value)
  && '项目'.includes(keyword.value.trim()))

// One picker survives folder changes. Pin each selection to its original device AND project.
function key(row: Row) { return JSON.stringify([props.projectId ?? null, row.path]) }
function item(row: Row): Selection {
  const owner = props.owner
  const path = row.path
  return {
    file: props.projectId ? { owner, projectId: props.projectId, path } : { owner, source: 'host', path },
    entry: { name: row.name, type: 'file', size: row.size },
  }
}
function selected(row?: Row) { return !!row && !row.folder && chosen.has(key(row)) }
function toggleMulti() {
  menu.value = ''
  warning.value = ''
  selecting.value = !selecting.value
  chosen.clear()
}
function choose(row: Row) {
  selecting.value = true
  warning.value = ''
  const id = key(row)
  if (!chosen.delete(id)) {
    if (chosen.size >= limit) warning.value = '一次最多选择 100 个文件。'
    else chosen.set(id, item(row))
  }
}
function selectVisible() {
  menu.value = ''
  selecting.value = true
  warning.value = ''
  for (const row of files.value) {
    if (!selected(row)) choose(row)
    if (warning.value) break
  }
}
async function download() {
  if (locked.value || !props.transferSelection) return
  menu.value = ''
  const batch = preview.value ? [item(preview.value)] : [...chosen.values()]
  if (!batch.length) return
  sending.value = true
  warning.value = ''
  try {
    const completed = await props.transferSelection(batch)
    if (preview.value) {
      if (completed.length) closePreview()
      return
    }
    // transferMany stops at the first unsaved receipt. Paths alone can collide across projects.
    const keys = [...chosen.keys()]
    for (let i = 0; i < completed.length && completed[i] === batch[i]?.file.path; i++) chosen.delete(keys[i])
    if (!chosen.size) selecting.value = false
  } finally { sending.value = false }
}

const preview = shallowRef<Row>()
const imageUrl = ref('')
const previewError = ref('')
let request: AbortController | undefined
function closePreview() {
  request?.abort()
  request = undefined
  if (imageUrl.value) URL.revokeObjectURL(imageUrl.value)
  imageUrl.value = ''
  previewError.value = ''
  preview.value = undefined
}
async function openImage(row: Row) {
  closePreview()
  preview.value = row
  const file = item(row).file
  const gate = new AbortController()
  request = gate
  try {
    await props.connect(gate.signal)
    const blob = await readPairedImage(props.invoke, file, row.size, gate.signal)
    if (!gate.signal.aborted) imageUrl.value = URL.createObjectURL(blob)
  } catch (error) {
    if (!gate.signal.aborted) previewError.value = error instanceof Error ? error.message : '图片加载失败。'
  }
}

let hold: ReturnType<typeof setTimeout> | undefined
let longPress = ''
let startX = 0, startY = 0
function stopPress() { clearTimeout(hold); hold = undefined }
function press(e: PointerEvent, row: Row) {
  stopPress()
  longPress = ''
  if (e.button !== 0 || row.folder || selecting.value || locked.value || menu.value) return
  startX = e.clientX
  startY = e.clientY
  hold = setTimeout(() => {
    longPress = key(row)
    choose(row)
  }, 480)
}
function move(e: PointerEvent) {
  if (hold && Math.hypot(e.clientX - startX, e.clientY - startY) > 10) stopPress()
}
function activate(row: Row) {
  if (longPress === key(row)) { longPress = ''; return }
  if (menu.value) { menu.value = ''; return }
  if (row.folder) emit('open', row)
  else if (!selecting.value && previewMime(row.path)) void openImage(row)
  else choose(row)
}
function resetDirectory() {
  stopPress()
  closePreview()
  longPress = ''
  keyword.value = ''
  menu.value = ''
  filter.value = 'all'
  warning.value = ''
  if (list.value) list.value.scrollTop = 0
}
watch(() => props.depth, resetDirectory)
onBeforeUnmount(() => { stopPress(); closePreview() })
defineExpose({
  handleBack() {
    if (locked.value) return true
    if (preview.value) closePreview()
    else if (menu.value) menu.value = ''
    else if (selecting.value) toggleMulti()
    else if (keyword.value) keyword.value = ''
    else return false
    return true
  },
})
</script>

<template>
  <section class="file-library-project" data-device-files :data-screen="screen" aria-label="从电脑下载">
    <header class="file-library-project__bar">
      <button type="button" class="file-library-project__back file-library-project__control device-files__back sunday-action"
        aria-label="返回" :disabled="locked" @click="emit('back')"><ArrowLeft :size="22" aria-hidden="true" /></button>
      <span class="file-library-project__folder-name device-files__bar" :title="preview?.name ?? title">{{ preview?.name ?? title }}</span>
      <div v-if="!preview" class="file-library-project__capsule sunday-action-group" role="group" aria-label="文件操作">
        <button type="button" class="file-library-project__control" :disabled="locked" :aria-pressed="selecting"
          :aria-label="selecting ? '退出多选' : '多选'" @click="toggleMulti">
          <X v-if="selecting" :size="22" aria-hidden="true" />
          <ListChecks v-else :size="22" aria-hidden="true" />
          <span v-if="!selecting">多选</span>
        </button>
        <button type="button" class="file-library-project__control" aria-label="筛选" :disabled="locked"
          :aria-expanded="menu === 'filter'" :aria-pressed="filter !== 'all'" @click="menu = menu === 'filter' ? '' : 'filter'">
          <SlidersHorizontal :size="22" aria-hidden="true" /><span>{{ filter === 'all' ? '筛选' : filters[filter] }}</span>
        </button>
        <button type="button" class="file-library-project__control" aria-label="更多" :disabled="locked"
          :aria-expanded="menu === 'more'" @click="menu = menu === 'more' ? '' : 'more'">
          <Ellipsis :size="22" aria-hidden="true" />
        </button>
      </div>
    </header>
    <div v-if="menu === 'filter'" class="file-library-project__popup" role="group" aria-label="文件类型">
      <button v-for="(label, id) in filters" :key="id" type="button" :aria-pressed="filter === id"
        @click="filter = id; menu = ''">{{ label }}</button>
    </div>
    <div v-if="menu === 'more'" class="file-library-project__popup" role="group" aria-label="更多操作">
      <button type="button" :disabled="busy" @click="menu = ''; emit('refresh', false)">刷新</button>
      <button type="button" :disabled="busy || !files.length" @click="selectVisible">全选当前结果</button>
      <button v-if="chosen.size" type="button" @click="toggleMulti">清空选择</button>
    </div>
    <main v-show="!preview" ref="list" class="file-library-project__list" @click.self="menu = ''" @scroll="stopPress">
      <p v-if="error" role="alert">{{ error }}</p>
      <p v-else-if="busy" role="status">正在读取…</p>
      <ul aria-label="文件列表">
        <li v-if="showProjects">
          <button class="file-library-project__row device-files__extra" type="button" :disabled="busy || locked"
            @click="emit('projects')"><FolderKanban :size="24" aria-hidden="true" /><span>项目</span></button>
        </li>
        <li v-for="(row, index) in visible" :key="row.path">
          <button class="file-library-project__row device-files__row" type="button" :disabled="busy || locked"
            :class="{
              'file-library-project__row--selectable': selecting && !row.folder,
              'file-library-project__row--joins-before': selected(row) && selected(visible[index - 1]),
              'file-library-project__row--joins-after': selected(row) && selected(visible[index + 1]),
              'file-library-project__row--before-selected': !selected(row) && selected(visible[index + 1]),
            }" :aria-pressed="selecting && !row.folder ? selected(row) : undefined"
            @pointerdown="press($event, row)" @pointermove="move" @pointerup="stopPress"
            @pointercancel="stopPress" @pointerleave="stopPress" @contextmenu.prevent @click="activate(row)">
            <Folder v-if="row.folder" class="file-library-project__type-icon file-library-project__type-icon--folder" :size="24" aria-hidden="true" />
            <FileImage v-else-if="previewMime(row.path)" class="file-library-project__type-icon" :size="24" aria-hidden="true" />
            <FileText v-else class="file-library-project__type-icon" :size="24" aria-hidden="true" />
            <span class="file-library-project__entry-name" :title="row.name">{{ row.name }}</span>
            <span v-if="selecting && !row.folder" class="file-library-project__mark" aria-hidden="true"><i v-if="selected(row)" /></span>
          </button>
        </li>
      </ul>
      <p v-if="!visible.length && !showProjects && !busy && !error">没有符合条件的文件。</p>
      <button v-if="!busy && (error || hasMore)" class="file-library-project__choose sunday-action" type="button"
        :disabled="locked" @click="emit('refresh', Boolean(hasMore))">{{ error ? '重试' : '加载更多' }}</button>
    </main>
    <template v-if="preview">
      <PreviewImageViewer v-if="imageUrl" :src="imageUrl" :name="preview.name" />
      <div v-else class="preview-state">
        <template v-if="previewError">
          <p role="alert">{{ previewError }}</p>
          <button type="button" class="sunday-action" :disabled="locked" @click="openImage(preview)">重试</button>
        </template>
        <p v-else role="status">正在读取图片…</p>
      </div>
    </template>
    <footer class="file-library-project__dock">
      <p v-if="warning" role="status">{{ warning }}</p>
      <div v-if="selecting || preview" class="file-library-project__actions file-library-project__actions--transfer sunday-action-group"
        role="group" :aria-label="preview ? '图片操作' : '多选操作'">
        <span class="file-library-project__count" role="status">{{ preview ? '' : chosen.size + ' 项' }}</span>
        <button type="button" class="file-library-project__control" data-host-download
          :disabled="locked || (!preview && !chosen.size)" @click="download">
          <ArrowDownToLine :size="24" aria-hidden="true" />
          <span>{{ preview ? '下载原图' : chosen.size ? '下载 ' + chosen.size + ' 项' : '下载' }}</span>
        </button>
      </div>
      <div v-else class="file-library-project__search sunday-action-group">
        <Search :size="21" aria-hidden="true" />
        <input v-model="keyword" type="search" placeholder="搜索当前文件夹" aria-label="搜索当前文件夹"
          @focus="searching = true; menu = ''" @blur="searching = false" @keydown.enter="searching = false" @input="searching = true" />
        <ul v-if="suggestions.length" class="file-library-project__suggestions" aria-label="关键字候选">
          <li v-for="row in suggestions" :key="row.path">
            <button type="button" @mousedown.prevent @click="keyword = row.name; searching = false">{{ row.name }}</button>
          </li>
        </ul>
      </div>
    </footer>
  </section>
</template>

<style scoped src="./mobile-file-list.css"></style>
<style scoped>
.preview-state { flex: 1; display: grid; place-content: center; justify-items: center; text-align: center; }
.file-library-project__popup button[aria-pressed="true"] { background: color-mix(in srgb, currentColor 10%, transparent); }
.file-library-project__row { -webkit-touch-callout: none; user-select: none; }
.file-library-project__list > p, .file-library-project__dock > p { text-align: center; }
</style>
