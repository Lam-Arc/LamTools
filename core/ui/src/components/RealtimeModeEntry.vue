<script setup lang="ts">
import ErrorFeedback from '@/components/ErrorFeedback.vue'
import { AudioLines, ArrowUpRight, Check, ChevronRight, Layers3, LoaderCircle, Menu, Mic, MicOff, SkipForward, Square, Volume2, VolumeX, X } from 'lucide-vue-next'
import { computed, inject, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, useId, watch } from 'vue'
import SundaySwitch from '@/components/SundaySwitch.vue'
import '@/styles/sunday-controls.css'
import CoreModelThinkingMenu from '@/components/CoreModelThinkingMenu.vue'
import type { CoreModelCatalogView, CoreSelectOption } from '@/composer/execution.ts'
import { t } from '@/i18n'
import { DICTATION_MODULE } from '@/composer/dictationPreferences'
import { hasSplitNative, splitNative } from '@/split/native'
import { isTrainedReadingVoice, isRetiredReadingVoice, isWorkshopVoice, loadReadingPreferences,
  recommendPrimaryReadingVoice, trainedVoiceId, trainedVoiceStatus, type TrainedVoiceStatus,
  type TrainedVoiceCatalog } from '@/speech/replyPlayback'
import { desktopSubtitlesSpeak, setDesktopSubtitlesSpeak, SUBTITLE_VOICE_PREFERENCE } from '@/speech/subtitleVoicePreference'
import { realtimeModeControllerKey, type RealtimeModelSelection, type RealtimeModeState, type RealtimeSpeechControl } from '@/speech/realtimeModeController'

const controller = inject(realtimeModeControllerKey, null)
const props = withDefaults(defineProps<{
  selection?: RealtimeModelSelection; footerTarget?: HTMLElement | null; footerVisible?: boolean
  modelCatalog?: (view: CoreModelCatalogView) => CoreSelectOption[]
  modelCatalogLoading?: boolean
  openSpeechSettings?: () => void
  openModelSettings?: () => void
  requestRpc?: (method: string, payload: Record<string, unknown>) => Promise<Record<string, unknown>>
}>(), { footerVisible: true })
const state = shallowRef<RealtimeModeState>(controller?.getState() ?? { phase: 'idle', enabled: false })
const hintRequested = ref(false)
const pending = ref<'start' | 'stop' | null>(null)
const failure = ref('')
const speechEnabled = ref(desktopSubtitlesSpeak())
const speechBusy = ref(false)
const speechPlaying = computed(() => speechEnabled.value && !state.value.speechStopped)
const speechLabel = computed(() => !controller?.controlSpeech || !speechEnabled.value
  ? t(speechEnabled.value ? '关闭语音播报' : '开启语音播报')
  : t(state.value.speechStopped ? '继续播报' : '停止播报'))
let revision = 0
const trigger = ref<HTMLButtonElement>()
const finish = ref<HTMLButtonElement>()
const dock = ref<HTMLElement>()
const entryDescriptionId = useId()
const more = ref<HTMLButtonElement>()
const settingsHeading = ref<HTMLElement>()
const settingsPlacement = ref<Record<string, string>>({})
const settingsTarget = shallowRef<HTMLElement | null>(null)
const savedRules = ref('')
const rulesCount = computed(() => Array.from(draftRules.value).length)
const rulesInvalid = computed(() => /[\x00-\x08\x0b\x0c\x0e-\x1f]/.test(draftRules.value)
  || rulesCount.value > constraintsLimit)
const rulesDirty = computed(() => draftRules.value !== savedRules.value)
const saveNotice = ref('')
const resources = ref<{recognition?: ResourceState; reading?: ResourceState}>({})
type ResourceState = 'loading' | 'ready' | 'busy' | 'missing' | 'unsupported' | 'unknown'
type VoiceStatus = {busy?: boolean; ready?: boolean; pack?: string; issue?: string
  studio?: {available: boolean; ready: boolean; bytes: number}; trained?: TrainedVoiceStatus; trainedVoices?: TrainedVoiceCatalog}
const resourceLabels: Record<ResourceState, string> = {
  loading:'加载中', ready:'已就绪', busy:'正在准备', missing:'需要准备', unsupported:'此设备不支持', unknown:'状态不可用',
}
const voiceStatusVisible = computed(() => Boolean(props.openSpeechSettings))
let resourcePoll: ReturnType<typeof setTimeout> | undefined
let modelNoticeTimer: ReturnType<typeof setTimeout> | undefined
const settingsId = useId()
const settingsHeadingId = useId()
const rulesHelpId = useId()
const rulesId = useId()
const rulesCounterId = useId()
const settingsOpen = ref(false)
const settingsLoading = ref(false)
const settingsSaving = ref(false)
const settingsLoaded = ref(false)
const settingsError = ref('')
const subtitleBackdrop = ref(false)
const backdropSaving = ref(false)
const backdropError = ref(false)
const draftRules = ref('')
let settingsRevision = 0
const constraintsLimit = 2000
const settingsNamespace = 'core.realtime'
const modelPreference = 'sunday.realtime.model-record'
const modelView = ref<CoreModelCatalogView>('provider')
const modelId = ref('')
try { modelId.value = window.localStorage.getItem(modelPreference) || '' } catch { /* storage unavailable */ }
const eligible = shallowRef<RealtimeModelSelection[]>([])
const modelLoading = ref(false)
const modelError = ref('')
const modelErrorStage = ref<'load' | 'save'>('load')
let modelRevision = 0
const catalog = computed(() => props.modelCatalog?.(modelView.value) ?? [])
const catalogKey = computed(() => JSON.stringify([...new Set(catalog.value.map(option => option.value).filter(Boolean))].sort()))
const modelOptions = computed(() => catalog.value.filter(option => eligible.value.some(model => model.id === option.value)))
const hasUsableModels = computed(() => modelOptions.value.some(option => !option.disabled))
const modelsPending = computed(() => Boolean(modelLoading.value || props.modelCatalogLoading))
const selection = computed(() => props.modelCatalog
  ? eligible.value.find(model => model.id === modelId.value && modelOptions.value.some(option => option.value === model.id && !option.disabled))
  : props.selection)
