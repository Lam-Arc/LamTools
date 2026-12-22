<template>
  <section class="artifact-panel" data-artifact-library :aria-label="t('项目成果库')">
    <header class="artifact-panel-head">
      <div class="artifact-panel-title">
        <strong>{{ t("成果库") }}</strong>
        <span class="artifact-panel-count">{{ visibleArtifacts.length }} / {{ roleArtifacts.length }}</span>
      </div>
      <div class="artifact-actions">
        <button
          v-if="!cleanupMode"
          class="btn btn--ghost btn--danger"
          type="button"
          :title="t('勾选后从成果库移除')"
          @click="enterCleanup"
        >{{ t("移除") }}</button>
        <template v-else>
          <button
            class="btn btn--ghost btn--danger"
            type="button"
            :disabled="!selected.length"
            @click="removeSelected"
          >{{ t("从成果库移除 (") }}{{ selected.length }})</button>
          <button class="btn btn--ghost" type="button" @click="exitCleanup">{{ t("取消") }}</button>
        </template>
        <button class="btn btn--ghost" type="button" :title="t('刷新成果库')" :aria-label="t('刷新成果库')" @click="fetchArtifacts">
          <RefreshCw :size="14" :stroke-width="1.8" aria-hidden="true" />
        </button>
      </div>
    </header>

    <!-- user:“统一与去重：建立统一的 Design Tokens 和可复用组件体系”+(成果库共享搜索结构，保留紧凑外观与清除操作)。 -->
    <LibrarySearchField v-model="searchText" class="artifact-search-row" :input-attrs="{ class: 'artifact-search' }" :placeholder="t('搜索名称、路径或来源…')" :label="t('搜索成果库')">
      <button
        v-if="searchText"
        type="button"
        class="artifact-search-clear"
        :aria-label="t('清除搜索')"
        @click="searchText = ''"
      >×</button>
    </LibrarySearchField>

    <div class="artifact-filters" :aria-label="t('成果筛选')">
      <UiSelect
        :model-value="roleFilter"
        :options="roleOptions"
        :aria-label="t('按角色筛选')"
        @update:model-value="roleFilter = $event"
      />
      <UiSelect
        :model-value="kindFilter"
        :options="kindOptions"
        :aria-label="t('按类型筛选')"
        @update:model-value="kindFilter = $event"
      />
      <UiSelect
        :model-value="statusFilter"
        :options="statusOptions"
        :aria-label="t('按状态筛选')"
        @update:model-value="statusFilter = $event"
      />
      <button
        class="artifact-removed-toggle"
        :class="{ active: showRemoved }"
        type="button"
        :aria-pressed="showRemoved"
        @click="showRemoved = !showRemoved"
      >{{ showRemoved ? t("隐藏已移除") : t("显示已移除") }}</button>
    </div>

    <p class="artifact-panel-hint">{{ t("仅展示用户、中间产物与产物三类。移除只改变成果库状态，不删除文件。") }}</p>
    <p v-if="error" class="artifact-error" role="alert"><SundayStatus kind="error">{{ error }}</SundayStatus></p>

    <div v-if="loading" class="artifact-state" data-state="loading" role="status" aria-live="polite">
      <SundayStatusMark kind="loading" :size="18" />
      <span>{{ t("正在加载成果库…") }}</span>
    </div>
    <div v-else-if="!projectId" class="artifact-state" data-state="empty"><SundayStatus kind="empty">{{ t("选择项目后查看成果库。") }}</SundayStatus></div>
    <div v-else-if="!visibleArtifacts.length" class="artifact-state" data-state="empty">
      <SundayStatus kind="empty">{{ showRemoved ? t("暂无已移除的成果。") : t("暂无符合筛选条件的成果。") }}</SundayStatus>
    </div>

    <ul v-else class="artifact-list" :aria-label="t('成果列表')">
      <li
        v-for="item in visibleArtifacts"
        :key="item.artifact_id"
        class="artifact-item"
        :class="{
          'artifact-item--selected': selectedArtifact?.artifact_id === item.artifact_id,
          'artifact-item--deleted': item.deleted,
          'artifact-item--missing': item.missing,
        }"
        :data-artifact-id="item.artifact_id"
        :data-role="item.role"
        :data-status="artifactStatus(item)"
        @contextmenu="onArtifactContextMenu($event, item)"
      >
        <button
          class="artifact-item-main"
          type="button"
          :aria-label="t('{0} {1}', { 0: item.deleted ? t('已移除') : t('打开'), 1: item.name })"
          @click="openArtifactInStage(item)"
        >
          <span class="artifact-kind" :title="kindLabel(item.kind)">
            <FileTypeBadge v-if="item.kind !== 'link'" :name="item.name" :failed="item.missing" :size="16" />
            <ExternalLink v-else :size="14" :stroke-width="1.8" aria-hidden="true" />
          </span>
          <span class="artifact-item-copy">
            <span class="artifact-name" :title="item.path || item.uri || item.name">{{ item.name }}</span>
            <span class="artifact-item-meta">
              {{ roleLabel(item.role) }} · {{ kindLabel(item.kind, item.name) }}
            </span>
          </span>
          <span class="artifact-status" :data-status="artifactStatus(item)">{{ statusLabel(item) }}</span>
        </button>

        <div class="artifact-item-actions">
          <label v-if="cleanupMode" class="artifact-check" @click.stop>
            <input
              class="sunday-checkbox"
              type="checkbox"
              :checked="selectedSet.has(item.artifact_id)"
              :aria-label="t('选择 {0}', { 0: item.name })"
              @change="toggleSelected(item.artifact_id)"
            />
          </label>
          <button
            type="button"
            class="artifact-icon-button"
            :aria-expanded="selectedArtifact?.artifact_id === item.artifact_id"
            :aria-label="t('{0} {1} 详情', { 0: selectedArtifact?.artifact_id === item.artifact_id ? t('收起') : t('查看'), 1: item.name })"
            :title="t('详情')"
            @click.stop="toggleDetails(item)"
          >
            <Info :size="14" :stroke-width="1.8" aria-hidden="true" />
          </button>
          <button
            v-if="item.deleted"
            type="button"
            class="artifact-icon-button artifact-icon-button--restore"
            :aria-label="t('恢复 {0}', { 0: item.name })"
            :title="t('恢复到成果库')"
            @click.stop="restoreArtifact(item)"
          >
            <RotateCcw :size="14" :stroke-width="1.8" aria-hidden="true" />
          </button>
          <button
            v-else
            type="button"
            class="artifact-icon-button artifact-icon-button--danger"
            :aria-label="t('从成果库移除 {0}', { 0: item.name })"
            :title="t('从成果库移除')"
            @click.stop="removeArtifact(item)"
          >
            <Trash2 :size="14" :stroke-width="1.8" aria-hidden="true" />
          </button>
        </div>
      </li>
    </ul>

    <section v-if="selectedArtifact" class="artifact-detail" :aria-label="t('{0} 详情', { 0: selectedArtifact.name })">
      <header class="artifact-detail-head">
        <div>
          <strong>{{ selectedArtifact.name }}</strong>
          <span>{{ provenanceLabel(selectedArtifact) }}</span>
        </div>
        <button type="button" class="artifact-open-button" @click="openArtifactInStage(selectedArtifact)">
          <ExternalLink :size="13" :stroke-width="1.8" aria-hidden="true" />{{ t("打开视窗") }}</button>
      </header>
      <dl class="artifact-meta">
        <dt>{{ t("角色") }}</dt><dd>{{ roleLabel(selectedArtifact.role) }}</dd>
        <dt>{{ t("类型") }}</dt><dd>{{ kindLabel(selectedArtifact.kind, selectedArtifact.name) }}</dd>
        <dt>{{ t("状态") }}</dt><dd>{{ statusLabel(selectedArtifact) }}</dd>
        <dt>{{ t("来源") }}</dt><dd>{{ provenanceLabel(selectedArtifact) }}</dd>
        <template v-if="selectedArtifact.thread_id || selectedArtifact.turn_id || selectedArtifact.item_id">
          <dt>{{ t("运行链路") }}</dt>
          <dd>{{ [selectedArtifact.thread_id, selectedArtifact.turn_id, selectedArtifact.item_id].filter(Boolean).join(' · ') }}</dd>
        </template>
        <template v-if="selectedArtifact.path || selectedArtifact.uri">
          <dt>{{ t("路径") }}</dt><dd :title="selectedArtifact.path || selectedArtifact.uri">{{ selectedArtifact.path || selectedArtifact.uri }}</dd>
        </template>
      </dl>
    </section>

  </section>

  <CoreConfirmDialog
    :open="Boolean(pendingRemove)"
    :title="t('从成果库移除？')"
    :detail="pendingRemove?.detail || ''"
    @cancel="pendingRemove = null"
    @confirm="confirmRemove"
  />
