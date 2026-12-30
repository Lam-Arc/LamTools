<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { AudioLines, Check, Download, Mic, Play, Square, Volume2 } from 'lucide-vue-next'
import { t } from '@/i18n/index.ts'
import { formatSpeechDownloadBytes as formattedBytes } from '@/speech/formatSpeechDownloadBytes'
import { splitNative } from '@/split/native'
import { DICTATION_MODULE } from '@/composer/dictationPreferences'
import { isTrainedReadingVoice, trainedVoiceId, trainedVoiceStatus, type TrainedVoiceStatus } from '@/speech/replyPlayback'

type Status = {
  busy: boolean
  checking?: boolean
  ready?: unknown
  pack?: string
  progress?: number
  issue?: string
  phase?: string
  downloads?: Partial<Record<typeof DICTATION_MODULE, number>>
  downloadReceivedBytes?: number
  downloadTotalBytes?: number
  trained?: TrainedVoiceStatus
  trainedVoices?: Partial<Record<typeof trainedVoiceId, TrainedVoiceStatus>>
}
const modules = [
  { id: 'recognition', name: '语音识别', description: '把麦克风里的话转成文字。', icon: Mic, method: 'native_dictation', pack: DICTATION_MODULE },
  { id: 'reading', name: '语音播报', description: '用 sunday 的声音读出回复。', icon: Volume2, method: 'native_read_aloud', pack: trainedVoiceId },
] as const
type Module = typeof modules[number]
type Id = Module['id']

const statuses = ref<Partial<Record<Id, Status>>>({})
const failures = ref<Partial<Record<Id, string>>>({})
const pending = ref<Partial<Record<Id, boolean>>>({})
const completedHere = ref<Partial<Record<Id, boolean>>>({})
const sample = ref<HTMLAudioElement>()
const playing = ref(false)
const sampleUnavailable = ref(false)
const sampleUrl = import.meta.env.BASE_URL + 'sunday-welcome.wav'
let active = true
let timer: ReturnType<typeof setInterval> | undefined
const requestIds = { recognition: 0, reading: 0 }
const polling = { recognition: false, reading: false }

