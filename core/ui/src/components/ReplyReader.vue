<!-- user:“做流式 TTS”+(可以从进行中的助手答复开始听，后续正文不断接上；完成后仍可重读整条答复)。 -->
<template>
  <button v-if="supported && !preview && !live" type="button" class="assistant-action" data-voice-workshop aria-label="训练音色" title="训练音色" @click="openWorkshop"><AudioLines :size="15" aria-hidden="true" /></button>
  <button v-if="supported && !state" type="button" class="assistant-action"
    data-reader-play :title="t('朗读回复')" :aria-label="t('朗读回复')" @click="open">
    <Volume2 :size="15" :stroke-width="1.8" aria-hidden="true" />
  </button>
  <div v-else-if="state" class="reader" data-reader-open :data-mode="state.mode"
    role="group" :aria-label="t('朗读回复')" @keydown.esc.stop="close">
    <template v-if="state.mode === 'ask'">
      <select v-if="state.studio || state.trained.length" v-model="state.prefs.voice" data-reader-pack :aria-label="t('朗读音色')" @change="player?.change()">
        <option v-for="id in state.trained" :key="id" :value="id">{{ trainedVoices[id].label }}</option>
        <option v-if="state.studio" value="star">{{ state.trained.length ? t('旧版高保真') : voices.star }}</option>
      </select>
      <span class="reader-note" role="status">{{ state.issue ? issue : t('本机合成，正文不上传') }}</span>
      <button type="button" class="reader-link" data-reader-install @click="player?.check(true)">
        <Download :size="13" aria-hidden="true" />
        {{ isTrainedReadingVoice(state.prefs.voice) && !state.bytes ? t('安装并朗读') : t('下载并朗读') }}<template v-if="state.bytes"> · {{ size }}</template>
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
        <select v-model="state.prefs.voice" data-reader-voice :aria-label="t('朗读音色')" @change="player?.change()">
          <option v-if="isWorkshopVoice(state.prefs.voice)" :value="state.prefs.voice">我的音色</option>
          <option v-for="id in state.trained" :key="id" :value="id">{{ trainedVoices[id].label }}</option>
          <option v-if="state.studio" value="star">{{ state.trained.length ? t('旧版高保真') : voices.star }}</option>
        </select>
        <select v-model="state.prefs.style" data-reader-style :aria-label="t('朗读语气')" @change="player?.change()">
          <option v-for="(label, id) in styles" :key="id" :value="id">{{ t(label) }}</option>
        </select>
        <select v-if="state.prefs.voice === 'star' || isTrainedReadingVoice(state.prefs.voice) || isWorkshopVoice(state.prefs.voice)" v-model.number="state.prefs.rate" data-reader-rate
          :aria-label="t('朗读速度')" @change="player?.change()">
          <option :value="0.9">{{ t('舒缓') }}</option>
          <option :value="1">{{ t('常速') }}</option>
          <option :value="1.1">{{ t('轻快') }}</option>
        </select>
        <select v-else v-model.number="state.prefs.rate" data-reader-rate :aria-label="t('朗读速度')" @change="player?.change()">
          <option v-for="speed in rates" :key="speed" :value="speed">{{ speed }}×</option>
        </select>
      </div>
    </template>
    <button type="button" class="reader-icon reader-close" data-reader-close @click="close"
      :aria-label="stopLabel" :title="stopLabel">
      <X :size="15" aria-hidden="true" />
    </button>
  </div>
  <Teleport to="body">
    <VoiceWorkshop v-if="workshop" :previewing="previewing" :preview-error="previewing && state?.mode === 'error' ? issue : ''" @close="closeWorkshop" @applied="useWorkshopVoice" @preview="previewVoice" @stop-preview="close" />
  </Teleport>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, shallowRef, watch, ref } from 'vue'
import { AudioLines, Download, LoaderCircle, Pause, Play, SkipBack, SkipForward, Volume2, X } from 'lucide-vue-next'
import { t } from '@/i18n/index.ts'
import { hasSplitNative } from '@/split/native'
import { ReplyPlayback, isTrainedReadingVoice, isWorkshopVoice, preferences, rates, styles, trainedVoices, voices, type TrainedVoiceId } from '@/speech/replyPlayback'

import VoiceWorkshop from './VoiceWorkshop.vue'

