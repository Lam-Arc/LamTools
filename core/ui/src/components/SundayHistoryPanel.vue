<template>
  <CoreConfirmDialog
    :open="mode === 'reset'" :title="t('sundayHistoryReset')"
    :detail="t('sundayHistoryResetDetail')" :error="error" :loading="busy"
    :confirm-label="t('sundayHistoryResetConfirm')" @cancel="close" @confirm="reset"
  />
  <SundayAppDialog v-if="mode === 'archives'" :open="mode === 'archives'" :embedded="embedded" :show-actions="!!selected" mode="notice" variant="ledger"
    :title="selected ? t(deleting ? 'sundayArchiveDelete' : 'sundayArchiveDigest') : t('sundayHistoryArchives')"
    :confirm-label="selected ? t(deleting ? 'sundayArchiveConfirmDelete' : restored ? 'sundayArchiveRestored' : 'sundayArchiveRestore') : t('delegationClose')"
    :compact-heading="!!selected" :danger-confirm="deleting" :keep-open-on-confirm="!!selected" :busy="busy && !!selected" :confirm-disabled="!!selected && !deleting && (!summary || restored)"
    @confirm="archiveConfirm" @cancel="embedded ? inlineBack() : close()">
    <template v-if="selected" #actions>
      <button type="button" class="archive-delete-action" :class="{ 'is-cancel': deleting }" :disabled="busy" @click="deleting = !deleting">{{ t(deleting ? '取消' : 'sundayArchiveDelete') }}</button>
    </template>
    <template #content>
      <div class="sunday-history-archive" data-sunday-history-archive>
        <div v-if="selected" class="archive-detail-meta">
          <button v-if="!embedded" type="button" class="archive-back" @click="back"><ArrowLeft :size="16" aria-hidden="true" />{{ t('sundayHistoryArchives') }}</button>
          <time :datetime="selected.created_at">{{ formatDate(selected.created_at) }}</time>
        </div>
        <p v-if="error" role="alert" class="archive-error">{{ error }}</p>
        <button v-if="error && !busy && !actionError" type="button" class="archive-more" @click="retry">{{ t('sundayHistoryRetry') }}</button>
        <p v-else-if="busy" role="status">{{ t('sundayHistoryLoading') }}</p>
        <template v-if="selected">
          <p v-if="deleting" class="archive-delete-warning">{{ t('sundayArchiveDeleteConfirm') }}</p>
          <template v-else-if="!fullHistory">
            <p v-if="summaryGenerating" role="status">{{ t('sundayArchiveGenerating') }}</p>
            <MarkdownRenderer v-if="summary" class="archive-summary" :content="summary" :interactive="false" :file-references="false" :mermaid="false" />
            <button v-if="!fullHistory" class="archive-original" type="button" @click="openFullHistory">{{ t('sundayArchiveOriginal') }}</button>
            <p v-if="restored" role="status">{{ t('sundayArchiveRestoredDetail') }}</p>
          </template>
          <template v-if="fullHistory && !deleting">
          <button type="button" class="archive-original" @click="fullHistory = false">{{ t('sundayArchiveSummary') }}</button>
          <button v-if="cursor && !busy" type="button" class="archive-more" @click="readPage(true)">{{ t('sundayHistoryEarlier') }}</button>
          <MessageView v-for="message in messages" :key="message.id" :msg="message"
            personal-assistant assistant-label="Sunday" :transport="transport"
            :project-id="projectId" :work-root="workRoot"
            :message-actions="false" :locked-message-ids="lockedIds"
            :decisions-disabled="true" :sub-agent-rows-inert="true" :process-expanded-ids="expandedProcessIds" @toggle-process="toggleProcess" />
          <p v-if="!busy && !error && !messages.length">{{ t('sundayHistoryEmpty') }}</p>
          </template>
        </template>
        <template v-else>
          <button v-for="archive in archives" :key="archive.id" type="button"
            class="archive-row" :data-sunday-archive-id="archive.id" @click="openArchive(archive)">
            <span>{{ formatDate(archive.created_at) }}</span><ChevronRight :size="17" aria-hidden="true" />
          </button>
          <p v-if="!busy && !error && !archives.length">{{ t('sundayHistoryEmpty') }}</p>
          <button v-if="nextOffset !== null && !busy" type="button" class="archive-more" @click="loadList(true)">{{ t('sundayHistoryEarlier') }}</button>
        </template>
      </div>
    </template>
  </SundayAppDialog>
</template>

<script setup lang="ts">
import { computed, onUnmounted, ref, shallowRef, watch } from 'vue'
import { ArrowLeft, ChevronRight } from 'lucide-vue-next'
import { t } from '@/i18n/index.ts'
import CoreConfirmDialog from './CoreConfirmDialog.vue'
import SundayAppDialog from './SundayAppDialog.vue'
import MessageView from './MessageView.vue'
import MarkdownRenderer from './MarkdownRenderer.vue'
import { selectCoreWorkbenchMessages } from '@/appServer/workbenchProjection.ts'
import { hydrateSnapshot } from '@/appServer/snapshot.ts'
import { mergeCoreHistorySnapshot } from '@/appServer/store.ts'
import type { CoreAppSnapshot } from '@/appServer/protocol.ts'
import type { LamToolsTransport } from '@/transport'

