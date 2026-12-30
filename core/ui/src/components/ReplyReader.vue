<!-- user:“做流式 TTS”+(可以从进行中的助手答复开始听，后续正文不断接上；完成后仍可重读整条答复)。 -->
<template>
  <!-- user:“朗读键放在下方的复制旁边就行”“朗读点击后变成停止，随时可结束”+(同一个按钮在调用前就换成停止，不移动焦点；资源下载另有所有者)。 -->
  <button v-if="supported && !preview" type="button" class="assistant-action reply-reader-trigger"
    :class="{ 'reply-reader-trigger--stop': pending }"
    :data-reader-play="!pending ? '' : undefined" :data-reader-close="pending ? '' : undefined"
    :title="triggerLabel" :aria-label="triggerLabel" @click="toggle" @keydown.esc.stop.prevent="close">
    <Square v-if="pending" :size="12" fill="currentColor" aria-hidden="true" />
    <Volume2 v-else :size="15" :stroke-width="1.8" aria-hidden="true" />
  </button>
  <div v-if="state" class="reader" data-reader-open :data-mode="state.mode"
    role="group" :aria-label="t('朗读回复')" @keydown.esc.stop="close">
    <template v-if="state.mode === 'ask'">
      <UiSelect v-if="state.studio || state.trained.length || isWorkshopVoice(state.prefs.voice)" class="reader-select"
        :model-value="state.prefs.voice" :options="voiceOptions" data-reader-pack :aria-label="t('朗读音色')"
        :menu-min-width="140" @update:model-value="changeVoice" />
      <span class="reader-note" role="status">{{ state.issue ? issue : missingLabel || t('本机合成，正文不上传') }}</span>
      <button type="button" class="reader-link" data-reader-install @click="player?.check(true)">
        <Download :size="13" aria-hidden="true" />
        {{ (isTrainedReadingVoice(state.prefs.voice) || isWorkshopVoice(state.prefs.voice)) && !state.bytes ? t('安装并朗读') : t('下载并朗读') }}<template v-if="state.bytes"> · {{ size }}</template>
      </button>
    </template>
    <template v-else-if="state.mode === 'download' || state.mode === 'verify' || state.mode === 'extract'">
      <span role="status">{{ state.mode === 'extract' ? t('正在解包') : state.mode === 'verify' ? t('正在校验语音包') : t('正在下载语音包') }}</span>
      <progress max="100" :value="state.mode === 'download' && state.progress > 0 ? state.progress : undefined" :aria-label="t('语音包进度')" />
      <span v-if="state.mode === 'download' && state.progress > 0" class="reader-counter">{{ state.progress }}%</span>
    </template>
    <template v-else-if="state.mode === 'error'">
      <span class="reader-note" role="status">{{ issue }}</span>
      <button v-if="state.issue === 'voice_retired' || (isTrainedReadingVoice(state.prefs.voice) && ['engine', 'memory', 'integrity', 'timeout', 'unsupported'].includes(state.issue))"
        class="reader-link" type="button" @click="player?.selectLegacyHighFidelity()">{{ t('选择旧版高保真') }}</button>
      <button v-if="!['unsupported', 'empty', 'long', 'voice_retired'].includes(state.issue)" class="reader-link" type="button"
        @click="open">{{ t('重试') }}</button>
    </template>
    <span v-else-if="state.mode === 'checking'" role="status">{{ t('检查语音包') }}</span>
    <template v-else>
      <span v-if="state.mode === 'playing'" class="reader-current" role="status">{{ t('正在朗读') }}</span>
      <button type="button" class="reader-icon reader-toggle" data-reader-pause
        :disabled="state.mode === 'loading' || state.mode === 'waiting'" @click="player?.pause()"
        :aria-label="action" :title="action">
        <LoaderCircle v-if="state.mode === 'loading' || state.mode === 'waiting'" class="reader-spinner" :size="14" aria-hidden="true" />
        <Play v-else-if="state.mode === 'paused'" :size="13" fill="currentColor" aria-hidden="true" />
        <Pause v-else :size="13" fill="currentColor" aria-hidden="true" />
      </button>
      <span v-if="state.mode === 'loading' || state.mode === 'waiting'" role="status">{{ action }}</span>
      <div v-else-if="!state.streaming && state.total > 1" class="reader-nav">
        <button type="button" class="reader-icon" data-reader-prev :disabled="state.index === 0"
          :title="t('上一句')" :aria-label="t('上一句')" @click="player?.start(state.index - 1)">
          <SkipBack :size="13" aria-hidden="true" />
        </button>
        <span class="reader-counter">{{ state.index + 1 }} / {{ state.total }}</span>
        <button type="button" class="reader-icon" data-reader-next :disabled="state.index + 1 >= state.total"
          :title="t('下一句')" :aria-label="t('下一句')" @click="player?.start(state.index + 1)">
          <SkipForward :size="13" aria-hidden="true" />
        </button>
      </div>
      <div v-if="!state.streaming" class="reader-selects">
        <UiSelect class="reader-select" :model-value="state.prefs.voice" :options="voiceOptions" data-reader-voice
          :aria-label="t('朗读音色')" :menu-min-width="140" @update:model-value="changeVoice" />
        <UiSelect class="reader-select" :model-value="state.prefs.style" :options="styleOptions" data-reader-style
          :aria-label="t('朗读语气')" :menu-min-width="120" @update:model-value="changeStyle" />
        <UiSelect class="reader-select" :model-value="String(state.prefs.rate)" :options="rateOptions" data-reader-rate
          :aria-label="t('朗读速度')" :menu-min-width="110" @update:model-value="changeRate" />
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import UiSelect from '@/components/UiSelect.vue'
import { computed, onBeforeUnmount, shallowRef, watch } from 'vue'
import { Download, LoaderCircle, Pause, Play, SkipBack, SkipForward, Square, Volume2 } from 'lucide-vue-next'
import { t } from '@/i18n/index.ts'
import { canReadReplyLocally } from '@/speech/replyAvailability'
import { formatSpeechDownloadBytes } from '@/speech/formatSpeechDownloadBytes'
import { ReplyPlayback, isTrainedReadingVoice, isWorkshopVoice, preferences, rates, styles, trainedVoices, voices, sharedPlaybackMissing, type SharedPlaybackAsset, type TrainedVoiceId } from '@/speech/replyPlayback'


