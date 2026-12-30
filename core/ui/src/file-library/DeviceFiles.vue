<script setup lang="ts">
import SundayStatus from '@/components/SundayStatus.vue'
import { computed, onBeforeUnmount, reactive, shallowRef, onMounted } from 'vue'
import { ArrowLeft, ArrowDownToLine, ChevronRight, FileText, Folder, FolderKanban, FolderOpen, HardDrive, Monitor, Smartphone, Star  } from 'lucide-vue-next'
import { ensureRemote, readDevices } from '@/app/remoteSession'
import TransferPanel from '@/components/TransferPanel.vue'
import ProjectFiles from './ProjectFiles.vue'
import { isLocalPickedPath, localPickedFile } from './android-picker'
import { remoteFileTransferService, type RemoteLibraryEntry } from '@/remote-desktop/file-transfer'
import type { FileHostInvoke, FileOwner, FileProject, ProjectRename, TransferFileRef, ProjectFileEntry, fileLibraryClient } from './client'
import {
  loadRecentlyViewed, ownerHistoryKey, recentTargetFolder, recentTargetKey, recentTargetTitle, rememberRecentlyViewed, retargetRecentlyViewed,
  type ProjectVisit, type RecentFileTarget,
} from './recently-viewed'

type Card = 'local' | 'favorites' | 'projects' | 'downloads'
type Screen = 'devices' | 'hub' | Card | 'directory' | 'file' | 'project'
type Device = { name: string; owner: FileOwner }
type Row = RemoteLibraryEntry & { project?: FileProject }
type Frame = {
  kind: Screen; title: string; device?: Device; rows: Row[]; path?: string; file?: Row
  project?: FileProject; initialVisit?: ProjectVisit; busy: boolean; error: string; text?: string; note?: string
  hasMore?: boolean; offset?: number; visitOnOpen?: RecentFileTarget
}
const props = defineProps<{
  client: ReturnType<typeof fileLibraryClient>
  transfer?: { direction: 'send' | 'download'; peer: string; name: string; connect: (signal: AbortSignal) => Promise<void> }
  transferBusy?: boolean
  transferSelection?: (items: { file: TransferFileRef; entry: ProjectFileEntry }[]) => Promise<string[]>
  activePeer?: string
  invoke: FileHostInvoke
}>()
const emit = defineEmits<{ back: []; pickSystem: [] }>()
const projectView = shallowRef<InstanceType<typeof ProjectFiles>>()
const cards = [
  { key: 'local', label: '本地', icon: HardDrive },
  { key: 'favorites', label: '收藏', icon: Star },
  { key: 'projects', label: '项目', icon: FolderKanban },
  { key: 'downloads', label: '下载', icon: ArrowDownToLine },
] as const
const hostSelection = reactive(new Map<string, Row>())
const selectingHost = computed(() => props.transfer?.direction === 'download'
  && ['local', 'directory'].includes(frame.value.kind))
const pathPageSize = 240
const favoritePageSize = 100
const stack = reactive<Frame[]>([{ kind: 'devices', title: '文件', rows: [], busy: false, error: '' }])
const frame = computed(() => stack[stack.length - 1])
const history = reactive<Record<string, RecentFileTarget[]>>({})
const recent = computed(() => frame.value.device ? history[ownerHistoryKey(frame.value.device.owner)] ?? [] : [])
let pending: AbortController | undefined
const paired = computed<Device[]>(() => {
  const items = readDevices().filter(row => row.id).map(row => ({
    name: row.name?.trim() || '已配对的电脑',
    owner: { kind: 'paired' as const, peer: row.id },
  }))
  if (props.activePeer && !items.some(row => row.owner.peer === props.activePeer)) {
    items.push({ name: '已配对的电脑', owner: { kind: 'paired', peer: props.activePeer } })
  }
  return items
})
const devices = computed<Device[]>(() => [
  { name: '此设备', owner: { kind: 'local' } },
  ...paired.value,
])
const peerForTransfer = computed(() => frame.value.device?.owner.kind === 'paired'
  ? frame.value.device.owner.peer : props.activePeer)
