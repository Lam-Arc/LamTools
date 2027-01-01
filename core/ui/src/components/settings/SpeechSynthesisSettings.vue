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
          <div class="preview-copy"><Headphones :size="16" aria-hidden="true" /><span role="status">{{ playbackStatus || backgroundDownloadStatus || '听听这个声音，再决定。' }}</span><ErrorFeedback v-if="player?.state.mode === 'error'" area="TTS / Preview" :error="playbackStatus" /></div>
          <button v-if="player?.state.mode === 'ask'" class="btn btn--primary" type="button" @click="player.check(true)">{{ previewPrepareLabel }}</button>
          <button v-else-if="player && player.state.mode !== 'error'" class="btn btn--secondary" type="button" @click="stop"><Square :size="14" aria-hidden="true" />停止试听</button>
          <button v-else data-voice-preview class="btn btn--primary" type="button" :disabled="exporting || missingVoice || unsupportedStudio || isRetiredReadingVoice(prefs.voice)" @click="preview()"><Play :size="14" aria-hidden="true" />试听</button>
        </div>
      </div>
      <section class="wav-export" aria-labelledby="wav-export-title">
        <div class="wav-export-heading"><div><h3 id="wav-export-title">文字转语音</h3><p>使用本机音色，将输入的文字保存为 WAV 音频。</p></div><span class="wav-format"><FileAudio :size="15" aria-hidden="true" /> WAV</span></div>
        <div class="wav-editor"><div class="wav-voice"><label>导出音色</label><UiSelect :model-value="wavVoice || prefs.voice" :options="voiceOptions" aria-label="导出音色" :disabled="exporting" :menu-min-width="240" @update:model-value="chooseWavVoice" /></div>
        <textarea v-model="wavText" @input="wavStatus = ''; wavFailed = false" data-wav-text aria-label="待合成文本" placeholder="输入要合成的文字…" maxlength="32768" rows="4" :disabled="exporting" />
        <div class="wav-export-actions">
          <span class="wav-status" :role="wavFailed ? 'alert' : 'status'" aria-live="polite"><span v-if="exporting" class="wav-pulse" aria-hidden="true"><i/><i/><i/></span>{{ wavStatus || (wavText.length ? wavText.length + ' 字符 · 24 kHz' : '24 kHz · 16-bit · 单声道') }} <ErrorFeedback v-if="wavFailed" area="TTS / WAV export" :error="wavStatus" /></span>
          <button v-if="exporting" data-wav-cancel type="button" class="btn btn--secondary" :disabled="wavCancelling" @click="cancelWav">{{ wavCancelling ? '正在取消' : '取消生成' }}</button>
          <button v-else data-wav-export type="button" class="btn btn--primary" :disabled="!wavText.trim() || !wavVoiceAvailable" @click="exportWav"><Download :size="15" aria-hidden="true" />生成并保存 WAV</button>
        </div>
        </div>
      </section>
      <div class="subtitle-row" data-ui-id="settings.desktop-subtitles-speak">
        <div><h3>朗读桌面字幕</h3><p>你说话时自动让声，结束后接着读。</p></div>
        <SundaySwitch v-model="subtitleSpeech" label="朗读桌面字幕" @update:model-value="setDesktopSubtitlesSpeak" />
      </div>
      <button data-voice-workshop-open class="workshop-entry" type="button" :disabled="exporting" @click="openWorkshop">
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
import ErrorFeedback from '@/components/ErrorFeedback.vue'
import { computed, onBeforeUnmount, onMounted, reactive, ref, shallowRef, watch } from 'vue'
import { AudioLines, ArrowUpRight, Download, FileAudio, Headphones, Play, Square, Volume2 } from 'lucide-vue-next'
import SundaySwitch from '@/components/SundaySwitch.vue'
import UiSelect from '@/components/UiSelect.vue'
import '@/styles/sunday-controls.css'
import VoiceWorkshop from '@/components/VoiceWorkshop.vue'
import { t } from '@/i18n/index.ts'
import { hasSplitNative, splitNative } from '@/split/native'
import { availableTrainedVoices, isRetiredReadingVoice, isTrainedReadingVoice, isWorkshopVoice, loadReadingPreferences, preferences, rates, recommendPrimaryReadingVoice, ReplyPlayback, saveReadingPreferences, styles, trainedVoiceId, trainedVoices, trainedVoiceStatus, voices, sharedPlaybackMissing, type SharedPlaybackStatus, type TrainedVoiceCatalog, type TrainedVoiceStatus } from '@/speech/replyPlayback'

