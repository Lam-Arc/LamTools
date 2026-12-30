<script setup lang="ts">
import ErrorFeedback from '@/components/ErrorFeedback.vue'
// user:“现在把 TTS 和 stt 的 UI 做好，放进设置页，stt 加上快捷键”+
// (设置负责语音包与快捷键；录音仍由聊天里的麦克风或同一个快捷键启动。)
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { AudioLines, Check, Download, HardDrive, Keyboard, Mic, RotateCcw } from 'lucide-vue-next'
import { t, uiLanguage } from '@/i18n/index.ts'
import { splitNative } from '@/split/native'
import { isModifierKey } from '@/pet/ui/hotkeyAccelerator'
import { speechLabel as s } from '@/composer/dictationSettingsLabels'
import {
  captureDictationShortcut, DEFAULT_DICTATION_SHORTCUT, DICTATION_MODULE,
  readDictationShortcut, writeDictationShortcut,
  type DictationPack,
} from '@/composer/dictationPreferences'

type Asset = DictationPack | 'turns'
interface SpeechStatus {
  busy: boolean
  ready?: DictationPack[]
  downloads?: Partial<Record<DictationPack, number>>
  turns_ready?: boolean
  turns_download?: number
  phase?: string
  pack?: Asset
  progress?: number
  issue?: string
}

const shortcut = ref(readDictationShortcut())
const capture = ref(false)
const shortcutMessage = ref('')
const recordButton = ref<HTMLButtonElement>()
const status = ref<SpeechStatus>()
const statusLoading = ref(true)
const actionPending = ref(false)
const statusIssue = ref('')
// A transport failure is not a known download failure or cancellation.
const statusStale = ref(false)
const statusReadPending = ref(false)
const transportDetail = ref('')
const installed = computed(() => status.value?.ready ?? [])
const moduleReady = computed(() => installed.value.includes(DICTATION_MODULE))
const legacyOnly = computed(() => !moduleReady.value && installed.value.includes('zh'))
const busy = computed(() => Boolean(status.value?.busy))
const percentage = computed(() => {
  const progress = Number(status.value?.progress)
  return progress > 0 && Number.isFinite(progress) && !['verify', 'extract'].includes(status.value?.phase || '')
    ? Math.round(Math.min(100, progress)) : undefined
})
const shortcutKeys = computed(() => shortcut.value ? shortcut.value.split('+').map(key => key === 'Space' ? s('space') : key) : [])
let disposed = false
let revision = 0
let poll: ReturnType<typeof setTimeout> | undefined
let retryDelay = 1500

function errorMessage(code: string) {
  if (code === 'unsupported') return t('此版本暂不支持本地听写。')
  if (code === 'integrity') return t('语音包校验失败，请重新下载。')
  if (code === 'network') return t('下载中断，请检查网络或 Sunday 代理设置。')
  if (code === 'space' || code === 'disk') return t('无法保存语音包，请检查磁盘空间和写入权限。')
  return s('statusIssue')
}

function formattedSize() {
  const bytes = status.value?.downloads?.[DICTATION_MODULE]
  return bytes && bytes > 0 ? new Intl.NumberFormat(uiLanguage.value, { maximumFractionDigits: 1 })
    .format(bytes / 1_000_000) + ' MB' : ''
}

async function reload(request: Record<string, unknown> = { kind: 'status' }) {
  const action = request.kind !== 'status'
  if (disposed || actionPending.value || (action ? statusStale.value : statusReadPending.value)) return
  const requestRevision = ++revision
  clearTimeout(poll)
  actionPending.value = action
  statusReadPending.value = !action
  try {
    const next = await splitNative<SpeechStatus>('native_dictation', { request })
    if (disposed || requestRevision !== revision) return
    status.value = next
    statusStale.value = false
    transportDetail.value = ''
    retryDelay = 1500
    statusIssue.value = next.pack === 'zh' || next.pack === 'turns' ? '' : next.issue || ''
    if (next.busy) poll = setTimeout(() => void reload(), 550)
  } catch (cause) {
    if (disposed || requestRevision !== revision) return
    // Even an action may have reached Core before the reply was lost. Keep
    // the last known progress; retry only its observational status, never the action.
    statusStale.value = true
    transportDetail.value = cause instanceof Error ? cause.message : typeof cause === 'string' ? cause : ''
    poll = setTimeout(() => void reload(), retryDelay)
    retryDelay = Math.min(6000, retryDelay * 2)
  } finally {
    if (!disposed && requestRevision === revision) {
      actionPending.value = false
      statusReadPending.value = false
      statusLoading.value = false
    }
  }
}

