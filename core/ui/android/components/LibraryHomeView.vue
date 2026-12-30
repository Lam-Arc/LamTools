<template>
  <div class="library-surface full-area-view library-home" :class="{ 'library-home--mobile': platform === 'mobile' }" :data-file-library-view="mobileFilePage ? '' : undefined" data-ui-id="library.root">
    <!-- user:“同时收敛一下套系”+(资料分区用共享筛选样式，保留原有切换和草稿保护)。 -->
    <Teleport v-if="!mobileFilePage" defer to="#full-area-band-actions" :disabled="!bandActions">
      <div class="library-bar" :class="{ 'library-bar--inline': !bandActions }">
        <div class="library-nav sunday-action-group" role="group" :aria-label="t('资料库导航')">
          <button type="button" class="library-return" data-full-area-back :aria-label="t('返回')" :title="t('返回')"
            @click="handleBack() || emit('back')"><ArrowLeft :size="18" aria-hidden="true" /></button>
          <div class="library-sections sunday-page-tabs" role="tablist" :aria-label="t('资料库分区')" data-library-sections @keydown="onManualTabGroupKeydown">
            <button
              v-for="item in sections"
              :key="item.id"
              type="button"
              role="tab"
              :aria-selected="section === item.id"
              :tabindex="section === item.id ? 0 : -1"
              :class="{ active: section === item.id }"
              :data-library-section="item.id"
              @click="selectSection(item.id)"
            >{{ item.label }}</button>
          </div>
          <UiSelect class="library-compact" :model-value="section" :aria-label="t('资料库分区')" :menu-min-width="144"
            :options="sections.map(item => ({ value: item.id, label: item.label }))"
            @update:model-value="selectSection($event as SectionId)" />
        </div>
        <div v-if="section === 'local'" ref="toolsTarget" class="library-local-tools" />
      </div>
    </Teleport>

    <MaterialsView
      v-if="section === 'materials'"
      data-library-materials
      :hide-heading="platform === 'mobile'"
      :use-project-file-sharing="platform === 'mobile'"
      :project-id="projectId ?? null"
      :transport="transport"
      :request-rpc="requestRpc"
      :work-root="workRoot"
      :artifact-signal="artifactSignal"
      :upload-files="uploadFiles"
      :projects="projects"
      :open-project-file="openProjectFile"
    />
    <!-- user:“全盘文件自动可搜索，不需要手动导入”+(本机文件与项目资料并列：搜索、浏览、预览、收藏共用一份文件身份)。 -->
    <DeviceFiles v-else-if="mobileFilePage" ref="sectionRef" :client="mobileFileClient" :active-peer="mobileFilePeer" :invoke="invokeFileHost" @back="selectSection('materials')" />
    <LocalFilesView
      ref="sectionRef"
      :tools-target="toolsTarget"
      v-else-if="section === 'local'"
      :request-rpc="requestRpc"
      :transport="transport"
      :requested-file="localFile"
      :project-root="projectRoot"
      :can-edit-file="Boolean(openProjectFile)"
      @edit-note="openNoteFile"
      @edit-file="editLocalFile"
    />
    <LibraryNotesView
      v-else-if="section === 'notes'"
      ref="sectionRef"
      :request-rpc="requestRpc"
      :requested-file="noteFile"
      :note-agent-available="Boolean(onNoteAgent)"
      :refresh-signal="refreshSignal"
      @note-agent="onNoteAgent?.($event)"
      @open-note="noteFile = $event"
      @open-file="openLocalFile"
    />
    <MemoryView
      v-else-if="section === 'memory'"
      ref="sectionRef"
      :root-label="t('记忆')"
      :request-rpc="requestRpc"
      :client="client"
      :platform="platform"
      :band-actions="bandActions"
      @back="emit('back')"
      @heading="onChildHeading"
    />
    <PlanLibraryView
      v-else-if="section === 'plans'"
      ref="sectionRef"
      :root-label="t('方案')"
      :platform="platform"
      :client="client"
      :project-id="projectId"
      :projects="projects"
      :refresh-signal="refreshSignal"
      :band-actions="bandActions"
      :import-plan-file="importPlanFile"
      @back="emit('back')"
      @start-plan="emit('start-plan', $event)"
      @plan-action="emit('plan-action', $event)"
      @heading="onChildHeading"
    />
    <WikiView
      v-else-if="section === 'wiki'"
      ref="sectionRef"
      :request-rpc="requestRpc"
      @heading="onChildHeading"
    />
    <CoreSplitFileTree
      v-if="filesVisited"
      v-show="section === 'files'"
      class="library-project-files"
      :root="workRoot ?? ''"
      :transport="transport"
      :list-files="listFiles"
      @open="openFile"
    />
    <CoreConfirmDialog :open="Boolean(pending)" :title="t('保存修改？')" :error="error" :loading="saving"
      :confirm-label="t('保存并继续')" :discard-label="t('放弃修改')"
      @confirm="save" @discard="discard" @cancel="cancel" />
  </div>