type Voice = { id: ReturnType<typeof preferences>['voice']; label: string; sharedPlayback?: boolean }
// user:“优化现有的，但是不加新功能”+(状态类型与朗读播放接口保持一致，保留完整的音色资源信息)。
type Status = Parameters<typeof recommendPrimaryReadingVoice>[0] & {
  busy?: boolean; checking?: boolean; phase?: string; progress?: number; issue?: string; ready?: boolean
  trained?: TrainedVoiceStatus; trainedVoices?: TrainedVoiceCatalog; sharedPlayback?: SharedPlaybackStatus
}
import { desktopSubtitlesSpeak, setDesktopSubtitlesSpeak } from '@/speech/subtitleVoicePreference'

const subtitleSpeech = ref(desktopSubtitlesSpeak())
const prefs = reactive(preferences())
const player = shallowRef<ReplyPlayback>()
const status = ref<Status>()
const custom = ref<Voice[]>([])
const catalogLoaded = ref(false)
const workshop = ref(false)
const wavText = ref('')
const wavVoice = ref<typeof prefs.voice | ''>('')
const wavStatus = ref('')
const wavFailed = ref(false)
const wavRun = ref('')
const wavCancelling = ref(false)
const exporting = computed(() => !!wavRun.value)
const wavVoiceAvailable = computed(() => voiceOptions.value.some(v => v.value === (wavVoice.value || prefs.voice) && !('disabled' in v && v.disabled)))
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
function chooseWavVoice(value: string) { wavVoice.value = value as typeof prefs.voice; wavStatus.value = ''; wavFailed.value = false }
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
  const saved = await loadReadingPreferences()
  if (disposed) return
  Object.assign(prefs, saved)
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
function stopWavRun(id: string) {
  return splitNative('native_read_aloud', { request: { kind: 'stop', id } })
}
async function cancelWav() {
  const id = wavRun.value
  if (!id || wavCancelling.value) return
  wavCancelling.value = true
  try { await stopWavRun(id) }
  catch {
    if (!disposed && wavRun.value === id) {
      wavCancelling.value = false
      wavStatus.value = '无法取消，请重试。'; wavFailed.value = true
    }
  }
}
async function exportWav() {
  if (exporting.value || !wavText.value.trim() || !wavVoiceAvailable.value) return
  stop()
  const id = crypto.randomUUID().replaceAll('-', '')
  const voice = wavVoice.value || prefs.voice
  const style = isWorkshopVoice(voice) ? 'auto' : prefs.style
  const rate = isWorkshopVoice(voice) ? 1 : Math.max(.9, Math.min(1.1, prefs.rate))
  wavRun.value = id
  wavCancelling.value = false
  wavStatus.value = '正在生成语音…'; wavFailed.value = false
  try {
    const result = await splitNative<{ path?: string; issue?: string; cancelled?: boolean; durationSeconds?: number }>('native_read_aloud', {
      request: { kind: 'export_wav', id, text: wavText.value, voice, style, rate },
    })
    if (disposed || wavRun.value !== id) return
    wavFailed.value = !result.path && !result.cancelled && !(wavCancelling.value && result.issue === 'stale')
    if (result.path) wavStatus.value = '已保存：' + result.path
    else if (result.cancelled || (wavCancelling.value && result.issue === 'stale')) wavStatus.value = '已取消'
    else if (result.issue === 'busy') wavStatus.value = '语音引擎正在使用，请停止其他朗读后重试。'
    else if (result.issue === 'missing' || result.issue === 'playback_setup_required') wavStatus.value = '音色资源未就绪，请先准备该音色的试听资源。'
    else wavStatus.value = errors[result.issue || ''] || '导出未完成，请重试。'
  } catch (e) {
    if (!disposed && wavRun.value === id) { wavFailed.value = true; wavStatus.value = e instanceof Error ? e.message : String(e) }
  } finally {
    if (wavRun.value === id) { wavRun.value = ''; wavCancelling.value = false }
  }
}
function save(voice = false) {
  stop()
  if ((prefs.voice === 'star' || isTrainedReadingVoice(prefs.voice)) && !speedOptions.value.includes(prefs.rate)) prefs.rate = 1
  saveReadingPreferences(prefs, voice)
}
function preview(voice = prefs.voice, prepare = false) {
  if (exporting.value) return
  stop()
  const next = new ReplyPlayback(() => {
    if (player.value === next) { player.value = undefined; void refresh() }
  })
  player.value = next
  Object.assign(next.state.prefs, prefs, { voice }, isWorkshopVoice(voice) ? { style: 'auto', rate: 1 } : {})
  void next.open('你好，这是一段朗读试听。你可以选择自己喜欢的声音。', false, undefined, prepare, false)
}
function previewCustom(voice: string, prepare = false) { if (isWorkshopVoice(voice)) preview(voice, prepare) }
watch(() => player.value?.state.mode, mode => { if (mode === 'playing' || mode === 'error' || mode === 'ask') void refreshDownloadStatus() })
function openWorkshop() { stop(); workshop.value = true }
function closeWorkshop() { stop(); workshop.value = false; void refresh() }
function applyVoice() { Object.assign(prefs, preferences()); closeWorkshop() }
onMounted(() => {
  if (!available) return
  void refresh()
  statusTimer = setInterval(() => {
    void refreshDownloadStatus()
    void loadReadingPreferences().then(saved => { if (!disposed) Object.assign(prefs, saved) })
  }, 1500)
})
onBeforeUnmount(() => { disposed = true; clearInterval(statusTimer); stop(); if (wavRun.value) void stopWavRun(wavRun.value).catch(() => {}) })
</script>
<style scoped>
.synthesis { container: speech-synthesis / inline-size; min-inline-size:0; max-inline-size:880px; padding:6px 0 28px; color:var(--settings-main-text,var(--theme-main-text)); font-size:var(--type-base); line-height:1.5 }
h2,h3,p { margin:0 }
h2 { font-size:var(--type-2xl); font-weight:680; letter-spacing:-.02em }
h3 { font-size:var(--type-base); font-weight:600 }
p,small,.voice-readiness,.preview-copy,.local-label { color:color-mix(in srgb,var(--settings-main-text,var(--theme-main-text)) 70%,transparent) }
.synthesis-heading { display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:20px; margin-bottom:20px }
.synthesis-heading p { margin-top:5px; font-size:var(--type-md) }
.local-label { display:flex; align-items:center; gap:6px; font-size:var(--type-sm); white-space:nowrap }
.reading-panel { border:1px solid color-mix(in srgb,currentColor 12%,transparent); border-radius:var(--radius); corner-shape: var(--sunday-g2-corner, superellipse(2)); background:color-mix(in srgb,var(--settings-main-text,var(--theme-main-text)) 2%,transparent); overflow:visible }
.voice-selection { display:flex; align-items:center; flex-wrap:wrap; gap:18px; padding:24px }
.voice-symbol { display:grid; place-items:center; inline-size:56px; block-size:56px; flex:none; border-radius:50%; corner-shape: round; background:color-mix(in srgb,currentColor 7%,transparent) }
.voice-field { display:grid; gap:6px; min-inline-size:min(200px,100%); flex:1 }
.voice-field label { font-size:var(--type-sm); color:color-mix(in srgb,currentColor 70%,transparent) }
.voice-field :deep(.ui-select) { width:100% }
/* Voice selection is a secondary field, not a primary action. Keep it on
   the settings surface palette; UiSelect also carries these tokens to its menu. */