</template>

<script setup lang="ts">
import SundayStatusMark from '@/components/SundayStatusMark.vue'
import SundayStatus from '@/components/SundayStatus.vue'
import { fetchArtifactRows } from '@/artifacts/model.ts'
// user:“统一与去重：建立统一的 Design Tokens 和可复用组件体系”+(成果加载复用共享旋转反馈)。
import '@/styles/sunday-spinner.css'
import { useReferenceActions } from '@/helpers/referenceActions'

import { t } from '@/i18n/index.ts'

import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import {
  ExternalLink,
  Info,
  RefreshCw,
  RotateCcw,
  Trash2
} from 'lucide-vue-next'
import type { ArtifactRole, ProjectArtifact } from '@/types.ts'
import type { LamToolsTransport } from '@/transport/index.ts'
import { copyText } from '@/helpers/clipboard.ts'
import { isNativeContextTarget, openContextMenu } from '@/components/context-menu/context-menu.ts'
import FileTypeBadge from '@/components/FileTypeBadge.vue'
import UiSelect from '@/components/UiSelect.vue'
import CoreConfirmDialog from '@/components/CoreConfirmDialog.vue'
import LibrarySearchField from '@/components/LibrarySearchField.vue'

const props = withDefaults(defineProps<{
  projectId: string | null
  transport?: LamToolsTransport
  requestRpc: (method: string, params?: Record<string, unknown>) => Promise<Record<string, unknown>>
  /** Last workbench event; artifact-bearing events trigger a quiet refresh. */
  artifactSignal?: unknown
  /** Optional host callback that owns StagePane tabs and preview bytes. */
  openArtifact?: (artifact: ProjectArtifact) => void | Promise<void>
}>(), {
  transport: undefined,
  openArtifact: undefined,
})

