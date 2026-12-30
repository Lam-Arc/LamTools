<script setup lang="ts">
// user:“最优秀本地轻量语音识别功能”+(桌面输入栏按需启用本地听写，实时预览，确认只写入草稿)。
import { computed, nextTick, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue'
import { AudioLines, Check, Download, LoaderCircle, Mic, X } from 'lucide-vue-next'
import { capturePcm, type PcmCapture } from '@/composer/dictationAudio'
import { splitNative } from '@/split/native'
import { speechLabel as s } from '@/composer/dictationSettingsLabels'
import { t } from '@/i18n/index.ts'
import { DictationPresentation, overlayTranscript } from '@/composer/dictationPresentation'

import {
  DICTATION_MODULE, matchesDictationShortcut, preferredInstalledDictationPack,
  type DictationPack,
} from '@/composer/dictationPreferences'

type Pack = DictationPack
type Phase = 'idle' | 'checking' | 'packs' | 'installing' | 'permission' | 'listening' | 'finishing' | 'error'
// user:“与落盘信号，落盘项不能被二次修改，以及整段结束信号”+(把本机已写入事件从普通草稿流中单独交给上层。)
type SpeechEvent = { session: string; seq: number; turn: number; audio_ms: number } & (
  { kind: 'stt_commit'; text: string } | { kind: 'stt_turn_end'; reason: 'pause' | 'stop' }
)
interface Status {
  ready: Pack[]; downloads: Record<Pack, number>; issue?: string; busy: boolean
  phase?: string; progress?: number; pack?: Pack | 'turns'; text?: string
  turns_ready?: boolean; turns_download?: number; turn_done?: string; speaking?: boolean
  speech_events?: SpeechEvent[]
}
interface Run {
  id: string; seq: number; buffered: number; started: number; lastFrame: number; capture?: PcmCapture
  pending: Promise<void>; controller: AbortController; turns: boolean
  presentation: DictationPresentation; presentationPrefix: string
}
const props = defineProps<{ session?: string | null; panel?: HTMLElement | null; preview?: boolean }>()
const emit = defineEmits<{ commit: [text: string]; active: [active: boolean]; speechEvent: [event: SpeechEvent]; 'live-transcript': [text: string] }>()
const micButton = ref<HTMLButtonElement>()
const phase = ref<Phase>('idle')
const status = ref<Status>()
const issue = ref('')
const draft = ref('')
const textBox = ref<HTMLElement>()
// user:“一长段真实音频，看拆出几条消息”+(完成的说话轮次可逐条查看；没有默认把麦克风转录发进聊天)。
const turnsActive = ref(false)
const completedTurns = ref<string[]>([])
const waitingToSpeak = ref(false)
const levels = ref([0, 0, 0, 0, 0, 0, 0, 0, 0])
const seconds = ref(0)
const active = computed(() => ['permission', 'listening', 'finishing'].includes(phase.value))
const elapsed = computed(() => [Math.floor(seconds.value / 60), seconds.value % 60].map(n => String(n).padStart(2, '0')).join(':'))
const panelId = useId()
const isBusy = computed(() => phase.value === 'permission' || phase.value === 'checking' || phase.value === 'finishing')
const panelVisible = computed(() => ['packs', 'installing', 'error'].includes(phase.value) || (active.value && turnsActive.value))
const ordinaryPreview = computed(() => active.value && !turnsActive.value ? draft.value : '')
watch(ordinaryPreview, text => emit('live-transcript', text), { flush: 'sync' })
const label = computed(() => phase.value === 'listening' ? t('完成听写')
  : phase.value === 'finishing' ? t('正在整理文字')
  : phase.value === 'permission' ? t('正在连接麦克风') : t('语音输入'))
let run: Run | undefined
let revision = 0
let poll = 0
let clock = 0
const moduleReady = computed(() => Boolean(preferredInstalledDictationPack(status.value?.ready ?? [])))
const legacyOnly = computed(() => !moduleReady.value && status.value?.ready?.includes('zh'))
function problem(code: string): string {
  switch (code) {
    case 'NotAllowedError': case 'SecurityError': return t('请允许 Sunday 使用麦克风后重试。')
    case 'NotFoundError': return t('没有找到麦克风，请连接后重试。')
    case 'NotSupportedError': case 'unsupported': return t('此版本暂不支持本地听写。')
    case 'NotReadableError': case 'interrupted': return t('麦克风不可用，请检查设备后重试。')
    case 'network': return t('下载中断，请检查网络或 Sunday 代理设置。')
    case 'space': case 'disk': return t('无法保存语音包，请检查磁盘空间和写入权限。')
    case 'transcript_disk': return t('无法在本机保存语音文字，请检查磁盘空间和写入权限。')
    case 'integrity': return t('语音包校验失败，请重新下载。')
    case 'silent': return t('没有听清，请靠近麦克风再试一次。')
    case 'timeout': return t('本机识别超时，请稍后重试。')
    default: return t('无法启动本地听写，请重试。')
  }
}
function command(request: Record<string, unknown>) {
  return splitNative<Status>('native_dictation', { request })
}
function release() {
  revision++
  clearInterval(clock)
  clearTimeout(poll)
  const current = run
  run = undefined
  if (current) {
    current.presentation.end('cancelled')
    current.controller.abort()
    void current.capture?.stop()
    void command({ kind: 'abort', id: current.id }).catch(() => {})
  }
  draft.value = ''
  turnsActive.value = false
  completedTurns.value = []
  waitingToSpeak.value = false
  seconds.value = 0
  levels.value.fill(0)
  emit('active', false)
}
function close() {
  release()
  phase.value = 'idle'
  issue.value = ''
}
function fail(code: string) {
  const keep = completedTurns.value
  release()
  // A microphone interruption doesn't erase turns the user already saw.
  completedTurns.value = keep
  phase.value = 'error'
  issue.value = code
}
function keepFinishedTurns() {
  const text = completedTurns.value.join('\n')
  if (text) emit('commit', text)
  close()
}
function updateFrame(r: Run, pcm: Int16Array, rate: number) {
  if (run !== r || !pcm.length) return
  r.lastFrame = performance.now()
  r.presentation.audio(pcm)
  r.buffered += pcm.length / rate
  // Bounded in-memory queue for the first load (about 1 MB at 16 kHz).
  if (r.buffered > 32) { fail('timeout'); return }
  let energy = 0
  for (const value of pcm) energy += (value / 32768) ** 2
  levels.value = [...levels.value.slice(1), Math.min(1, 3 * Math.pow(energy / pcm.length, 0.25))]
  r.pending = r.pending.then(async () => {
    if (run !== r) return
    const bytes = new Uint8Array(pcm.buffer, pcm.byteOffset, pcm.byteLength)
    const result = await command({
      kind: 'feed', id: r.id, seq: r.seq++, rate, pcm: btoa(String.fromCharCode(...bytes)),
    })
    if (run !== r) return
    r.buffered -= pcm.length / rate
    if (result.issue) { fail(result.issue); return }
    if (r.turns) for (const event of result.speech_events ?? []) {
      r.presentationPrefix = event.kind === 'stt_commit' ? r.presentationPrefix + event.text : ''
      emit('speechEvent', event)
    }
    const newTurn = r.turns ? result.turn_done?.trim() : ''
    if (r.turns) waitingToSpeak.value = !result.speaking
    if (newTurn) {
      completedTurns.value.push(newTurn)
      r.presentationPrefix = ''
    }
    r.presentation.transcript(overlayTranscript(completedTurns.value, r.presentationPrefix, result.text || ''))
    if (newTurn || draft.value !== result.text) {
      draft.value = result.text || ''
      await nextTick()
      if (run === r && textBox.value) textBox.value.scrollTop = textBox.value.scrollHeight
    }
  }).catch(() => { if (run === r) fail('engine') })
}
async function listen(turns = false) {
  if (props.preview) {
    emit('active', true)
    phase.value = 'listening'
    draft.value = t('请帮我整理今天的会议记录。')
    levels.value = [0.1, 0.35, 0.8, 0.6, 0.32, 0.75, 0.8, 0.4, 0.2]
    return
  }
  turnsActive.value = turns
  completedTurns.value = []
  waitingToSpeak.value = turns
  const id = crypto.randomUUID().replaceAll('-', '')
  const r: Run = {
    id, seq: 0, buffered: 0, started: 0, lastFrame: 0,
    controller: new AbortController(), pending: Promise.resolve(), turns,
    presentation: new DictationPresentation(id), presentationPrefix: '',
  }
  // The first audio callback can arrive before AudioContext.resume() resolves.
  // Hold every frame behind the same BEGIN instead of replacing the queue.
  let start!: () => void
  const armed = new Promise<void>(resolve => { start = resolve })
  r.pending = armed.then(async () => {
    if (run !== r) return
    const reply = await command({ kind: 'begin', pack: DICTATION_MODULE, id: r.id, ...(r.turns ? { turns: true } : {}) })
    if (run !== r) return
    if (reply.issue) fail(reply.issue)
  }).catch(() => { if (run === r) fail('engine') })
  run = r
  emit('active', true)
  phase.value = 'permission'
  try {
    const capture = await capturePcm((pcm, rate) => updateFrame(r, pcm, rate), () => {
      if (run === r && phase.value !== 'finishing') fail('interrupted')
    }, r.controller.signal)
    if (run !== r) { await capture.stop(); return }
    r.capture = capture
    phase.value = 'listening'
    r.presentation.start()
    r.started = r.lastFrame = performance.now()
    clock = window.setInterval(() => {
      const now = performance.now()
      // A silent mic still produces frames. No frames means the device,
      // Web Audio thread or audio graph has stopped delivering input.
      if (now - r.lastFrame >= 5000) { fail('interrupted'); return }
      seconds.value = Math.floor((now - r.started) / 1000)
      if (seconds.value >= 300) void finish()
    }, 250)
    start()
  } catch (e) {
    if (run === r) fail(e instanceof DOMException ? e.name : 'interrupted')
  }
}
async function finish() {
  if (props.preview) { emit('commit', draft.value); close(); return }
  const r = run
  if (!r || phase.value !== 'listening') return
  phase.value = 'finishing'
  clearInterval(clock)
  try {
    await r.capture?.stop(true)
    await r.pending
    if (run !== r) return
    const result = await command({ kind: 'finish', id: r.id, seq: r.seq })
    if (run !== r) return
    if (r.turns && !result.issue) for (const event of result.speech_events ?? []) emit('speechEvent', event)
    const text = r.turns
      ? [...completedTurns.value, result.text || ''].filter(s => s.trim()).join('\n')
      : result.text
    if (result.issue || !text?.trim()) { fail(result.issue || 'silent'); return }
    r.presentation.end('completed', text)
    run = undefined
    emit('commit', text)
    close()
  } catch { if (run === r) fail('engine') }
}
async function check(mode: 'listen' | 'choose' | 'install' | 'poll' | 'cancel') {
  const version = ++revision
  clearTimeout(poll)
  if (mode === 'install' || mode === 'cancel') phase.value = 'installing'
  else if (mode !== 'poll') phase.value = 'checking'
  try {
    const next = await command(mode === 'install' ? { kind: 'install', pack: DICTATION_MODULE }
      : { kind: mode === 'cancel' ? 'cancel_install' : 'status' })
    if (revision !== version) return
    status.value = next
    if (next.busy) {
      phase.value = 'installing'
      poll = window.setTimeout(() => void check('poll'), 500)
    } else if (next.issue === 'unsupported') fail(next.issue)
    else if (mode === 'listen' && moduleReady.value) await listen()
    else if (next.issue && next.pack !== 'zh' && next.pack !== 'turns' && (mode === 'install' || mode === 'poll')) fail(next.issue)
    else phase.value = 'packs'
  } catch { if (revision === version) fail('engine') }
}
function chooseModule() {
  issue.value = ''
  if (moduleReady.value) void listen()
  else void check('install')
}
function chooseTurns() {
  if (!moduleReady.value || !status.value?.turns_ready) return
  issue.value = ''
  void listen(true)
}
function toggle() {
  if (phase.value === 'listening') void finish()
  else if (isBusy.value) return
  else if (phase.value !== 'idle') close()
  else if (props.preview) void listen()
  else void check('listen')
}
function openPacks() {
  if (active.value || props.preview || phase.value === 'installing') return
  if (phase.value !== 'error') issue.value = ''
  void check('choose')
}
function onKey(event: KeyboardEvent) {
  if (event.isComposing) return
  if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close() }
  else if (phase.value === 'listening' && event.key === 'Enter' && !event.shiftKey &&
    event.target instanceof Element && event.target.closest('.composer-main-card') && !event.target.closest('button')) {
    event.preventDefault()
    event.stopPropagation()
    void finish()
  }
}
// user:“stt 加上快捷键”+(快捷键和麦克风按钮走同一个开始/完成入口；设置、弹窗或隐藏的聊天栏不会开启麦克风。)
function onShortcut(event: KeyboardEvent) {
  if (event.defaultPrevented || !matchesDictationShortcut(event)) return
  const button = micButton.value
  if (!button?.isConnected || !button.getClientRects().length || document.hidden
    || button.closest('[inert],[aria-hidden="true"]')
    || (event.target instanceof Element && event.target.closest('.settings-page,[role="dialog"],dialog'))) return
  if (!['idle', 'listening', 'packs', 'error'].includes(phase.value)) return
  event.preventDefault()
  event.stopPropagation()
  if (!event.repeat) toggle()
}