.voice-field,.control-field,.wav-voice {
  --settings-control-solid:color-mix(in srgb,var(--settings-main-solid,var(--theme-main-solid)) 88%,var(--settings-main-text,var(--theme-main-text)) 12%);
  --settings-control-text:var(--settings-main-text,var(--theme-main-text));
}
.voice-readiness { max-inline-size:210px; font-size:var(--type-sm); text-wrap:pretty; overflow-wrap:anywhere }
.voice-controls { display:flex; flex-wrap:wrap; gap:28px; padding:0 24px 24px min(98px,16%) }
.control-field { display:flex; align-items:center; gap:12px; min-inline-size:0 }
.control-field > span { font-size:var(--type-md); color:color-mix(in srgb,currentColor 76%,transparent); overflow-wrap:anywhere }
.preview-row { display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:16px; min-block-size:68px; padding:16px 24px; border-top:1px solid color-mix(in srgb,currentColor 10%,transparent) }
.preview-copy { display:flex; align-items:center; gap:9px; font-size:var(--type-md); flex:1 1 180px; min-inline-size:0 }
.preview-copy > span { min-inline-size:0; overflow-wrap:anywhere }
.preview-row > button { flex:none; max-inline-size:100%; white-space:normal; overflow-wrap:anywhere; margin-inline-start:auto }
.preview-copy svg { flex:none }
.wav-export { padding:24px 2px 20px; display:grid; gap:14px; border-bottom:1px solid color-mix(in srgb,currentColor 9%,transparent) }
.wav-export-heading,.wav-export-actions { display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:16px }
.wav-format { display:inline-flex; align-items:center; gap:6px; font-size:var(--type-sm); font-weight:600; letter-spacing:.07em; opacity:.72; flex:none }
.wav-export-heading p { font-size:var(--type-md); margin-top:4px }
.wav-editor { display:grid; grid-template-rows:auto minmax(128px,auto) auto; border:1px solid color-mix(in srgb,currentColor 15%,transparent); border-radius:var(--radius-lg); corner-shape:var(--sunday-g2-corner,superellipse(2)); background:color-mix(in srgb,currentColor 2%,transparent); transition:border-color .18s ease,background-color .18s ease; overflow:visible }
.wav-editor:focus-within { border-color:color-mix(in srgb,currentColor 35%,transparent); background:color-mix(in srgb,currentColor 3%,transparent) }
.wav-voice { display:flex; align-items:center; flex-wrap:wrap; gap:12px; padding:12px 15px 8px; font-size:var(--type-md) }
.wav-voice label { opacity:.72 }
.wav-voice :deep(.ui-select) { min-inline-size:min(180px,100%) }
.wav-export textarea { display:block; font:inherit; line-height:1.7; resize:vertical; min-block-size:128px; color:inherit; background:transparent; border:0; border-radius:0; padding:12px 16px 16px; box-sizing:border-box; width:100%; outline:none }
.wav-export textarea::placeholder { color:color-mix(in srgb,currentColor 48%,transparent) }
.wav-export-actions { padding:12px 15px; border-top:1px solid color-mix(in srgb,currentColor 10%,transparent) }
.wav-status { display:flex; align-items:center; gap:8px; font-size:var(--type-sm); overflow-wrap:anywhere; min-inline-size:0; flex:1 1 180px; color:color-mix(in srgb,currentColor 70%,transparent) }
.wav-pulse { display:inline-flex; align-items:center; gap:3px; height:18px; flex:none }
.wav-pulse i { width:3px; height:12px; border-radius:10px; background:currentColor; animation:wav-breathe .9s ease-in-out infinite alternate }
.wav-pulse i:nth-child(2) { animation-delay:.2s }
.wav-pulse i:nth-child(3) { animation-delay:.4s }
@keyframes wav-breathe { from { transform:scaleY(.35); opacity:.45 } to { transform:scaleY(1); opacity:.95 } }
@media(prefers-reduced-motion:reduce) { .wav-pulse i { animation:none } .wav-editor { transition:none } }
.wav-export-actions button { flex-shrink:0; max-inline-size:100%; white-space:normal; overflow-wrap:anywhere; margin-inline-start:auto }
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
/* Settings may occupy a narrow pane in a wide desktop window. Reflow by
   the actual component width, not just the viewport. Shared flex wrapping
   above also keeps content usable on older WebViews without this query. */