</template>

<script setup lang="ts">
import UiSelect from '@/components/UiSelect.vue'
import { ArrowLeft } from 'lucide-vue-next'
import CoreSplitFileTree from '@/components/CoreSplitFileTree.vue'
import type { SplitFileEntry } from '@/split/native'
import CoreConfirmDialog from './CoreConfirmDialog.vue'
import { usePageDraftNavigation } from '@/composables/usePageDraftNavigation'
import { t } from '@/i18n/index.ts'
import '@/styles/section-heading.css'
// user:“确保视觉、功能和交互不退化”+(先移动标签焦点，激活仍经过现有草稿保护)。
import { onManualTabGroupKeydown } from '@/composables/radioGroupKeyboard.ts'

import { computed, onMounted, ref, watch } from 'vue'
import type { CoreProjectClient } from '@/projects/client.ts'
import type { LamToolsTransport } from '@/transport/index.ts'
// user:“该修修”+(Wiki 分区使用真实组件，避免未注册标签导致空白)。
import WikiView from '@/components/WikiView.vue'
import MaterialsView from '@/components/MaterialsView.vue'
import LocalFilesView from '@/components/LocalFilesView.vue'
import DeviceFiles from '@/file-library/DeviceFiles.vue'
import { fileLibraryClient } from '@/file-library/client'
import LibraryNotesView from '@/components/LibraryNotesView.vue'
import MemoryView from '@/components/MemoryView.vue'
import PlanLibraryView from '@/components/PlanLibraryView.vue'
import type { PlanAction, PlanLaunchSource } from '@/components/PlanLibraryView.vue'
import { fileLocationKey, parentFileLocation } from '@/helpers/fileLocation'
import type { CoreProject } from '@/projects/types'
import type { NoteAgentLaunch } from '@/app/noteAgentLaunch'

const props = defineProps<{
  /** The switchable project client (desktop HTTP or the phone's standalone bridge). */
  client: CoreProjectClient
  /** The project every section reads. */
  projectId?: string | null
  /** The project work root — the materials tier needs it. */
  workRoot?: string | null
  /** Transport + RPC for the artifact catalog. */
  transport?: LamToolsTransport
  /** Durable RPC bridge — the artifact catalog and memory both read through it. */
  requestRpc: (method: string, params?: Record<string, unknown>) => Promise<Record<string, unknown>>
  /** Last workbench event; artifact-bearing events trigger a quiet refresh. */
  artifactSignal?: unknown
  /** 上传文件到资料库的当前层（选文件与传字节都由宿主负责）。 */
  uploadFiles?: (folder: string) => Promise<void>
  /** 从现有文件导入方案（桌面给路径，其它环境给内容）。 */
  importPlanFile?: () => Promise<{ path?: string; name?: string; text?: string } | null>
  /** Bumped by the host when a turn finishes — the cue to rescan. */
  refreshSignal?: number
  /** Desktop sends actions into the header band; phones render them in place. */
  bandActions?: boolean
  /** Phones have no memory RPC, so that section explains instead of pretending. */
  platform?: string
  openProjectFile?: (path: string, scope: { workRoot: string; projectId?: string }) => void | Promise<void>
  listFiles?: (root: string, path: string) => Promise<SplitFileEntry[]>
  onNoteAgent?: (note: NoteAgentLaunch) => void | Promise<void>
}>()

const emit = defineEmits<{
  back: []
  'start-plan': [source: PlanLaunchSource]
  'plan-action': [payload: PlanLaunchSource & { action: PlanAction }]
  /** 顶部条标题跟随分区与分区内的子页。 */
  heading: [payload: { title: string; subtitle: string }]
}>()