async function refreshModels() {
  if (!controller?.modelOptions || !props.modelCatalog || !state.value.enabled) return
  const current = ++modelRevision
  modelLoading.value = true
  saveNotice.value = ''
  modelError.value = ''
  try {
    const rows = await controller.modelOptions(JSON.parse(catalogKey.value))
    if (current === modelRevision) eligible.value = rows
  } catch (error) {
    if (current === modelRevision) {
      eligible.value = []
      modelErrorStage.value = 'load'
      modelError.value = error instanceof Error && error.message ? error.message
        : typeof error === 'string' && error.trim() ? error.trim() : t('无法读取实时模式模型。')
    }
  } finally { if (current === modelRevision) modelLoading.value = false }
}
function selectRealtimeModel(id: string) {
  if (!eligible.value.some(model => model.id === id) || !modelOptions.value.some(option => option.value === id && !option.disabled)) return
  try {
    window.localStorage.setItem(modelPreference, id)
    modelId.value = id
    modelError.value = ''
    saveNotice.value = '已保存模型选择'
    clearTimeout(modelNoticeTimer)
    modelNoticeTimer = setTimeout(() => { saveNotice.value = '' }, 3000)
  } catch {
    modelErrorStage.value = 'save'
    modelError.value = t('无法保存实时模式模型。')
  }
}
watch([catalogKey, () => state.value.enabled], () => {
  if (modelId.value || settingsOpen.value) void refreshModels()
})
let unsubscribe: (() => void) | undefined

onMounted(() => {
  if (!controller) return
  window.addEventListener(SUBTITLE_VOICE_PREFERENCE, syncSpeechEnabled)
  window.addEventListener('lamtools:preference-changed', syncSubtitleBackdrop)
  window.addEventListener('resize', positionSettings)
  unsubscribe = controller.subscribe(next => { state.value = { ...next } })
  state.value = { ...controller.getState() }
  if (modelId.value) void refreshModels()
})
onBeforeUnmount(() => {
  ++settingsRevision
  ++modelRevision
  clearTimeout(resourcePoll)
  clearTimeout(modelNoticeTimer)
  window.removeEventListener('resize', positionSettings)
  unsubscribe?.()
  window.removeEventListener(SUBTITLE_VOICE_PREFERENCE, syncSpeechEnabled)
  window.removeEventListener('lamtools:preference-changed', syncSubtitleBackdrop)
})
function syncSubtitleBackdrop(event: Event) {
  const detail = (event as CustomEvent<{ namespace: string; value: Record<string, unknown> }>).detail
  if (detail?.namespace === settingsNamespace && !backdropSaving.value) {
    subtitleBackdrop.value = detail.value.subtitle_backdrop === true
  }
}
function syncSpeechEnabled(event: Event) {
  speechEnabled.value = (event as CustomEvent<boolean>).detail === true
}
async function controlSpeech(action: RealtimeSpeechControl) {
  if (!controller?.controlSpeech || speechBusy.value) return
  speechBusy.value = true
  try { await controller.controlSpeech(action) }
  catch (error) { failure.value = error instanceof Error && error.message ? error.message : t('暂时无法控制播报。') }
  finally { speechBusy.value = false }
}
function toggleSpeech() {
  if (controller?.controlSpeech && speechEnabled.value) {
    void controlSpeech(state.value.speechStopped ? 'resume' : 'stop')
    return
  }
  toggleSpeechPreference()
}
function toggleSpeechPreference() {
  const next = !speechEnabled.value
  speechEnabled.value = next
  setDesktopSubtitlesSpeak(next)
}
const phase = computed(() => pending.value === 'start' && state.value.phase === 'idle' ? 'starting'
  : pending.value === 'stop' && state.value.phase !== 'idle' ? 'stopping' : state.value.phase)
const ongoing = computed(() => ['starting','active','stopping'].includes(phase.value))
const inFooter = computed(() => Boolean(props.footerTarget) && props.footerVisible !== false)
const floating = computed(() => (ongoing.value || settingsOpen.value) && !inFooter.value && props.footerVisible === false)
const availableHere = computed(() => settingsOpen.value || ongoing.value || inFooter.value || props.footerTarget === undefined)
const caption = computed(() => phase.value === 'starting' ? t('正在进入实时模式')
  : phase.value === 'stopping' ? t('正在退出实时模式') : t('实时'))
// The event trace is a developer diagnostic; keep only user-facing status in release builds.
const showDebugTimeline = import.meta.env.DEV || import.meta.env.TAURI_ENV_DEBUG === 'true'
const timeline = computed(() => (state.value.timeline ?? []).slice(-8).reverse())
const entryHint = computed(() => !state.value.enabled ? state.value.disabledReason || t('实时模式在此设备上关闭。')
  : !selection.value ? t(props.modelCatalog ? '请在更多中选择可用的实时模型。' : '请先在对话的模型选择器选一个支持图像的模型。') : '')
const failureText = computed(() => failure.value || state.value.error)
const entryNotice = computed(() => failureText.value || (phase.value === 'idle' && state.value.status)
  || (hintRequested.value ? entryHint.value : ''))
const externalDisclosure = computed(() => t('屏幕画面和识别文字会发送至 OpenCode Go；麦克风音频留在本机。'))
const modelDisclosure = computed(() => selection.value
  ? t('实时模式使用所选模型 {0}，会开启整屏共享和麦克风。', {0: selection.value.label}) : '')
const entryDescription = computed(() => entryHint.value || [modelDisclosure.value,
  selection.value?.external ? externalDisclosure.value : ''].filter(Boolean).join(' '))
const eventLabels = { listen:'语音', screen:'画面', understood:'理解', respond:'回应', system:'系统' }