function isReady(module: Module) {
  const status = statuses.value[module.id]
  if (!status) return false
  return module.id === 'recognition'
    ? Array.isArray(status.ready) && status.ready.includes(module.pack)
    : Boolean(trainedVoiceStatus(status, trainedVoiceId)?.ready)
}
function isBusy(module: Module) { return Boolean(statuses.value[module.id]?.busy) }
function mine(module: Module) {
  const status = statuses.value[module.id]
  return status && (!status.pack || status.pack === module.pack
    || (module.id === 'reading' && isTrainedReadingVoice(status.pack)))
}
function transfer(module: Module) {
  const status = statuses.value[module.id]
  const received = status?.downloadReceivedBytes
  const total = status?.downloadTotalBytes
  return mine(module) && typeof received === 'number' && typeof total === 'number'
    && Number.isSafeInteger(received) && Number.isSafeInteger(total) && total > 0 && received >= 0 && received <= total
    ? { received, total } : undefined
}
function percent(module: Module) {
  const progress = statuses.value[module.id]?.progress
  const bytes = transfer(module)
  // A zero status before the server knows the total is a placeholder, not 0%.
  if (typeof progress === 'number' && Number.isFinite(progress) && progress >= 0 && progress <= 100 && (progress > 0 || bytes)) {
    return Math.round(progress)
  }
  return bytes ? Math.floor(100 * bytes.received / bytes.total) : undefined
}
function unavailable(module: Module) {
  const status = statuses.value[module.id]
  return Boolean((mine(module) && status?.issue === 'unsupported') || (module.id === 'reading'
    && trainedVoiceStatus(status, trainedVoiceId)?.available === false))
}
function issue(module: Module) {
  const code = failures.value[module.id] || (mine(module) ? statuses.value[module.id]?.issue : undefined)
  switch (code) {
    case 'denied': case 'forbidden': case 'permission': return '下载被拒绝，请检查权限后重试。'
    case 'network': return '下载中断，请检查网络或 Sunday 代理设置。'
    case 'integrity': return '语音包校验失败，请重新下载。'
    case 'space': case 'disk': return '无法保存语音包，请检查磁盘空间和写入权限。'
    default: return code ? '暂时无法准备语音模块，请重试。' : ''
  }
}
function isCachedInstall(module: Module) {
  if (module.id === 'recognition') return statuses.value.recognition?.downloads?.[DICTATION_MODULE] === 0 && !isReady(module)
  const trained = trainedVoiceStatus(statuses.value[module.id], trainedVoiceId)
  return trained?.available === true && trained.ready === false && trained.bytes === 0
}
function sizeLabel(module: Module, busy: boolean, loading: boolean, cached: boolean) {
  const status = statuses.value[module.id]
  if (busy) {
    if (status?.phase === 'verify' || status?.phase === 'extract') return ''
    const bytes = transfer(module)
    return bytes ? t('已下载 {received} / {total}', {
      received: formattedBytes(bytes.received), total: formattedBytes(bytes.total),
    }) : ''
  }
  if (loading) return ''
  if (cached) return t('已缓存，无需下载')
  const trained = module.id === 'reading' ? trainedVoiceStatus(status, trainedVoiceId) : undefined
  const size = module.id === 'recognition' ? status?.downloads?.[DICTATION_MODULE] : trained?.bytes
  if (typeof size === 'number' && Number.isSafeInteger(size) && size > 0) {
    return t('约 {size} 下载量', { size: formattedBytes(size) })
  }
  const model = trained?.modelBytes
  if (typeof model === 'number' && Number.isSafeInteger(model) && model > 0) {
    return t('共享模型 {size}，CUDA 运行组件待定', { size: formattedBytes(model) })
  }
  return t('下载大小待确认')
}
async function request(module: Module, kind: 'status' | 'install') {
  const id = module.id
  if (!active || pending.value[id] || (kind === 'status' && polling[id])) return
  const revision = ++requestIds[id]
  if (kind === 'install') pending.value[id] = true
  else polling[id] = true
  try {
    const status = await splitNative<Status>(module.method, { request: kind === 'status' ? { kind } : { kind, pack: module.pack } })
    if (!active || revision !== requestIds[id] || status.checking) return
    statuses.value[id] = status
    failures.value[id] = ''
  } catch (cause) {
    if (active && revision === requestIds[id]) {
      const code = typeof cause === 'object' && cause !== null && 'code' in cause ? cause.code
        : cause instanceof Error ? cause.message : cause
      failures.value[id] = /denied|forbidden|permission|not allowed|unauthorized/i.test(String(code)) ? 'denied' : 'unavailable'
    }
  } finally {
    if (kind === 'status') polling[id] = false
    else if (active && revision === requestIds[id]) pending.value[id] = false
  }
}
function download(module: Module) {
  if (!isReady(module) && !isBusy(module) && !unavailable(module)) void request(module, 'install')
}
const rows = computed(() => modules.map(module => {
  const ready = isReady(module)
  const busy = isBusy(module)
  const loading = !statuses.value[module.id] && !failures.value[module.id]
  const notSupported = unavailable(module)
  const cached = isCachedInstall(module)
  const requesting = Boolean(pending.value[module.id])
  const ownedDownload = busy && !!mine(module)
  const showProgress = !ready && !notSupported && (requesting || ownedDownload)
  const stage = statuses.value[module.id]?.phase
  const unpacking = stage === 'extract'
  const checking = stage === 'verify'
  const p = showProgress && ownedDownload && !requesting && !unpacking && !checking ? percent(module) : undefined
  const error = !busy && !ready && !notSupported && issue(module)
  const label = ready ? '已就绪'
    : showProgress ? (unpacking ? '正在解包' : checking ? '正在校验' : cached ? '处理中' : '下载中')
    : busy ? '下载中' : error ? '重试' : cached ? '安装' : '下载'
  return {
    ...module, ready, label, cached, error: Boolean(error), p, showProgress,
    sizeLabel: ready || notSupported ? '' : sizeLabel(module, busy, loading, cached),
    status: ready ? '已就绪'
      : notSupported ? '此设备不支持此语音模块。'
      : requesting ? '正在启动下载…'
      : busy ? (mine(module) ? (unpacking ? '正在解包' : checking ? '正在校验' : '正在后台准备语音模块') : '另一项下载正在进行')
      : loading ? '正在检查下载状态…'
      : error || '尚未下载',
    disabled: ready || busy || loading || notSupported || requesting,
  }
}))
watch(rows, (current, previous) => {
  // An already installed module enters ready without replaying completion.
  for (const [i, row] of current.entries()) {
    if (!row.ready) completedHere.value[row.id] = false
    else if (previous[i]?.showProgress) completedHere.value[row.id] = true
  }
})
async function toggleSample() {
  const audio = sample.value
  if (!audio) return
  if (!audio.paused) {
    audio.pause()
    audio.currentTime = 0
    return
  }
  try { await audio.play() }
  catch (cause) {
    if (cause instanceof DOMException && cause.name === 'AbortError') return
    sampleUnavailable.value = true
  }
}
function refresh() { for (const module of modules) void request(module, 'status') }
onMounted(() => { refresh(); timer = setInterval(refresh, 1500) })
onBeforeUnmount(() => {
  active = false
  if (timer !== undefined) clearInterval(timer)
  sample.value?.pause()
})
</script>