type SectionId = 'files' | 'materials' | 'local' | 'notes' | 'memory' | 'plans' | 'wiki'
const SECTIONS: Array<{ id: SectionId; label: string }> = [
  { id: 'materials', get label() { return t("资料") } },
  { id: 'local', get label() { return t(props.platform === 'mobile' ? '文件' : '本机文件') } },
  { id: 'files', get label() { return t('项目文件') } },
  { id: 'notes', get label() { return t('笔记') } },
  { id: 'memory', get label() { return t("记忆") } },
  { id: 'plans', get label() { return t("方案") } },
  { id: 'wiki', get label() { return t("Wiki") } },
]

const section = ref<SectionId>('materials')
const mobileFilePage = computed(() => props.platform === 'mobile' && section.value === 'local')
const mobileFilePeer = ref('')
const invokeFileHost = async (command: string, args?: Record<string, unknown>): Promise<unknown> =>
  (await import('@tauri-apps/api/core')).invoke(command, args)
const mobileFileClient = fileLibraryClient(invokeFileHost, 'mobile')
let deviceRead = 0
watch(section, async value => {
  const read = ++deviceRead
  if (value !== 'local' || props.platform !== 'mobile') { mobileFilePeer.value = ''; return }
  try {
    const status = await invokeFileHost('p2p_status') as { connected?: boolean; peer?: string }
    if (read === deviceRead && section.value === 'local' && status.connected && status.peer) mobileFilePeer.value = status.peer
  } catch { /* Local project file management does not require a PC. */ }
})
/** 全部项目（id/name）：资料、记忆、方案都用它跨项目展示，项目只是文件位置。 */
const projects = ref<Array<Pick<CoreProject, 'id' | 'name' | 'workRoot'>>>([])
// user:“合并吧，左栏可以有一个快捷入口直接导航到项目目录”+(项目位置来自项目本身，未打开会话时也能进入)。
const projectRoot = computed(() => projects.value.find(project => project.id === props.projectId)?.workRoot || '')
async function loadProjects(): Promise<void> {
  try {
    projects.value = (await props.client.list()).map(({ id, name, workRoot }) => ({ id, name, workRoot }))
  } catch {
    projects.value = []
  }
}
onMounted(() => { void loadProjects() })
const filesVisited = ref(false)
const toolsTarget = ref<HTMLElement | null>(null)
const sections = computed(() => SECTIONS.filter(item => {
  if (item.id === 'files') return Boolean(props.openProjectFile && props.platform !== 'mobile')
  if (item.id === 'notes') return props.platform !== 'mobile'
  return true
}))
const localFile = ref('')
const noteFile = ref('')
const childHeading = ref<{ title: string; subtitle: string } | null>(null)
const sectionRef = ref<{ handleBack?: () => boolean; isEditing?: () => boolean; hasUnsavedChanges?: () => boolean; savePendingChanges?: () => Promise<boolean>; discardPendingChanges?: () => void } | null>(null)
const { pending, saving, error, request: requestNavigation, save, discard, cancel } = usePageDraftNavigation(() => sectionRef.value)

/** 正在写的草稿不该被一次分区切换吞掉：编辑中先不让切走。 */
function selectSection(next: SectionId, prepare?: () => void): void {
  if (section.value === next) { prepare?.(); return }
  requestNavigation(() => {
    prepare?.()
    if (next === 'files') filesVisited.value = true
    section.value = next
    childHeading.value = null
  })
}

// user:“吃掉Obsidian 和 everything 以及文件资源管理器它们的能力”+(笔记附件在本机文件预览，Markdown 原件能直接进入笔记编辑器)。
function openNoteFile(path: string): void {
  selectSection('notes', () => { noteFile.value = path })
}

function openLocalFile(path: string): void {
  selectSection('local', () => { localFile.value = path })
}

// user:“文件预览/编辑什么的你一起完善一下”+(普通文本沿用工作区编辑器及其保存保护)。
function editLocalFile(path: string): void {
  const root = fileLocationKey(projectRoot.value)
  if (root && fileLocationKey(path).startsWith(root.endsWith('/') ? root : root + '/')) {
    void props.openProjectFile?.(path, { workRoot: projectRoot.value, projectId: props.projectId ?? undefined })
    return
  }
  const directory = parentFileLocation(path)
  if (directory) void props.openProjectFile?.(path, { workRoot: directory })
}

function openFile(path: string) {
  if (props.workRoot) void props.openProjectFile?.(path, { workRoot: props.workRoot, projectId: props.projectId ?? undefined })
}

watch(() => props.projectId, () => {
  if (!sectionRef.value?.isEditing?.()) {
    section.value = 'materials'
    childHeading.value = null
  }
  // 项目可能新建/改名：重新取一次清单，资料与方案的项目筛选才能跟上。
  void loadProjects()
})