function onEscape(event: KeyboardEvent) {
  const picker = (event.target as HTMLElement | null)?.closest('[data-core-model-thinking-menu]')
  if (picker?.querySelector('button[aria-expanded="true"]') || !settingsOpen.value) return
  event.stopPropagation()
  closeSettings()
}
function positionSettings() {
  if (!settingsOpen.value || !dock.value) return
  const rect = dock.value.getBoundingClientRect()
  const width = Math.min(448, Math.max(1, window.innerWidth - 24))
  const left = Math.max(12, Math.min(rect.left, window.innerWidth - width - 12))
  const above = Math.max(1, rect.top - 19)
  const below = Math.max(1, window.innerHeight - rect.bottom - 19)
  const alignAbove = above >= below
  settingsPlacement.value = {
    left: left + 'px', width: width + 'px', maxHeight: Math.min(736, alignAbove ? above : below) + 'px',
    ...(alignAbove ? { bottom: window.innerHeight - rect.top + 7 + 'px' } : {top: rect.bottom + 7 + 'px'}),
  }
}
watch([inFooter, floating], () => void nextTick(positionSettings))

function closeSettings(focus = true) {
  if (settingsSaving.value || backdropSaving.value) return
  ++settingsRevision
  settingsOpen.value = false
  clearTimeout(resourcePoll)
  if (focus) void nextTick(() => {
    if (more.value?.isConnected) { more.value.focus(); return }
    settingsTarget.value?.querySelector<HTMLButtonElement>('[data-project-sidebar-placement="titlebar-right"]')?.focus()
  })
}
async function refreshResources(current: number) {
  clearTimeout(resourcePoll)
  if (!voiceStatusVisible.value || !hasSplitNative()) return
  const savedVoice = (await loadReadingPreferences()).voice
  if (current !== settingsRevision) return
  const [recognition, reading, workshop] = await Promise.allSettled([
    splitNative<{ready?: unknown; turns_ready?: boolean; busy?: boolean; issue?: string; pack?: string}>('native_dictation', {request:{kind:'status'}}),
    splitNative<VoiceStatus>('native_read_aloud', {request:{kind:'status'}}),
    isWorkshopVoice(savedVoice)
      ? splitNative<{voices?: Array<{id: string}>}>('native_read_aloud', {request:{kind:'workshop_voices'}})
      : Promise.resolve(undefined),
  ])
  if (current !== settingsRevision) return
  let stt: ResourceState = 'unknown'
  let tts: ResourceState = 'unknown'
  if (recognition.status === 'fulfilled' && recognition.value && typeof recognition.value === 'object') {
    const value = recognition.value
    stt = Array.isArray(value.ready) && value.ready.includes(DICTATION_MODULE) && value.turns_ready === true ? 'ready'
      : value.issue === 'unsupported' ? 'unsupported' : value.busy && (!value.pack || value.pack === DICTATION_MODULE) ? 'busy' : 'missing'
  }
  if (reading.status === 'fulfilled' && reading.value && typeof reading.value === 'object') {
    const value = reading.value
    const choice = savedVoice === 'star' && recommendPrimaryReadingVoice(value) ? trainedVoiceId : savedVoice
    if (isTrainedReadingVoice(choice)) {
      const trained = trainedVoiceStatus(value, choice)
      tts = trained?.ready ? 'ready' : value.busy && (!value.pack || value.pack === choice || isTrainedReadingVoice(value.pack))
        ? 'busy' : trained?.available === false ? 'unsupported' : 'missing'
    } else if (isWorkshopVoice(choice)) {
      if (workshop.status === 'fulfilled' && Array.isArray(workshop.value?.voices)) {
        tts = workshop.value.voices.some(voice => voice.id === choice) ? 'ready' : 'missing'
      }
    }
    else if (isRetiredReadingVoice(choice)) tts = 'missing'
    else tts = value.studio?.ready ? 'ready' : value.busy && (!value.pack || value.pack === 'star')
      ? 'busy' : value.studio?.available === false ? 'unsupported' : 'missing'
  }
  resources.value = {recognition:stt, reading:tts}
  if (stt === 'busy' || tts === 'busy') resourcePoll = setTimeout(() => void refreshResources(current), 1200)
}
function goToSpeech() {
  closeSettings(false)
  props.openSpeechSettings?.()
}
function goToModels() {
  closeSettings(false)
  props.openModelSettings?.()
}
async function readRules(current: number) {
  if (!props.requestRpc) return
  settingsLoaded.value = false
  settingsLoading.value = true
  settingsError.value = ''
  backdropError.value = false
  try {
    const result = await props.requestRpc('settings.get', {namespace:settingsNamespace})
    if (current !== settingsRevision) return
    const value = result.value as {constraints?: unknown; subtitle_backdrop?: unknown} | undefined
    subtitleBackdrop.value = value?.subtitle_backdrop === true
    savedRules.value = draftRules.value = typeof value?.constraints === 'string' ? value.constraints : ''
    settingsLoaded.value = true
  } catch {
    if (current === settingsRevision) settingsError.value = t('无法读取实时模式设置。')
  } finally {
    if (current === settingsRevision) settingsLoading.value = false
  }
}
async function openSettings() {
  if (!props.requestRpc || phase.value === 'stopping') return
  if (settingsOpen.value) { closeSettings(); return }
  const current = ++settingsRevision
  settingsTarget.value = dock.value?.closest<HTMLElement>('.workspace-shell') ?? null
  settingsOpen.value = true
  resources.value = hasSplitNative() ? {recognition:'loading',reading:'loading'} : {}
  saveNotice.value = ''
  void refreshModels()
  void refreshResources(current)
  void nextTick(() => {
    if (current !== settingsRevision) return
    positionSettings()
    settingsHeading.value?.focus()
  })
  await readRules(current)
}
async function saveSubtitleBackdrop(desired: boolean) {
  if (!props.requestRpc || !settingsLoaded.value || backdropSaving.value || settingsSaving.value) return
  const current = settingsRevision
  backdropSaving.value = true
  backdropError.value = false
  try {
    await props.requestRpc('settings.update', {namespace:settingsNamespace, value:{subtitle_backdrop:desired}})
    if (current === settingsRevision) subtitleBackdrop.value = desired
  } catch {
    if (current === settingsRevision) backdropError.value = true
  } finally { backdropSaving.value = false }
}
async function saveRules() {
  if (!props.requestRpc || !settingsLoaded.value || settingsSaving.value || backdropSaving.value || !rulesDirty.value || rulesInvalid.value) return
  settingsSaving.value = true
  settingsError.value = ''
  let saved = false
  try {
    await props.requestRpc('settings.update', {namespace:settingsNamespace,value:{constraints:draftRules.value}})
    savedRules.value = draftRules.value
    saved = true
  } catch {
    settingsError.value = t('无法保存实时模式设置。')
  } finally { settingsSaving.value = false }
  if (saved) {
    closeSettings()
    saveNotice.value = '全局约束已保存'
    clearTimeout(modelNoticeTimer)
    modelNoticeTimer = setTimeout(() => { saveNotice.value = '' }, 3000)
  }
}
async function request(action: 'start' | 'stop') {
  const model = selection.value
  if (!controller || pending.value === action || (action === 'start' && (!model || !state.value.enabled || ongoing.value))) return
  const restoreFocus = Boolean(dock.value?.contains(document.activeElement))
  const requestRevision = ++revision
  if (action === 'stop' && settingsOpen.value) closeSettings(false)
  hintRequested.value = false
  pending.value = action
  failure.value = ''
  if (action === 'start' && restoreFocus) void nextTick(() => finish.value?.focus())
  try {
    if (action === 'start' && model) await controller.start(model)
    else await controller.stop()
  } catch (error) {
    if (requestRevision !== revision) return
    failure.value = error instanceof Error && error.message ? error.message
      : t(action === 'start' ? '未能进入实时模式。' : '未能退出实时模式。')
  } finally {
    if (requestRevision === revision) {
      state.value = { ...controller.getState() }
      pending.value = null
      if (restoreFocus && !ongoing.value) void nextTick(() => trigger.value?.focus())
    }
  }
}
function clickEntry() {
  if (settingsSaving.value) return
  if (settingsOpen.value) { closeSettings(); return }
  if (props.modelCatalog && state.value.enabled && !selection.value) { void openSettings(); return }
  // user:“这个去掉，左上角那个共享屏幕也去掉，只要有中间那个横线 就代表现在是实时模式”+(保留现有胶囊的单次启动；去掉额外浮卡，操作和告知不变。)
  if (!state.value.enabled || !selection.value) { hintRequested.value = true; return }
  void request('start')
}
// The tray uses the same selected model, readiness and start/stop transaction.
async function toggleFromTray(): Promise<boolean> {
  if (pending.value || state.value.phase === 'starting' || state.value.phase === 'stopping') return false
  if (state.value.phase === 'active') await request('stop')
  else if (state.value.enabled && !selection.value) { await openSettings(); return true }
  else if (state.value.enabled) await request('start')
  else { hintRequested.value = true; return true }
  if (failure.value || state.value.error) return true
  return false
}
defineExpose({
  toggleFromTray,
  trayState: () => phase.value === 'idle' && !state.value.enabled ? 'unavailable' as const : phase.value,
})