const isLocalAndroid = computed(() => frame.value.device?.owner.kind === 'local')

function push(value: Pick<Frame, 'kind' | 'title'> & Partial<Frame>) {
  const page = reactive<Frame>({ rows: [], busy: false, error: '', ...value })
  stack.push(page)
  return page
}
function goBack(): boolean {
  if (frame.value.kind === 'project' && projectView.value?.handleBack()) return true
  if (props.transferBusy) return true
  if (stack.length <= 1) return false
  pending?.abort()
  stack.pop()
  return true
}
onBeforeUnmount(() => pending?.abort())
defineExpose({
  handleBack: goBack,
  hasUnsavedChanges: () => projectView.value?.hasUnsavedChanges() || false,
  isEditing: () => projectView.value?.isEditing() || false,
  savePendingChanges: () => projectView.value?.savePendingChanges() ?? Promise.resolve(true),
  discardPendingChanges: () => projectView.value?.discardPendingChanges(),
})

async function withPage(page: Frame, action: (signal: AbortSignal) => Promise<void>) {
  if (page.busy) return
  pending?.abort()
  const gate = new AbortController()
  pending = gate
  page.busy = true
  page.error = ''
  try {
    await action(gate.signal)
  } catch (error) {
    if (!gate.signal.aborted) page.error = error instanceof Error ? error.message : String(error)
  } finally {
    page.busy = false
    if (pending === gate) pending = undefined
  }
}
async function ownerReady(device: Device, signal: AbortSignal) {
  if (device.owner.kind === 'local') return
  if (props.transfer) { await props.transfer.connect(signal); return }
  const { peer } = device.owner
  // Return to the same authorised owner, never the last active device.
  const live = await props.invoke('p2p_status').catch(() => null) as { peer?: string; connected?: boolean } | null
  if (live?.connected && live.peer === peer) return
  if (await ensureRemote(7000, peer, signal) !== peer || signal.aborted)
    throw new Error('这台已配对设备当前不可用，请连接后重试。')
}
async function rpc<T>(device: Device, method: string, params?: Record<string, unknown>): Promise<T> {
  const reply = device.owner.kind === 'local'
    ? await props.invoke('core_rpc', { method, params })
    : await props.invoke('p2p_call', { method, params: params ?? {}, expectedPeer: device.owner.peer, timeoutMs: 15_000 })
  return reply as T
}
function fileRows(input: unknown, roots = false): Row[] {
  if (!Array.isArray(input)) return []
  return input.flatMap(raw => {
    const item = raw as { path?: unknown; name?: unknown; display_name?: unknown; size?: unknown; is_dir?: unknown; missing?: unknown }
    if (!item || item.missing || typeof item.path !== 'string' || !item.path || typeof item.name !== 'string') return []
    return [{
      path: item.path, name: (typeof item.display_name === 'string' && item.display_name.trim()) || item.name,
      size: typeof item.size === 'number' ? item.size : 0, folder: roots || item.is_dir === true,
    }]
  })
}
async function projectRows(device: Device): Promise<Row[]> {
  return (await props.client.projects(device.owner)).map(project => ({
    project, path: project.id, name: project.name, size: 0, folder: true,
  }))
}
async function roots(device: Device): Promise<Row[]> {
  const reply = await rpc<{ roots?: unknown }>(device, 'libraryfs.roots')
  if (!Array.isArray(reply?.roots)) throw new Error('没有收到这台设备的目录。')
  return fileRows(reply.roots, true)
}
async function readDirectory(page: Frame, device: Device, path: string, offset: number, signal: AbortSignal) {
  const reply = await rpc<{ entries?: unknown; truncated?: boolean; error?: string }>(
    device, 'libraryfs.browse', { path, sort: 'name', limit: pathPageSize, offset },
  )
  if (signal.aborted) return
  if (reply?.error) throw new Error(reply.error)
  if (!Array.isArray(reply?.entries)) throw new Error('没有收到文件列表。')
  page.rows = [...(offset ? page.rows : []), ...fileRows(reply.entries)]
  page.hasMore = reply.truncated === true
  page.offset = offset + reply.entries.length
}
async function readFavorites(page: Frame, device: Device, offset: number, signal: AbortSignal) {
  const reply = await rpc<{ assets?: unknown; has_more?: boolean; total?: number; error?: string | { message?: string } }>(
    device, 'libraryfs.asset.list', { favorite_only: true, ordered_asset_page: true, limit: favoritePageSize, offset },
  )
  if (signal.aborted) return
  if (reply?.error) throw new Error(typeof reply.error === 'string' ? reply.error : reply.error.message || '暂时读不到收藏。')
  if (!Array.isArray(reply?.assets)) throw new Error('没有收到收藏列表。')
  page.rows = [...(offset ? page.rows : []), ...fileRows(reply.assets)]
  page.offset = offset + reply.assets.length
  // Older bundled Cores return total instead of the ordered-page boolean.
  page.hasMore = reply.has_more ?? (reply.assets.length === favoritePageSize
    && (typeof reply.total !== 'number' || page.offset < reply.total))
}