function onChildHeading(payload: { title: string; subtitle: string }): void {
  childHeading.value = payload
}

/** 顶栏动作条与标题都归当前分区；标题再统一挂到「资料库」下面。 */
const heading = computed<{ title: string; subtitle: string }>(() => {
  if (section.value === 'materials') {
    return { get title() { return t("资料库 › 资料") }, get subtitle() { return t("项目里进出的文件 — 用户上传、中间产物与最终产物。") } }
  }
  if (section.value === 'local') {
    return { get title() { return t("资料库 › 本机文件") }, get subtitle() { return t("搜索整台电脑、浏览目录、预览并管理本机文件与资产。") } }
  }
  const label = SECTIONS.find(item => item.id === section.value)?.label ?? ''
  const child = childHeading.value
  if (!child) return { title: t("资料库 › {0}", { 0: label }), subtitle: '' }
  return { title: t("资料库 › {0}", { 0: child.title }), subtitle: child.subtitle }
})
watch(heading, (value) => emit('heading', { ...value }), { immediate: true })

/* ---- 返回层级：分区内先回上一层，都不在了才退出整版 ---- */
function handleBack(): boolean {
  return sectionRef.value?.handleBack?.() ?? false
}
// user:“内置文本编辑器”+(分屏关闭资料库时也要保护正在编辑的记忆与方案)。
defineExpose({ handleBack, requestNavigation, hasUnsavedChanges: () => sectionRef.value?.hasUnsavedChanges?.() || false, savePendingChanges: () => sectionRef.value?.savePendingChanges?.() ?? Promise.resolve(true), discardPendingChanges: () => sectionRef.value?.discardPendingChanges?.() })
</script>

<style scoped>
.library-project-files { flex: 1 1 auto; min-height: 0; }
/* Keep desktop and split headers on one line; only the tabs scroll. */
.library-bar, .library-nav, .library-local-tools {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}
.library-bar { flex: 1; container: library-bar / inline-size; color: var(--theme-main-text); }
.library-bar--inline { flex: none; margin-bottom: 12px; }
.library-local-tools { flex: 1; }
.library-bar .library-nav {
  flex: 0 1 auto;
  max-width: 43%;
  gap: 2px;
  padding: 3px;
  border-radius: 999px;
  corner-shape: var(--sunday-g2-corner, superellipse(2));
}
.library-bar .library-nav:only-child { max-width: 100%; }
.library-nav .library-return {
  flex: none;
  display: grid;
  place-items: center;
  height: 34px;
  width: 34px;
  border-radius: 50%;
  corner-shape: round;
  color: var(--theme-main-text);
  background: transparent;
}
.library-nav .library-return:hover { background: color-mix(in srgb, currentColor 7%, transparent); }
.library-bar .library-nav .library-sections {
  margin: 0;
  padding: 0;
  border: 0;
  min-width: 0;
  flex: 1 1 auto;
  flex-wrap: nowrap;
  overflow-x: auto;
  scrollbar-width: none;
  gap: 2px;
}
.library-nav .library-sections > button { flex: none; height: 34px; white-space: nowrap; border-radius: 999px; corner-shape: var(--sunday-g2-corner, superellipse(2)); }
.library-nav button:focus-visible { outline: 1px solid currentColor; outline-offset: -3px; }
.library-nav .library-compact { display: none; }
@container library-bar (max-width: 880px) {
  .library-bar .library-nav { flex: none; max-width: 110px; }
  .library-nav .library-return { width: 28px; }
  .library-nav .library-sections { display: none; }
  .library-nav .library-compact {
    display: block;
    width: 74px;
    --ui-select-arrow-size: 5px;
    --ui-select-arrow-inset: 8px;
    --ui-select-arrow-gap: 3px;
  }
  .library-compact :deep(.ui-select-trigger) {
    height: 34px;
    color: var(--theme-raised-face, var(--theme-main-solid));
    background: var(--theme-main-text);
    border: none;
    border-radius: 999px;
    corner-shape: var(--sunday-g2-corner, superellipse(2));
    font-size: 12px;
    padding-left: 7px;
  }
  .library-compact :deep(.ui-select-trigger span) { margin: 0; font: inherit; color: inherit; }
}
</style>

<style scoped>
.library-home[data-file-library-view] { overflow: hidden; padding-block: 0; }
.library-home--mobile .library-sections > button { min-height: 44px; }
</style>