function download() {
  if (moduleReady.value || busy.value || actionPending.value || statusStale.value || statusIssue.value === 'unsupported') return
  void reload({ kind: 'install', pack: DICTATION_MODULE })
}

function stopCapture(message = '') {
  capture.value = false
  shortcutMessage.value = message
  window.removeEventListener('keydown', recordKey, true)
}
function storeShortcut(value: string) {
  if (!writeDictationShortcut(value)) {
    shortcutMessage.value = s('saveIssue')
    return
  }
  shortcut.value = value
  stopCapture(s('saved'))
}
function recordKey(event: KeyboardEvent) {
  if (!capture.value) return
  event.preventDefault()
  event.stopImmediatePropagation()
  if (event.key === 'Escape') { stopCapture(s('cancelRecording')); return }
  if (event.repeat || isModifierKey(event.key)) return
  const result = captureDictationShortcut(event)
  if ('value' in result) {
    storeShortcut(result.value)
    void nextTick(() => recordButton.value?.focus())
  } else shortcutMessage.value = s(result.issue)
}
function toggleCapture() {
  if (capture.value) { stopCapture(s('cancelRecording')); return }
  capture.value = true
  shortcutMessage.value = s('instructions')
  window.addEventListener('keydown', recordKey, true)
  void nextTick(() => recordButton.value?.focus())
}

onMounted(() => { void reload() })
onBeforeUnmount(() => {
  disposed = true
  clearTimeout(poll)
  stopCapture()
})
</script>

<template>
  <section class="stt-settings" data-ui-id="settings.speech-recognition">
    <header class="stt-hero">
      <span class="stt-icon hero-icon"><Mic :size="21" :stroke-width="1.7" aria-hidden="true" /></span>
      <div class="stt-copy">
        <h2>{{ s('heading') }}</h2>
        <p>{{ s('about') }}</p>
      </div>
      <span class="stt-local"><HardDrive :size="13" aria-hidden="true" />{{ s('offline') }}</span>
    </header>

    <section class="stt-section">
      <div class="stt-line shortcut-line">
        <span class="stt-icon"><Keyboard :size="19" :stroke-width="1.7" aria-hidden="true" /></span>
        <div class="stt-copy">
          <h3>{{ s('shortcut') }}</h3>
          <p>{{ s('shortcutAbout') }}</p>
        </div>
        <div class="stt-shortcut-controls">
          <div class="stt-keys" :class="{ recording: capture }" data-stt-shortcut-keys>
            <kbd v-for="key in shortcutKeys" :key="key">{{ key }}</kbd>
            <span v-if="!shortcut" class="stt-secondary">{{ s('disabled') }}</span>
          </div>
          <button ref="recordButton" class="stt-button" type="button" data-stt-record
            :aria-pressed="capture" @click="toggleCapture">{{ capture ? s('recordOn') : s('record') }}</button>
          <button class="stt-button stt-quiet" type="button" data-stt-disable
            @click="storeShortcut(shortcut ? '' : DEFAULT_DICTATION_SHORTCUT)">
            {{ shortcut ? s('disable') : s('enable') }}
          </button>
          <button v-if="shortcut !== DEFAULT_DICTATION_SHORTCUT" class="stt-button stt-quiet" type="button"
            data-stt-reset @click="storeShortcut(DEFAULT_DICTATION_SHORTCUT)">
            <RotateCcw :size="12" aria-hidden="true" />{{ s('reset') }}
          </button>
        </div>
      </div>
      <p v-if="shortcutMessage" class="stt-feedback" role="status" data-stt-shortcut-feedback>{{ shortcutMessage }}</p>
    </section>

    <section class="stt-section stt-models">
      <header class="stt-line">
        <span class="stt-icon"><AudioLines :size="19" :stroke-width="1.7" aria-hidden="true" /></span>
        <div class="stt-copy">
          <h3>{{ s('models') }}</h3>
          <p>{{ s('modelAbout') }}</p>
        </div>
      </header>

      <div v-if="statusLoading" class="stt-loading" aria-live="polite" data-stt-loading>
        <span></span><span></span>
        <p>{{ t('正在加载') }}</p>
      </div>
      <template v-else>
        <div v-if="statusStale" class="stt-issue" role="alert" data-stt-status-stale>
          <span>{{ s('statusIssue') }}<small v-if="transportDetail" class="stt-transport-detail">{{ transportDetail }}</small></span>
          <button class="stt-button" type="button" data-stt-refresh :disabled="actionPending || statusReadPending" @click="reload()">{{ t('重试') }}</button>
          <ErrorFeedback area="STT / Status" :error="transportDetail || s('statusIssue')" />
        </div>
        <div v-else-if="statusIssue" class="stt-issue" role="alert">
          <span>{{ errorMessage(statusIssue) }}</span><ErrorFeedback area="STT" :error="errorMessage(statusIssue)" />
        </div>

        <div v-if="status && statusIssue !== 'unsupported'" class="stt-assets">
          <div class="stt-asset" data-stt-pack="mixed">
            <div class="stt-copy">
              <p v-if="legacyOnly" data-stt-legacy>{{ s('legacyModule') }}</p>
              <p v-else-if="moduleReady && status.turns_ready === false">{{ s('continuousUnavailable') }}</p>
            </div>
            <div v-if="!busy" class="stt-asset-actions">
              <span v-if="moduleReady" class="stt-selected" data-stt-selected>
                <Check v-if="!statusStale" :size="14" aria-hidden="true" />{{ statusStale ? t('状态待刷新') : s('ready') }}
              </span>
              <button v-else class="stt-button" type="button" data-stt-install
                :disabled="actionPending || statusStale" @click="download()">
                <Download :size="13" aria-hidden="true" />{{ s('downloadModule') }}
                <span v-if="formattedSize()" class="stt-secondary">{{ formattedSize() }}</span>
              </button>
            </div>
          </div>
        </div>

        <div v-if="busy" class="stt-download" role="status" data-stt-download>
          <div>
            <strong>{{ statusStale ? t('下载状态待刷新') : t(status?.phase === 'extract' ? '正在解包' : status?.phase === 'verify' ? '正在校验语音包' : '正在下载语音包') }}</strong>
            <span v-if="percentage !== undefined">{{ percentage }}%</span>
          </div>
          <progress :value="percentage" max="100" :aria-label="t('下载进度')" />
          <button class="stt-button stt-quiet" type="button" data-stt-cancel :disabled="actionPending || statusStale"
            @click="reload({ kind: 'cancel_install' })">{{ t('取消下载') }}</button>
        </div>
      </template>
    </section>
  </section>
