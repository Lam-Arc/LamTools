<template>
  <div class="library-surface full-area-view library-home" :class="{ 'library-home--mobile': platform === 'mobile' }" data-ui-id="library.root"
    :data-section-nav="platform !== 'mobile' ? '' : undefined"
    :data-file-library-view="mobileFilePage ? '' : undefined">
    <!-- user:“你来做 UI 吧，以易用/美观为第一性，深度重做”+(工作区先展示标题，再选择资料、记忆和方案)。 -->
    <header v-if="platform === 'mobile' && !mobileFilePage" class="library-home__mobile-head">
      <h1>{{ t('工作区') }}</h1>
    </header>
    <!-- user:“采用更易用/直观的分类方式”+(桌面一级按文件、知识、方案分类，只展开当前分类的子页)。 -->
    <div v-if="!mobileFilePage" class="library-navigation">
      <div v-if="platform !== 'mobile'" class="library-sections library-categories sunday-page-tabs sunday-action-group"
        role="tablist" :aria-label="t('资料库分类')" data-library-categories @keydown="onManualTabGroupKeydown">
        <button v-for="category in categories" :key="category.id" type="button" role="tab"
          :data-library-category="category.id"
          :data-library-section="category.id === 'plans' ? 'plans' : undefined"
          :aria-selected="activeCategory.id === category.id"
          :tabindex="activeCategory.id === category.id ? 0 : -1"
          @click="selectCategory(category.id)"
        >{{ t(category.label) }}</button>
      </div>
      <div v-if="platform === 'mobile' || visibleSections.length > 1" class="library-sections sunday-page-tabs sunday-action-group"
        :class="{ 'library-subsections': platform !== 'mobile' }"
        role="tablist" :aria-label="platform === 'mobile' ? t('资料库分区') : t(activeCategory.label)"
        data-library-sections @keydown="onManualTabGroupKeydown">
        <button
          v-for="item in visibleSections"
          :key="item.id"
          type="button"
          role="tab"
          :aria-selected="section === item.id"
          :tabindex="section === item.id ? 0 : -1"
          :class="{ active: section === item.id }"
          :data-library-section="item.id"
          @click="selectSection(item.id)"
        >{{ platform !== 'mobile' && item.id === 'materials' ? t('项目资料') : item.label }}</button>
      </div>
    </div>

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
    <DeviceFiles v-else-if="mobileFilePage"
      ref="sectionRef" :client="mobileFileClient" :active-peer="mobileFilePeer" :invoke="invokeFileHost"
      @back="selectSection('materials')" />
    <LocalFilesView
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
    <CoreConfirmDialog :open="Boolean(pending)" :title="t('保存修改？')" :error="error" :loading="saving"
      :confirm-label="t('保存并继续')" :discard-label="t('放弃修改')"
      @confirm="save" @discard="discard" @cancel="cancel" />
  </div>
</template>

<script setup lang="ts">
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
  onNoteAgent?: (note: NoteAgentLaunch) => void | Promise<void>
}>()

const emit = defineEmits<{
  back: []
  'start-plan': [source: PlanLaunchSource]
  'plan-action': [payload: PlanLaunchSource & { action: PlanAction }]
  /** 顶部条标题跟随分区与分区内的子页。 */
  heading: [payload: { title: string; subtitle: string }]
}>()

type SectionId = 'materials' | 'local' | 'notes' | 'memory' | 'plans' | 'wiki'
type CategoryId = 'files' | 'knowledge' | 'plans'
const categories: Array<{ id: CategoryId; label: string; sections: SectionId[] }> = [
  { id: 'files', label: '文件', sections: ['local', 'materials'] },
  { id: 'knowledge', label: '知识', sections: ['notes', 'memory', 'wiki'] },
  { id: 'plans', label: '方案', sections: ['plans'] },
]
const SECTIONS: Array<{ id: SectionId; label: string }> = [
  { id: 'materials', get label() { return t("资料") } },
  { id: 'local', get label() { return t(props.platform === 'mobile' ? '文件' : '本机文件') } },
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
watch(section, async value => {
  if (value !== 'local' || props.platform !== 'mobile') { mobileFilePeer.value = ''; return }
  try {
    const status = await invokeFileHost('p2p_status') as { connected?: boolean; peer?: string }
    if (section.value === 'local' && status.connected && status.peer) mobileFilePeer.value = status.peer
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
const sections = computed(() => SECTIONS.filter(item => {
  if (item.id === 'notes') return props.platform !== 'mobile'
  return true
}))
const activeCategory = computed(() => categories.find(category => category.sections.includes(section.value)) ?? categories[0])
const visibleSections = computed(() => props.platform === 'mobile' ? sections.value
  : activeCategory.value.sections.flatMap(id => sections.value.filter(item => item.id === id)))
const recentSection: Record<CategoryId, SectionId> = { files: 'materials', knowledge: 'notes', plans: 'plans' }
const localFile = ref('')
const noteFile = ref('')
const childHeading = ref<{ title: string; subtitle: string } | null>(null)
const sectionRef = ref<{ handleBack?: () => boolean; isEditing?: () => boolean; hasUnsavedChanges?: () => boolean; savePendingChanges?: () => Promise<boolean>; discardPendingChanges?: () => void } | null>(null)
const { pending, saving, error, request: requestNavigation, save, discard, cancel } = usePageDraftNavigation(() => sectionRef.value)

function selectCategory(id: CategoryId): void {
  if (activeCategory.value.id === id) return
  const previous = recentSection[id]
  selectSection(sections.value.some(item => item.id === previous) ? previous : 'local')
}

/** 正在写的草稿不该被一次分区切换吞掉：编辑中先不让切走。 */
function selectSection(next: SectionId, prepare?: () => void): void {
  if (section.value === next) { prepare?.(); return }
  requestNavigation(() => {
    prepare?.()
    section.value = next
    recentSection[activeCategory.value.id] = next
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

watch(() => props.projectId, () => {
  if (!sectionRef.value?.isEditing?.()) {
    section.value = 'materials'
    recentSection.files = 'materials'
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
.library-home__mobile-head {
  padding: var(--space-3) 0 var(--space-4);
}

.library-home__mobile-head h1 {
  margin: 0;
  font-size: 32px;
  line-height: 1.18;
  letter-spacing: -.035em;
}

/* File browsing owns its floating controls; the workspace index still owns its tabs. */
.library-home[data-file-library-view] { overflow: hidden; padding-block: 0; }

.library-home--mobile .library-sections > button {
  min-height: 44px;
}
</style>
