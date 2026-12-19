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
        <div v-if="!isWorkshopVoice(prefs.voice)" class="voice-controls">
          <div class="control-field"><span>语气</span><UiSelect :model-value="prefs.style" :options="styleOptions" aria-label="语气" :menu-min-width="180" @update:model-value="chooseStyle" /></div>
          <div class="control-field"><span>朗读速度</span><UiSelect :model-value="String(prefs.rate)" :options="speedOptions.map(rate => ({ value: String(rate), label: rate + '×' }))" aria-label="朗读速度" :menu-min-width="140" @update:model-value="chooseRate" /></div>
        </div>
        <div class="preview-row">
          <div class="preview-copy"><Headphones :size="16" aria-hidden="true" /><span role="status">{{ playbackStatus || '听听这个声音，再决定。' }}</span></div>
          <button v-if="player?.state.mode === 'ask'" class="btn btn--primary" type="button" @click="player.check(true)">下载并试听</button>
          <button v-else-if="player && player.state.mode !== 'error'" class="btn btn--secondary" type="button" @click="stop"><Square :size="14" aria-hidden="true" />停止试听</button>
          <button v-else data-voice-preview class="btn btn--primary" type="button" :disabled="missingVoice || unsupportedStudio" @click="preview()"><Play :size="14" aria-hidden="true" />试听</button>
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
        <VoiceWorkshop v-if="workshop" :previewing="!!player && player.state.mode !== 'error'" :preview-error="player?.state.mode === 'error' ? playbackStatus : ''" @close="closeWorkshop" @applied="applyVoice" @preview="previewCustom" @stop-preview="stop" />
      </Teleport>
    </template>
  </section>
</template>
<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, shallowRef } from 'vue'
import { AudioLines, ArrowUpRight, Headphones, Play, Square, Volume2 } from 'lucide-vue-next'
import SundaySwitch from '@/components/SundaySwitch.vue'
import UiSelect from '@/components/UiSelect.vue'
import '@/styles/sunday-controls.css'
import VoiceWorkshop from '@/components/VoiceWorkshop.vue'
import { hasSplitNative, splitNative } from '@/split/native'
import { isWorkshopVoice, preferences, rates, ReplyPlayback, saveReadingPreferences, styles, voices } from '@/speech/replyPlayback'

type Voice = { id: ReturnType<typeof preferences>['voice']; label: string }
type Status = { ready?: boolean; studio?: { ready?: boolean; available?: boolean } }
import { desktopSubtitlesSpeak, setDesktopSubtitlesSpeak } from '@/speech/subtitleVoicePreference'

const subtitleSpeech = ref(desktopSubtitlesSpeak())
const prefs = reactive(preferences())
const player = shallowRef<ReplyPlayback>()
const status = ref<Status>()
const custom = ref<Voice[]>([])
const workshop = ref(false)
const available = hasSplitNative() && typeof AudioContext !== 'undefined' && (!navigator.platform || navigator.platform === 'Win32') && !/Android/i.test(navigator.userAgent)
let disposed = false