const emit = defineEmits<{
  'open-artifact': [artifact: ProjectArtifact]
}>()

const ROLE_VALUES: ArtifactRole[] = ['input', 'intermediate', 'deliverable']
const artifacts = ref<ProjectArtifact[]>([])
const loading = ref(false)
const error = ref('')
const searchText = ref('')
const roleFilter = ref('all')
const kindFilter = ref('all')
const statusFilter = ref('all')
const showRemoved = ref(false)
const cleanupMode = ref(false)
const selectedSet = ref<Set<string>>(new Set())
const selectedArtifact = ref<ProjectArtifact | null>(null)
// 列表请求的先后守卫：慢响应回来时不能覆盖更新的一次。
let fetchSeq = 0

const roleOptions = [
  { value: 'all', get label() { return t("全部角色") } },
  { value: 'input', get label() { return t("用户") } },
  { value: 'intermediate', get label() { return t("中间产物") } },
  { value: 'deliverable', get label() { return t("产物") } },
]
const kindOptions = computed(() => [
  { value: 'all', get label() { return t("全部类型") } },
  ...Array.from(new Set(artifacts.value.map(item => item.kind).filter(Boolean))).sort().map(kind => ({
    value: kind,
    label: kindLabel(kind),
  })),
])
const statusOptions = [
  { value: 'all', get label() { return t("全部状态") } },
  { value: 'ready', get label() { return t("就绪") } },
  { value: 'running', get label() { return t("处理中") } },
  { value: 'completed', get label() { return t("已完成") } },
  { value: 'failed', get label() { return t("失败") } },
  { value: 'missing', get label() { return t("文件缺失") } },
  { value: 'deleted', get label() { return t("已移除") } },
]

