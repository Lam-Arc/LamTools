<template>
  <!-- user:“好他妈丑，重做，按照最优秀的标准，全力以赴”+(重排朗读设置的信息层级，复用 Sunday 控件，不改变语音能力)。 -->
  <section class="synthesis" aria-labelledby="speech-synthesis-title" data-ui-id="settings.speech-synthesis">
    <header class="synthesis-heading">
      <div><h2 id="speech-synthesis-title">朗读</h2><p>让助手的回复，有你喜欢的声音。</p></div>
      <span class="local-label"><Volume2 :size="14" aria-hidden="true" /> 本机合成</span>
    </header>
    <p v-if="!available" class="availability" role="status">请在 Sunday Windows 桌面版使用朗读和音色训练。</p>
    <template v-else>
      <div class="reading-panel">
        <div class="voice-selection">
          <span class="voice-symbol" aria-hidden="true"><AudioLines :size="30" :stroke-width="1.4" /></span>
          <div class="voice-field"><label>默认音色</label>
            <UiSelect :model-value="prefs.voice" :options="voiceOptions" aria-label="默认音色" :menu-min-width="240" @update:model-value="chooseVoice" />
          </div>
          <div class="voice-readiness"><span>{{ packStatus }}</span></div>
        </div>
        <div v-if="!isWorkshopVoice(prefs.voice) && !isRetiredReadingVoice(prefs.voice)" class="voice-controls">
          <div class="control-field"><span>语气</span><UiSelect :model-value="prefs.style" :options="styleOptions" aria-label="语气" :menu-min-width="180" @update:model-value="chooseStyle" /></div>
          <div class="control-field"><span>朗读速度</span><UiSelect :model-value="String(prefs.rate)" :options="speedOptions.map(rate => ({ value: String(rate), label: rate + '×' }))" aria-label="朗读速度" :menu-min-width="140" @update:model-value="chooseRate" /></div>
        </div>
        <div class="preview-row">
          <div class="preview-copy"><Headphones :size="16" aria-hidden="true" /><span role="status">{{ playbackStatus || backgroundDownloadStatus || '听听这个声音，再决定。' }}</span></div>
          <button v-if="player?.state.mode === 'ask'" class="btn btn--primary" type="button" @click="player.check(true)">{{ previewPrepareLabel }}</button>
          <button v-else-if="player && player.state.mode !== 'error'" class="btn btn--secondary" type="button" @click="stop"><Square :size="14" aria-hidden="true" />停止试听</button>
          <button v-else data-voice-preview class="btn btn--primary" type="button" :disabled="missingVoice || unsupportedStudio || isRetiredReadingVoice(prefs.voice)" @click="preview()"><Play :size="14" aria-hidden="true" />试听</button>
        </div>
      </div>
      <div class="subtitle-row" data-ui-id="settings.desktop-subtitles-speak">
        <div><h3>朗读桌面字幕</h3><p>你说话时自动让声，结束后接着读。</p></div>
        <SundaySwitch v-model="subtitleSpeech" label="朗读桌面字幕" @update:model-value="setDesktopSubtitlesSpeak" />
      </div>
      <button data-voice-workshop-open class="workshop-entry" type="button" @click="openWorkshop">
        <span class="workshop-entry-icon" aria-hidden="true"><AudioLines :size="22" :stroke-width="1.5" /></span>
        <span class="workshop-entry-copy"><strong>音色工坊</strong><small>从一组录音开始，训练你的专属音色。</small></span>
        <span class="workshop-entry-action">打开工坊 <ArrowUpRight :size="16" aria-hidden="true" /></span>
      </button>
      <Teleport to="body">
        <VoiceWorkshop v-if="workshop" :playback="status?.sharedPlayback"
          :previewing="!!player && player.state.mode !== 'error'" :preview-error="player?.state.mode === 'error' ? playbackStatus : ''"
          :preview-status="playbackStatus" :preview-needs-preparation="player?.state.mode === 'ask'" :preview-prepare-label="previewPrepareLabel"
          @close="closeWorkshop" @applied="applyVoice" @preview="previewCustom" @stop-preview="stop" @prepare-preview="player?.check(true)" />
      </Teleport>
    </template>
  </section>
