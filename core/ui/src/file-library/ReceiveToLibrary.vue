<script setup lang="ts">
import UiSelect from '@/components/UiSelect.vue'
import SundayStatus from '@/components/SundayStatus.vue'
import { ref } from 'vue'
import { fileLibraryClient, type FileHostInvoke, type FileProject, type ReceiptInput } from './client'

const props = defineProps<{
  invoke: FileHostInvoke
  host: 'mobile' | 'desktop'
  receipt: { id: string; peer: string; name: string; size: number; desktopPath?: string }
}>()
const open = ref(false)
const loading = ref(false)
const submitting = ref(false)
const projects = ref<FileProject[]>([])
const projectId = ref('')
const error = ref('')
const outcome = ref('')

async function choose(): Promise<void> {
  if (loading.value || submitting.value) return
  open.value = !open.value
  if (!open.value) return
  loading.value = true
  error.value = ''
  outcome.value = ''
  projectId.value = ''
  try {
    projects.value = await fileLibraryClient(props.invoke, props.host).projects({ kind: 'local' })
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : String(cause)
  } finally { loading.value = false }
}

async function submit(): Promise<void> {
  const target = projects.value.find(project => project.id === projectId.value)
  if (!target || submitting.value) return
  const { id, peer, name, size, desktopPath } = props.receipt
  submitting.value = true
  error.value = ''
  outcome.value = ''
  try {
    let receipt: ReceiptInput
    if (props.host === 'mobile') {
      receipt = await props.invoke('p2p_stage_received_for_library', { id, expectedPeer: peer }) as ReceiptInput
      if (!receipt || receipt.receipt_id !== id || receipt.from_peer !== peer || receipt.size !== size || !receipt.staging_key)
        throw new Error('未收到与这条收件相符的手机回执')
    } else {
      const parts = (desktopPath || '').split(/[\\/]/).filter(Boolean)
      if (parts.length < 2) throw new Error('这条收件没有本机位置')
      receipt = { receipt_id: id, from_peer: peer, name, size, relative: parts.slice(-2).join('/') }
    }
    const saved = await fileLibraryClient(props.invoke, props.host).importReceived(target.id, receipt)
    outcome.value = saved.state === 'removed'
      ? '这份资料已从项目移除，没有自动恢复。'
      : '已收入「' + target.name + '」的项目资料。'
    if (receipt.staging_key) {
      // A cleanup failure cannot turn a confirmed registration into a failure.
      void props.invoke('p2p_discard_file_library_stage', { stagingKey: receipt.staging_key }).catch(() => undefined)
    }
    open.value = false
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : String(cause)
  } finally { submitting.value = false }
}
</script>

<template>
  <div class="received-library">
    <button type="button" class="btn btn--ghost" :aria-expanded="open" :disabled="submitting" @click="choose">
      加入本机项目资料
    </button>
    <form v-if="open" class="received-library__target" @submit.prevent="submit">
      <label>
        目标项目
        <UiSelect v-model="projectId" :disabled="loading || submitting" aria-label="目标项目"
          :options="[{ value: '', label: loading ? '正在读取本机项目…' : '请选择' }, ...projects.map(project => ({ value: project.id, label: project.name }))]"
          :search-placeholder="projects.length > 8 ? '搜索项目' : undefined" :menu-min-width="160" />
      </label>
      <button type="submit" class="btn btn--primary" :disabled="!projectId || submitting">
        {{ submitting ? '正在入库…' : '确认入库' }}
      </button>
    </form>
    <p v-if="error" role="alert"><SundayStatus kind="error">{{ error }}</SundayStatus></p>
    <p v-else-if="outcome" role="status"><SundayStatus kind="notice">{{ outcome }}</SundayStatus></p>
  </div>
</template>

<style scoped>
.received-library { display: grid; gap: var(--space-2, 8px); align-items: start; }
.received-library__target { display: flex; flex-wrap: wrap; align-items: end; gap: var(--space-2, 8px); }
.received-library label { display: grid; gap: var(--space-1, 4px); min-width: min(160px, 100%); max-width: 100%; --ui-select-layer: calc(var(--z-fullscreen, 900) + 1); }
.received-library label :deep(.ui-select-trigger) { min-height: 42px; }
.received-library p { margin: 0; font-size: 0.85em; }
</style>
