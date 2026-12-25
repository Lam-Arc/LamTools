<script setup lang="ts">
import ErrorFeedback from '@/components/ErrorFeedback.vue'
import { computed, inject, onBeforeUnmount, ref, useId, watch } from 'vue'
import { AudioLines, ArrowDownToLine, Check, LoaderCircle, Mic, Package, RefreshCw, Square, Volume2 } from 'lucide-vue-next'
import { hasSplitNative, splitNative } from '@/split/native'
import { coreUpdateStateKey, useCoreUpdateState } from '@/composables/useCoreUpdateState'
import { t } from '@/i18n'
import '@/styles/download-workbench.css'
import { DICTATION_MODULE } from '@/composer/dictationPreferences'
import { trainedVoiceId } from '@/speech/replyPlayback'
import { formatSpeechDownloadBytes as bytes } from '@/speech/formatSpeechDownloadBytes'
import { downloadIds, projectManagedDownload, updateIsInSharedTransferList, type DownloadAction, type DownloadId, type DownloadPayload, type DownloadStage, type ManagedDownloadRow } from '@/downloads/managedDownloads'

const props = defineProps<{ visible: boolean; requestRpc: (method: string, args?: DownloadPayload) => Promise<unknown> }>()
// user:“重做这个界面 UI，完全重做”+(任务阶段、容量与操作共享下载页的行式布局，不改原生任务身份)。
const titleId = useId()
const metadata = {
  recognition: { icon: Mic, name: '语音识别模块' },
  reading: { icon: Volume2, name: '语音播报模块' },
  workshop: { icon: AudioLines, name: '音色工坊依赖' },
  update: { icon: Package, name: 'Sunday 更新' },
}
const labels: Record<DownloadStage, string> = {
  checking: '正在读取状态', ready: '已就绪', missing: '待下载', download: '正在下载', verify: '正在校验',
  extract: '正在解包', prepare: '正在准备', failed: '下载未完成', cancelled: '已停止', training: '工坊正在训练',
  unsupported: '此设备暂不支持', idle: '未开始', install: '正在移交安装',
}
const payloads = ref<Partial<Record<DownloadId, DownloadPayload>>>({})
const readFailures = ref<Partial<Record<DownloadId, boolean>>>({})
const actionIssues = ref<Partial<Record<DownloadId, string>>>({})
const actionPending = ref<Partial<Record<DownloadId, DownloadAction>>>({})
const update = inject(coreUpdateStateKey, undefined) ?? useCoreUpdateState(props.requestRpc)
const refreshes = new Set<DownloadId>()
const active = new Set<DownloadStage>(['download', 'verify', 'extract', 'prepare', 'install'])
let timer: ReturnType<typeof setTimeout> | undefined
let discarded = false
let generation = 0
const ids = hasSplitNative() ? downloadIds : ['update'] as const
const rows = computed(() => ids
  .filter(id => id !== 'update' || !updateIsInSharedTransferList(update.hostProgress.value ?? undefined))
  .map(id => projectManagedDownload(id, id === 'update' ? update.hostProgress.value ?? {} : payloads.value[id], id === 'update' ? { ...update.checkedOffer.value } : undefined)))

const runningCount = computed(() => rows.value.filter(row => active.has(row.stage)).length)
function percentage(row: ManagedDownloadRow) {
  const { received, total } = row.progress || {}
  return received !== undefined && total && row.stage === 'download' ? Math.round(received / total * 100) : null
}
function stateIcon(row: ManagedDownloadRow) {
  return row.stage === 'ready' ? Check : active.has(row.stage) || row.stage === 'checking' ? LoaderCircle : undefined
}

function nativeCommand(id: DownloadId, request: DownloadPayload) {
  return splitNative<DownloadPayload>(id === 'recognition' ? 'native_dictation' : 'native_read_aloud', { request })
}
const current = (token: number) => !discarded && props.visible && token === generation