</template>
<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, shallowRef, watch } from 'vue'
import { AudioLines, ArrowUpRight, Headphones, Play, Square, Volume2 } from 'lucide-vue-next'
import SundaySwitch from '@/components/SundaySwitch.vue'
import UiSelect from '@/components/UiSelect.vue'
import '@/styles/sunday-controls.css'
import VoiceWorkshop from '@/components/VoiceWorkshop.vue'
import { t } from '@/i18n/index.ts'
import { hasSplitNative, splitNative } from '@/split/native'
import { availableTrainedVoices, isRetiredReadingVoice, isTrainedReadingVoice, isWorkshopVoice, preferences, rates, recommendPrimaryReadingVoice, ReplyPlayback, saveReadingPreferences, styles, trainedVoiceId, trainedVoices, trainedVoiceStatus, voices, sharedPlaybackMissing, type SharedPlaybackStatus, type TrainedVoiceCatalog, type TrainedVoiceStatus } from '@/speech/replyPlayback'

type Voice = { id: ReturnType<typeof preferences>['voice']; label: string; sharedPlayback?: boolean }
type Status = { busy?: boolean; checking?: boolean; phase?: string; progress?: number; pack?: string; issue?: string; ready?: boolean; studio?: { ready?: boolean; available?: boolean }; trained?: TrainedVoiceStatus; trainedVoices?: TrainedVoiceCatalog; sharedPlayback?: SharedPlaybackStatus }
import { desktopSubtitlesSpeak, setDesktopSubtitlesSpeak } from '@/speech/subtitleVoicePreference'

const subtitleSpeech = ref(desktopSubtitlesSpeak())
const prefs = reactive(preferences())
const player = shallowRef<ReplyPlayback>()
const status = ref<Status>()
const custom = ref<Voice[]>([])
const catalogLoaded = ref(false)
const workshop = ref(false)
const available = hasSplitNative() && typeof AudioContext !== 'undefined' && (!navigator.platform || navigator.platform === 'Win32') && !/Android/i.test(navigator.userAgent)
let disposed = false
let statusPending = false
let statusTimer: ReturnType<typeof setInterval> | undefined

const voiceOptions = computed(() => [
  ...availableTrainedVoices(status.value).map(value => ({ value, label: trainedVoices[value].label + ' · ' + trainedVoices[value].tone })),
  { value: 'star', label: availableTrainedVoices(status.value).length ? '旧版高保真' : voices.star + ' · 高保真', disabled: status.value?.studio?.available === false },
  ...(isRetiredReadingVoice(prefs.voice) ? [{ value: prefs.voice, label: '原轻量音色已下线', disabled: true }] : []),
  ...custom.value.map(voice => ({ value: voice.id, label: voice.label + ' · 我的音色' })),
  ...(isTrainedReadingVoice(prefs.voice) && status.value && !trainedVoiceStatus(status.value, prefs.voice)?.available
    ? [{ value: prefs.voice, label: trainedVoices[prefs.voice].label + ' · 当前不可用', disabled: true }] : []),
  ...(missingVoice.value ? [{ value: prefs.voice, label: '未找到的本地音色', disabled: true }] : []),
])
const styleOptions = Object.entries(styles).map(([value, label]) => ({ value, label }))
function chooseVoice(value: string) { prefs.voice = value as typeof prefs.voice; save(true) }
function chooseStyle(value: string) { prefs.style = value as typeof prefs.style; save() }
function chooseRate(value: string) { prefs.rate = Number(value); save() }
const speedOptions = computed(() => (prefs.voice === 'star' || isTrainedReadingVoice(prefs.voice)) ? [.9, 1, 1.1] : rates)
const selectedCustom = computed(() => custom.value.find(voice => voice.id === prefs.voice))
const missingVoice = computed(() => catalogLoaded.value && isWorkshopVoice(prefs.voice) && !selectedCustom.value)
const unsupportedStudio = computed(() => (prefs.voice === 'star' && status.value?.studio?.available === false)
  || (isTrainedReadingVoice(prefs.voice) && !!status.value && !trainedVoiceStatus(status.value, prefs.voice)?.available))