const props = defineProps<{ text: string; live?: boolean; interrupted?: boolean; preview?: boolean }>()
const supported = canReadReplyLocally()
const player = shallowRef<ReplyPlayback>()
const example = props.preview ? {
  mode: 'paused' as const, index: 1, total: 5, prefs: preferences(), issue: '', progress: 0, bytes: 0, missingAssets: [] as SharedPlaybackAsset[], studio: true, trained: [] as TrainedVoiceId[], streaming: false,
} : undefined
const state = computed(() => player.value?.state ?? example)
const voiceOptions = computed(() => {
  const current = state.value
  if (!current) return []
  return [
    ...(isWorkshopVoice(current.prefs.voice) ? [{ value: current.prefs.voice, label: t('我的音色') }] : []),
    ...current.trained.map(id => ({ value: id, label: trainedVoices[id].label })),
    ...(current.studio ? [{ value: 'star', label: current.trained.length ? t('旧版高保真') : voices.star }] : []),
  ]
})
const styleOptions = computed(() => Object.entries(styles).map(([value, label]) => ({ value, label: t(label) })))
const rateOptions = computed(() => {
  const voice = state.value?.prefs.voice
  return voice === 'star' || isTrainedReadingVoice(voice) || isWorkshopVoice(voice)
    ? [{ value: '0.9', label: t('舒缓') }, { value: '1', label: t('常速') }, { value: '1.1', label: t('轻快') }]
    : rates.map(rate => ({ value: String(rate), label: rate + '×' }))
})
function changeVoice(value: string) {
  if (!state.value || !voiceOptions.value.some(option => option.value === value)) return
  state.value.prefs.voice = value as typeof state.value.prefs.voice
  player.value?.change()
}
function changeStyle(value: string) {
  if (!state.value || !styleOptions.value.some(option => option.value === value)) return
  state.value.prefs.style = value as keyof typeof styles
  player.value?.change()
}
function changeRate(value: string) {
  if (!state.value || !rateOptions.value.some(option => option.value === value)) return
  state.value.prefs.rate = Number(value)
  player.value?.change()
}
const pending = computed(() => Boolean(player.value && state.value?.mode !== 'error'))
const triggerLabel = computed(() => pending.value ? t('停止朗读') : t('朗读回复'))
const size = computed(() => formatSpeechDownloadBytes(state.value?.bytes || 0))
const missingLabel = computed(() => {
  const missing = sharedPlaybackMissing(state.value?.missingAssets ?? [])
  return missing ? '缺少' + missing : ''
})
const action = computed(() => state.value?.mode === 'loading' ? t('正在合成语音')
  : state.value?.mode === 'waiting' ? t('等待下一句')
  : state.value?.mode === 'paused' ? t('继续朗读') : t('暂停朗读'))