function time(at: number) { return Number.isFinite(at) ? new Date(at).toLocaleTimeString() : '' }
</script>

<template>
  <Teleport v-if="controller && availableHere" :to="footerTarget ?? 'body'" :disabled="!inFooter">
  <div ref="dock" class="rt-mode" :class="{ 'rt-mode--footer': inFooter, 'rt-mode--floating': floating }" @pointerdown.stop @keydown.esc="onEscape">
    <div class="rt-controls" :data-phase="phase" role="group" :aria-label="t('实时模式')">
      <span v-if="!ongoing" :id="entryDescriptionId" class="sr-only">{{ entryDescription }}</span>
      <button v-if="!ongoing" ref="trigger" type="button" class="rt-entry" :aria-describedby="entryDescriptionId"
        :disabled="settingsSaving" :title="entryDescription" @click.stop="clickEntry">
        <span class="rt-entry-icon" aria-hidden="true">
          <svg class="rt-entry-wave" viewBox="0 0 19 19" width="17" height="17" fill="none"
            stroke="currentColor" stroke-linecap="round" stroke-linejoin="round">
            <path d="M2.2 9.5h2.5l1.9-3.6 2.47 7.15 1.93-5.13 1.3 1.58h4.5" stroke-width="1.32" />
          </svg>
        </span>
        <span class="rt-entry-separator" aria-hidden="true" />
        <span>{{ caption }}</span>
        <span v-if="!state.enabled && !ongoing" class="rt-off">{{ t('已关闭') }}</span>
      </button>
      <template v-if="phase === 'active'">
        <button type="button" class="rt-toggle" :aria-pressed="!state.micMuted"
          :title="t(state.micMuted ? '开启麦克风' : '静音麦克风')"
          :aria-label="t(state.micMuted ? '开启麦克风' : '静音麦克风')"
          @click.stop="controller?.setMicMuted(!state.micMuted)">
          <MicOff v-if="state.micMuted" :size="15" aria-hidden="true" />
          <Mic v-else :size="15" aria-hidden="true" />
        </button>
        <!-- user:「跳过这段」「停止播报」+(沿用实时控制条，不退出或关闭麦克风。) -->
        <button type="button" class="rt-toggle" :aria-pressed="speechPlaying"
          :title="speechLabel" :aria-label="speechLabel" :disabled="speechBusy"
          @click.stop="toggleSpeech">
          <Volume2 v-if="speechPlaying" :size="15" aria-hidden="true" />
          <VolumeX v-else :size="15" aria-hidden="true" />
        </button>
        <button v-if="controller?.controlSpeech && speechPlaying" type="button" class="rt-toggle"
          :aria-label="t('跳过这段')" :title="t('跳过这段')" :disabled="speechBusy"
          @click.stop="controlSpeech('skip')">
          <SkipForward :size="15" aria-hidden="true" />
        </button>
      </template>
      <span v-else-if="ongoing" class="rt-phase-glyph" role="status" :aria-label="state.status || caption" :title="state.status || caption">
        <LoaderCircle :size="13" aria-hidden="true" />
      </span>
      <button v-if="ongoing" ref="finish" class="rt-stop" type="button" :disabled="phase === 'stopping'" @click.stop="request('stop')">
        <Square :size="11" fill="currentColor" aria-hidden="true" />
        <span>{{ t('结束') }}</span>
      </button>
      <button v-if="requestRpc" ref="more" aria-haspopup="dialog" type="button" class="rt-more" :disabled="phase === 'stopping'" :aria-expanded="settingsOpen" :aria-controls="settingsId"
        :aria-label="t('实时模式设置')" :title="t('实时模式设置')" @click.stop="openSettings">
        <Menu :size="15" :stroke-width="1.55" aria-hidden="true" />
      </button>
    </div>
    <p v-if="!ongoing && !settingsOpen && entryNotice" class="rt-entry-notice" :role="failureText ? 'alert' : 'status'">{{ entryNotice }} <ErrorFeedback v-if="failureText" area="Realtime" :error="failureText" /></p>
    <p class="rt-sr-only" role="status">{{ saveNotice ? t(saveNotice) : '' }}</p>
    <Teleport v-if="settingsOpen" :to="settingsTarget ?? 'body'" :disabled="!settingsTarget">
    <!-- user:“界面重做”“保持 sunday 设计风格”+(沿用模型菜单和 Sunday 控件；即时开关和手动保存的约束互不干扰。) -->
    <div :id="settingsId" class="rt-settings-pane" role="dialog"
      :aria-labelledby="settingsHeadingId" :style="settingsPlacement" @pointerdown.stop @keydown.esc="onEscape">
      <header class="rt-settings-header">
        <span class="rt-settings-mark" aria-hidden="true"><AudioLines :size="20" :stroke-width="1.65" /></span>
        <h2 :id="settingsHeadingId" ref="settingsHeading" tabindex="-1">{{ t('实时模式设置') }}</h2>
        <button type="button" class="btn btn--quiet rt-icon-button" :disabled="settingsSaving || backdropSaving"
          :aria-label="t('关闭')" @click="closeSettings()"><X :size="17" aria-hidden="true" /></button>
      </header>
      <form class="rt-settings" :aria-label="t('实时模式设置')" @submit.prevent="saveRules">
        <div class="rt-settings-body">
          <section v-if="modelCatalog || modelDisclosure || phase === 'active'" class="rt-setting-section rt-model-preference">
            <template v-if="modelCatalog">
              <div class="rt-setting-line">
                <h3>{{ t('模型') }}</h3>
                <span class="rt-minor">{{ t('所选模型下次进入生效。') }}</span>
              </div>
              <div v-if="modelsPending && !hasUsableModels" class="rt-inline-state" role="status">
                <LoaderCircle class="rt-spin" :size="16" aria-hidden="true" />{{ t('加载中') }}
              </div>
              <div v-else-if="hasUsableModels" class="rt-model-field">
                <Layers3 class="rt-model-icon" :size="17" :stroke-width="1.6" aria-hidden="true" />
                <CoreModelThinkingMenu model-only thinking-mode="" :model-aria-label="t(selection ? '实时模式模型' : '选择模型')"
                  :model-value="selection?.id || ''" :model-options="modelOptions" :model-loading="modelsPending"
                  :disabled="modelsPending" :catalog-view="modelView"
                  @update:catalog-view="modelView = $event" @update:model-value="selectRealtimeModel" />
              </div>
              <div v-else-if="!modelError" class="rt-empty-model">
                <Layers3 :size="18" :stroke-width="1.6" aria-hidden="true" />
                <span>{{ t('暂无可用的实时模型') }}</span>
                <button v-if="openModelSettings" type="button" class="btn btn--ghost rt-link" :disabled="settingsSaving || backdropSaving || rulesDirty"
                  @click="goToModels">{{ t('配置模型') }}<ChevronRight :size="14" aria-hidden="true" /></button>
              </div>
              <p v-if="modelError" class="rt-settings-message" role="alert">{{ modelError }}
                <button v-if="modelErrorStage === 'load'" type="button" class="btn btn--ghost" @click="refreshModels">{{ t('重试') }}</button>
                <ErrorFeedback area="Realtime / Models" :error="modelError" />
              </p>
              <p v-else-if="modelId && !selection && !modelsPending && hasUsableModels" class="rt-settings-note" role="status">
                {{ t('已保存的模型不可用。请选择一个可用模型。') }}
              </p>
            </template>
            <p v-if="phase === 'active'" class="rt-settings-note" role="status">{{ t('正在共享整屏。结束实时模式可停止共享。') }}</p>
            <p v-else-if="!ongoing && modelDisclosure" class="rt-settings-note">{{ modelDisclosure }}</p>
            <p v-if="(phase === 'active' || modelDisclosure) && (selection?.external || state.source === 'opencode-go')" class="rt-settings-note">{{ externalDisclosure }}</p>
          </section>

          <section class="rt-setting-section">
            <div class="rt-setting-line">
              <h3>{{ t(voiceStatusVisible ? '语音与字幕' : '字幕') }}</h3>
              <button v-if="voiceStatusVisible" type="button" class="btn btn--ghost rt-link" :disabled="settingsSaving || backdropSaving || rulesDirty"
                @click="goToSpeech">{{ t('打开语音设置') }}<ArrowUpRight :size="13" aria-hidden="true" /></button>
            </div>
            <dl v-if="voiceStatusVisible" class="rt-readiness" aria-live="polite">
              <div v-for="item in (['recognition','reading'] as const)" :key="item">
                <dt><component :is="item === 'recognition' ? Mic : Volume2" class="rt-resource-icon" :size="17" :stroke-width="1.6" aria-hidden="true" />
                  {{ t(item === 'recognition' ? '语音识别' : '语音播报') }}</dt>
                <dd :data-availability="resources[item] || 'unknown'">
                  <Check v-if="resources[item] === 'ready'" :size="12" aria-hidden="true" />
                  <LoaderCircle v-else-if="resources[item] === 'loading' || resources[item] === 'busy'" class="rt-spin" :size="11" aria-hidden="true" />
                  {{ t(resourceLabels[resources[item] || 'unknown']) }}
                </dd>
              </div>
            </dl>
            <div class="rt-switches">
              <SundaySwitch v-if="voiceStatusVisible" size="sm" :model-value="speechEnabled" :label="t('朗读桌面字幕')"
                @update:model-value="toggleSpeechPreference">{{ t('朗读桌面字幕') }}</SundaySwitch>
              <SundaySwitch size="sm" :model-value="subtitleBackdrop" :label="t('字幕暗底')"
                :disabled="!settingsLoaded || settingsSaving || backdropSaving" @update:model-value="saveSubtitleBackdrop">{{ t('字幕暗底') }}</SundaySwitch>
            </div>
            <p v-if="backdropError" class="rt-settings-message" role="alert">{{ t('未能保存字幕暗底。') }} <ErrorFeedback area="Realtime / Subtitle settings" :error="t('未能保存字幕暗底。')" /></p>
          </section>

          <section class="rt-setting-section rt-instructions">
            <div class="rt-setting-line">
              <h3><label :for="rulesId">{{ t('全局约束') }}</label></h3>
              <button v-if="settingsLoaded && draftRules" type="button" class="btn btn--ghost rt-link" :disabled="settingsSaving" @click="draftRules = ''">{{ t('恢复默认') }}</button>
            </div>
            <p :id="rulesHelpId" class="rt-settings-note">{{ t('实时模式下一次模型调用生效，不影响普通聊天。') }}</p>
            <p v-if="settingsLoading" role="status" class="rt-inline-state"><LoaderCircle class="rt-spin" :size="16" aria-hidden="true" />{{ t('加载中') }}</p>
            <div v-else-if="settingsLoaded" class="rt-editor" :class="{ 'is-invalid': rulesInvalid }">
              <textarea :id="rulesId" v-model="draftRules" rows="2" :aria-describedby="`${rulesHelpId} ${rulesCounterId}`"
                :disabled="settingsSaving" :aria-invalid="rulesInvalid" :placeholder="t('留空使用默认行为')" />
              <p :id="rulesCounterId" class="rt-rule-counter">
                <span v-if="rulesInvalid">{{ t('请不要使用控制字符，且不超过 2000 字。') }}</span>
                <span>{{ rulesCount }} / {{ constraintsLimit }}</span>
              </p>
            </div>
            <p v-if="settingsError" class="rt-settings-message" role="alert">{{ settingsError }}
              <button v-if="!settingsLoaded" type="button" class="btn btn--ghost" @click="readRules(settingsRevision)">{{ t('重试') }}</button>
              <ErrorFeedback area="Realtime / Settings" :error="settingsError" />
            </p>
          </section>
          <details v-if="showDebugTimeline && timeline.length" class="rt-setting-section rt-settings-note">
            <summary>{{ t('实时时间轴') }}</summary>
            <ol class="rt-timeline"><li v-for="event in timeline" :key="event.id">
              <span class="rt-event-kind">{{ t(eventLabels[event.kind]) }}</span><span class="rt-event-label">{{ event.label }}</span><time>{{ time(event.at) }}</time>
            </li></ol>
          </details>
        </div>
        <footer class="rt-setting-actions">
          <span v-if="rulesDirty" class="rt-minor" role="status">{{ t('约束有未保存的修改') }}</span>
          <button type="button" class="btn btn--quiet" :disabled="settingsSaving || backdropSaving" @click="closeSettings()">{{ t('取消') }}</button>
          <button type="submit" class="btn btn--primary" :disabled="!settingsLoaded || settingsSaving || backdropSaving || !rulesDirty || rulesInvalid">
            {{ settingsSaving ? t('保存中…') : t('保存约束') }}
          </button>
        </footer>
      </form>
    </div>
    </Teleport>
  </div>
  </Teleport>
