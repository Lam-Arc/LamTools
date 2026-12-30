<script setup lang="ts">
import UiSelect from '@/components/UiSelect.vue'
import SundayStatus from '@/components/SundayStatus.vue'
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { ArrowDownToLine, ArrowUpFromLine, ArrowLeft, ClipboardPaste, Copy, Ellipsis, FileText, Folder, FolderOpen, ListChecks, PencilLine, RotateCcw, RotateCw, Save, Search, Share2, SlidersHorizontal, Star, Tag, Trash2, X  } from 'lucide-vue-next'
import CoreConfirmDialog from '@/components/CoreConfirmDialog.vue'
import DocumentEditor from '@/components/DocumentEditor.vue'
import { projectCopyReceipts, type FileOwner, type FileProject, type ProjectActionResult, type ProjectFileEntry, type ProjectFileRef, type ProjectRename, type ProjectText, type fileLibraryClient } from './client'
import type { ProjectVisit } from './recently-viewed'

type FileClient = ReturnType<typeof fileLibraryClient>
const props = defineProps<{
  client: FileClient
  peer?: string
  initialProjectId?: string | null
  fixedOwner?: FileOwner
  fixedProject?: FileProject
  initialVisit?: ProjectVisit
  pickMode?: 'send' | 'download'
  externalBusy?: boolean
  transferSelection?: (items: { file: ProjectFileRef; entry: ProjectFileEntry }[]) => Promise<string[]>
}>()
const emit = defineEmits<{ back: []; visited: [visit: ProjectVisit]; renamed: [rename: ProjectRename] }>()
const source = ref<'local' | 'paired'>('local')
const projectId = ref('')
const projectByOwner = new Map<string, string>()
const projects = ref<FileProject[]>([])
const directory = ref('')
const entries = ref<ProjectFileEntry[]>([])
const current = shallowRef<{ ref: ProjectFileRef; original: ProjectText }>()
const draft = ref('')
const busy = ref(false)
const error = ref('')
const message = ref('')
let generation = 0

const owner = computed<FileOwner>(() => props.fixedOwner ?? (source.value === 'paired'
  ? { kind: 'paired', peer: props.peer || '' } : { kind: 'local' }))
const ownerKey = computed(() => owner.value.kind === 'paired' ? owner.value.peer : 'local')
const dirty = computed(() => Boolean(current.value && draft.value !== current.value.original.content))
const parent = computed(() => directory.value.split('/').slice(0, -1).join('/'))
const folderName = computed(() => directory.value
  ? directory.value.split('/').at(-1) || ''
  : projects.value.find(project => project.id === projectId.value)?.name || '')
const childPath = (name: string) => directory.value ? directory.value + '/' + name : name
const reason = (cause: unknown) => cause instanceof Error ? cause.message : String(cause)

async function loadProjects() {
  const run = ++generation
  if (dirty.value) return
  projects.value = []
  projectId.value = ''
  directory.value = ''
  entries.value = []
  current.value = undefined
  message.value = ''
  error.value = ''
  busy.value = true
  try {
    const key = ownerKey.value
    const options = props.fixedProject ? [props.fixedProject] : await props.client.projects(owner.value)
    if (run !== generation || key !== ownerKey.value) return
    projects.value = options
    const preferred = [projectByOwner.get(key), props.initialProjectId, options.length === 1 ? options[0].id : '']
      .find(id => id && options.some(option => option.id === id))
    if (preferred) {
      projectId.value = preferred
      const initial = props.initialVisit
      if (!initial) {
        void list('')
      } else if (initial.folder) {
        void list(initial.path, true)
      } else {
        // Open the original via our normal directory + reader, not a second preview implementation.
        const parts = initial.path.split('/')
        const name = parts.pop()
        if (await list(parts.join('/'))) {
          const entry = entries.value.find(row => row.type === 'file' && row.name === name)
          if (entry) await openFile(entry)
          else error.value = '这份文件已不在原位置。'
        }
      }
    }
  } catch (cause) {
    if (run === generation) error.value = reason(cause)
  } finally { if (run === generation) busy.value = false }
}

async function list(path: string, record = false): Promise<boolean> {
  if (dirty.value || !projectId.value) return false
  const run = ++generation
  const ref: ProjectFileRef = { owner: owner.value, projectId: projectId.value, path }
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    const rows = await props.client.list(ref)
    if (run !== generation) return false
    entries.value = rows
    directory.value = path
    current.value = undefined
    draft.value = ''
    textFilter.value = ''
    if (record) emit('visited', { path, folder: true, name: folderName.value })
    return true
  } catch (cause) {
    if (run === generation) error.value = reason(cause)
    return false
  } finally { if (run === generation) busy.value = false }
}

function onProject() {
  current.value = undefined
  entries.value = []
  directory.value = ''
  if (projectId.value) {
    projectByOwner.set(ownerKey.value, projectId.value)
    moreOpen.value = false
    void list('')
  }
}

