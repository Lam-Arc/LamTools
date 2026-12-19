<script setup lang="ts">
// user:“现在把 TTS 和 stt 的 UI 做好，放进设置页，stt 加上快捷键”+
// (设置负责语音包与快捷键；录音仍由聊天里的麦克风或同一个快捷键启动。)
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { AudioLines, Check, Download, HardDrive, Keyboard, Mic, RotateCcw } from 'lucide-vue-next'
import { t, uiLanguage } from '@/i18n/index.ts'
import { splitNative } from '@/split/native'
import { isModifierKey } from '@/pet/ui/hotkeyAccelerator'
import { speechLabel as s } from '@/composer/dictationSettingsLabels'
import {
  captureDictationShortcut, DEFAULT_DICTATION_SHORTCUT, DICTATION_PACKS,
  preferredInstalledDictationPack, readDictationShortcut, setPreferredDictationPack, writeDictationShortcut,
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
const selected = ref<DictationPack>()
const status = ref<SpeechStatus>()
const statusLoading = ref(true)
const actionPending = ref(false)
const statusIssue = ref('')
const installed = computed(() => status.value?.ready ?? [])
const busy = computed(() => Boolean(status.value?.busy))
const percentage = computed(() => Math.round(Math.max(0, Math.min(100, Number(status.value?.progress) || 0))))
const shortcutKeys = computed(() => shortcut.value ? shortcut.value.split('+').map(key => key === 'Space' ? s('space') : key) : [])
let disposed = false
let revision = 0
let poll: ReturnType<typeof setTimeout> | undefined

function errorMessage(code: string) {
  if (code === 'unsupported') return t('此版本暂不支持本地听写。')
  if (code === 'integrity') return t('语音包校验失败，请重新下载。')
  if (code === 'network') return t('下载中断，请检查网络或 Sunday 代理设置。')
  if (code === 'space' || code === 'disk') return t('无法保存语音包，请检查磁盘空间和写入权限。')
  return s('statusIssue')
}

function isReady(asset: Asset) {
  return asset === 'turns' ? Boolean(status.value?.turns_ready) : installed.value.includes(asset)
}
function bytesFor(asset: Asset) {
  return asset === 'turns' ? status.value?.turns_download : status.value?.downloads?.[asset]
}
function assetName(asset: Asset) {
  if (asset === 'turns') return s('continuous')
  return t(asset === 'zh' ? '轻量中文' : '中英混说')
}
function formattedSize(asset: Asset) {
  const bytes = bytesFor(asset)
  return bytes && bytes > 0 ? new Intl.NumberFormat(uiLanguage.value, { maximumFractionDigits: 1 })
    .format(bytes / 1_000_000) + ' MB' : ''
}

async function reload(request: Record<string, unknown> = { kind: 'status' }) {
  const requestRevision = ++revision
  clearTimeout(poll)
  const action = request.kind !== 'status'
  if (action) actionPending.value = true
  try {
    const next = await splitNative<SpeechStatus>('native_dictation', { request })
    if (disposed || requestRevision !== revision) return
    status.value = next
    selected.value = preferredInstalledDictationPack(installed.value)
    statusIssue.value = next.issue || ''
    if (next.busy) poll = setTimeout(() => void reload(), 550)
  } catch {
    if (!disposed && requestRevision === revision) statusIssue.value = 'engine'
  } finally {
    if (!disposed && requestRevision === revision) {
      actionPending.value = false
      statusLoading.value = false
    }
  }
}
function download(asset: Asset) {
  if (busy.value || actionPending.value || statusIssue.value === 'unsupported') return
  if (asset === 'turns') void reload({ kind: 'install_turns' })
  else void reload({ kind: 'install', pack: asset })
}
function retry() {
  const recent = status.value?.pack
  if (recent && ['network', 'space', 'disk', 'integrity'].includes(statusIssue.value)) download(recent)
  else void reload()
}
function pick(pack: DictationPack) {
  if (!isReady(pack)) return
  if (setPreferredDictationPack(pack)) {
    selected.value = pack
    statusIssue.value = ''
  } else statusIssue.value = 'preferences'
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
        <div v-if="statusIssue" class="stt-issue" role="alert">
          <span>{{ statusIssue === 'preferences' ? s('saveIssue') : errorMessage(statusIssue) }}</span>
          <button v-if="statusIssue !== 'unsupported'" class="stt-button" type="button"
            data-stt-refresh @click="retry()">{{ t('重试') }}</button>
        </div>

        <div v-if="status && statusIssue !== 'unsupported'" class="stt-assets">
          <div v-for="p in DICTATION_PACKS" :key="p" class="stt-asset" :data-stt-pack="p">
            <div class="stt-copy">
              <strong>{{ assetName(p) }}</strong>
              <p>{{ p === 'zh' ? t('普通话 · 低占用') : t('中文与英文 · 自动标点') }}</p>
            </div>
            <div class="stt-asset-actions">
              <span v-if="isReady(p) && p === selected" class="stt-selected" data-stt-selected>
                <Check :size="14" aria-hidden="true" />{{ s('current') }}
              </span>
              <button v-else-if="isReady(p)" class="stt-button" type="button" data-stt-use
                @click="pick(p)">{{ s('use') }}</button>
              <button v-else class="stt-button" type="button" data-stt-install
                :disabled="busy || actionPending" @click="download(p)">
                <Download :size="13" aria-hidden="true" />{{ s('downloading') }}
                <span v-if="formattedSize(p)" class="stt-secondary">{{ formattedSize(p) }}</span>
              </button>
            </div>
          </div>
          <div class="stt-asset" data-stt-pack="turns">
            <div class="stt-copy">
              <strong>{{ s('continuous') }}</strong>
              <p>{{ s('continuousAbout') }}</p>
            </div>
            <span v-if="isReady('turns')" class="stt-selected"><Check :size="14" aria-hidden="true" />{{ s('ready') }}</span>
            <button v-else class="stt-button" type="button" data-stt-install
              :disabled="busy || actionPending" @click="download('turns')">
              <Download :size="13" aria-hidden="true" />{{ s('downloading') }}
              <span v-if="formattedSize('turns')" class="stt-secondary">{{ formattedSize('turns') }}</span>
            </button>
          </div>
        </div>

        <div v-if="busy" class="stt-download" role="status" data-stt-download>
          <div>
            <strong>{{ t(status?.phase === 'verify' ? '正在校验语音包' : '正在下载语音包') }}</strong>
            <span>{{ status?.pack ? assetName(status.pack) + ' · ' : '' }}{{ percentage }}%</span>
          </div>
          <progress :value="percentage" max="100" :aria-label="t('下载进度')" />
          <button class="stt-button stt-quiet" type="button" data-stt-cancel :disabled="actionPending"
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
  gap: 12px;
  min-width: 0;
  color: inherit;
}
.stt-hero, .stt-section {
  border: 1px solid var(--stt-line);
  border-radius: 12px;
  padding: 15px 16px;
}
.stt-hero, .stt-line {
  display: flex;
  align-items: center;
  gap: 12px;
}
.stt-hero { background: var(--stt-background) }
.stt-line { flex-wrap: wrap }
.stt-copy { flex: 1; min-width: min(148px, 100%) }
.stt-copy h2, .stt-copy h3, .stt-copy p { margin: 0 }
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
  background: var(--stt-background);
}
.hero-icon { width: 38px; height: 38px }
.stt-local, .stt-selected {
  inline-size: max-content;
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
  gap: 6px;
}
.stt-keys { min-height: 28px; font-size: 12px }
.stt-keys kbd {
  font: inherit;
  display: inline-flex;
  align-items: center;
  border: 1px solid var(--stt-line);
  border-radius: 5px;
  min-height: 23px;
  padding: 2px 6px;
  background: var(--stt-background);
}
.stt-keys.recording kbd { border-color: var(--stt-focus) }
.stt-button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: none;
  gap: 5px;
  min-height: 30px;
  padding: 4px 9px;
  color: inherit;
  background: var(--stt-background);
  border: 1px solid var(--stt-line);
  border-radius: 7px;
  font: inherit;
  font-size: 12px;
  cursor: pointer;
  transition: background-color .16s ease, border-color .16s ease;
}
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
.stt-download > div { display: grid; font-size: 12px; gap: 3px; min-width: 130px }
.stt-download progress { flex: 1; min-width: 65px; accent-color: var(--stt-focus) }
.stt-download > div span, .stt-issue { font-size: 12px; color: var(--stt-muted) }
.stt-issue { margin-top: 10px }
.stt-issue span { flex: 1 }
.stt-loading { margin: 12px 0 0; display: grid; gap: 8px; color: var(--stt-muted); font-size: 12px }
.stt-loading span { height: 14px; border-radius: 4px; background: var(--stt-background); max-width: 260px }
.stt-loading span:nth-child(2) { max-width: 170px }
.stt-loading p { margin: 0 }
@media (max-width: 580px) {
  .stt-hero, .stt-section { padding: 12px }
  .stt-shortcut-controls { margin-inline-start: 44px }
}
@media (max-width: 400px) {
  .stt-hero { flex-wrap: wrap }
  .stt-local { margin-inline-start: 50px }
  .stt-shortcut-controls, .stt-feedback { margin-inline-start: 0 }
}
@media (prefers-reduced-motion: reduce) {
  .stt-button { transition: none }
}
</style>