const issue = computed(() => {
  switch (state.value?.issue) {
    case 'voice_retired': return t('此前选用的轻量音色已下线，请选择高保真音色。')
    case 'unsupported': return t('此版本暂不支持本机朗读')
    case 'empty': return t('这条回复没有可朗读的正文')
    case 'long': return t('回复过长，暂时无法朗读')
    case 'memory': return t('显存不足，请释放显存后重试')
    case 'network': return t('语音包下载中断，请检查网络')
    case 'space': return t('语音包安装空间不足')
    case 'integrity': return isWorkshopVoice(state.value?.prefs.voice) ? t('音色或播报组件校验失败，请重新导入或准备。') : t('语音包校验失败，请重新下载')
    case 'install': return t('未能安装语音包')
    case 'missing': return t('本机未找到此音色。')
    case 'playback_setup_required': return t('本地播报资源未就绪，请在语音设置中准备后重试。')
    case 'denied': case 'permission': return t('无法访问播报资源，请检查权限后重试。')
    case 'cancelled': return t('准备已取消，可重新准备。')
    case 'timeout': return t('准备播报超时，请重试。')
    default: return t('朗读中断，请重试')
  }
})
function open() {
  const next = new ReplyPlayback(() => { player.value = undefined })
  player.value = next
  void next.open(props.text, props.live)
}
function toggle() {
  if (pending.value) close()
  else open()
}
function close() { player.value?.close() }
watch(() => [props.text, props.live, props.interrupted] as const, ([text, live, interrupted], [before]) => {
  if (player.value?.state.streaming) player.value.update(text, !!live, interrupted)
  else if (text !== before) close()
})
onBeforeUnmount(close)
</script>

<style scoped>
.reply-reader-trigger { flex: none; color: color-mix(in srgb, var(--theme-main-text, currentColor) 74%, transparent); }
.reply-reader-trigger--stop { color: var(--theme-main-text, currentColor); background: color-mix(in srgb, currentColor 10%, transparent); }
.reply-reader-trigger--stop svg { width: 11px; height: 11px; }
.reader-current { padding-inline: 3px; white-space: nowrap; }
.reader {
  --ink: var(--theme-main-text, #34363b);
  --line: color-mix(in srgb, var(--ink) 14%, transparent);
  --wash: color-mix(in srgb, var(--ink) 7%, transparent);
  display: inline-flex;
  flex: 0 1 auto;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px;
  min-width: 0;
  max-width: 100%;
  padding: 3px 5px;
  border-radius: 9px;
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: color-mix(in srgb, var(--ink) 5%, transparent);
  color: var(--ink);
  font: inherit;
  font-size: 12px;
  line-height: 1.4;
}
.reader-note { padding-inline: 4px; }
.reader-counter { font-variant-numeric: tabular-nums; opacity: .78; white-space: nowrap; }
.reader-nav, .reader-selects { display: flex; align-items: center; flex-wrap: wrap; min-width: 0; gap: 2px; }
.reader-nav + .reader-selects { border-inline-start: 1px solid var(--line); padding-inline-start: 4px; }
.reader-icon, .reader-link {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: none;
  border-radius: 5px;
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: transparent;
  color: inherit;
  padding: 0 4px;
  height: 24px;
  font: inherit;
  cursor: pointer;
}
.reader-select { min-width: 0; max-width: 100%; --settings-control-solid: var(--theme-main-solid); --settings-control-text: var(--ink); }
.reader-select :deep(.ui-select-trigger) { height: 28px; min-height: 28px; font: inherit; }
.reader-icon { width: 24px; }
.reader-toggle, .reader-link { background-color: var(--wash); }
.reader-link { gap: 4px; padding-inline: 7px; }
.reader-icon:disabled { opacity: .34; cursor: default; }
.reader button:hover:not(:disabled) { background-color: var(--line); }
.reader button:focus-visible { outline: 2px solid var(--blue, #448cdc); outline-offset: 1px; }
.reader progress { width: 68px; height: 4px; accent-color: currentColor; }
@media (prefers-reduced-motion: no-preference) {
  .reader-spinner { animation: reader-turn 1s linear infinite; }
  @keyframes reader-turn { to { transform: rotate(1turn); } }
}
</style>