const voiceOptions = computed(() => [
  ...Object.entries(voices).map(([value, label]) => ({ value, label: label + (value === 'star' ? ' · 高保真' : ' · 轻量'), disabled: value === 'star' && status.value?.studio?.available === false })),
  ...custom.value.map(voice => ({ value: voice.id, label: voice.label + ' · 我的音色' })),
  ...(missingVoice.value ? [{ value: prefs.voice, label: '未找到的本地音色', disabled: true }] : []),
])
const styleOptions = Object.entries(styles).map(([value, label]) => ({ value, label }))
function chooseVoice(value: string) { prefs.voice = value as typeof prefs.voice; save() }
function chooseStyle(value: string) { prefs.style = value as typeof prefs.style; save() }
function chooseRate(value: string) { prefs.rate = Number(value); save() }
const speedOptions = computed(() => prefs.voice === 'star' ? [.9, 1, 1.1] : rates)
const missingVoice = computed(() => isWorkshopVoice(prefs.voice) && !custom.value.some(voice => voice.id === prefs.voice))
const unsupportedStudio = computed(() => prefs.voice === 'star' && status.value?.studio?.available === false)
const packStatus = computed(() => {
  if (isWorkshopVoice(prefs.voice)) return missingVoice.value ? '本机未找到此音色。' : '已训练，可在本机朗读。'
  if (unsupportedStudio.value) return '此设备不支持高保真音色，请选轻量音色。'
  if (!status.value) return '可试听或准备语音包。'
  return (prefs.voice === 'star' ? status.value.studio?.ready : status.value.ready) ? '语音包已就绪。' : '首次试听前需要下载语音包。'
})
const errors: Record<string, string> = { memory: '显存不足，请释放显存或改用轻量音色。', network: '下载中断，请检查网络后重试。', space: '语音包安装空间不足。', integrity: '语音包校验失败，请重新下载。', missing: '本机未找到此音色。' }
const playbackStatus = computed(() => {
  const state = player.value?.state
  if (!state) return ''
  if (state.mode === 'error') return errors[state.issue] ?? '试听未完成，请重试。'
  if (state.mode === 'ask') return state.bytes ? '需要下载约 ' + Math.round(state.bytes / 1e6) + ' MB' : '此音色需要下载。'
  if (state.mode === 'download' || state.mode === 'verify') return (state.mode === 'verify' ? '正在校验 ' : '正在下载 ') + Math.round(state.progress) + '%'
  return state.mode === 'playing' ? '正在试听' : '正在准备试听'
})
async function refresh() {
  if (disposed) return
  const call = <T,>(kind: string) => splitNative<T>('native_read_aloud', { request: { kind } })
  const [pack, catalog] = await Promise.allSettled([call<Status>('status'), call<{voices?: Voice[]}>('workshop_voices')])
  if (disposed) return
  if (pack.status === 'fulfilled') status.value = pack.value
  if (catalog.status === 'fulfilled') custom.value = (catalog.value.voices ?? []).filter(v => isWorkshopVoice(v.id))
}
function stop() { player.value?.close() }
function save() {
  stop()
  if (prefs.voice === 'star' && !speedOptions.value.includes(prefs.rate)) prefs.rate = 1
  saveReadingPreferences(prefs)
}
function preview(voice = prefs.voice) {
  stop()
  const next = new ReplyPlayback(() => {
    if (player.value === next) { player.value = undefined; void refresh() }
  })
  player.value = next
  Object.assign(next.state.prefs, prefs, { voice }, isWorkshopVoice(voice) ? { style: 'auto', rate: 1 } : {})
  void next.open('你好，这是一段朗读试听。你可以选择喜欢的声音，也可以调整朗读速度。')
}
function previewCustom(voice: string) { if (isWorkshopVoice(voice)) preview(voice) }
function openWorkshop() { stop(); workshop.value = true }
function closeWorkshop() { stop(); workshop.value = false; void refresh() }
function applyVoice() { Object.assign(prefs, preferences()); closeWorkshop() }
onMounted(() => { if (available) void refresh() })
onBeforeUnmount(() => { disposed = true; stop() })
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
.reading-panel { border:1px solid color-mix(in srgb,currentColor 12%,transparent); border-radius:var(--radius); background:color-mix(in srgb,var(--settings-main-text,var(--theme-main-text)) 2%,transparent); overflow:visible }
.voice-selection { display:flex; align-items:center; gap:18px; padding:24px }
.voice-symbol { display:grid; place-items:center; inline-size:56px; block-size:56px; flex:none; border-radius:50%; background:color-mix(in srgb,currentColor 7%,transparent) }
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
.workshop-entry { display:flex; align-items:center; gap:16px; inline-size:100%; padding:21px 22px; border:1px solid color-mix(in srgb,currentColor 12%,transparent); border-radius:var(--radius); background:transparent; text-align:start; font:inherit; color:inherit; cursor:pointer; transition:background-color .18s ease-out }
.workshop-entry:hover { background:color-mix(in srgb,currentColor var(--alpha-hover),transparent) }
.workshop-entry:active { background:color-mix(in srgb,currentColor var(--alpha-active),transparent) }
.workshop-entry-icon { display:grid; place-items:center; inline-size:40px; block-size:40px; flex:none; border:1px solid color-mix(in srgb,currentColor 16%,transparent); border-radius:50% }
.workshop-entry-copy { flex:1; min-inline-size:0 }
.workshop-entry-copy strong { display:block; font-size:var(--type-base); font-weight:600 }
.workshop-entry-copy small { display:block; font-size:var(--type-md); margin-top:3px }
.workshop-entry-action { display:flex; align-items:center; gap:7px; font-size:var(--type-md); white-space:nowrap }
.availability { padding:22px 0 }
@media(max-width:1050px) { .voice-selection { flex-wrap:wrap }.voice-readiness { max-inline-size:none; padding-inline-start:74px; flex-basis:100% }.voice-controls { padding-inline-start:24px; flex-wrap:wrap }.workshop-entry-action { font-size:0; gap:0 } }
@media(prefers-reduced-motion:reduce) { .workshop-entry { transition:none } }
</style>