const roleArtifacts = computed(() => artifacts.value.filter(item => ROLE_VALUES.includes(item.role as ArtifactRole)))
const visibleArtifacts = computed(() => {
  const query = searchText.value.trim().toLocaleLowerCase()
  return roleArtifacts.value.filter(item => {
    if (showRemoved.value ? !item.deleted : item.deleted) return false
    if (roleFilter.value !== 'all' && item.role !== roleFilter.value) return false
    if (kindFilter.value !== 'all' && item.kind !== kindFilter.value) return false
    if (statusFilter.value !== 'all' && artifactStatus(item) !== statusFilter.value) return false
    if (!query) return true
    const searchable = [
      item.name,
      item.path,
      item.uri,
      item.kind,
      item.role,
      item.source,
      provenanceLabel(item),
    ].filter(Boolean).join(' ').toLocaleLowerCase()
    return searchable.includes(query)
  })
})
const selected = computed(() => Array.from(selectedSet.value))

function asRecord(value: unknown): Record<string, unknown> | null {
  return value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : null
}

function stringValue(value: unknown): string {
  return typeof value === 'string' ? value : value == null ? '' : String(value)
}

function roleFor(raw: Record<string, unknown>): ArtifactRole {
  const explicit = stringValue(raw.role || asRecord(raw.metadata)?.role)
  if (ROLE_VALUES.includes(explicit as ArtifactRole)) return explicit as ArtifactRole
  const source = stringValue(raw.source || asRecord(raw.metadata)?.source).toLowerCase()
  if (source === 'user_upload' || source === 'user' || source === 'input') return 'input'
  if (source === 'agent_generated' || source === 'agent' || source === 'generated') return 'deliverable'
  if (stringValue(raw.kind) === 'file_change') return 'deliverable'
  return ''
}

function normalizeArtifact(value: unknown): ProjectArtifact | null {
  const raw = asRecord(value)
  if (!raw) return null
  const metadata = asRecord(raw.metadata) || {}
  const artifactId = stringValue(raw.artifact_id || raw.id)
  if (!artifactId) return null
  const path = stringValue(raw.path || raw.uri || metadata.path)
  const deleted = raw.deleted === true
  const availability = stringValue(raw.availability || metadata.availability).toLowerCase()
  // 后端说 missing 就是文件不在了（成果没有历史版本可兜底），如实呈现。
  const missing = raw.missing === true || availability === 'missing' || availability === 'metadata_only'
  const role = roleFor(raw)
  if (!ROLE_VALUES.includes(role as ArtifactRole)) return null
  return {
    ...raw,
    artifact_id: artifactId,
    name: stringValue(raw.name || metadata.name || path.split(/[\\/]/).pop() || artifactId),
    kind: stringValue(raw.kind || metadata.kind || 'file'),
    mime_type: stringValue(raw.mime_type || metadata.mime_type),
    path,
    uri: stringValue(raw.uri),
    role,
    status: stringValue(raw.status || metadata.status) || undefined,
    source: stringValue(raw.source || metadata.source),
    provenance: raw.provenance ?? metadata.provenance,
    availability: availability || undefined,
    created_at: stringValue(raw.created_at || metadata.created_at),
    updated_at: stringValue(raw.updated_at || metadata.updated_at),
    thread_id: stringValue(raw.thread_id || metadata.thread_id),
    turn_id: stringValue(raw.turn_id || metadata.turn_id),
    item_id: stringValue(raw.item_id || metadata.item_id),
    missing,
    deleted,
  }
}

function inferredKind(kind: string, name = ''): string {
  if (!['file', 'document', 'file_change'].includes(kind)) return kind
  const ext = name.split('.').pop()?.toLowerCase() || ''
  if (['xlsx', 'xls', 'ods', 'csv', 'tsv'].includes(ext)) return 'spreadsheet'
  if (['pptx', 'ppt', 'odp'].includes(ext)) return 'presentation'
  if (['ts', 'tsx', 'js', 'jsx', 'vue', 'py', 'rs', 'go', 'java', 'c', 'cpp', 'h', 'hpp', 'cs', 'rb', 'php', 'sh', 'ps1', 'sql', 'html', 'css', 'scss', 'json', 'jsonc', 'yaml', 'yml', 'toml', 'xml'].includes(ext)) return 'code'
  return kind
}