async function openFile(entry: ProjectFileEntry) {
  if (busy.value || props.externalBusy || dirty.value || !projectId.value) return
  if (entry.type === 'directory') { await list(childPath(entry.name), true); return }
  if (props.pickMode) {
    return
  }
  if (entry.size > 1024 * 1024) {
    error.value = '此处只编辑 1 MiB 内的文本文件；其他文件请在原件设备打开。'
    return
  }
  const run = ++generation
  const ref: ProjectFileRef = { owner: owner.value, projectId: projectId.value, path: childPath(entry.name) }
  error.value = ''
  message.value = ''
  busy.value = true
  try {
    const original = await props.client.read(ref)
    if (run !== generation) return
    current.value = { ref, original }
    draft.value = original.content
    emit('visited', { path: ref.path, name: entry.name, folder: false })
  } catch (cause) { if (run === generation) error.value = reason(cause) }
  finally { if (run === generation) busy.value = false }
}

async function save() {
  const file = current.value
  if (!file || !dirty.value || busy.value) return
  const submitted = draft.value
  if (new TextEncoder().encode(submitted).byteLength > 1024 * 1024) {
    error.value = '编辑后的正文超过 1 MiB；草稿还在，未发送。'
    return
  }
  const run = generation
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    const original = await props.client.write(file.ref, submitted, file.original.revision)
    if (run !== generation || current.value !== file) return
    current.value = { ref: file.ref, original }
    if (draft.value === submitted) draft.value = original.content
    message.value = '已保存到原件设备'
  } catch (cause) {
    if (run === generation) error.value = reason(cause) + '。草稿还在。'
  } finally { if (run === generation) busy.value = false }
}

function discard() {
  if (busy.value || !current.value) return
  draft.value = current.value.original.content
  error.value = ''
}

const filtersOpen = ref(false)
const moreOpen = ref(false)
const textFilter = ref('')
const kindFilter = ref<'all' | 'file' | 'directory'>('all')
const selected = ref<string[]>([])
const selecting = ref(false)
const actionName = ref<'tag' | 'delete' | 'rename' | ''>('')
const renameName = ref('')
const renameError = ref('')
const tag = ref('')
const clipboard = shallowRef<{ owner: FileOwner; projectId: string; paths: string[]; retryDirectory?: string; unconfirmed?: string[] }>()
const shareIds = new Map<string, string>()
let press: ReturnType<typeof setTimeout> | undefined
let startX = 0, startY = 0
let suppressClick = false

const suggestions = computed(() => {
  const query = textFilter.value.trim().toLocaleLowerCase()
  if (!query) return []
  return [...new Set(entries.value.map(item => item.name))]
    .filter(name => name.toLocaleLowerCase().includes(query) && name !== textFilter.value)
    .slice(0, 5)
})
const visible = computed(() => entries.value.filter(item =>
  (kindFilter.value === 'all' || item.type === kindFilter.value)
  && item.name.toLocaleLowerCase().includes(textFilter.value.trim().toLocaleLowerCase())
))
const clipboardHere = computed(() => clipboard.value && clipboard.value.projectId === projectId.value
  && JSON.stringify(clipboard.value.owner) === JSON.stringify(owner.value))
const canPaste = computed(() => clipboardHere.value && Boolean(clipboard.value?.paths.length)
  && (clipboard.value?.retryDirectory === undefined || clipboard.value.retryDirectory === directory.value))

const renameSelection = computed<ProjectFileRef | undefined>(() => !props.pickMode && selecting.value && selected.value.length === 1 && projectId.value
  ? { owner: owner.value, projectId: projectId.value, path: selected.value[0] } : undefined)
const renameCapability = shallowRef<{ ref: ProjectFileRef; version: string }>()
watch(renameSelection, async (value, _last, onCleanup) => {
  renameCapability.value = undefined
  if (!value) return
  let current = true
  onCleanup(() => { current = false })
  try {
    const version = await props.client.renameVersion(value)
    if (current && version) renameCapability.value = { ref: value, version }
  } catch {
    // An older paired Core or an unsupported item must not offer a fake operation.
  }
}, { flush: 'sync' })
const renameTarget = shallowRef<{ ref: ProjectFileRef; version: string }>()
const oldRenameName = computed(() => renameTarget.value?.ref.path.split('/').at(-1) ?? '')
function startRename() {
  if (busy.value || !renameCapability.value || selected.value.length !== 1) return
  renameTarget.value = renameCapability.value
  renameName.value = oldRenameName.value
  error.value = ''
  renameError.value = ''
  actionName.value = 'rename'
}
async function confirmRename() {
  const target = renameTarget.value
  if (busy.value || !target || actionName.value !== 'rename' || !renameName.value.trim() ||
      renameName.value === oldRenameName.value) return
  busy.value = true
  renameError.value = ''
  message.value = ''
  try {
    const confirmed = await props.client.rename(target.ref, renameName.value, target.version)
    // Retarget existing references, but this operation is not a file browse.
    if (clipboardHere.value && clipboard.value) {
      clipboard.value = { ...clipboard.value, paths: clipboard.value.paths.map(path => path === confirmed.from ? confirmed.path : path) }
    }
    emit('renamed', confirmed)
    actionName.value = ''
    renameTarget.value = undefined
    selected.value = [confirmed.path]
    const refreshed = await list(directory.value)
    message.value = confirmed.warning || (refreshed ? '已重命名' : '原件已重命名，请刷新当前目录')
  } catch (cause) { renameError.value = reason(cause) }
  finally { busy.value = false }
}
function closeRename() {
  actionName.value = ''
  renameTarget.value = undefined
  renameError.value = ''
}