onMounted(() => {
  if (!props.transfer) return
  const local = props.transfer.direction === 'send'
  const device: Device = { name: local ? '此设备' : props.transfer.name, owner: local ? { kind: 'local' } : { kind: 'paired', peer: props.transfer.peer } }
  stack.splice(0, stack.length, reactive({ kind: local ? 'projects' : 'local',
    title: local ? '本机项目' : device.name + ' · 文件', device, rows: [], busy: false, error: '' }))
  void refresh()
})

function enterDevice(device: Device) {
  const key = ownerHistoryKey(device.owner)
  history[key] ??= loadRecentlyViewed(device.owner)
  push({ kind: 'hub', title: device.name, device })
}
function remember(device: Device, target: RecentFileTarget) {
  const key = ownerHistoryKey(device.owner)
  history[key] = rememberRecentlyViewed(device.owner, history[key] ?? loadRecentlyViewed(device.owner), target)
}
function rememberOpen(page: Frame) {
  if (!page.device || !page.visitOnOpen || frame.value !== page) return
  remember(page.device, page.visitOnOpen)
  page.visitOnOpen = undefined
}
function rememberProject(page: Frame, visit: ProjectVisit) {
  if (frame.value !== page || page.kind !== 'project' || !page.project || !page.device) return
  remember(page.device, { kind: 'project', project: page.project, visit })
}
function retargetProjectHistory(page: Frame, rename: ProjectRename) {
  if (frame.value !== page || page.kind !== 'project' || !page.project || !page.device) return
  const owner = page.device.owner
  const key = ownerHistoryKey(owner)
  history[key] = retargetRecentlyViewed(owner, history[key] ?? loadRecentlyViewed(owner), page.project, rename)
}
function filesystemTarget(row: Row): RecentFileTarget {
  return { kind: 'filesystem', path: row.path, name: row.name, folder: row.folder, size: row.size }
}
function openProject(device: Device, project: FileProject, initialVisit?: ProjectVisit) {
  push({ kind: 'project', title: project.name, project, device,
    initialVisit: initialVisit ?? { path: '', name: project.name, folder: true } })
}
async function reopenRecent(target: RecentFileTarget) {
  if (target.kind === 'filesystem') { await openVisibleRow(target); return }
  const page = frame.value
  const device = page.device
  if (!device) return
  await withPage(page, async signal => {
    await ownerReady(device, signal)
    if (signal.aborted) return
    const project = (await props.client.projects(device.owner)).find(item => item.id === target.project.id)
    if (signal.aborted) return
    if (!project) throw new Error('原项目已不在这台设备上。')
    openProject(device, project, target.visit)
  })
}
function openCard(key: Card, label: string) {
  const device = frame.value.device
  if (!device) return
  const page = push({ kind: key, title: label, device })
  void refresh(page)
}
async function refresh(page = frame.value, more = false) {
  const device = page.device
  if (!device || page.kind === 'hub' || page.kind === 'devices') return
  if (page.kind === 'downloads' && device.owner.kind === 'local') return
  await withPage(page, async signal => {
    await ownerReady(device, signal)
    if (signal.aborted) return
    if (page.kind === 'projects') {
      const rows = await projectRows(device)
      if (!signal.aborted) page.rows = rows
    } else if (page.kind === 'local') {
      if (props.transfer?.direction === 'download') {
        const folders = await roots(device)
        if (!signal.aborted) page.rows = folders
        return
      }
      // The phone's Linux guest root is app infrastructure, not the user's Android file system.
      // Show its actual projects plus SAF; on a paired PC, keep the existing Library roots.
      const list = await projectRows(device)
      if (!signal.aborted) page.rows = list
      if (device.owner.kind === 'paired') {
        const folders = await roots(device)
        if (!signal.aborted) page.rows = [...list, ...folders]
      }
    } else if (page.kind === 'favorites') {
      await readFavorites(page, device, more ? page.offset ?? 0 : 0, signal)
    } else if (page.kind === 'downloads' || page.kind === 'directory') {
      const path = page.path ?? (await roots(device)).find(row => row.name === '下载')?.path
      if (!path) throw new Error('这台设备没有可访问的下载文件夹。')
      if (signal.aborted) return
      page.path = path
      await readDirectory(page, device, path, more ? page.offset ?? 0 : 0, signal)
      if (!signal.aborted) rememberOpen(page)
    } else if (page.kind === 'file' && page.file) {
      if (props.transfer?.direction === 'download') return
      const info = await rpc<{ text?: unknown; error?: string; kind?: string }>(device, 'libraryfs.preview', {
        path: page.file.path, max_chars: 200_000,
      })
      if (signal.aborted) return
      if (!info || typeof info !== 'object') throw new Error('没有收到文件预览。')
      if (info.error) throw new Error(info.error)
      page.text = typeof info.text === 'string' && info.text ? info.text : undefined
      page.note = page.text ? '' : '此页没有可显示的文本预览。'
      rememberOpen(page)
    }
  })
}
function openRow(row: Row) {
  const device = frame.value.device
  if (!device) return
  if (row.project) { openProject(device, row.project); return }
  const page = push({ kind: row.folder ? 'directory' : 'file', title: row.name, path: row.path, file: row, device,
    visitOnOpen: filesystemTarget(row) })
  void refresh(page)
}
async function chooseSystem(source: 'file' | 'downloads') {
  const page = frame.value
  if (page.device?.owner.kind !== 'local') return
  await withPage(page, async signal => {
    const answer = await props.invoke('pick_paths', { source, accept: '' })
    if (signal.aborted || !Array.isArray(answer) || !answer.length) return
    for (const path of answer) {
      if (typeof path !== 'string' || !isLocalPickedPath(path)) continue
      // This is a user-authorised SAF copy; the app does not treat it as a writable project original.
      const title = path.split('/').at(-1) || '所选文件'
      const row: Row = { path, name: title, size: 0, folder: false }
      if (!page.rows.some(item => item.path === path)) page.rows = [...page.rows, row]
    }
  })
}
async function openVisibleRow(row: Row) {
  if (selectingHost.value && !row.folder && !row.project) {
    if (hostSelection.has(row.path)) hostSelection.delete(row.path)
    else if (hostSelection.size < 100) hostSelection.set(row.path, row)
    return
  }
  const device = frame.value.device
  if (!device || device.owner.kind !== 'local' || !isLocalPickedPath(row.path)) return openRow(row)
  const page = push({ kind: 'file', title: row.name, file: row, device, visitOnOpen: filesystemTarget(row) })
  await withPage(page, async signal => {
    const file = await localPickedFile(row.path, row.name, 8 * 1024 ** 2, props.invoke)
    if (signal.aborted) return
    if (file.type.startsWith('text/') || file.type === 'application/json') {
      const text = await file.text()
      if (!signal.aborted) { page.text = text; rememberOpen(page) }
    } else {
      page.note = '已读取系统选择器提供的文件；此处只预览文本。'
    }
  })
}
async function downloadHostSelection() {
  const owner = frame.value.device?.owner
  if (!selectingHost.value || owner?.kind !== 'paired' || !hostSelection.size || props.transferBusy) return
  const rows = [...hostSelection.values()]
  const completed = await props.transferSelection?.(rows.map(row => ({
    file: { owner, source: 'host', path: row.path },
    entry: { name: row.name, type: 'file', size: row.size },
  })))
  for (const path of completed ?? []) hostSelection.delete(path)
}
async function downloadFromComputer(page: Frame) {
  const device = page.device
  if (device?.owner.kind !== 'paired' || !page.file) return
  const peer = device.owner.peer
  const file = page.file
  await withPage(page, async signal => {
    await ownerReady(device, signal)
    if (signal.aborted) return
    await remoteFileTransferService(peer).download(file)
    if (!signal.aborted) page.note = '已交给本机下载。'
  })
}
</script>