function kindLabel(kind: string, name = ''): string {
  const resolved = inferredKind(kind, name)
  return ({ image: '图片', video: '视频', audio: '音频', pdf: 'PDF', document: '文档', code: '代码', spreadsheet: '表格', presentation: '演示文稿', file: '文件', file_change: '文件改动' } as Record<string, string>)[resolved] || resolved || t("文件")
}

function roleLabel(role?: string): string {
  return ({ input: '用户', intermediate: '中间产物', deliverable: '产物' } as Record<string, string>)[role || ''] || t("成果")
}

function artifactStatus(item: ProjectArtifact): string {
  if (item.deleted) return 'deleted'
  if (item.missing) return 'missing'
  const value = stringValue(item.status).toLowerCase()
  if (value === 'in_progress') return 'running'
  return value || 'ready'
}

function statusLabel(item: ProjectArtifact): string {
  return ({ ready: '就绪', running: '处理中', completed: '已完成', failed: '失败', missing: '文件缺失', deleted: '已移除' } as Record<string, string>)[artifactStatus(item)] || artifactStatus(item)
}

function provenanceLabel(item: ProjectArtifact): string {
  const provenance = asRecord(item.provenance)
  if (provenance) {
    const label = stringValue(provenance.label || provenance.name || provenance.source)
    if (label) return label
  }
  if (item.source === 'user_upload' || item.source === 'user') return t("用户上传")
  if (item.source === 'agent_generated' || item.source === 'agent') return t("Agent 生成")
  return item.source || t("工作区")
}

function formatTime(value: string): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })
}