function assetSize(bytes: number) {
  return bytes >= 1e9 ? (bytes / 1e9).toFixed(2) + ' GB' : Math.ceil(bytes / 1e6) + ' MB'
}
const packStatus = computed(() => {
  if (isRetiredReadingVoice(prefs.voice)) return '此前选用的轻量音色已下线，请选择高保真音色。'
  if (isWorkshopVoice(prefs.voice)) {
    if (missingVoice.value) return '本机未找到此音色。'
    if (!catalogLoaded.value) return '正在检查本地音色。'
    if (!selectedCustom.value?.sharedPlayback) return '本地音色，试听时检查播报资源。'
    const shared = status.value?.sharedPlayback
    if (!shared) return '正在检查本地播报组件。'
    if (shared.issue) return errors[shared.issue] ?? '无法检查本地播报资源。'
    if (!shared.available) return '此设备不支持本地播报。'
    if (shared.ready) return '本地播报组件已就绪。'
    const details = sharedPlaybackMissing(shared.missing ?? [])
    return (details ? '缺少' + details : '本地播报资源未就绪') + (shared.bytes ? ' · 约 ' + assetSize(shared.bytes) : '')
  }
  if (unsupportedStudio.value) return '此设备不支持高保真音色，请选轻量音色。'
  if (!status.value) return '可试听或准备语音包。'
  const trained = isTrainedReadingVoice(prefs.voice) ? trainedVoiceStatus(status.value, prefs.voice) : undefined
  if (trained && !trained.ready) {
    const remaining = []
    if (!trained.runtimeReady) remaining.push(trained.runtimeBytes
      ? '一次性播放组件约 ' + assetSize(trained.runtimeBytes)
      : '播放组件已缓存，可本地安装')
    if (trained.modelBytes) remaining.push('共享模型约 ' + assetSize(trained.modelBytes))
    if (remaining.length) return remaining.join(' · ')
  }
  return (isTrainedReadingVoice(prefs.voice) ? trained?.ready : prefs.voice === 'star' ? status.value.studio?.ready : status.value.ready) ? '语音包已就绪。' : '首次试听前需要下载语音包。'
})
const errors: Record<string, string> = {
  memory: '显存不足，请释放显存后重试。', network: '下载中断，请检查网络或 Sunday 代理设置后重试。',
  space: '语音包安装空间不足。', integrity: '文件校验失败，请重新导入或下载缺失组件。',
  missing: '本机未找到此音色。', unsupported: '此设备不支持本地播报。',
  playback_setup_required: '本地播报资源未就绪，请准备后重试。', cancelled: '准备已取消，可重新准备。',
  denied: '下载被拒绝，请检查权限后重试。', permission: '无法访问本地文件，请检查权限后重试。',
  install: '未能安装播报组件，请重试。', busy: '正在准备播报资源，请稍后重试。',
  timeout: '准备播报超时，请重试。',
}
const backgroundDownloadStatus = computed(() => {
  const pack = status.value
  if (!pack?.busy) {
    if (pack?.issue === 'network') return t('下载中断，请检查网络或 Sunday 代理设置。')
    if (pack?.issue === 'denied' || pack?.issue === 'permission') return t('下载被拒绝，请检查权限后重试。')
    return ''
  }
  if (pack.phase === 'extract') return t('正在解包')
  if (pack.phase === 'verify') return t('正在校验语音包')
  const progress = Number.isFinite(pack.progress) && (pack.progress ?? 0) > 0 ? ' · ' + Math.round(Math.min(100, Math.max(0, pack.progress ?? 0))) + '%' : ''
  return t('正在后台准备语音模块') + progress
})
const playbackStatus = computed(() => {
  const state = player.value?.state
  if (!state) return ''
  if (state.mode === 'error') return errors[state.issue] ?? '试听未完成，请重试。'
  if (state.mode === 'ask') {
    const missing = isWorkshopVoice(state.prefs.voice) ? sharedPlaybackMissing(state.missingAssets) : ''
    const size = state.bytes ? '需要下载约 ' + assetSize(state.bytes) : '需要准备本地播报资源。'
    return [state.issue ? errors[state.issue] : '', missing ? '缺少' + missing : '', size].filter(Boolean).join(' · ')
  }
  if (state.mode === 'extract') return t('正在解包')
  if (state.mode === 'verify') return t('正在校验语音包')
  if (state.mode === 'download') return t('正在下载语音包') + (state.progress > 0 ? ' · ' + Math.round(state.progress) + '%' : '')
  return state.mode === 'playing' ? '正在试听' : '正在准备试听'
})
const previewPrepareLabel = computed(() => {
  const state = player.value?.state
  return state && (isTrainedReadingVoice(state.prefs.voice) || isWorkshopVoice(state.prefs.voice)) && !state.bytes
    ? '安装并试听' : '下载并试听'
})
async function refreshDownloadStatus() {
  if (disposed || statusPending) return
  statusPending = true
  try {
    const next = await splitNative<Status>('native_read_aloud', { request: { kind: 'status' } })
    if (disposed || next.checking) return
    status.value = next
    if (recommendPrimaryReadingVoice(next)) prefs.voice = trainedVoiceId
  } catch { /* Preserve the last status during a transient bridge interruption. */ }
  finally { statusPending = false }
}
async function refresh() {
  if (disposed) return
  await Promise.allSettled([
    refreshDownloadStatus(),
    splitNative<{voices?: Voice[]}>('native_read_aloud', { request: { kind: 'workshop_voices' } }).then(catalog => {
      if (!disposed && Array.isArray(catalog.voices)) {
        custom.value = catalog.voices.filter(v => isWorkshopVoice(v.id))
        catalogLoaded.value = true
      }
    }),
  ])
}
function stop() { player.value?.close() }
function save(voice = false) {
  stop()
  if ((prefs.voice === 'star' || isTrainedReadingVoice(prefs.voice)) && !speedOptions.value.includes(prefs.rate)) prefs.rate = 1
  saveReadingPreferences(prefs, voice)
}
function preview(voice = prefs.voice, prepare = false) {
  stop()
  const next = new ReplyPlayback(() => {
    if (player.value === next) { player.value = undefined; void refresh() }
  })
  player.value = next
  Object.assign(next.state.prefs, prefs, { voice }, isWorkshopVoice(voice) ? { style: 'auto', rate: 1 } : {})
  void next.open('你好，这是一段朗读试听。你可以选择自己喜欢的声音。', false, undefined, prepare)
}
function previewCustom(voice: string, prepare = false) { if (isWorkshopVoice(voice)) preview(voice, prepare) }
watch(() => player.value?.state.mode, mode => { if (mode === 'playing' || mode === 'error' || mode === 'ask') void refreshDownloadStatus() })
function openWorkshop() { stop(); workshop.value = true }
function closeWorkshop() { stop(); workshop.value = false; void refresh() }
function applyVoice() { Object.assign(prefs, preferences()); closeWorkshop() }
onMounted(() => {
  if (!available) return
  void refresh()
  statusTimer = setInterval(() => void refreshDownloadStatus(), 1500)
})
onBeforeUnmount(() => { disposed = true; clearInterval(statusTimer); stop() })
</script>
<style scoped>
.synthesis { max-inline-size:880px; padding:6px 0 28px; color:var(--settings-main-text,var(--theme-main-text)); font-size:var(--type-base); line-height:1.5 }
h2,h3,p { margin:0 }
h2 { font-size:var(--type-2xl); font-weight:680; letter-spacing:-.02em }
h3 { font-size:var(--type-base); font-weight:600 }
p,small,.voice-readiness,.preview-copy,.local-label { color:color-mix(in srgb,var(--settings-main-text,var(--theme-main-text)) 70%,transparent) }
.synthesis-heading { display:flex; align-items:center; justify-content:space-between; gap:20px; margin-bottom:20px }
.synthesis-heading p { margin-top:5px; font-size:var(--type-md) }
.local-label { display:flex; align-items:center; gap:6px; font-size:var(--type-sm); white-space:nowrap }
.reading-panel { border:1px solid color-mix(in srgb,currentColor 12%,transparent); border-radius:var(--radius); corner-shape: var(--sunday-g2-corner, superellipse(2)); background:color-mix(in srgb,var(--settings-main-text,var(--theme-main-text)) 2%,transparent); overflow:visible }
.voice-selection { display:flex; align-items:center; gap:18px; padding:24px }
.voice-symbol { display:grid; place-items:center; inline-size:56px; block-size:56px; flex:none; border-radius:50%; corner-shape: round; background:color-mix(in srgb,currentColor 7%,transparent) }
.voice-field { display:grid; gap:6px; min-inline-size:200px; flex:1 }
.voice-field label { font-size:var(--type-sm); color:color-mix(in srgb,currentColor 70%,transparent) }
.voice-field :deep(.ui-select) { width:100% }
.voice-readiness { max-inline-size:210px; font-size:var(--type-sm); text-wrap:pretty }
.voice-controls { display:flex; gap:28px; padding:0 24px 24px 98px }
.control-field { display:flex; align-items:center; gap:12px; min-inline-size:0 }
.control-field > span { font-size:var(--type-md); color:color-mix(in srgb,currentColor 76%,transparent); white-space:nowrap }
.preview-row { display:flex; align-items:center; justify-content:space-between; gap:16px; min-block-size:68px; padding:16px 24px; border-top:1px solid color-mix(in srgb,currentColor 10%,transparent) }
.preview-copy { display:flex; align-items:center; gap:9px; font-size:var(--type-md) }
.preview-copy svg { flex:none }
.subtitle-row { display:flex; align-items:center; justify-content:space-between; gap:24px; padding:24px 2px }
.subtitle-row p { margin-top:4px; font-size:var(--type-md) }
.workshop-entry { display:flex; align-items:center; gap:16px; inline-size:100%; padding:21px 22px; border:1px solid color-mix(in srgb,currentColor 12%,transparent); border-radius:var(--radius); corner-shape: var(--sunday-g2-corner, superellipse(2)); background:transparent; text-align:start; font:inherit; color:inherit; cursor:pointer; transition:background-color .18s ease-out }
.workshop-entry:hover { background:color-mix(in srgb,currentColor var(--alpha-hover),transparent) }
.workshop-entry:active { background:color-mix(in srgb,currentColor var(--alpha-active),transparent) }
.workshop-entry-icon { display:grid; place-items:center; inline-size:40px; block-size:40px; flex:none; border:1px solid color-mix(in srgb,currentColor 16%,transparent); border-radius:50%; corner-shape: round; }
.workshop-entry-copy { flex:1; min-inline-size:0 }
.workshop-entry-copy strong { display:block; font-size:var(--type-base); font-weight:600 }
.workshop-entry-copy small { display:block; font-size:var(--type-md); margin-top:3px }
.workshop-entry-action { display:flex; align-items:center; gap:7px; font-size:var(--type-md); white-space:nowrap }
.availability { padding:22px 0 }
@media(max-width:1050px) { .voice-selection { flex-wrap:wrap }.voice-readiness { max-inline-size:none; padding-inline-start:74px; flex-basis:100% }.voice-controls { padding-inline-start:24px; flex-wrap:wrap }.workshop-entry-action { font-size:0; gap:0 } }
@media(prefers-reduced-motion:reduce) { .workshop-entry { transition:none } }
</style>