function isSelectedEntry(entry?: ProjectFileEntry): boolean {
  return Boolean(entry?.type === 'file' && selected.value.includes(childPath(entry.name)))
}
function leaveSelection() { selecting.value = false; selected.value = [] }
function toggleMulti() {
  if (busy.value || props.externalBusy) return
  if (selecting.value) leaveSelection()
  else { selecting.value = true; filtersOpen.value = false; moreOpen.value = false }
}
function toggleFile(path: string) {
  if (busy.value || props.externalBusy) return
  if (selected.value.includes(path)) selected.value = selected.value.filter(value => value !== path)
  else if (selected.value.length < 100) selected.value = [...selected.value, path]
}
function onPress(event: PointerEvent, entry: ProjectFileEntry) {
  suppressClick = false
  if (props.externalBusy || entry.type !== 'file' || busy.value || event.button !== 0) return
  startX = event.clientX
  startY = event.clientY
  stopPress()
  press = setTimeout(() => {
    selecting.value = true
    suppressClick = true
    if (!selected.value.includes(childPath(entry.name))) toggleFile(childPath(entry.name))
  }, 500)
}
function onPointerMove(event: PointerEvent) {
  if (Math.abs(event.clientX - startX) + Math.abs(event.clientY - startY) > 12) stopPress()
}
function stopPress() { if (press !== undefined) clearTimeout(press); press = undefined }
function activate(entry: ProjectFileEntry) {
  if (busy.value || props.externalBusy) return
  if (suppressClick) { suppressClick = false; return }
  if ((selecting.value || props.pickMode) && entry.type === 'file') {
    if (!selecting.value) toggleMulti()
    toggleFile(childPath(entry.name))
    return
  }
  if (selecting.value) leaveSelection()
  void openFile(entry)
}

async function pasteSelection() {
  const snapshot = clipboard.value
  if (!snapshot || busy.value || !canPaste.value) return
  const target = directory.value
  const run = generation
  const root = projects.value.find(project => project.id === snapshot.projectId)?.work_root
  busy.value = true
  error.value = ''
  message.value = ''
  let result: ProjectActionResult | undefined, failure = ''
  try {
    try {
      result = await props.client.action(snapshot.owner, snapshot.projectId, { action: 'copy', paths: snapshot.paths, directory: target })
    } catch (cause) { failure = reason(cause) }
    if (clipboard.value !== snapshot) return
    // Refresh once: an existing partial target is not safe to copy again.
    // If the view changed meanwhile, still retire confirmed receipts on the
    // original clipboard, but don't use the new device's listing as evidence.
    const shouldRefresh = clipboardHere.value && directory.value === target && generation === run
    const refreshed = shouldRefresh && await list(target)
    if (clipboard.value !== snapshot) return
    const here = clipboardHere.value && directory.value === target
    const { confirmed, retry, uncertain } = projectCopyReceipts(snapshot.paths, root, target, result, refreshed && here ? entries.value : undefined)
    const unconfirmed = [...(snapshot.unconfirmed || []), ...uncertain]
    clipboard.value = retry.length || unconfirmed.length ? { ...snapshot, paths: retry, retryDirectory: target, unconfirmed } : undefined
    if (!here) return
    const status = `已复制 ${confirmed.length} 项` + (retry.length ? `，${retry.length} 项未复制，可继续粘贴` : '')
      + (uncertain.length ? `，${uncertain.length} 项未确认` : '')
    if (failure || !refreshed) error.value = [status, failure, !refreshed ? error.value : ''].filter(Boolean).join('；')
    else message.value = status
  } finally { if (generation === run) busy.value = false }
}