<template>
  <div class="voice-setup" data-onboarding-voice>
    <section v-for="row in rows" :key="row.id" class="voice-module" :data-voice-module="row.id">
      <div class="voice-module-icon"><component :is="row.icon" :size="21" aria-hidden="true" /></div>
      <div class="voice-module-main">
        <h3>{{ t(row.name) }}</h3>
        <p>{{ t(row.description) }}</p>
        <span :role="row.error ? 'alert' : undefined" class="voice-module-state">
          {{ t(row.status) }}<template v-if="row.showProgress && row.p !== undefined"> · {{ row.p }}%</template>
        </span>
        <progress v-if="row.showProgress" class="sr-only" max="100" :value="row.p" :aria-label="t(row.name)" />
      </div>
      <div class="voice-module-action">
        <button class="btn btn--secondary voice-download voice-download--module" type="button" :disabled="row.disabled"
          :class="{ 'voice-download--working': row.showProgress, 'voice-download--ready': row.ready,
            'voice-download--complete': completedHere[row.id] }"
          :aria-busy="row.showProgress || undefined"
          :aria-label="row.disabled || row.error ? t(row.name) + ' · ' + t(row.label)
            : t(row.cached ? '安装{module}' : '下载{module}', { module: t(row.name) })"
          @click="download(row)">
          <Check v-if="row.ready" class="voice-download__check" :size="16" aria-hidden="true" />
          <Download v-else :size="16" aria-hidden="true" />
          <span class="voice-download__label" :data-reserve="t('下载中')"><span>{{ t(row.label) }}</span></span>
          <span v-if="row.showProgress" class="voice-download__track" aria-hidden="true">
            <span v-if="row.p !== undefined" class="voice-download__fill"
              :style="{ '--voice-download-progress': row.p / 100 }" />
            <span v-else class="voice-download__sweep" />
          </span>
        </button>
        <small v-if="row.sizeLabel" class="voice-module-size">{{ row.sizeLabel }}</small>
      </div>
    </section>
    <section class="voice-sample" aria-labelledby="onboarding-sample-title">
      <div class="voice-module-icon"><AudioLines :size="21" aria-hidden="true" /></div>
      <div class="voice-module-main">
        <h3 id="onboarding-sample-title">{{ t('示例语音') }}</h3>
        <p>{{ t('你好，欢迎来到 sunday') }}</p>
        <p v-if="sampleUnavailable" role="status">{{ t('示例语音暂不可用。') }}</p>
        <p v-else>{{ t('随应用附带，无需下载模型。') }}</p>
      </div>
      <button class="btn btn--secondary voice-download" type="button" :disabled="sampleUnavailable" @click="toggleSample">
        <Square v-if="playing" :size="15" aria-hidden="true" />
        <Play v-else :size="15" aria-hidden="true" />
        {{ t(playing ? '停止试听' : '试听') }}
      </button>
      <audio ref="sample" :src="sampleUrl" preload="metadata" hidden @play="playing = true"
        @pause="playing = false" @ended="playing = false" @error="sampleUnavailable = true" />
    </section>
    <p class="voice-note">{{ t('离开这里，下载也会继续。可在「下载」或语音设置查看进度。') }}</p>
  </div>