function onVisibility() { if (document.hidden && (active.value || phase.value === 'checking')) close() }
watch(phase, (state, _, cleanup) => {
  if (state === 'idle') return
  window.addEventListener('keydown', onKey, true)
  document.addEventListener('visibilitychange', onVisibility)
  window.addEventListener('pagehide', close)
  cleanup(() => {
    window.removeEventListener('keydown', onKey, true)
    document.removeEventListener('visibilitychange', onVisibility)
    window.removeEventListener('pagehide', close)
  })
})
watch(() => props.session, close, { flush: 'sync' })
onMounted(() => {
  if (!props.preview) window.addEventListener('keydown', onShortcut)
})
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onShortcut)
  close()
})
</script>

<template>
  <div class="speech-tools">
    <button
      ref="micButton"
      type="button"
      class="speech-mic"
      data-dictation-mic
      :data-dictation-done="phase === 'listening' ? '' : undefined"
      :class="{ live: active }"
      :aria-label="label"
      :aria-pressed="active"
      :aria-expanded="panelVisible"
      :aria-controls="panelVisible ? panelId : undefined"
      :aria-disabled="isBusy || undefined"
      :title="phase === 'idle' ? t('语音输入 · 右键管理语音包') : label"
      @click="toggle"
      @contextmenu.prevent.stop="openPacks"
    >
      <template v-if="phase === 'listening'">
        <span class="speech-wave" aria-hidden="true">
          <i v-for="(v, i) in levels.slice(-5)" :key="i" :style="{ transform: 'scaleY(' + (0.22 + v * 0.78) + ')' }" />
        </span>
        <span class="speech-time" aria-hidden="true">{{ elapsed }}</span>
        <Check :size="13" :stroke-width="2.1" aria-hidden="true" />
      </template>
      <LoaderCircle v-else-if="isBusy" class="spin" :size="16" aria-hidden="true" />
      <Mic v-else :size="18" :stroke-width="1.85" aria-hidden="true" />
    </button>
    <button v-if="active" type="button" class="speech-cancel" data-dictation-cancel
      :aria-label="t('取消听写')" :title="t('取消听写')" @click="close">
      <X :size="14" :stroke-width="1.8" aria-hidden="true" />
    </button>
    <span v-if="active && !turnsActive" class="speech-status" role="status">
      {{ phase === 'listening' ? t('正在听写') : label }}
    </span>
  </div>
  <Teleport v-if="panelVisible" :to="panel || 'body'" :disabled="!panel">
    <section :id="panelId" class="speech-strip" data-dictation-panel :aria-label="t('本地听写')">
      <div class="speech-head">
        <AudioLines :size="17" :stroke-width="1.8" aria-hidden="true" />
        <strong role="status">{{ phase === 'permission' ? t('正在连接麦克风') : phase === 'listening'
          ? turnsActive ? t(waitingToSpeak && !draft ? '等待下一句' : '正在听你说') : t('正在听写') :
            phase === 'finishing' ? t('正在整理文字') : phase === 'installing' ? (status?.phase === 'extract' ? t('正在解包') : status?.phase === 'verify' ? t('正在校验语音包') : t('正在下载语音包')) : t('本地听写') }}</strong>
        <span v-if="phase === 'installing' && status?.progress && !['verify','extract'].includes(status?.phase || '')" class="elapsed">{{ status.progress }}%</span>
        <div class="speech-actions">
          <button v-if="phase === 'installing'" type="button" @click="check('cancel')">{{ t('取消下载') }}</button>
          <button v-if="phase === 'error' && issue !== 'unsupported' && !completedTurns.length" type="button"
            @click="['network','space','disk','integrity'].includes(issue) ? openPacks() : check('listen')">{{ t('重试') }}</button>
          <button v-if="!active" class="close" type="button" :aria-label="t('关闭')" :title="t('关闭')" @click="close">
            <X :size="16" aria-hidden="true" />
          </button>
        </div>
      </div>
      <template v-if="phase === 'packs'">
        <p class="hint">{{ legacyOnly ? s('legacyModule') : t('下载后即可听写。只在本机识别，不保存录音。') }}</p>
        <div class="packs">
          <button type="button" data-pack="mixed" @click="chooseModule">
            <span>{{ moduleReady ? s('models') : s('downloadModule') }}<small>{{ t('中文与英文 · 自动标点') }}</small></span>
            <span v-if="moduleReady" class="action">
              <Mic :size="14" aria-hidden="true" /> {{ t('开始听写') }}
            </span>
            <span v-else class="action">
              <Download :size="14" aria-hidden="true" />
              {{ status?.downloads?.mixed ? Math.round(status.downloads.mixed / 1e6) + ' MB' : '' }}
            </span>
          </button>
        </div>
        <button v-if="moduleReady" data-speech-turns class="turns-entry" type="button"
          :disabled="!status?.turns_ready" @click="chooseTurns">
          <AudioLines :size="17" aria-hidden="true" />
          <span>{{ t('连续语音') }}<small>{{ status?.turns_ready ? t('自动分段，文字留在本机，不保存录音。') : s('continuousUnavailable') }}</small></span>
          <span v-if="status?.turns_ready" class="turns-action">{{ t('开始') }}</span>
        </button>
      </template>
      <template v-else-if="phase === 'installing'">
        <progress :value="status?.progress || 0" max="100" :aria-label="t('下载进度')" />
        <p class="hint">{{ s('models') }} · {{ t('关闭面板可继续下载') }}</p>
      </template>
      <template v-else-if="phase === 'error'">
        <p role="alert">{{ problem(issue) }}</p>
        <button v-if="completedTurns.length" data-speech-keep type="button" class="confirm" @click="keepFinishedTurns">
          <Check :size="14" aria-hidden="true" /> {{ t('保留已完成的文字') }}
        </button>
      </template>
      <div v-else-if="active && turnsActive" ref="textBox" class="transcript turns-transcript">
        <ol v-if="completedTurns.length" :start="Math.max(1, completedTurns.length - 3)">
          <li v-for="(finished, index) in completedTurns.slice(-4)" :key="completedTurns.length - 4 + index" data-speech-completed>{{ finished }}</li>
        </ol>
        <p v-if="draft" class="turns-preview">{{ draft }}</p>
        <p v-else class="hint">{{ t('说完停一下，即可开始下一句。点完成会写入草稿。') }}</p>
      </div>
    </section>
  </Teleport>