<template>
  <ProjectFiles v-if="frame.kind === 'project' && frame.project && frame.device" ref="projectView"
    :key="frame.project.id" :client="client" :peer="peerForTransfer" :fixed-project="frame.project"
    :fixed-owner="frame.device.owner" :initial-visit="frame.initialVisit"
    :pick-mode="transfer?.direction" :external-busy="transferBusy" :transfer-selection="transferSelection"
    @visited="rememberProject(frame, $event)" @renamed="retargetProjectHistory(frame, $event)" @back="goBack" />
  <section v-else class="device-files" aria-label="按设备浏览文件" data-device-files :data-screen="frame.kind">
    <header class="device-files__bar">
      <button class="device-files__back sunday-action" type="button" aria-label="返回" @click="goBack() || emit('back')">
        <ArrowLeft :size="22" aria-hidden="true" />
      </button>
      <span :title="frame.title">{{ frame.title }}</span>
    </header>

    <main class="device-files__body">
      <button v-if="transfer?.direction === 'download' && frame.kind === 'local'" class="device-files__extra sunday-action"
        type="button" :disabled="frame.busy || transferBusy" @click="openCard('projects', frame.device?.name + ' · 项目')">
        <FolderKanban :size="23" aria-hidden="true" /><span>项目</span>
      </button>
      <button v-if="transfer?.direction === 'send' && frame.kind === 'projects'" class="device-files__extra sunday-action"
        type="button" :disabled="transferBusy" @click="emit('pickSystem')">
        <FolderOpen :size="23" aria-hidden="true" /><span>从本机选择文件</span>
      </button>
      <div v-if="frame.kind === 'devices'" class="device-files__cards" role="group" aria-label="设备">
        <button v-for="device in devices" :key="device.owner.kind === 'paired' ? device.owner.peer : 'local'"
          class="device-files__card sunday-action" type="button" @click="enterDevice(device)">
          <Smartphone v-if="device.owner.kind === 'local'" :size="32" aria-hidden="true" />
          <Monitor v-else :size="32" aria-hidden="true" />
          <span>{{ device.name }}</span>
        </button>
      </div>
      <template v-else-if="frame.kind === 'hub'">
        <div class="device-files__cards" role="group" aria-label="文件入口">
          <button v-for="card in cards" :key="card.key" class="device-files__card sunday-action" type="button"
            :disabled="frame.busy" :data-device-card="card.key" @click="openCard(card.key, card.label)">
            <component :is="card.icon" :size="30" aria-hidden="true" />
            <span>{{ card.label }}</span>
          </button>
        </div>
        <section class="device-files__recent" aria-label="最近浏览">
          <h2>最近浏览</h2>
          <p v-if="frame.error" class="device-files__status" role="alert"><SundayStatus kind="error">{{ frame.error }}</SundayStatus></p>
          <ul v-if="recent.length" class="device-files__list">
            <li v-for="item in recent" :key="recentTargetKey(item)">
              <button class="device-files__row" type="button" :disabled="frame.busy" @click="reopenRecent(item)">
                <Folder v-if="recentTargetFolder(item)" :size="22" aria-hidden="true" />
                <FileText v-else :size="22" aria-hidden="true" />
                <span :title="recentTargetTitle(item)">{{ recentTargetTitle(item) }}</span>
                <ChevronRight :size="16" aria-hidden="true" />
              </button>
            </li>
          </ul>
          <p v-else-if="!frame.error" class="device-files__status"><SundayStatus kind="empty">还没有浏览记录。</SundayStatus></p>
        </section>
      </template>
      <template v-else>
        <p v-if="frame.error" class="device-files__status" role="alert"><SundayStatus kind="error">{{ frame.error }}</SundayStatus></p>
        <p v-if="frame.busy" class="device-files__status" role="status"><SundayStatus kind="loading">正在读取…</SundayStatus></p>
        <ul v-if="frame.rows.length" class="device-files__list" aria-label="文件列表">
          <li v-for="entry in frame.rows" :key="(entry.project ? 'project:' : 'file:') + entry.path">
            <button class="device-files__row" type="button"
              :class="{ 'device-files__row--selected': selectingHost && hostSelection.has(entry.path) }"
              :aria-pressed="selectingHost && !entry.folder ? hostSelection.has(entry.path) : undefined"
              :disabled="frame.busy || transferBusy" @click="openVisibleRow(entry)">
              <Folder v-if="entry.folder" :size="24" aria-hidden="true" />
              <FileText v-else :size="24" aria-hidden="true" />
              <span :title="entry.name">{{ entry.name }}</span>
              <ChevronRight v-if="entry.folder" :size="17" aria-hidden="true" />
            </button>
          </li>
        </ul>
        <button v-if="isLocalAndroid && (frame.kind === 'local' || frame.kind === 'downloads')"
          class="device-files__extra sunday-action" type="button" :disabled="frame.busy"
          @click="chooseSystem(frame.kind === 'downloads' ? 'downloads' : 'file')">
          <FolderOpen :size="23" aria-hidden="true" />
          <span>{{ frame.kind === 'downloads' ? '打开系统下载' : '从手机选择文件' }}</span>
        </button>
        <TransferPanel v-if="isLocalAndroid && frame.kind === 'downloads'" :invoke="invoke" mobile incoming-only />
        <template v-else-if="frame.kind === 'file'">
          <pre v-if="frame.text !== undefined" class="device-files__text">{{ frame.text }}</pre>
          <p v-if="frame.note" class="device-files__status"><SundayStatus kind="notice">{{ frame.note }}</SundayStatus></p>
          <button v-if="frame.device?.owner.kind === 'paired' && frame.file && frame.file.size <= 8 * 1024 ** 2" class="device-files__extra sunday-action"
            type="button" :disabled="frame.busy || transferBusy" @click="downloadFromComputer(frame)">
            <ArrowDownToLine :size="23" aria-hidden="true" /><span>下载到此设备</span>
          </button>
        </template>
        <p v-else-if="!frame.rows.length && !frame.busy && !frame.error && !(isLocalAndroid && frame.kind === 'local')"
          class="device-files__status"><SundayStatus kind="empty">{{ frame.kind === 'favorites' ? '这台设备还没有收藏。' : '这里还没有文件。' }}</SundayStatus></p>
        <button v-if="!frame.busy && (frame.hasMore || frame.error && frame.device)"
          class="device-files__extra sunday-action" type="button" @click="refresh(frame, Boolean(frame.hasMore))">
          {{ frame.hasMore ? '加载更多' : '重试' }}
        </button>
      </template>
    </main>
    <footer v-if="selectingHost && hostSelection.size" class="device-files__transfer-actions">
      <button class="device-files__extra sunday-action" type="button" :disabled="transferBusy"
        data-host-download @click="downloadHostSelection">
        <ArrowDownToLine :size="23" aria-hidden="true" /><span>下载 {{ hostSelection.size }} 项</span>
      </button>
    </footer>
  </section>