async function applyAction(action: 'favorite' | 'tag' | 'delete') {
  if (busy.value || !projectId.value) return
  const snapshot = { owner: owner.value, projectId: projectId.value, paths: [...selected.value] }
  if (!snapshot.paths.length) return
  if (action === 'delete' && actionName.value !== 'delete') return
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    const result = await props.client.action(snapshot.owner, snapshot.projectId, {
      action, paths: snapshot.paths, tag: tag.value,
      confirm: action === 'delete',
    })
    actionName.value = ''
    const status = '完成 ' + result.ok + ' 项' + (result.failed ? '，失败 ' + result.failed + ' 项' : '')
    if (result.ok) {
      leaveSelection()
      await list(directory.value)
    }
    message.value = status
  } catch (cause) { error.value = reason(cause) }
  finally { busy.value = false }
}

function copySelection() {
  if (!selected.value.length) return
  clipboard.value = { owner: owner.value, projectId: projectId.value, paths: [...selected.value] }
  leaveSelection()
  message.value = '已复制选择。打开同一项目的另一个文件夹后粘贴。'
}

async function transferSelected() {
  if (!props.pickMode || !props.transferSelection || busy.value || props.externalBusy || !selected.value.length) return
  const run = generation
  const snapshot = entries.value.filter(entry => entry.type === 'file' && selected.value.includes(childPath(entry.name)))
    .map(entry => ({ file: { owner: owner.value, projectId: projectId.value, path: childPath(entry.name) }, entry }))
  if (!snapshot.length) return
  busy.value = true
  error.value = ''
  try {
    const completed = await props.transferSelection(snapshot)
    if (run !== generation) return
    selected.value = selected.value.filter(path => !completed.includes(path))
    if (!selected.value.length) leaveSelection()
  } catch (cause) {
    if (run === generation) error.value = reason(cause)
  } finally { if (run === generation) busy.value = false }
}

async function shareSelection() {
  if (busy.value || !props.peer || !selected.value.length) return
  const peer = props.peer
  const snapshot = { owner: owner.value, projectId: projectId.value, paths: [...selected.value] }
  busy.value = true
  error.value = ''
  message.value = ''
  let complete = 0
  try {
    for (const path of snapshot.paths) {
      const key = JSON.stringify([peer, snapshot.owner, snapshot.projectId, path])
      const id = shareIds.get(key) || crypto.randomUUID().replaceAll('-', '')
      shareIds.set(key, id)
      await props.client.share({ owner: snapshot.owner, projectId: snapshot.projectId, path }, peer, id)
      shareIds.delete(key)
      selected.value = selected.value.filter(selectedPath => selectedPath !== path)
      complete++
    }
    message.value = '已分享 ' + complete + ' 项。收件不会自动入库。'
    leaveSelection()
  } catch (cause) {
    error.value = (complete ? '已完成 ' + complete + ' 项；' : '') + reason(cause)
  } finally { busy.value = false }
}

function goBack() {
  if (props.externalBusy) return true
  if (dirty.value || busy.value) { error.value = dirty.value ? '请先保存或放弃草稿。' : '请等待当前文件操作完成。'; return true }
  if (moreOpen.value || filtersOpen.value) { moreOpen.value = filtersOpen.value = false; return true }
  if (selecting.value) { leaveSelection(); return true }
  if (current.value) { void list(directory.value); return true }
  if (directory.value) { void list(parent.value); return true }
  return false
}

onBeforeUnmount(() => { generation++; stopPress() })

watch([source, () => props.fixedProject?.id, () => props.fixedOwner], () => void loadProjects(), { immediate: true })
defineExpose({ hasUnsavedChanges: () => dirty.value, isBusy: () => busy.value && Boolean(current.value), handleBack: goBack, isEditing: () => Boolean(current.value), savePendingChanges: async () => { await save(); return !dirty.value }, discardPendingChanges: discard })
</script>