async function pollRow(id: DownloadId, token: number) {
  if (id === 'update') { await update.syncFromHost(); return }
  if (refreshes.has(id) || actionPending.value[id]) return
  refreshes.add(id)
  try {
    const reply = await nativeCommand(id, { kind: id === 'workshop' ? 'workshop_download_status' : 'status' })
    if (current(token) && !actionPending.value[id]) {
      payloads.value[id] = reply
      readFailures.value[id] = false
    }
  } catch {
    if (current(token)) readFailures.value[id] = true
  } finally {
    refreshes.delete(id)
    if (props.visible && token !== generation) schedule(100)
  }
}
function schedule(ms: number) {
  clearTimeout(timer)
  if (!discarded && props.visible) timer = setTimeout(() => { void poll() }, ms)
}
async function poll() {
  const token = generation
  await Promise.all(ids.map(id => pollRow(id, token)))
  if (current(token)) schedule(rows.value.some(row => active.has(row.stage)) ? 850 : 3500)
}
watch(() => props.visible, visible => {
  generation++
  clearTimeout(timer)
  if (visible) void poll()
}, { immediate: true })
onBeforeUnmount(() => { discarded = true; generation++; clearTimeout(timer) })

async function act(row: ManagedDownloadRow, action: DownloadAction) {
  const id = row.id
  if (actionPending.value[id] || readFailures.value[id] || (action === 'cancel' ? !row.cancel : row.action !== action)) return
  actionPending.value[id] = action
  actionIssues.value[id] = ''
  // Invalidate any status request that was started before the explicit click.
  generation++
  try {
    let reply: DownloadPayload
    if (id === 'update') {
      if (action === 'check') await update.check()
      else if (action === 'install') await update.runInstaller()
      else if (action === 'cancel') await update.cancelDownload()
      else void update.downloadInstaller()
      return
    } else if (id === 'workshop') {
      reply = await nativeCommand(id, { kind: action === 'cancel' ? 'workshop_cancel_prepare' : 'workshop_download_prepare' })
    } else {
      reply = await nativeCommand(id, action === 'cancel' ? { kind: 'cancel_install' }
        : { kind: 'install', pack: id === 'reading' ? trainedVoiceId : DICTATION_MODULE })
    }
    if (discarded) return
    if (reply.issue && !reply.setup && !('ready' in reply) && !('trained' in reply)) {
      actionIssues.value[id] = issueText(String(reply.issue))
    } else {
      payloads.value[id] = reply
    }
  } catch (err) {
    if (!discarded) actionIssues.value[id] = id === 'update' && err instanceof Error ? err.message
      : t('暂时无法完成操作，请稍后重试。')
  } finally {
    actionPending.value[id] = undefined
    schedule(80)
  }
}
function statusText(row: ManagedDownloadRow) {
  if (readFailures.value[row.id]) return t('连接暂不可用，正在重新读取')
  if (row.id === 'update' && row.stage === 'ready' && row.action === 'install') return t('已下载并校验，待安装')
  if (row.id === 'update' && row.stage === 'ready') return t('已是最新版本')
  if (row.stage === 'failed') {
    if (row.failedPhase === 'verify' || row.issue === 'integrity') return t('文件校验未完成')
    if (row.failedPhase === 'extract') return t('解包未完成')
  }
  return t(labels[row.stage])
}
function issueText(issue: string) {
  const key = ({
    network: '网络中断，可重试。',
    space: '磁盘空间不足。',
    disk: '无法写入，请检查空间或权限。',
    integrity: '文件未通过校验，请重试。',
    busy: '已有任务正在进行，请稍后重试。',
    unsupported: '此设备暂不支持',
    cancelled: '已停止',
  } as Record<string,string>)[issue]
  return key ? t(key) : t('下载未完成，请重试。')
}
function detail(row: ManagedDownloadRow) {
  if (row.stage === 'download' && row.progress) {
    const { received, total } = row.progress
    if (received !== undefined && total !== undefined) {
      return t(row.currentFile ? '当前文件 {received} / {total}' : '{received} / {total}', { received: bytes(received), total: bytes(total) })
    }
    if (received) return t('已接收 {received}，总量待确认', { received: bytes(received) })
  }
  if (row.stage === 'missing' || row.stage === 'failed' || row.stage === 'cancelled') {
    if (row.missing === 0 && !row.additional) return t('已缓存，无需下载')
    if (row.missing !== undefined && row.additional) return row.missing > 0
      ? t('已知缺件 {size}，另有组件大小待确认', { size: bytes(row.missing) })
      : t('部分组件大小待确认')
    if (row.missing !== undefined) return t('还需下载 {size}', { size: bytes(row.missing) })
  }
  return ''
}
function actionText(row: ManagedDownloadRow) {
  if (row.action === 'install') return t('安装更新')
  if (row.action === 'check') return t('检查更新')
  if (row.stage === 'failed' || row.stage === 'cancelled') return t('重试')
  if (row.missing === 0 && !row.additional) return t('准备')
  return t('开始下载')
}
</script>