function toggleSelected(id: string): void {
  const next = new Set(selectedSet.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  selectedSet.value = next
}

function enterCleanup(): void {
  cleanupMode.value = true
  selectedSet.value = new Set()
}

function exitCleanup(): void {
  cleanupMode.value = false
  selectedSet.value = new Set()
}

function toggleDetails(item: ProjectArtifact): void {
  selectedArtifact.value = selectedArtifact.value?.artifact_id === item.artifact_id ? null : item
}

function openArtifactInStage(item: ProjectArtifact): void {
  if (item.kind === 'link') { void referenceActions.open(item.path || item.uri || ''); return }
  selectedArtifact.value = item
  emit('open-artifact', item)
  void props.openArtifact?.(item)
}

const referenceActions = useReferenceActions(props.transport)
function onArtifactContextMenu(event: MouseEvent, item: ProjectArtifact): void {
  referenceActions.menu(event, item.path || item.uri || '')
}

/** 移出资料库的确认（应用内，替代系统弹窗）。 */
const pendingRemove = ref<{ detail: string; ids: string[]; after?: () => void } | null>(null)

function removeArtifact(item: ProjectArtifact): void {
  if (!props.projectId) return
  pendingRemove.value = { detail: t("{0} · 文件保留", { 0: item.name }), ids: [item.artifact_id] }
}

function removeSelected(): void {
  if (!selected.value.length || !props.projectId) return
  pendingRemove.value = {
    detail: t("{0} 项 · 文件保留", { 0: selected.value.length }),
    ids: [...selected.value],
    after: () => {
      selectedArtifact.value = null
      exitCleanup()
    },
  }
}

async function confirmRemove(): Promise<void> {
  const pending = pendingRemove.value
  pendingRemove.value = null
  if (!pending) return
  await mutateArtifact('artifact.delete', pending.ids)
  pending.after?.()
}

async function restoreArtifact(item: ProjectArtifact): Promise<void> {
  if (!props.projectId) return
  error.value = ''
  try {
    await props.requestRpc('artifact.restore', {
      project_id: props.projectId,
      artifact_ids: [item.artifact_id],
    })
    await fetchArtifacts()
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : String(cause)
  }
}

async function mutateArtifact(method: string, ids: string[]): Promise<void> {
  error.value = ''
  try {
    await props.requestRpc(method, { project_id: props.projectId, artifact_ids: ids })
    await fetchArtifacts()
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : String(cause)
  }
}

function isArtifactSignal(value: unknown): boolean {
  const signal = asRecord(value)
  if (!signal) return false
  const method = stringValue(signal.method || signal.event_type || signal.type).toLowerCase()
  const payload = asRecord(signal.payload) || signal
  return method.includes('artifact')
    || Boolean(payload.artifact_id || payload.artifactId)
    || Array.isArray(payload.artifacts)
    || stringValue(payload.kind).toLowerCase() === 'artifact.changed'
}

async function fetchArtifacts(): Promise<void> {
  const projectId = props.projectId
  const requestSeq = ++fetchSeq
  if (!projectId) {
    artifacts.value = []
    loading.value = false
    return
  }
  loading.value = true
  error.value = ''
  try {
    const rows = await fetchArtifactRows(
      props.requestRpc, { project_id: projectId, include_deleted: true }, () => requestSeq === fetchSeq,
    )
    if (requestSeq !== fetchSeq) return
    artifacts.value = rows
      .flatMap(value => {
        const normalized = normalizeArtifact(value)
        return normalized ? [normalized] : []
      })
    if (selectedArtifact.value) {
      selectedArtifact.value = artifacts.value.find(item => item.artifact_id === selectedArtifact.value?.artifact_id) || null
    }
  } catch (cause) {
    if (requestSeq === fetchSeq) error.value = cause instanceof Error ? cause.message : String(cause)
  } finally {
    if (requestSeq === fetchSeq) loading.value = false
  }
}

watch(() => props.projectId, () => {
  selectedArtifact.value = null
  exitCleanup()
  void fetchArtifacts()
})

/** 成果信号的合并定时器：一轮对话里连续产出多个成果时只取一次。 */
let reloadTimer: ReturnType<typeof setTimeout> | null = null
watch(() => props.artifactSignal, signal => {
  if (!isArtifactSignal(signal)) return
  // user:“桌面端出字卡卡的”+(逐条成果刷新会把面板反复重建，挤占流式回复；
  // 信号合并到静默 400ms 之后再取一次)。
  if (reloadTimer) clearTimeout(reloadTimer)
  reloadTimer = setTimeout(() => {
    reloadTimer = null
    void fetchArtifacts()
  }, 400)
}, { deep: true })

onMounted(() => { void fetchArtifacts() })
onUnmounted(() => {
  if (reloadTimer) clearTimeout(reloadTimer)
})
</script>

<style scoped>
.artifact-panel { --text: var(--theme-backdrop-text); display: flex; flex-direction: column; min-height: 0; color: var(--text); }
.artifact-panel-head { display: flex; align-items: center; justify-content: space-between; gap: var(--space-2); padding: var(--space-1) 0 var(--space-2); }
.artifact-panel-title { display: flex; align-items: baseline; gap: var(--space-1); min-width: 0; }
.artifact-panel-title strong { font-size: 13px; font-weight: 760; }
.artifact-panel-count { color: color-mix(in srgb, var(--text) 52%, transparent); font-size: 10px; }
.artifact-actions { display: flex; align-items: center; gap: var(--space-1); }
/* user:“合并去重”+(按钮几何交给 .btn 基件，这里只声明成果面板自己的取色) */
.artifact-panel .btn--ghost { min-height: 28px; padding: 0 var(--space-1); font-size: 11px; color: color-mix(in srgb, var(--text) 64%, transparent); }
.artifact-panel .btn--danger { color: color-mix(in srgb, var(--red) 80%, var(--text) 20%); }
.artifact-search-row { display: flex; align-items: center; gap: var(--space-1); min-height: 32px; border: 1px solid color-mix(in srgb, var(--theme-composer-text) 12%, transparent); border-radius: var(--radius-sm); corner-shape: var(--sunday-g2-corner, superellipse(2)); padding: 0 var(--space-2); background: color-mix(in srgb, var(--theme-composer-background) 70%, transparent); color: color-mix(in srgb, var(--theme-composer-text) 52%, transparent); }
.artifact-search-row :deep(.artifact-search) { min-width: 0; flex: 1 1 auto; border: 0; outline: 0; background: transparent; color: var(--theme-composer-text); caret-color: var(--theme-composer-text); font: inherit; font-size: 11px; }
.artifact-search-row :deep(.artifact-search::placeholder) { color: color-mix(in srgb, var(--theme-composer-text) 45%, transparent); }
.artifact-search-clear { border: 0; border-radius: var(--radius-sm); corner-shape: var(--sunday-g2-corner, superellipse(2)); background: transparent; color: inherit; font-size: 15px; line-height: 1; }
.artifact-filters { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: var(--space-1); padding: var(--space-2) 0 var(--space-1); }
.artifact-filters :deep(.ui-select-trigger) { min-height: 28px; padding-inline: var(--space-1); font-size: 10px; }
.artifact-removed-toggle { grid-column: 1 / -1; justify-self: start; min-height: 26px; border: 0; border-radius: var(--radius-sm); corner-shape: var(--sunday-g2-corner, superellipse(2)); padding: 0 var(--space-1); background: transparent; color: color-mix(in srgb, var(--text) 55%, transparent); font-size: 10px; }
.artifact-removed-toggle:hover { background: color-mix(in srgb, var(--text) var(--alpha-hover), transparent); color: var(--text); }
.artifact-removed-toggle.active { color: var(--orange); }
.artifact-panel-hint { margin: 0 0 var(--space-2); color: color-mix(in srgb, var(--text) 46%, transparent); font-size: 10px; line-height: 1.45; }
.artifact-error { margin: 0 0 var(--space-2); border: 1px solid color-mix(in srgb, var(--red) 22%, transparent); border-radius: var(--radius-sm); padding: var(--space-1) var(--space-2); background: color-mix(in srgb, var(--red) 10%, var(--theme-backdrop-background)); color: color-mix(in srgb, var(--red) 80%, var(--text) 20%); font-size: 11px; }
.artifact-state { display: flex; align-items: center; justify-content: center; gap: var(--space-1); min-height: 88px; padding: var(--space-3); color: color-mix(in srgb, var(--text) 52%, transparent); font-size: 11px; line-height: 1.5; text-align: center; }
.artifact-state-spinner { color: var(--blue); }
.artifact-list { display: grid; gap: var(--space-1); min-height: 0; max-height: 42vh; overflow: auto; margin: 0; padding: 0; list-style: none; }
.artifact-item { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center; gap: var(--space-1); min-width: 0; border: 1px solid color-mix(in srgb, var(--text) 10%, transparent); border-radius: var(--radius-sm); corner-shape: var(--sunday-g2-corner, superellipse(2)); padding: var(--space-1); background: var(--theme-backdrop-background); }
.artifact-item:hover { border-color: color-mix(in srgb, var(--text) var(--alpha-hover), transparent); background: color-mix(in srgb, var(--text) var(--alpha-hover), var(--theme-backdrop-background)); }
.artifact-item--selected { border-color: color-mix(in srgb, var(--text) 28%, transparent); background: color-mix(in srgb, var(--text) var(--alpha-active), var(--theme-backdrop-background)); }
.artifact-item--deleted { opacity: .68; }
.artifact-item--missing .artifact-name { text-decoration: line-through; text-decoration-color: color-mix(in srgb, var(--red) 70%, transparent); }
.artifact-item-main { display: flex; align-items: center; gap: var(--space-2); min-width: 0; border: 0; border-radius: var(--radius-sm); corner-shape: var(--sunday-g2-corner, superellipse(2)); padding: var(--space-1); background: transparent; color: inherit; text-align: left; }
.artifact-item-main:focus-visible, .artifact-icon-button:focus-visible, .artifact-open-button:focus-visible { outline: 2px solid color-mix(in srgb, var(--blue) 75%, transparent); outline-offset: 1px; }
.artifact-kind { display: inline-flex; flex: 0 0 auto; color: color-mix(in srgb, var(--text) 66%, transparent); }
.artifact-item-copy { display: grid; min-width: 0; gap: 2px; }
.artifact-name { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 11px; font-weight: 700; }
.artifact-item-meta { min-width: 0; overflow: hidden; color: color-mix(in srgb, var(--text) 48%, transparent); font-size: 10px; text-overflow: ellipsis; white-space: nowrap; }
.artifact-status { flex: 0 0 auto; border-radius: 999px; corner-shape: var(--sunday-g2-corner, superellipse(2)); padding: 1px var(--space-1); color: color-mix(in srgb, var(--text) 58%, transparent); font-size: 9px; }
.artifact-status[data-status="running"] { color: var(--orange); }
.artifact-status[data-status="failed"], .artifact-status[data-status="missing"] { color: var(--red); }
.artifact-status[data-status="completed"] { color: var(--green); }
.artifact-status[data-status="deleted"] { color: color-mix(in srgb, var(--red) 68%, var(--text) 32%); }
.artifact-item-actions { display: inline-flex; align-items: center; gap: 2px; }
.artifact-icon-button { display: inline-flex; align-items: center; justify-content: center; min-width: 26px; min-height: 26px; border: 0; border-radius: var(--radius-sm); corner-shape: var(--sunday-g2-corner, superellipse(2)); padding: 0; background: transparent; color: color-mix(in srgb, var(--text) 52%, transparent); }
.artifact-icon-button:hover { background: color-mix(in srgb, var(--text) var(--alpha-hover), transparent); color: var(--text); }
.artifact-icon-button:active { background: color-mix(in srgb, var(--text) var(--alpha-active), transparent); }
.artifact-icon-button--danger:hover { color: var(--red); }
.artifact-icon-button--restore:hover { color: var(--green); }
.artifact-check { display: inline-flex; align-items: center; justify-content: center; min-width: 26px; min-height: 26px; }
/* user:“存量迁移：将现有页面逐步接入统一组件库”+(成果多选继续使用原生表单交互，外观由共享配方提供) */
.artifact-check .sunday-checkbox { --checkbox-size: 14px; }
.artifact-detail { margin-top: var(--space-2); border-top: 1px solid color-mix(in srgb, var(--text) 12%, transparent); padding-top: var(--space-2); }
.artifact-detail-head { display: flex; align-items: center; justify-content: space-between; gap: var(--space-2); }
.artifact-detail-head > div { display: grid; min-width: 0; gap: 2px; }
.artifact-detail-head strong { overflow: hidden; font-size: 11px; text-overflow: ellipsis; white-space: nowrap; }
.artifact-detail-head span { color: color-mix(in srgb, var(--text) 48%, transparent); font-size: 10px; }
.artifact-open-button { display: inline-flex; align-items: center; gap: var(--space-1); flex: 0 0 auto; min-height: 28px; border: 1px solid color-mix(in srgb, var(--text) 14%, transparent); border-radius: var(--radius-sm); corner-shape: var(--sunday-g2-corner, superellipse(2)); padding: 0 var(--space-2); background: transparent; color: color-mix(in srgb, var(--text) 72%, transparent); font-size: 10px; }
.artifact-open-button:hover { background: color-mix(in srgb, var(--text) var(--alpha-hover), transparent); color: var(--text); }
.artifact-meta { display: grid; grid-template-columns: max-content minmax(0, 1fr); gap: 3px var(--space-2); margin: var(--space-2) 0 0; color: color-mix(in srgb, var(--text) 68%, transparent); font-size: 10px; }
.artifact-meta dt { color: color-mix(in srgb, var(--text) 45%, transparent); }
.artifact-meta dd { min-width: 0; overflow: hidden; margin: 0; text-overflow: ellipsis; white-space: nowrap; }
@media (max-width: 640px) {
  .artifact-filters { grid-template-columns: 1fr 1fr; }
  .artifact-filters :deep(.ui-select-trigger) { min-height: 34px; }
  .artifact-removed-toggle { grid-column: 1 / -1; min-height: 34px; }
  .artifact-icon-button, .artifact-check { min-width: 34px; min-height: 34px; }
}
</style>

<style scoped>
/* user:“样式也要重做，追求简单。实用。干净。柔和”+(成果名称采用统一的柔和蓝色引用)。 */
.artifact-name { color: var(--blue); }
</style>