<template>
  <section aria-label="项目文件" class="file-library-project">
    <header class="file-library-project__bar">
      <button class="file-library-project__back file-library-project__control sunday-action" type="button" aria-label="返回" @click="goBack() || emit('back')">
        <ArrowLeft :size="22" aria-hidden="true" />
      </button>
      <span class="file-library-project__folder-name" :title="directory || folderName">{{ folderName }}</span>
      <div class="file-library-project__capsule sunday-action-group" role="group" aria-label="文件操作">
        <button class="file-library-project__control" type="button" :aria-expanded="filtersOpen"
          @click="filtersOpen = !filtersOpen; moreOpen = false">
          <SlidersHorizontal :size="22" aria-hidden="true" />
          <span>筛选</span>
        </button>
        <button class="file-library-project__control" type="button" :aria-pressed="selecting"
          :aria-label="selecting ? '退出多选' : '多选'" :disabled="!projectId || Boolean(current) || busy || externalBusy" @click="toggleMulti">
          <X v-if="selecting" :size="22" aria-hidden="true" />
          <ListChecks v-else :size="22" aria-hidden="true" />
          <span v-if="!selecting">多选</span>
        </button>
        <button v-if="!pickMode" class="file-library-project__control" type="button" aria-label="更多" :aria-expanded="moreOpen"
          @click="moreOpen = !moreOpen; filtersOpen = false">
          <Ellipsis :size="22" aria-hidden="true" />
        </button>
      </div>
    </header>
    <div v-if="filtersOpen" class="file-library-project__popup" role="group" aria-label="文件类型">
      <button v-for="item in [{ id: 'all', name: '全部' }, { id: 'file', name: '文件' }, { id: 'directory', name: '文件夹' }] as const"
        :key="item.id" type="button" :aria-pressed="kindFilter === item.id"
        @click="kindFilter = item.id; filtersOpen = false">{{ item.name }}</button>
    </div>
    <div v-if="moreOpen" class="file-library-project__popup file-library-project__location" role="group" aria-label="文件位置">
      <label v-if="!fixedOwner">原件设备
        <UiSelect :model-value="source" :options="[{ value: 'local', label: '此设备' }, ...(peer ? [{ value: 'paired', label: '已配对的电脑' }] : [])]"
          :disabled="busy || dirty" aria-label="原件设备" :menu-min-width="160"
          @update:model-value="source = $event === 'paired' ? 'paired' : 'local'; leaveSelection()" />
      </label>
      <label v-if="!fixedProject">项目
        <UiSelect data-file-library-project :model-value="projectId" :disabled="busy || dirty" aria-label="项目"
          :options="[{ value: '', label: '请选择项目' }, ...projects.map(project => ({ value: project.id, label: project.name }))]"
          :search-placeholder="projects.length > 8 ? '搜索项目' : undefined" :menu-min-width="160"
          @update:model-value="projectId = $event; leaveSelection(); onProject()" />
      </label>
      <button class="file-library-project__control" type="button" :disabled="busy || dirty"
        @click="projectId ? list(directory) : loadProjects(); moreOpen = false">
        <RotateCw :size="20" aria-hidden="true" />
        <span>刷新</span>
      </button>
    </div>
    <main class="file-library-project__list">
      <p v-if="error" role="alert"><SundayStatus kind="error">{{ error }}</SundayStatus></p>
      <p v-else-if="message" role="status"><SundayStatus kind="notice">{{ message }}</SundayStatus></p>
      <p v-if="clipboardHere && clipboard?.unconfirmed?.length" role="alert"><SundayStatus kind="error">复制结果未确认：{{ clipboard.unconfirmed.join('、') }}。请先核对目标目录「{{ clipboard.retryDirectory || '项目根目录' }}」，确认未复制后再选中相应文件。</SundayStatus></p>
      <p v-if="clipboardHere && clipboard?.paths.length && clipboard.retryDirectory !== undefined && clipboard.retryDirectory !== directory" role="status">还有 {{ clipboard.paths.length }} 项未复制，请返回目标目录继续粘贴。</p>
      <p v-if="busy" role="status"><SundayStatus kind="loading">正在处理…</SundayStatus></p>
      <div v-if="current" class="file-library-project__editor">
        <DocumentEditor id-prefix="file-library-editor" :title="current.ref.path" v-model="draft" />
        <div class="file-library-project__editor-actions">
          <button class="btn btn--primary file-library-project__control" type="button" :disabled="!dirty || busy" @click="save">
            <Save :size="21" aria-hidden="true" />
            <span>保存到原件设备</span>
          </button>
          <button v-if="dirty" class="btn btn--ghost file-library-project__control sunday-action" type="button" :disabled="busy" @click="discard">
            <RotateCcw :size="21" aria-hidden="true" />
            <span>放弃本次修改</span>
          </button>
        </div>
      </div>
      <ul v-else-if="projectId && visible.length">
        <li v-for="(entry, index) in visible" :key="entry.name">
          <button class="file-library-project__row" type="button" :disabled="busy || externalBusy"
            :class="{
              'file-library-project__row--selectable': selecting && entry.type === 'file',
              'file-library-project__row--joins-before': selecting && isSelectedEntry(entry) && isSelectedEntry(visible[index - 1]),
              'file-library-project__row--joins-after': selecting && isSelectedEntry(entry) && isSelectedEntry(visible[index + 1]),
              'file-library-project__row--before-selected': selecting && !isSelectedEntry(entry) && isSelectedEntry(visible[index + 1]),
            }"
            :aria-pressed="selecting && entry.type === 'file' ? isSelectedEntry(entry) : undefined"
            @pointerdown="onPress($event, entry)" @pointermove="onPointerMove" @pointerup="stopPress"
            @pointercancel="stopPress" @pointerleave="stopPress" @contextmenu.prevent
            @click="activate(entry)">
            <Folder v-if="entry.type === 'directory'" class="file-library-project__type-icon file-library-project__type-icon--folder"
              :size="24" aria-hidden="true" />
            <FileText v-else class="file-library-project__type-icon" :size="24" aria-hidden="true" />
            <span class="file-library-project__entry-name" :title="entry.name">{{ entry.name }}</span>
            <span v-if="selecting && entry.type === 'file'" class="file-library-project__mark" aria-hidden="true">
              <i v-if="isSelectedEntry(entry)" />
            </span>
          </button>
        </li>
      </ul>
      <p v-else-if="projectId && !busy && !error"><SundayStatus kind="empty">没有符合条件的文件。</SundayStatus></p>
      <button v-else-if="!current && !busy && !moreOpen" class="file-library-project__choose btn btn--ghost file-library-project__control sunday-action"
        type="button" @click="moreOpen = true; filtersOpen = false">
        <FolderOpen :size="22" aria-hidden="true" />
        <span>选择文件位置</span>
      </button>
    </main>
    <footer v-if="projectId && !current" class="file-library-project__dock">
      <div v-if="selecting" class="file-library-project__actions sunday-action-group"
        :class="{ 'file-library-project__actions--rename': renameCapability, 'file-library-project__actions--transfer': pickMode }" role="group" aria-label="多选操作">
        <span class="file-library-project__count" role="status">{{ selected.length }} 项</span>
        <template v-if="pickMode">
          <button class="file-library-project__control" type="button" :disabled="!selected.length || busy || externalBusy"
            @click="transferSelected">
            <ArrowUpFromLine v-if="pickMode === 'send'" :size="24" aria-hidden="true" />
            <ArrowDownToLine v-else :size="24" aria-hidden="true" />
            <span>{{ pickMode === 'send' ? '上传' : '下载' }} {{ selected.length }} 项</span>
          </button>
        </template>
        <template v-else>
        <button class="file-library-project__control" type="button" :disabled="!peer || !selected.length || busy" @click="shareSelection">
          <Share2 :size="24" aria-hidden="true" />
          <span>分享</span>
        </button>
        <button class="file-library-project__control" type="button" :disabled="!selected.length || busy" @click="applyAction('favorite')">
          <Star :size="24" aria-hidden="true" />
          <span>收藏</span>
        </button>
        <button class="file-library-project__control" type="button" :disabled="!selected.length || busy" @click="tag = ''; actionName = 'tag'">
          <Tag :size="24" aria-hidden="true" />
          <span>标签</span>
        </button>
        <button class="file-library-project__control" type="button" :disabled="!selected.length || busy" @click="copySelection">
          <Copy :size="24" aria-hidden="true" />
          <span>复制</span>
        </button>
        <button v-if="renameCapability" class="file-library-project__control" type="button"
          :disabled="busy" @click="startRename">
          <PencilLine :size="24" aria-hidden="true" />
          <span>重命名</span>
        </button>
        <button class="file-library-project__control file-library-project__danger" type="button"
          :disabled="!selected.length || busy" @click="actionName = 'delete'">
          <Trash2 :size="24" aria-hidden="true" />
          <span>删除</span>
        </button>
        </template>
      </div>
      <div v-else class="file-library-project__search sunday-action-group">
        <Search :size="21" aria-hidden="true" />
        <input v-model="textFilter" type="search" placeholder="搜索当前文件夹" aria-label="搜索当前文件夹" />
        <button v-if="canPaste" class="file-library-project__control" type="button" :disabled="busy" @click="pasteSelection">
          <ClipboardPaste :size="20" aria-hidden="true" />
          <span>粘贴</span>
        </button>
        <ul v-if="suggestions.length" class="file-library-project__suggestions" aria-label="关键字候选">
          <li v-for="name in suggestions" :key="name"><button type="button" @click="textFilter = name">{{ name }}</button></li>
        </ul>
      </div>
    </footer>
    <CoreConfirmDialog :open="actionName === 'rename'" title="重命名" :detail="'原件保留在当前文件夹。'"
      input input-feedback v-model:input-value="renameName" input-placeholder="新的文件名（含扩展名）"
      :loading="busy" :error="renameError" :confirm-disabled="!renameName.trim() || renameName === oldRenameName"
      confirm-label="重命名" @confirm="confirmRename" @cancel="closeRename" />
    <CoreConfirmDialog :open="actionName === 'delete'" title="确认删除所选文件？"
      :detail="'将永久删除 ' + selected.length + ' 个原件，不能撤销。'" :loading="busy" :error="error"
      confirm-label="确认删除" @confirm="applyAction('delete')" @cancel="actionName = ''; error = ''" />
    <CoreConfirmDialog :open="actionName === 'tag'" title="添加标签" input v-model:input-value="tag"
      input-placeholder="输入标签" :loading="busy" :error="error" :confirm-disabled="!tag.trim()"
      confirm-label="添加" @confirm="applyAction('tag')" @cancel="actionName = ''; error = ''" />
  </section>