</template>

<style scoped>
.device-files {
  --file-device-border: color-mix(in srgb, var(--theme-main-text, currentColor) 14%, transparent);
  flex: 1 1 auto; min-height: 0; min-width: 0; display: flex; flex-direction: column;
  gap: var(--space-3, 12px); padding: var(--space-2, 8px) clamp(14px, 3.6vw, 26px) 0;
}
.device-files__row--selected {
  background: color-mix(in srgb, currentColor 10%, transparent);
  border-radius: 999px;
}
.device-files__transfer-actions {
  display: flex;
  justify-content: center;
  flex: 0 0 auto;
}
.device-files__bar {
  display: grid; grid-template-columns: 56px minmax(0, 1fr) 56px; align-items: center;
  gap: var(--space-2, 8px); flex: 0 0 auto; padding-block: var(--space-2, 8px);
}
.device-files__bar > span {
  overflow: hidden; white-space: nowrap; text-overflow: ellipsis; text-align: center;
  font-size: 18px; font-weight: 600; line-height: 1.3;
}
.device-files__back {
  display: grid; place-items: center; width: 56px; height: 56px; border-radius: 50%; corner-shape: round;
  color: inherit; background: var(--theme-main-background); border: 1px solid var(--file-device-border);
}
.device-files__body { min-height: 0; overflow-y: auto; flex: 1 1 auto; padding-bottom: var(--space-4, 16px); }
.device-files__cards {
  display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-3, 12px);
  max-width: 740px; margin-inline: auto;
}
.device-files__card {
  display: flex; flex-direction: column; align-items: flex-start; justify-content: space-between;
  min-height: clamp(118px, 31vw, 170px); padding: clamp(16px, 4.5vw, 28px);
  gap: 18px; color: inherit; border: 1px solid var(--file-device-border); border-radius: 24px; corner-shape: var(--sunday-g2-corner, superellipse(2)); background:
    color-mix(in srgb, var(--theme-main-text, currentColor) var(--alpha-subtle, 5%), transparent);
  font: inherit; font-size: 19px; font-weight: 600; text-align: start;
}
.device-files__card:hover, .device-files__row:hover, .device-files__extra:hover {
  background: color-mix(in srgb, currentColor var(--alpha-hover, 8%), transparent);
}
.device-files__card > span { max-width: 100%; overflow-wrap: anywhere; }
.device-files__recent {
  max-width: 740px; margin: clamp(20px, 5vh, 34px) auto 0;
}
.device-files__recent h2 { margin: 0 14px var(--space-2, 8px); font-size: 16px; font-weight: 650; }
.device-files__recent .device-files__row { font-size: 16px; }
.device-files__recent > .device-files__status { padding-inline: 14px; }
.device-files__list { list-style: none; margin: 0; padding: 0; }
.device-files__list li + li { border-top: 1px solid var(--file-device-border); }
.device-files__row {
  display: grid; grid-template-columns: 24px minmax(0, 1fr) 20px; align-items: center; gap: 10px;
  width: 100%; min-height: 55px; padding: 7px 14px; color: inherit; background: transparent; border: 0;
  font: inherit; font-size: 18px; text-align: start;
}
.device-files__row span { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.device-files__extra {
  display: inline-flex; align-items: center; gap: 10px; min-height: 48px;
  padding: 8px 14px; margin: var(--space-2, 8px) 0; border-radius: 18px; corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: transparent; border: 1px solid var(--file-device-border); color: inherit; font: inherit;
}
.device-files__status { margin: var(--space-3, 12px) 0; color: color-mix(in srgb, currentColor 75%, transparent); }
.device-files__status[role='alert'] { color: var(--theme-danger, #ff727a); }
.device-files__text { white-space: pre-wrap; overflow-wrap: anywhere; font-size: 15px; }
</style>