type ArchiveSummary = { id: string; created_at: string; item_count: number }
const props = defineProps<{
  embedded?: boolean
  mode: 'reset' | 'archives' | null
  threadId: string
  requestRpc: (method: string, params: Record<string, unknown>) => Promise<Record<string, unknown>>
  transport: LamToolsTransport
  projectId?: string | null
  workRoot?: string | null
}>()
const emit = defineEmits<{ close: []; reset: [threadId: string] }>()
const busy = ref(false)
const summary = ref('')
const summaryGenerating = ref(false)
let poll: ReturnType<typeof setTimeout> | undefined
function stopPolling() { clearTimeout(poll); poll = undefined; summaryGenerating.value = false }
onUnmounted(() => { ++generation; stopPolling() })
const fullHistory = ref(false)
const deleting = ref(false)
const restored = ref(false)
const actionError = ref(false)
function clearDetail() {
  stopPolling()
  summary.value = ''
  actionError.value = false
  fullHistory.value = false
  deleting.value = false
  restored.value = false
}
async function readSummary(retry = false) {
  if (!selected.value) return
  const request = generation
  const archiveId = selected.value.id
  if (busy.value) {
    poll = setTimeout(() => { if (request === generation) void readSummary(retry) }, 1000)
    return
  }
  summaryGenerating.value = true
  if (!fullHistory.value && !deleting.value) error.value = ''
  try {
    const result = await props.requestRpc('session.sunday.archive.summary', { thread_id: props.threadId, archive_id: archiveId, ...(retry ? { retry: true } : {}) })
    if (request !== generation) return
    if (result.status === 'generating') {
      poll = setTimeout(() => { if (request === generation) void readSummary() }, 1000)
      return
    }
    stopPolling()
    if (result.status === 'failed') throw new Error(typeof result.error === 'string' ? result.error : t('sundayHistoryUnavailable'))
    if (typeof result.summary !== 'string') throw new Error(t('sundayHistoryUnavailable'))
    summary.value = result.summary
    restored.value = result.restored === true
  } catch (cause) {
    if (request === generation) { stopPolling(); error.value = explain(cause) }
  }
}
function openFullHistory() { fullHistory.value = true; archiveSnapshot.value = null; cursor.value = null; void readPage(false) }
async function archiveConfirm() {
  if (!selected.value) { close(); return }
  if (busy.value || (!deleting.value && (!summary.value || restored.value))) return
  const request = generation
  actionError.value = false
  const method = deleting.value ? 'session.sunday.archive.delete' : 'session.sunday.archive.restore'
  busy.value = true
  error.value = ''
  try {
    const result = await props.requestRpc(method, { thread_id: props.threadId, archive_id: selected.value.id })
    if (request !== generation) return
    if (deleting.value) {
      if (result.deleted !== true) throw new Error(t('sundayHistoryUnavailable'))
      back()
      void loadList()
    } else {
      if (result.restored !== true) throw new Error(t('sundayHistoryUnavailable'))
      restored.value = true
    }
  } catch (cause) { if (request === generation) { error.value = explain(cause); actionError.value = true } }
  finally { if (request === generation) busy.value = false }
}
const error = ref('')
const archives = ref<ArchiveSummary[]>([])
const selected = ref<ArchiveSummary | null>(null)
const archiveSnapshot = shallowRef<CoreAppSnapshot | null>(null)
const messages = computed(() => archiveSnapshot.value ? selectCoreWorkbenchMessages(archiveSnapshot.value) : [])
const expandedProcessIds = shallowRef(new Set<string>())
function toggleProcess(id: string) {
  const next = new Set(expandedProcessIds.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  expandedProcessIds.value = next
}
const cursor = ref<Record<string, unknown> | null>(null)
const nextOffset = ref<number | null>(null)
const lockedIds = computed(() => new Set(messages.value.map(message => message.id)))
let generation = 0
let resetId = ''
let retryEarlier = false
function formatDate(value: string) {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString()
}
function close() {
  if (props.mode === 'reset' && busy.value) return
  ++generation
  stopPolling()
  emit('close')
}
function explain(cause: unknown) {
  const text = cause instanceof Error ? cause.message : String(cause)
  return text.includes('Sunday is busy') ? t('sundayHistoryBusy') : text
}
async function reset() {
  if (busy.value || props.mode !== 'reset' || !props.threadId) return
  const thread = props.threadId
  const request = generation
  busy.value = true
  error.value = ''
  try {
    await props.requestRpc('session.sunday.reset', { thread_id: thread, client_message_id: resetId })
    if (request !== generation || props.threadId !== thread) return
    busy.value = false
    emit('reset', thread)
    emit('close')
  } catch (cause) {
    if (request === generation) error.value = explain(cause)
  } finally { if (request === generation) busy.value = false }
}
async function loadList(earlier = false) {
  if (busy.value || !props.threadId) return
  const request = generation
  busy.value = true
  error.value = ''
  retryEarlier = earlier
  try {
    const result = await props.requestRpc('session.sunday.archives', {
      thread_id: props.threadId, offset: earlier ? nextOffset.value : 0,
    })
    if (request !== generation) return
    const incoming = Array.isArray(result.archives) ? result.archives as ArchiveSummary[] : []
    archives.value = earlier ? [...archives.value, ...incoming] : incoming
    nextOffset.value = typeof result.next_offset === 'number' ? result.next_offset : null
  } catch (cause) {
    if (request === generation) error.value = explain(cause)
  } finally { if (request === generation) busy.value = false }
}
function openArchive(archive: ArchiveSummary) {
  if (busy.value) return
  selected.value = archive
  clearDetail()
  archiveSnapshot.value = null
  expandedProcessIds.value = new Set()
  cursor.value = null
  void readSummary()
}
async function readPage(earlier = false) {
  if (busy.value || !selected.value || (earlier && !cursor.value)) return
  const request = generation
  busy.value = true
  error.value = ''
  retryEarlier = earlier
  try {
    const result = await props.requestRpc('session.sunday.archive.read', {
      thread_id: props.threadId, archive_id: selected.value.id, ...(earlier ? cursor.value : {}),
    })
    if (request !== generation) return
    if (!result.snapshot || typeof result.snapshot !== 'object') throw new Error(t('sundayHistoryUnavailable'))
    const snapshot = hydrateSnapshot(result.snapshot as CoreAppSnapshot)
    // Pages are item-bounded, not message-bounded. Rebuild from a merged raw
    // snapshot so a partial assistant turn retains every earlier part.
    archiveSnapshot.value = earlier && archiveSnapshot.value
      ? mergeCoreHistorySnapshot(archiveSnapshot.value, snapshot) : snapshot
    const page = snapshot.history_page
    cursor.value = page?.has_more && (page.next_before_item_id || page.next_before_seq)
      ? { before_item_id: page.next_before_item_id, before_seq: page.next_before_seq } : null
  } catch (cause) {
    if (request === generation) error.value = explain(cause)
  } finally { if (request === generation) busy.value = false }
}
function back() {
  ++generation
  busy.value = false
  error.value = ''
  selected.value = null
  clearDetail()
  archiveSnapshot.value = null
  expandedProcessIds.value = new Set()
  cursor.value = null
}
function goBack() {
  if (busy.value && selected.value && actionError.value === false && !fullHistory.value) return true
  if (deleting.value) { deleting.value=false; return true }
  if (fullHistory.value) { fullHistory.value=false; return true }
  if (selected.value) { back(); return true }
  return false
}
function inlineBack(){if(!goBack())close()}
defineExpose({goBack})
function retry() { if (selected.value) { if (fullHistory.value) void readPage(retryEarlier); else void readSummary(true) } else void loadList(retryEarlier) }
watch([() => props.mode, () => props.threadId], ([mode]) => {
  ++generation
  busy.value = false
  error.value = ''
  selected.value = null
  clearDetail()
  archiveSnapshot.value = null
  expandedProcessIds.value = new Set()
  cursor.value = null
  archives.value = []
  nextOffset.value = null
  if (mode === 'reset') resetId = crypto.randomUUID()
  if (mode === 'archives') void loadList()
}, { immediate: true })
</script>

<style scoped>
.sunday-history-archive { display: grid; gap: 8px; text-align: start; min-width: 0; }
.sunday-history-archive > p { text-align: center; font-size: 13px; color: var(--theme-main-text); }
.archive-error { color: var(--theme-danger, #b74545) !important; overflow-wrap: anywhere; }
.archive-row, .archive-back, .archive-more {
  font: inherit; cursor: pointer; color: inherit; border: 0; background: transparent;
  min-height: 44px; padding: 8px 12px; border-radius: 14px;
  corner-shape: var(--sunday-g2-corner, superellipse(2));
}
.archive-row { display: flex; align-items: center; justify-content: space-between; gap: 8px; background: color-mix(in srgb, currentColor 5%, transparent); }
.archive-back { display: flex; gap: 6px; align-items: center; justify-self: start; padding-inline: 0; }
.archive-detail-meta { display:flex; align-items:center; justify-content:space-between; gap:8px; min-width:0; }
.archive-detail-meta time { font-size:12px; opacity:.65; text-align:end; overflow-wrap:anywhere; }
.archive-more { width: 100%; background: color-mix(in srgb, currentColor 5%, transparent); }
.archive-row:focus-visible, .archive-back:focus-visible, .archive-more:focus-visible { outline: 2px solid currentColor; outline-offset: -3px; }
.archive-summary { min-width:0; overflow-wrap:anywhere; font-size:14px; }
.archive-original { border:0; background:transparent; color:inherit; opacity:.68; text-align:start; cursor:pointer; padding:8px 0; font:inherit; font-size:13px; }
.archive-delete-warning { color:var(--theme-danger,#b74545) !important; }
.archive-delete-action:not(.is-cancel) { color:var(--theme-danger,#b74545) !important; }
</style>