const props = defineProps<{ text: string; live?: boolean; interrupted?: boolean; preview?: boolean }>()
const supported = hasSplitNative() && typeof AudioContext !== 'undefined'
  && (!navigator.platform || navigator.platform === 'Win32') && !/Android/i.test(navigator.userAgent)
const workshop = ref(false)
const previewing = ref(false)
const player = shallowRef<ReplyPlayback>()
const example = props.preview ? {
  mode: 'paused' as const, index: 1, total: 5, prefs: preferences(), issue: '', progress: 0, bytes: 0, studio: true, trained: [] as TrainedVoiceId[], streaming: false,
} : undefined
const state = computed(() => player.value?.state ?? example)
const size = computed(() => {
  const bytes = state.value?.bytes || 0
  return bytes > 1e9 ? (bytes / 1e9).toFixed(2) + ' GB' : Math.ceil(bytes / 1e6) + ' MB'
})
const action = computed(() => state.value?.mode === 'loading' ? t('正在合成语音')
  : state.value?.mode === 'waiting' ? t('等待下一句')
  : state.value?.mode === 'paused' ? t('继续朗读') : t('暂停朗读'))
const stopLabel = computed(() => ['download', 'verify', 'extract'].includes(state.value?.mode || '') ? t('取消下载')
  : ['checking', 'ask', 'error'].includes(state.value?.mode || '') ? t('关闭') : t('停止朗读'))
const issue = computed(() => {
  switch (state.value?.issue) {
    case 'voice_retired': return t('此前选用的轻量音色已下线，请选择高保真音色。')
    case 'unsupported': return t('此版本暂不支持本机朗读')
    case 'empty': return t('这条回复没有可朗读的正文')
    case 'long': return t('回复过长，暂时无法朗读')
    case 'memory': return t('显存不足，请释放显存或改用轻量音色')
    case 'network': return t('语音包下载中断，请检查网络')
    case 'space': return t('语音包安装空间不足')
    case 'integrity': return t('语音包校验失败，请重新下载')
    case 'install': return t('未能安装语音包')
    default: return t('朗读中断，请重试')
  }
})
function open() {
  const next = new ReplyPlayback(() => { player.value = undefined; previewing.value = false })
  player.value = next
  void next.open(props.text, props.live)
}
function previewVoice(id: string) {
  if (!isWorkshopVoice(id)) return
  const next = new ReplyPlayback(() => { player.value = undefined; previewing.value = false })
  player.value = next
  previewing.value = true
  next.state.prefs.voice = id
  void next.open('你好，很高兴见到你。今天有什么想聊的吗？')
}
function openWorkshop() {
  close()
  workshop.value = true
}
function closeWorkshop() {
  if (previewing.value) close()
  workshop.value = false
}
function useWorkshopVoice(id: string) {
  closeWorkshop()
  if (isWorkshopVoice(id)) open()
}
function close() { player.value?.close() }
watch(() => [props.text, props.live, props.interrupted] as const, ([text, live, interrupted], [before]) => {
  if (player.value?.state.streaming) player.value.update(text, !!live, interrupted)
  else if (text !== before) close()
})
onBeforeUnmount(close)
</script>

<style scoped>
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
.reader-icon, .reader-link, .reader select {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: none;
  border-radius: 5px;
  background: transparent;
  color: inherit;
  padding: 0 4px;
  height: 24px;
  font: inherit;
  cursor: pointer;
}
.reader select { padding-inline: 3px 0; width: auto; min-width: 0; max-width: 100%; }
.reader select option { color: CanvasText; background: Canvas; }
.reader-icon { width: 24px; }
.reader-toggle, .reader-link { background-color: var(--wash); }
.reader-link { gap: 4px; padding-inline: 7px; }
.reader-icon:disabled { opacity: .34; cursor: default; }
.reader :is(button, select):hover:not(:disabled) { background-color: var(--line); }
.reader :is(button, select):focus-visible { outline: 2px solid var(--blue, #448cdc); outline-offset: 1px; }
.reader progress { width: 68px; height: 4px; accent-color: currentColor; }
.reader-close { margin-inline-start: auto; opacity: .78; }
@media (prefers-reduced-motion: no-preference) {
  .reader-spinner { animation: reader-turn 1s linear infinite; }
  @keyframes reader-turn { to { transform: rotate(1turn); } }
}
</style>