</template>

<style scoped>
.speech-strip .turns-entry {
  border: 1px solid color-mix(in srgb, currentColor 13%, transparent);
  width: 100%;
  gap: 12px;
  justify-content: flex-start;
  margin: 8px 0 0;
  padding: 8px 10px;
  text-align: left;
}
.turns-entry small { display: block; color: var(--speech-muted); font-size: 12px; margin-top: 1px; }
.turns-action { margin-inline-start: auto; color: var(--speech-muted); text-align: right; }
.turns-transcript ol { margin: 0 0 3px; padding-inline-start: 22px; }
.turns-transcript li { margin: 3px 0; padding-inline-start: 3px; }
.turns-transcript li::marker { color: var(--speech-muted); font-variant-numeric: tabular-nums; }
.turns-transcript p { margin: 3px 0 0; }
.turns-preview { color: var(--speech-muted); }
.speech-mic, .speech-cancel, .speech-strip button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 5px;
  border: none;
  border-radius: var(--radius-sm);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: transparent;
  color: inherit;
  font: inherit;
  cursor: pointer;
  transition: background var(--dur-base) var(--ease-out), color var(--dur-base) var(--ease-out);
}
.speech-mic {
  width: 32px;
  height: 32px;
  flex: none;
  padding: 0;
  color: color-mix(in srgb, var(--theme-composer-text) 72%, transparent);
}
.speech-mic:hover, .speech-cancel:hover, .speech-strip button:hover {
  color: var(--theme-composer-text);
  background: var(--theme-composer-soft-background);
}
.speech-strip .confirm {
  color: var(--theme-composer-background);
  background: var(--theme-composer-text);
}
.speech-tools { position: relative; display: inline-flex; align-items: center; flex: none; gap: 1px; }
.speech-mic.live {
  width: auto;
  min-width: 32px;
  padding-inline: 7px;
  gap: 5px;
  border-radius: var(--radius-pill, 999px); corner-shape: var(--sunday-g2-corner, superellipse(2));
  color: var(--theme-composer-text);
  background: color-mix(in srgb, var(--red) 9%, transparent);
}
.speech-mic.live:not([aria-disabled='true']):hover { background: color-mix(in srgb, var(--red) 16%, transparent); }
.speech-mic[aria-disabled='true'] { cursor: default; }
.speech-wave { display: inline-flex; flex: none; align-items: center; gap: 2px; height: 14px; }
.speech-wave i {
  width: 2px;
  height: 12px;
  border-radius: 2px;
  background: var(--red);
  opacity: .84;
  transition: transform 140ms ease-out;
}
.speech-time { font-size: 11px; font-variant-numeric: tabular-nums; }
.speech-cancel {
  width: 26px;
  height: 32px;
  padding: 0;
  color: color-mix(in srgb, var(--theme-composer-text) 72%, transparent);
}
.speech-status { position: absolute; inset: 0 auto auto 0; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
.speech-mic:focus-visible, .speech-cancel:focus-visible, .speech-strip button:focus-visible { outline: 2px solid var(--theme-composer-text); outline-offset: 1px; }
.speech-strip {
  --speech-muted: color-mix(in srgb, var(--theme-composer-text) 72%, transparent);
  --speech-edge: color-mix(in srgb, var(--theme-composer-text) 14%, transparent);
  container-type: inline-size;
  box-sizing: border-box;
  min-width: 0;
  margin: 0 16px 4px;
  padding: 11px 0 13px;
  color: var(--theme-composer-text);
  font-size: 13px;
  line-height: 1.5;
  text-align: left;
  border-bottom: 1px solid var(--speech-edge);
  animation: speech-enter 150ms ease-out;
}
.speech-strip button { padding: 5px 10px; }
.speech-strip .close { width: 28px; height: 28px; padding: 0; color: var(--speech-muted); }
.speech-head, .speech-actions, .packs .action { display: flex; align-items: center; gap: 8px; }
.speech-head > svg, .speech-actions { flex: none; }
.speech-head strong { font-size: 14px; font-weight: 600; }
.speech-head .speech-actions { margin-right: -6px; }
.speech-actions { margin-inline-start: auto; gap: 4px; }
.elapsed { font-variant-numeric: tabular-nums; font-size: 12px; color: var(--speech-muted); }
.speech-strip p { margin: 4px 0 0; overflow-wrap: anywhere; }
.speech-strip .transcript { max-height: min(20vh, 6.6em); overflow-y: auto; line-height: 1.65; font-size: 15px; }
.speech-strip .hint, .packs small { font-size: 12px; color: var(--speech-muted); }
.packs { margin-top: 12px; display: grid; gap: 8px; grid-template-columns: repeat(2, minmax(0, 1fr)); }
.packs button {
  gap: 12px;
  justify-content: space-between;
  text-align: left;
  padding: 11px 12px;
  border: 1px solid var(--speech-edge);
  border-radius: var(--radius);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
}
.packs small { display: block; margin-top: 2px; }
.packs .action { flex: none; gap: 5px; font-size: 12px; font-variant-numeric: tabular-nums; }
.speech-strip progress {
  display: block;
  appearance: none;
  width: 100%;
  height: 4px;
  border: none;
  border-radius: 4px;
  corner-shape: round;
  margin: 12px 0 8px;
  overflow: hidden;
}
.speech-strip progress::-webkit-progress-bar { background: var(--speech-edge); }
.speech-strip progress::-webkit-progress-value { background: var(--theme-composer-text); transition: width 250ms ease; }
.spin { animation: speech-rotate 1s linear infinite; }
@keyframes speech-rotate { to { transform: rotate(360deg); } }
@keyframes speech-enter { from { transform: translateY(4px); opacity: 0; } }
@container (max-width: 510px) {
  .packs { grid-template-columns: minmax(0, 1fr); }
  .packs button { padding: 7px 10px; }
}
@container (max-width: 310px) {
  .speech-head { flex-wrap: wrap; gap: 4px; }
  .speech-head .confirm { padding: 4px 8px; }
}
@media (prefers-reduced-motion: reduce) {
  .speech-strip, .spin { animation: none; }
  .speech-wave i, .speech-strip progress::-webkit-progress-value { transition: none; }
}
</style>