@container speech-synthesis (max-width:620px) {
  .voice-selection { gap:12px; padding:16px }
  .voice-field { flex:1 1 160px; min-inline-size:0 }
  .voice-readiness { flex-basis:100%; max-inline-size:none }
  .voice-controls { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(230px,100%),1fr)); gap:12px; padding:0 16px 16px }
  .control-field { display:grid; grid-template-columns:minmax(0,92px) minmax(0,1fr) }
  .preview-row { gap:12px; padding:16px }
  .wav-voice :deep(.ui-select) { min-inline-size:0; flex:1 1 140px }
  .workshop-entry-action { font-size:0; gap:0 }
}
@supports not (container-type:inline-size) {
  @media(max-width:620px) {
    .voice-selection { gap:12px; padding:16px }
    .voice-field { flex:1 1 160px; min-inline-size:0 }
    .voice-readiness { flex-basis:100%; max-inline-size:none }
    .voice-controls { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(230px,100%),1fr)); gap:12px; padding:0 16px 16px }
    .control-field { display:grid; grid-template-columns:minmax(0,92px) minmax(0,1fr) }
    .preview-row { gap:12px; padding:16px }
    .wav-voice :deep(.ui-select) { min-inline-size:0; flex:1 1 140px }
    .workshop-entry-action { font-size:0; gap:0 }
  }
}
@media(prefers-reduced-motion:reduce) { .workshop-entry { transition:none } }
</style>