</template>

<style scoped>
.stt-settings {
  --stt-line: var(--settings-main-border, var(--theme-main-border, rgba(125, 125, 125, .28)));
  --stt-muted: var(--settings-main-muted, var(--theme-main-muted, color-mix(in srgb, currentColor 72%, transparent)));
  --stt-background: var(--settings-main-soft-background, var(--theme-main-soft-background, rgba(125, 125, 125, .08)));
  --stt-focus: var(--settings-main-accent, var(--theme-main-accent, #5376a5));
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  container-type: inline-size;
  gap: 12px;
  min-width: 0;
  color: inherit;
}
.stt-hero, .stt-section {
  border: 1px solid var(--stt-line);
  border-radius: 12px;
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  padding: 15px 16px;
  min-width: 0;
}
.stt-hero, .stt-line {
  display: flex;
  align-items: center;
  gap: 12px;
}
.stt-hero { background: var(--stt-background); flex-wrap: wrap }
.stt-line { flex-wrap: wrap }
.stt-copy { flex: 1; min-width: min(148px, 100%) }
.stt-copy h2, .stt-copy h3, .stt-copy p { margin: 0; overflow-wrap: anywhere }
.stt-copy h2 { font-size: 17px; line-height: 1.35; font-weight: 630 }
.stt-copy h3, .stt-copy strong { font-size: 13px; line-height: 1.35; font-weight: 620 }
.stt-copy p, .stt-secondary {
  color: var(--stt-muted);
  font-size: 12px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}
.stt-copy p { margin-top: 3px }
.stt-icon {
  display: inline-grid;
  flex: none;
  place-items: center;
  width: 32px;
  height: 32px;
  border: 1px solid var(--stt-line);
  border-radius: 9px;
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: var(--stt-background);
}
.hero-icon { width: 38px; height: 38px }
.stt-local, .stt-selected {
  inline-size: max-content;
  max-inline-size: 100%;
  flex: none;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 12px;
  color: var(--stt-muted);
  white-space: nowrap;
}
.stt-selected { color: inherit }
.stt-shortcut-controls, .stt-asset-actions, .stt-keys {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  min-width: 0;
  max-inline-size: 100%;
  gap: 6px;
}
.stt-keys { min-height: 28px; font-size: 12px }
.stt-keys kbd {
  font: inherit;
  display: inline-flex;
  align-items: center;
  border: 1px solid var(--stt-line);
  border-radius: 5px;
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  min-height: 23px;
  padding: 2px 6px;
  background: var(--stt-background);
}
.stt-keys.recording kbd { border-color: var(--stt-focus) }
.stt-button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: 0 1 auto;
  box-sizing: border-box;
  min-width: 0;
  max-inline-size: 100%;
  white-space: normal;
  overflow-wrap: anywhere;
  text-align: center;
  gap: 5px;
  min-height: 30px;
  padding: 4px 9px;
  color: inherit;
  background: var(--stt-background);
  border: 1px solid var(--stt-line);
  border-radius: 7px;
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  font: inherit;
  font-size: 12px;
  cursor: pointer;
  transition: background-color .16s ease, border-color .16s ease;
}
/* The button label may wrap within the actual settings pane; icons and
   measured download sizes must retain their natural size. */
.stt-button svg, .stt-button .stt-secondary, .stt-local svg { flex: none }
.stt-button .stt-secondary { white-space: nowrap; overflow-wrap: normal }
.stt-button:hover:not(:disabled), .stt-button[aria-pressed="true"] {
  border-color: var(--stt-focus);
}
.stt-button:focus-visible { outline: 2px solid var(--stt-focus); outline-offset: 2px }
.stt-button:disabled { opacity: .5; cursor: default }
.stt-quiet { background: transparent }
.stt-feedback {
  margin: 8px 0 0 44px;
  color: var(--stt-muted);
  font-size: 12px;
  line-height: 1.5;
}
.stt-assets { margin-top: 10px }
.stt-asset, .stt-download, .stt-issue {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 10px;
  padding: 10px 0;
  border-top: 1px solid var(--stt-line);
}
.stt-asset:last-child { padding-bottom: 0 }
.stt-download { margin-top: 10px; padding-bottom: 0 }
.stt-download > div { display: grid; font-size: 12px; gap: 3px; min-width: min(130px, 100%) }
.stt-download progress { flex: 1; min-width: min(65px, 100%); max-inline-size: 100%; accent-color: var(--stt-focus) }
.stt-download > div span, .stt-issue { font-size: 12px; color: var(--stt-muted) }
.stt-issue { margin-top: 10px }
.stt-issue span { flex: 1; min-width: 0; overflow-wrap: anywhere }
.stt-transport-detail { display: block; margin-top: 3px; font-size: inherit }
.stt-loading { margin: 12px 0 0; display: grid; gap: 8px; color: var(--stt-muted); font-size: 12px }
.stt-loading span { height: 14px; border-radius: 4px; corner-shape: var(--sunday-g2-corner, superellipse(2)); background: var(--stt-background); max-width: 260px }
.stt-loading span:nth-child(2) { max-width: 170px }
.stt-loading p { margin: 0 }
@container (max-width: 580px) {
  .stt-hero, .stt-section { padding: 12px }
  .stt-shortcut-controls { margin-inline-start: 44px }
}
@container (max-width: 400px) {
  .stt-hero .stt-copy { flex-basis: calc(100% - 50px); min-width: 0 }
  .stt-local { margin-inline-start: 50px }
  .stt-shortcut-controls, .stt-feedback { margin-inline-start: 0 }
}
/* Older WebViews retain the viewport-based compact layout. Modern browsers
   use only the pane-width rules above, regardless of window width. */
@supports not (container-type: inline-size) {
  @media (max-width: 580px) {
    .stt-hero, .stt-section { padding: 12px }
    .stt-shortcut-controls { margin-inline-start: 44px }
  }
  @media (max-width: 400px) {
    .stt-hero .stt-copy { flex-basis: calc(100% - 50px); min-width: 0 }
    .stt-local { margin-inline-start: 50px }
    .stt-shortcut-controls, .stt-feedback { margin-inline-start: 0 }
  }
}
@media (prefers-reduced-motion: reduce) {
  .stt-button { transition: none }
}
</style>