</template>

<style scoped>
.file-library-project {
  --file-library-row-height: 55px;
  --file-library-type-icon-size: 24px;
  --file-library-check-size: 19px;
  /* Use the mobile Question choice palette (CoreQuestionGroup.vue). */
  --file-library-choice-text: var(--theme-main-text, currentColor);
  --file-library-choice-hairline: color-mix(in srgb, var(--file-library-choice-text) 10%, transparent);
  position: relative; display: flex; flex: 1 1 auto; flex-direction: column;
  gap: var(--space-2, 8px); min-height: 0; min-width: 0;
  padding: var(--space-2, 8px) clamp(14px, 3.6vw, 26px) 0;
}
.file-library-project__bar {
  position: relative; z-index: 3; flex: 0 0 auto; display: grid; align-items: center;
  grid-template-columns: auto minmax(0, 1fr) auto;
  gap: clamp(5px, 2vw, 12px); padding: var(--space-2, 8px) 0;
}
.file-library-project__folder-name {
  min-width: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis;
  text-align: center; font-size: clamp(15px, 3.8vw, 18px); font-weight: 600; line-height: 1.3;
}
.file-library-project__bar button, .file-library-project__popup button,
.file-library-project__dock button, .file-library-project__row {
  cursor: pointer; color: inherit; font: inherit;
}
.file-library-project__back, .file-library-project__capsule, .file-library-project__search,
.file-library-project__actions, .file-library-project__popup {
  background: var(--theme-main-background, var(--panel)); border: 1px solid var(--theme-main-border, var(--line));
}
.file-library-project__popup { box-shadow: 0 4px 14px rgb(0 0 0 / .09); }
.file-library-project__control {
  display: flex; flex-direction: column; align-items: center; justify-content: center;
  gap: 4px; min-width: 44px; padding: 5px 4px;
}
.file-library-project__control > span {
  font-size: 11px; font-weight: 500; line-height: 1.15; white-space: nowrap;
  color: color-mix(in srgb, currentColor 75%, transparent);
}
.file-library-project__back { border-radius: 50%; width: 56px; height: 56px; flex: none; }
.file-library-project__capsule {
  display: flex; align-items: stretch; min-height: 56px; border-radius: 28px; padding-inline: 4px;
}
.file-library-project__capsule > button { min-width: clamp(44px, 13vw, 56px); }
.file-library-project__capsule > button, .file-library-project__actions > button,
.file-library-project__popup button, .file-library-project__search button {
  background: transparent; border: 0; border-radius: 18px;
}
.file-library-project__capsule > button[aria-pressed="true"] { position: relative; isolation: isolate; }
.file-library-project__capsule > button[aria-pressed="true"]::before {
  content: ""; position: absolute; z-index: -1; inset: 50% auto auto 50%; transform: translate(-50%, -50%);
  width: 44px; height: 44px; border-radius: 50%; pointer-events: none;
  background: color-mix(in srgb, currentColor 9%, transparent);
}
.file-library-project__row[aria-pressed="true"] {
  background: color-mix(in srgb, var(--file-library-choice-text) 5.5%, transparent);
  color: var(--file-library-choice-text);
  border-radius: calc(var(--file-library-row-height) / 2);
}
.file-library-project__row[aria-pressed="true"]::before {
  content: ""; position: absolute; inset: 0; border-radius: inherit;
  border: 1px solid var(--file-library-choice-hairline); pointer-events: none;
}
.file-library-project__row[aria-pressed="true"].file-library-project__row--joins-before::before { border-block-start-color: transparent; }
.file-library-project__row[aria-pressed="true"].file-library-project__row--joins-after::before { border-block-end-color: transparent; }
.file-library-project__row[aria-pressed="true"].file-library-project__row--joins-before {
  border-start-start-radius: 0; border-start-end-radius: 0;
}
.file-library-project__row[aria-pressed="true"].file-library-project__row--joins-after {
  border-end-start-radius: 0; border-end-end-radius: 0;
}
.file-library-project__popup button:not(.file-library-project__control),
.file-library-project__suggestions button { min-height: 44px; padding: 0 11px; }
.file-library-project__popup {
  position: absolute; z-index: 4; inset-inline-end: clamp(14px, 3.6vw, 26px); top: 78px;
  max-width: calc(100% - 24px); border-radius: 14px; padding: 4px;
}
.file-library-project__location {
  display: grid; gap: var(--space-2, 8px); width: min(235px, 70vw); padding: var(--space-3, 12px); --ui-select-layer: var(--z-toast, 800);
}
.file-library-project__location label { display: grid; gap: var(--space-1, 4px); min-width: 0; }
.file-library-project__location :deep(.ui-select-trigger) { width: 100%; min-height: 42px; font: inherit; }
.file-library-project__location > button { justify-self: end; }
.file-library-project__list { min-width: 0; min-height: 0; flex: 1 1 auto; overflow: auto; }
.file-library-project__choose, .file-library-project__editor-actions > button { min-height: 54px; padding-inline: 12px; }
.file-library-project__editor-actions { display: flex; flex-wrap: wrap; gap: var(--space-2, 8px); }
.file-library-project ul { margin: 0; padding: 0; list-style: none; }
.file-library-project__row {
  position: relative; width: 100%; display: grid;
  grid-template-columns: var(--file-library-type-icon-size) minmax(0, 1fr); align-items: center;
  gap: 10px; background: transparent; border: 0; min-height: var(--file-library-row-height);
  padding-block: 7px; padding-inline-start: calc((var(--file-library-row-height) - var(--file-library-type-icon-size)) / 2);
  text-align: start; font-size: 18px; line-height: 1.3; touch-action: pan-y;
}
/* Anchor the icon to the left end-cap; account for the two Lucide outlines' ink weight. */
.file-library-project__type-icon { translate: -.13px -.05px; }
.file-library-project__type-icon--folder { translate: .47px -.16px; }
.file-library-project__entry-name { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.file-library-project__list li:not(:last-child) > .file-library-project__row::after {
  content: ""; position: absolute; inset-inline: 24px; bottom: 0; height: 1px;
  background: var(--theme-main-border, var(--line)); pointer-events: none;
}
.file-library-project__list li:not(:last-child) > .file-library-project__row:is(
  .file-library-project__row--before-selected,
  [aria-pressed="true"]:not(.file-library-project__row--joins-after)
)::after { content: none; }
.file-library-project__list li:not(:last-child) > .file-library-project__row--joins-after::after {
  background: var(--file-library-choice-hairline);
}
.file-library-project__row--selectable {
  grid-template-columns: var(--file-library-type-icon-size) minmax(0, 1fr) calc((var(--file-library-row-height) + var(--file-library-check-size)) / 2);
}
.file-library-project__mark {
  position: absolute; inset-block-start: 50%;
  /* Use the end-cap's radius to place this circle on the same centre. */
  inset-inline-end: calc((var(--file-library-row-height) - var(--file-library-check-size)) / 2);
  transform: translateY(-50%);
  display: grid; place-items: center; box-sizing: border-box;
  inline-size: var(--file-library-check-size); block-size: var(--file-library-check-size);
  border: 1.5px solid var(--file-library-choice-hairline); border-radius: 50%;
}
.file-library-project__row[aria-pressed="true"] .file-library-project__mark {
  border-color: var(--theme-control-solid, var(--file-library-choice-text));
  background: var(--theme-control-solid, var(--file-library-choice-text));
}
.file-library-project__mark > i {
  width: 6px; height: 6px; border-radius: 50%;
  background: var(--theme-control-text, var(--theme-main-background, #181817));
}
.file-library-project__editor { min-height: 250px; }
.file-library-project__dock { position: relative; z-index: 2; flex: 0 0 auto; padding: var(--space-2, 8px) 0; }
.file-library-project__search {
  position: relative; display: flex; align-items: center; gap: 10px;
  border-radius: 28px; padding: 0 16px; min-height: 56px;
}
.file-library-project__search > svg { flex: 0 0 auto; }
.file-library-project__search > input { background: transparent; border: 0; padding-block: 10px; flex: 1; min-width: 0; color: inherit; font: inherit; }
.file-library-project__search > input::placeholder { color: color-mix(in srgb, currentColor 66%, transparent); }
.file-library-project__search > .file-library-project__control { align-self: stretch; }
.file-library-project__suggestions {
  position: absolute; bottom: 100%; inset-inline: 0; border: 1px solid var(--theme-main-border, var(--line));
  border-radius: 14px; background: var(--theme-main-background, var(--panel));
}
.file-library-project__suggestions button { width: 100%; text-align: start; overflow-wrap: anywhere; }
.file-library-project__actions {
  display: grid; grid-template-columns: minmax(28px, auto) repeat(5, minmax(0, 1fr));
  align-items: stretch; gap: 2px; padding: 3px 8px; border-radius: 30px; min-height: 62px;
}
.file-library-project__actions--rename { grid-template-columns: minmax(28px, auto) repeat(6, minmax(0, 1fr)); }
.file-library-project__actions > button { min-width: 0; min-height: 54px; }
@media (max-width: 375px) {
  .file-library-project__actions--rename { grid-template-columns: repeat(6, minmax(0, 1fr)); }
  .file-library-project__actions--rename > .file-library-project__count {
    position: absolute; width: 1px; height: 1px; padding: 0; clip-path: inset(50%); overflow: hidden;
  }
}
.file-library-project__count {
  align-self: center; padding-inline: 5px; font-size: 11px; white-space: nowrap;
  color: color-mix(in srgb, currentColor 75%, transparent);
}
.file-library-project button.file-library-project__danger { color: #ff626e; color: var(--theme-danger, #ff626e); }
.file-library-project__danger > span { color: currentColor; }
.file-library-project button:disabled { opacity: .48; cursor: default; }
.file-library-project__actions--transfer { grid-template-columns: 44px minmax(0, 1fr) 44px; }
</style>
