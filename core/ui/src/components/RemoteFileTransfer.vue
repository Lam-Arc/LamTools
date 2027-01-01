<script setup lang="ts">
import SundayStatus from '@/components/SundayStatus.vue'
import { ArrowLeft, ChevronRight, Download, Folder, Upload  } from 'lucide-vue-next'
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import SundaySegmented from './SundaySegmented.vue'
import { trapDialogTab } from '@/composables/trapDialogTab'
import { formatBytes } from '@/transfer/shape'
import type { RemoteFileTransferService, RemoteLibraryEntry } from '@/remote-desktop/file-transfer'

const props = defineProps<{ service: RemoteFileTransferService; embedded?:boolean; sendOnly?: boolean; targetName?: string; closeLabel?: string }>()
const emit = defineEmits<{ close: [] }>()
const backButton = ref<HTMLButtonElement>()
const mode = ref('send')
const modes = [{ value: 'send', label: '发送文件' }, { value: 'download', label: '下载文件' }]
const directory = ref<{ entries: RemoteLibraryEntry[]; path: string; parent: string }>()
const listing = ref(false)
const sending = ref(false)
const downloading = ref('')
const sendError = ref('')
const downloadError = ref('')
const browseFailure = ref<{ path: string; message: string }>()
const error = computed(() => mode.value === 'send' ? sendError.value : (browseFailure.value?.message || downloadError.value))
let serviceGeneration = 0

onMounted(() => backButton.value?.focus({ preventScroll: true }))
onBeforeUnmount(() => { serviceGeneration++ })

watch(() => props.service, () => {
  serviceGeneration++
  directory.value = undefined
  listing.value = false
  sending.value = false
  downloading.value = ''
  sendError.value = ''
  downloadError.value = ''
  browseFailure.value = undefined
  if (mode.value === 'download') void list('')
}, { flush: 'sync' })

function messageOf(cause: unknown) {
  return cause instanceof Error ? cause.message : String(cause)
}

async function list(path: string) {
  if (listing.value) return
  const generation = serviceGeneration
  listing.value = true
  browseFailure.value = undefined
  downloadError.value = ''
  try {
    const result = await props.service.list(path)
    if (generation === serviceGeneration) directory.value = result
  }
  catch (cause) {
    if (generation === serviceGeneration) browseFailure.value = { path, message: messageOf(cause) }
  }
  finally { if (generation === serviceGeneration) listing.value = false }
}

function selectMode(next: string) {
  mode.value = next
  if (next === 'download' && !directory.value && !browseFailure.value) void list('')
}

async function send() {
  if (sending.value) return
  const generation = serviceGeneration
  sending.value = true
  sendError.value = ''
  try { await props.service.send() }
  catch (cause) { if (generation === serviceGeneration) sendError.value = messageOf(cause) }
  finally { if (generation === serviceGeneration) sending.value = false }
}

async function download(entry: RemoteLibraryEntry) {
  if (downloading.value) return
  const generation = serviceGeneration
  // Selecting a file is a new intent, not another attempt at the failed folder.
  browseFailure.value = undefined
  downloading.value = entry.path
  downloadError.value = ''
  try { await props.service.download(entry) }
  catch (cause) { if (generation === serviceGeneration) downloadError.value = messageOf(cause) }
  finally { if (generation === serviceGeneration) downloading.value = '' }
}
</script>