</template>

<style scoped>
.voice-setup { display:grid; gap:12px; }
.voice-module,.voice-sample { display:grid; grid-template-columns:auto minmax(0,1fr) auto; align-items:start; gap:14px; padding:16px; border:1px solid var(--theme-main-border); border-radius:var(--radius); corner-shape: var(--sunday-g2-corner, superellipse(2)); }
.voice-sample { border-style:dashed; }
.voice-module-icon { display:grid; place-items:center; width:38px; height:38px; border-radius:var(--radius-sm); corner-shape: var(--sunday-g2-corner, superellipse(2)); background:color-mix(in srgb,currentColor 8%,transparent); }
.voice-module-main { display:grid; gap:4px; }
.voice-module-main h3,.voice-module-main p,.voice-note { margin:0; }
.voice-module-main h3 { font-size:15px; font-weight:650; }
.voice-module-main p,.voice-note,.voice-module-state { font-size:13px; line-height:1.5; color:color-mix(in srgb,currentColor 72%,transparent); }
.voice-module-state { font-variant-numeric:tabular-nums; }
.voice-module-state[role=alert] { color:var(--red); }
.voice-module-action { display:grid; justify-items:end; gap:5px; }
.voice-module-size { color:color-mix(in srgb,currentColor 65%,transparent); font-size:12px; font-variant-numeric:tabular-nums; text-align:end; }
.voice-download { min-width:5.5em; justify-content:center; }
.voice-download--module { position:relative; }
.voice-download--working:disabled,.voice-download--ready:disabled { opacity:1; }
.voice-download__label { display:grid; text-align:center; }
.voice-download__label::before {
  content:attr(data-reserve); grid-area:1 / 1; visibility:hidden;
}
.voice-download__label > span { grid-area:1 / 1; }
.voice-download__track {
  position:absolute; inset-inline:10px; inset-block-end:3px;
  height:2px; overflow:hidden; border-radius:1px; corner-shape: round; pointer-events:none;
  background:color-mix(in srgb,currentColor 18%,transparent);
}
.voice-download__fill,.voice-download__sweep {
  display:block; height:100%; border-radius:inherit; corner-shape: inherit;
  background:currentColor;
}
.voice-download__fill {
  transform:scaleX(var(--voice-download-progress));
  transform-origin:left;
  transition:transform 220ms cubic-bezier(.25,1,.5,1);
}
.voice-download__sweep {
  width:32%;
  animation:voice-download-sweep 1.05s cubic-bezier(.4,0,.6,1) infinite alternate;
}
.voice-download--complete .voice-download__check {
  animation:voice-download-check 180ms cubic-bezier(.25,1,.5,1) both;
}
@keyframes voice-download-sweep {
  from { transform:translateX(-12%); }
  to { transform:translateX(224%); }
}
@keyframes voice-download-check {
  from { opacity:0; transform:translateY(1px) scale(.86); }
  to { opacity:1; transform:translateY(0) scale(1); }
}
@media (prefers-reduced-motion:reduce) {
  .voice-download__fill { transition:none; }
  .voice-download__sweep { animation:none; transform:translateX(106%); }
  .voice-download--complete .voice-download__check { animation:none; }
}
.voice-note { margin-inline:2px; }
@media(max-width:420px) {
  .voice-module,.voice-sample { grid-template-columns:auto minmax(0,1fr); gap:10px; padding:12px; }
  .voice-module-action,.voice-sample > .voice-download { grid-column:2; justify-self:start; }
  .voice-module-action { justify-items:start; }
}
</style>