</template>

<style scoped>
.rt-mode { position: relative; display: inline-flex; flex: none; pointer-events: auto; -webkit-app-region: no-drag; }
.rt-mode--floating { position: fixed; inset-inline-start: 13px; inset-block-end: 12px; }
.rt-controls {
  --entry-size: 30px;
  box-sizing: border-box; display: inline-flex; align-items: center;
  min-block-size: var(--entry-size); min-inline-size: 118px;
  border: 1px solid color-mix(in srgb, currentColor 19%, transparent);
  border-radius: 999px;
  corner-shape: var(--sunday-g2-corner, superellipse(2)); background: color-mix(in srgb, currentColor 3%, transparent);
}
.rt-mode--floating .rt-controls { background: var(--theme-main-solid, Canvas); color: var(--theme-main-text, CanvasText); }
.rt-entry, .rt-stop, .rt-toggle, .rt-more {
  display: inline-flex; gap: 5px; align-items: center; border: 0; border-radius: 5px; corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: transparent; color: inherit; font: inherit; font-size: 12px; white-space: nowrap;
  padding: 4px 7px; cursor: pointer; line-height: 1.35;
}
.rt-mode :is(.rt-entry,.rt-stop,.rt-toggle,.rt-more):hover { background: color-mix(in srgb, currentColor 10%, transparent); }
.rt-mode :is(button,textarea):focus-visible { outline: 2px solid currentColor; outline-offset: 1px; }
.rt-mode button:disabled { opacity: .55; cursor: default; }
.rt-toggle { justify-content: center; width: 29px; height: 27px; padding: 0; }
.rt-toggle[aria-pressed="true"] { background: color-mix(in srgb, currentColor 8%, transparent); }
.rt-toggle[aria-pressed="false"] { opacity: .70; }
.rt-entry {
  flex: 1; gap: 0; min-height: calc(var(--entry-size) - 2px); padding: 0 10px 0 0;
  border-radius: 999px;
  corner-shape: var(--sunday-g2-corner, superellipse(2));
}
.rt-entry-icon { width: calc(var(--entry-size) - 2px); display: grid; place-items: center; flex: none; }
.rt-entry-wave { display: block; }
.rt-entry-separator { width: 1px; height: 11px; margin-inline-end: 7px; background: color-mix(in srgb, currentColor 28%, transparent); }
.rt-more { position: relative; flex: 0 0 30px; justify-content: center; padding: 0; height: 28px; border-radius: 0 999px 999px 0; corner-shape: var(--sunday-g2-corner, superellipse(2)); }
.rt-more::before { content: ''; position: absolute; inset-inline-start: 0; inset-block-start: 50%; width: 1px; height: 11px; transform: translateY(-50%); background: color-mix(in srgb, currentColor 23%, transparent); }
.rt-more[aria-expanded="true"] { background: color-mix(in srgb, currentColor 10%, transparent); }
.rt-controls > .rt-toggle { width: 31px; height: 28px; border-radius: 999px; corner-shape: var(--sunday-g2-corner, superellipse(2)); }
.rt-stop { position: relative; flex: 1; justify-content: center; min-height: 28px; padding-inline: 8px 10px; border-radius: 0 999px 999px 0; corner-shape: var(--sunday-g2-corner, superellipse(2)); }
.rt-stop:not(:last-child) { border-radius: 5px; corner-shape: var(--sunday-g2-corner, superellipse(2)); }
.rt-stop::before { content: ''; position: absolute; inset-inline-start: 0; inset-block-start: 50%; width: 1px; height: 11px; transform: translateY(-50%); background: color-mix(in srgb, currentColor 28%, transparent); }
.rt-phase-glyph { flex: 1; display: grid; place-items: center; color: currentColor; }
.rt-phase-glyph svg { animation: rt-dock-spin .85s linear infinite; }
@keyframes rt-dock-spin { to { transform: rotate(1turn); } }
@media (prefers-reduced-motion: reduce) { .rt-phase-glyph svg { animation: none; } }
.rt-off { font-size: 10px; margin-inline-start: 2px; }
.rt-entry-notice {
  position: absolute; inset-inline-end: 0; inset-block-end: calc(100% + 6px);
  width: min(272px, calc(100vw - 28px)); margin: 0;
  color: var(--theme-text, CanvasText); font-size: 11px; line-height: 1.4; overflow-wrap: anywhere;
  text-align: end;
}
.rt-status { margin: 5px 0 9px; overflow-wrap: anywhere; }
.rt-timeline { list-style: none; padding: 0; margin: 0; }
.rt-timeline li { display: grid; grid-template-columns: auto minmax(0,1fr) auto; align-items: baseline; gap: 8px; padding: 6px 0; border-top: 1px solid color-mix(in srgb, currentColor 14%, transparent); }
.rt-event-kind { font-weight: 600; }
.rt-event-label { overflow-wrap: anywhere; }
.rt-timeline time { font-size: 10px; font-variant-numeric: tabular-nums; }
.rt-sr-only { position: absolute; inline-size: 1px; block-size: 1px; clip-path: inset(50%); overflow: hidden; white-space: nowrap; }
.rt-settings-pane {
  --rt-ink: var(--theme-main-text, CanvasText);
  --rt-paper: var(--theme-main-solid, Canvas);
  --rt-secondary: color-mix(in srgb, var(--rt-ink) 72%, var(--rt-paper));
  --rt-hairline: color-mix(in srgb, var(--rt-ink) 12%, transparent);
  --rt-surface: color-mix(in srgb, var(--rt-ink) 4%, var(--rt-paper));
  --rt-g2: var(--sunday-g2-corner, superellipse(2));
  position: fixed; z-index: var(--z-popover, 600); box-sizing: border-box; display: flex; flex-direction: column;
  color: var(--rt-ink); background: var(--rt-paper); border: 1px solid var(--rt-hairline);
  border-radius: var(--radius-lg); corner-shape: var(--rt-g2); box-shadow: var(--shadow-md);
  font-family: var(--font-sans); font-size: var(--type-md); line-height: 1.5; text-align: start;
  pointer-events: auto; -webkit-app-region: no-drag;
}
.rt-settings-header { display: flex; align-items: center; flex: none; gap: var(--space-3);
  padding: var(--space-4) var(--space-4) var(--space-3) var(--space-5); border-block-end: 1px solid var(--rt-hairline); }