<template>
  <!-- user:“文件传输：全屏页面（和libary合作）：发送文件/下载文件”+(保留远控会话，单独全屏浏览与选择文件)。 -->
  <section class="remote-files" :class="{'is-inline-transfer':embedded}" :role="embedded ? undefined : 'dialog'" :aria-modal="embedded ? undefined : true" aria-label="文件传输" @keydown.esc="!embedded && ($event.stopPropagation(),$event.preventDefault(),emit('close'))" @keydown.tab="!embedded && trapDialogTab($event)">
    <header class="remote-files__header">
      <button ref="backButton" type="button" class="btn btn--ghost" :aria-label="closeLabel || '返回远控'" @click="emit('close')"><ArrowLeft :size="20" aria-hidden="true" /></button>
      <div><h2>文件传输</h2><p v-if="targetName" class="remote-files__target">{{ targetName }}</p></div>
    </header>
    <div class="remote-files__body">
      <SundaySegmented v-if="!sendOnly" :model-value="mode" :options="modes" label="传输方向" @update:model-value="selectMode" />
      <p v-if="error" class="remote-files__error" role="alert"><SundayStatus kind="error">{{ error }}</SundayStatus></p>
      <div v-if="mode === 'send'" class="remote-files__send">
        <button type="button" class="btn btn--primary" aria-label="选择本机文件" :disabled="sending" @click="send">
          <Upload :size="17" aria-hidden="true" />{{ sending ? '正在发送…' : '选择本机文件' }}
        </button>
      </div>
      <section v-else aria-label="电脑 Library">
        <div class="remote-files__location">
          <h3>电脑 Library</h3>
          <button v-if="directory?.path" type="button" class="btn btn--ghost" :disabled="listing" @click="list(directory.parent)">上一级</button>
          <button v-if="browseFailure && !listing" type="button" class="btn btn--ghost" @click="list(browseFailure.path)">重试</button>
          <button v-else-if="downloadError && !listing" type="button" class="btn btn--ghost" @click="list(directory?.path ?? '')">刷新</button>
        </div>
        <p v-if="directory?.path" class="remote-files__path">{{ directory.path }}</p>
        <p v-if="listing" role="status"><SundayStatus kind="loading">正在读取文件…</SundayStatus></p>
        <ul v-else-if="directory?.entries.length" class="remote-files__list">
          <li v-for="entry in directory.entries" :key="entry.path">
            <button v-if="entry.folder" type="button" @click="list(entry.path)">
              <Folder :size="17" aria-hidden="true" /><span>{{ entry.name }}</span><ChevronRight :size="16" aria-hidden="true" />
            </button>
            <button v-else type="button" :aria-label="'下载 ' + entry.name" :disabled="Boolean(downloading)" @click="download(entry)">
              <Download :size="17" aria-hidden="true" /><span>{{ entry.name }}</span><small>{{ downloading === entry.path ? '正在下载…' : formatBytes(entry.size) }}</small>
            </button>
          </li>
        </ul>
        <p v-else-if="directory && !error"><SundayStatus kind="empty">此处没有文件。</SundayStatus></p>
      </section>
    </div>
  </section>
</template>

<style scoped>
.remote-files { position: fixed; inset: 0; z-index: var(--z-fullscreen, 900); display: flex; flex-direction: column; overflow: auto; color: var(--theme-main-text, #f3f6fc); background: var(--theme-main-background, #181c23); padding-block: env(safe-area-inset-top) env(safe-area-inset-bottom); }
.remote-files__header { display: flex; align-items: center; gap: var(--space-2, 8px); padding: var(--space-2, 8px) max(var(--space-4, 16px), env(safe-area-inset-left)); border-bottom: 1px solid var(--theme-main-border, #394250); }
.remote-files__header h2 { margin: 0; font-size: 18px; }
.remote-files__body { width: min(100%, 760px); margin-inline: auto; padding: var(--space-4, 16px); }
.remote-files__body > .sunday-segmented { width: 100%; }
.remote-files__body > .sunday-segmented :deep(button) { flex: 1; min-height: var(--interaction-height-lg, 42px); }
.remote-files__send { padding-block: var(--space-5, 24px); }
.remote-files__location { display: flex; align-items: center; gap: var(--space-2, 8px); margin-top: var(--space-4, 16px); }
.remote-files__location h3 { flex: 1; margin: 0; font-size: 15px; }
.remote-files__path { overflow-wrap: anywhere; font-size: 12px; color: color-mix(in srgb, currentColor 65%, transparent); }
.remote-files__list { list-style: none; margin: var(--space-3, 12px) 0; padding: 0; border: 1px solid var(--theme-main-border, #394250); border-radius: var(--radius, 12px); corner-shape: var(--sunday-g2-corner, superellipse(2)); overflow: hidden; }
.remote-files__list li + li { border-top: 1px solid var(--theme-main-border, #394250); }
.remote-files__list button { width: 100%; min-height: 44px; display: flex; align-items: center; gap: var(--space-3, 12px); padding: var(--space-2, 8px) var(--space-3, 12px); border: 0; background: transparent; color: inherit; text-align: start; }
.remote-files__list button:hover { background: color-mix(in srgb, currentColor var(--alpha-hover, 8%), transparent); }
.remote-files__list button span { flex: 1; overflow-wrap: anywhere; }
.remote-files__list button small { flex-shrink: 0; }
.remote-files__error { color: var(--red, #f5555d); overflow-wrap: anywhere; }
.remote-files__target { margin: 3px 0 0; font-size: 12px; overflow-wrap: anywhere; }
.remote-files.is-inline-transfer{position:static;inset:auto;z-index:auto;padding:0;background:transparent;overflow:visible;}
</style>