<template>
  <section class="managed-downloads download-section" :aria-labelledby="titleId" data-managed-downloads data-download-section="components">
    <header class="download-section__heading">
      <h2 :id="titleId">{{ t('应用与组件') }}</h2>
      <span class="download-section__hint">{{ runningCount ? t('{count} 个任务进行中', { count: runningCount }) : t('语音能力与应用更新') }}</span>
    </header>
    <ul class="download-list">
      <li v-for="row in rows" :key="row.id" class="download-row" :data-download-id="row.id" :data-stage="row.stage">
        <span class="download-row__icon"><component :is="metadata[row.id].icon" :size="19" :stroke-width="1.65" aria-hidden="true" /></span>
        <div class="download-row__body">
          <div class="download-row__title"><strong>{{ t(metadata[row.id].name) }}</strong><span v-if="row.version" class="download-row__version">{{ row.version }}</span></div>
          <div class="download-row__meta">
            <span class="download-state" :class="{ 'is-error': row.stage === 'failed' || readFailures[row.id] }" role="status">
              <component v-if="stateIcon(row) && !readFailures[row.id]" :is="stateIcon(row)" :class="{ 'download-spin': active.has(row.stage) || row.stage === 'checking' }" :size="12" aria-hidden="true" />
              {{ statusText(row) }}
            </span>
            <span v-if="detail(row)" class="download-row__size">{{ detail(row) }}</span>
          </div>
          <div v-if="percentage(row) !== null && !readFailures[row.id]" class="download-row__progress">
            <progress class="download-progress" :value="row.progress?.received" :max="row.progress?.total" :aria-label="t(metadata[row.id].name)" />
            <span>{{ percentage(row) }}%</span>
          </div>
          <p v-if="(row.id === 'update' && update.installError.value) || actionIssues[row.id] || (row.stage === 'failed' && row.issue)" class="download-error" role="alert">
            {{ actionIssues[row.id] || (row.id === 'update' ? row.issue : issueText(row.issue)) }}
            <ErrorFeedback :area="'Downloads / ' + row.id" :error="actionIssues[row.id] || row.issue || (row.id === 'update' ? update.installError.value : '')" />
          </p>
        </div>
        <div class="download-row__actions">
          <button v-if="row.cancel" class="btn btn--secondary download-action" type="button" :disabled="Boolean(actionPending[row.id] || readFailures[row.id])" @click="act(row, 'cancel')">
            <Square :size="12" aria-hidden="true" />{{ actionPending[row.id] === 'cancel' ? t('正在停止') : t('停止') }}
          </button>
          <button v-else-if="row.action" class="btn btn--secondary download-action" type="button" :disabled="Boolean(actionPending[row.id] || readFailures[row.id])" @click="act(row, row.action)">
            <component :is="row.action === 'check' ? RefreshCw : ArrowDownToLine" :size="14" aria-hidden="true" />{{ actionPending[row.id] ? t('处理中') : actionText(row) }}
          </button>
        </div>
      </li>
    </ul>
  </section>
</template>