.rt-settings-mark { width: 34px; height: 34px; display: grid; place-items: center; flex: none;
  border-radius: var(--radius); corner-shape: var(--rt-g2); color: var(--theme-control-text, var(--rt-paper)); background: var(--theme-control-solid, var(--rt-ink)); }
.rt-settings-header h2, .rt-setting-section h3 { margin: 0; font-weight: 650; line-height: 1.35; }
.rt-settings-header h2 { flex: 1; min-width: 0; font-size: var(--type-xl); letter-spacing: -.02em; overflow-wrap: anywhere; }
.rt-settings-header h2:focus { outline: none; }
.rt-settings-header .rt-icon-button { padding: 0; width: 32px; height: 32px; flex: none; color: var(--rt-secondary); }
.rt-settings { display: flex; flex: 1 1 auto; flex-direction: column; min-height: 0; }
.rt-settings-body { overflow: auto; overscroll-behavior: contain; min-height: 0; padding-inline: var(--space-5); }
.rt-setting-section { padding-block: var(--space-4); }
.rt-setting-section + .rt-setting-section { border-block-start: 1px solid var(--rt-hairline); }
.rt-setting-line { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; column-gap: var(--space-2); row-gap: var(--space-1); margin-bottom: var(--space-2); }
.rt-setting-section h3 { min-width: 0; font-size: var(--type-base); overflow-wrap: anywhere; }
.rt-minor, .rt-settings-note { color: var(--rt-secondary); font-size: var(--type-sm); overflow-wrap: anywhere; }
.rt-settings-note { margin: var(--space-2) 0 0; }
.rt-setting-line > .rt-minor { text-align: end; }
.rt-setting-line .rt-link { margin-block: -6px; margin-inline-end: -6px; }
.rt-link { font-weight: 550; color: var(--rt-secondary); }
.rt-inline-state, .rt-empty-model, .rt-model-field {
  display: flex; align-items: center; gap: var(--space-2); min-height: var(--interaction-height-lg);
  padding-inline: var(--space-3); box-sizing: border-box; border: 1px solid var(--rt-hairline);
  background: var(--rt-surface); border-radius: var(--radius); corner-shape: var(--rt-g2);
}
.rt-inline-state { margin: 0; color: var(--rt-secondary); }
.rt-empty-model { flex-wrap: wrap; row-gap: 0; padding-block: var(--space-1); }
.rt-empty-model > svg, .rt-model-icon { flex: none; color: var(--rt-secondary); }
.rt-empty-model > span { flex: 1 1 7em; overflow-wrap: anywhere; }
.rt-empty-model .rt-link { margin-inline-start: auto; margin-inline-end: -6px; }
.rt-model-field { position: relative; padding: 0; }
.rt-model-icon { position: absolute; inset-inline-start: var(--space-3); pointer-events: none; }
.rt-model-field :deep(.core-model-thinking-menu) { display: flex; width: 100%; min-width: 0; }
.rt-model-field :deep(.core-model-thinking-menu__trigger) {
  width: 100%; min-width: 0; max-width: none; min-height: var(--interaction-height-lg); justify-content: space-between;
  padding-inline: calc(var(--space-3) + 17px + var(--space-2)) var(--space-3);
  border: 0; border-radius: var(--radius); corner-shape: var(--rt-g2); color: var(--rt-ink); background: transparent;
}
.rt-model-field :deep(.core-model-thinking-menu__trigger:hover:not(:disabled)) { background: color-mix(in srgb,var(--rt-ink) var(--alpha-hover),transparent); }
.rt-model-field :deep(.core-model-thinking-menu__model) { min-width: 0; max-width: none; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.rt-readiness { margin: 0 0 var(--space-1); padding: 0; display: grid; grid-template-columns: repeat(2,minmax(0,1fr));
  border: 1px solid var(--rt-hairline); border-radius: var(--radius); corner-shape: var(--rt-g2); background: var(--rt-surface); }
.rt-readiness > div { min-width: 0; padding: var(--space-2) var(--space-3); display: grid; grid-template-columns: 18px minmax(0,1fr); align-items: center; gap: 0 var(--space-2); }
.rt-readiness > div + div { border-inline-start: 1px solid var(--rt-hairline); }
.rt-resource-icon { flex: none; color: var(--rt-secondary); }
.rt-readiness dt { grid-column: 1 / -1; display: flex; align-items: center; gap: var(--space-2); font-size: var(--type-md); font-weight: 550; }
.rt-readiness dd { grid-column: 2; display: flex; align-items: center; gap: var(--space-1); margin: 0; color: var(--rt-secondary); font-size: var(--type-sm); }
.rt-readiness dd[data-availability=ready] svg { color: var(--rt-ink); }
.rt-spin { animation: rt-dock-spin .9s linear infinite; }
.rt-switches .sunday-switch { display: flex; flex-direction: row-reverse; gap: var(--space-3); justify-content: space-between;
  min-height: 40px; width: 100%; border-radius: var(--radius-sm); corner-shape: var(--rt-g2); }
.rt-switches .sunday-switch + .sunday-switch { border-block-start: 1px solid var(--rt-hairline); }
.rt-switches :deep(.sunday-switch__label) { flex: 1; margin: 0; white-space: normal; overflow-wrap: anywhere; }
.rt-instructions .rt-setting-line { margin-bottom: var(--space-1); }
.rt-instructions .rt-settings-note { margin: 0 0 var(--space-2); }
.rt-editor { padding: var(--space-2) var(--space-3) var(--space-1); background: var(--rt-surface);
  border: 1px solid var(--rt-hairline); border-radius: var(--radius); corner-shape: var(--rt-g2); }
.rt-editor:focus-within { border-color: var(--rt-secondary); outline: 1px solid var(--rt-secondary); outline-offset: -1px; }
.rt-editor.is-invalid { border-color: var(--red, Mark); }
.rt-settings textarea { display: block; box-sizing: border-box; min-height: 38px; width: 100%; resize: vertical; max-height: min(12rem,35vh); padding: 0;
  color: var(--rt-ink); background: transparent; border: 0; outline: none; font: inherit; line-height: 1.55; }
.rt-settings textarea::placeholder { color: var(--rt-secondary); opacity: 1; }
.rt-rule-counter { display: flex; justify-content: space-between; gap: var(--space-2); margin: var(--space-1) 0 0;
  color: var(--rt-secondary); font-variant-numeric: tabular-nums; font-size: var(--type-xs); }
.rt-rule-counter span:last-child { margin-inline-start: auto; white-space: nowrap; }
.rt-settings-message { margin: var(--space-2) 0 0; color: var(--rt-ink); font-size: var(--type-sm); }
.rt-setting-actions { flex: none; display: flex; align-items: center; justify-content: flex-end; flex-wrap: wrap; gap: var(--space-2);
  padding: var(--space-3) var(--space-5); border-block-start: 1px solid var(--rt-hairline); }
.rt-setting-actions .rt-minor { flex: 1 1 7em; }
.rt-setting-actions button { flex: none; }
.rt-settings-pane button:focus-visible { outline: 2px solid var(--rt-ink); outline-offset: 2px; }
@media (max-width: 420px), (max-height: 540px) {
  .rt-settings-header { padding: var(--space-3) var(--space-4); }
  .rt-settings-body { padding-inline: var(--space-4); }
  .rt-setting-section { padding-block: var(--space-3); }
  .rt-setting-actions { padding: var(--space-2) var(--space-4); }
}
@media (prefers-reduced-motion: reduce) { .rt-spin { animation: none; } }
@media (forced-colors: active) {
  .rt-settings-pane, .rt-settings-header, .rt-setting-section, .rt-setting-actions, .rt-empty-model, .rt-model-field, .rt-readiness, .rt-editor { border-color: CanvasText; }
  .rt-editor:focus-within, .rt-settings-pane button:focus-visible { outline-color: Highlight; }
  .rt-settings-mark { border: 1px solid CanvasText; }
}
</style>
