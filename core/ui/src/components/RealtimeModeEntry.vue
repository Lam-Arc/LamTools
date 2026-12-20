<script setup lang="ts">
import { LoaderCircle, Menu, Mic, MicOff, Square, Volume2, VolumeX } from 'lucide-vue-next'
import { computed, inject, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, useId, watch } from 'vue'
import CoreModelThinkingMenu from '@/components/CoreModelThinkingMenu.vue'
import type { CoreModelCatalogView, CoreSelectOption } from '@/composer/execution.ts'
import { t } from '@/i18n'
import { desktopSubtitlesSpeak, setDesktopSubtitlesSpeak, SUBTITLE_VOICE_PREFERENCE } from '@/speech/subtitleVoicePreference'
import { realtimeModeControllerKey, type RealtimeModelSelection, type RealtimeModeState } from '@/speech/realtimeModeController'

const controller = inject(realtimeModeControllerKey, null)
const props = withDefaults(defineProps<{
  selection?: RealtimeModelSelection; footerTarget?: HTMLElement | null; footerVisible?: boolean
  modelCatalog?: (view: CoreModelCatalogView) => CoreSelectOption[]
  modelCatalogLoading?: boolean
  requestRpc?: (method: string, payload: Record<string, unknown>) => Promise<Record<string, unknown>>
}>(), { footerVisible: true })
const state = shallowRef<RealtimeModeState>(controller?.getState() ?? { phase: 'idle', enabled: false })
const panel = ref(false)
const pending = ref<'start' | 'stop' | null>(null)
const failure = ref('')
const speechEnabled = ref(desktopSubtitlesSpeak())
let revision = 0
const trigger = ref<HTMLButtonElement>()
const finish = ref<HTMLButtonElement>()
const dock = ref<HTMLElement>()
const panelId = useId()
const more = ref<HTMLButtonElement>()
const rulesInput = ref<HTMLTextAreaElement>()
const settingsId = useId()
const rulesId = useId()
const settingsOpen = ref(false)
const settingsLoading = ref(false)
const settingsSaving = ref(false)
const settingsLoaded = ref(false)
const settingsError = ref('')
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
let modelRevision = 0
const catalog = computed(() => props.modelCatalog?.(modelView.value) ?? [])
const catalogKey = computed(() => JSON.stringify([...new Set(catalog.value.map(option => option.value).filter(Boolean))].sort()))
const modelOptions = computed(() => catalog.value.filter(option => eligible.value.some(model => model.id === option.value)))
const selection = computed(() => props.modelCatalog
  ? eligible.value.find(model => model.id === modelId.value && modelOptions.value.some(option => option.value === model.id))
  : props.selection)
async function refreshModels() {
  if (!controller?.modelOptions || !props.modelCatalog || !state.value.enabled) return
  const current = ++modelRevision
  modelLoading.value = true
  modelError.value = ''
  try {
    const rows = await controller.modelOptions(JSON.parse(catalogKey.value))
    if (current === modelRevision) eligible.value = rows
  } catch {
    if (current === modelRevision) {
      eligible.value = []
      modelError.value = t('无法读取实时模式模型。')
    }
  } finally { if (current === modelRevision) modelLoading.value = false }
}
function selectRealtimeModel(id: string) {
  if (!eligible.value.some(model => model.id === id) || !modelOptions.value.some(option => option.value === id)) return
  try {
    window.localStorage.setItem(modelPreference, id)
    modelId.value = id
    modelError.value = ''
  } catch { modelError.value = t('无法保存实时模式模型。') }
}
watch([catalogKey, () => state.value.enabled], () => {
  if (modelId.value || settingsOpen.value) void refreshModels()
})
let unsubscribe: (() => void) | undefined

onMounted(() => {
  if (!controller) return
  window.addEventListener(SUBTITLE_VOICE_PREFERENCE, syncSpeechEnabled)
  unsubscribe = controller.subscribe(next => { state.value = { ...next } })
  state.value = { ...controller.getState() }
  if (modelId.value) void refreshModels()
})
onBeforeUnmount(() => {
  ++settingsRevision
  ++modelRevision
  unsubscribe?.()
  window.removeEventListener(SUBTITLE_VOICE_PREFERENCE, syncSpeechEnabled)
})
function syncSpeechEnabled(event: Event) {
  speechEnabled.value = (event as CustomEvent<boolean>).detail === true
}
function toggleSpeech() {
  const next = !speechEnabled.value
  speechEnabled.value = next
  setDesktopSubtitlesSpeak(next)
}
const phase = computed(() => pending.value === 'start' && state.value.phase === 'idle' ? 'starting'
  : pending.value === 'stop' && state.value.phase !== 'idle' ? 'stopping' : state.value.phase)
const ongoing = computed(() => ['starting','active','stopping'].includes(phase.value))
const inFooter = computed(() => Boolean(props.footerTarget) && props.footerVisible !== false)
const floating = computed(() => ongoing.value && !inFooter.value && props.footerVisible === false)
const availableHere = computed(() => ongoing.value || inFooter.value || props.footerTarget === undefined)
const caption = computed(() => phase.value === 'starting' ? t('正在进入实时模式')
  : phase.value === 'stopping' ? t('正在退出实时模式')
  : phase.value === 'active' ? t('实时中') : t('实时'))
// The event trace is a developer diagnostic; keep only user-facing status in release builds.
const showDebugTimeline = import.meta.env.DEV || import.meta.env.TAURI_ENV_DEBUG === 'true'
const timeline = computed(() => (state.value.timeline ?? []).slice(-8).reverse())
const details = computed(() => failure.value || state.value.error || (!state.value.enabled
  ? state.value.disabledReason || t('实时模式在此设备上关闭。')
  : state.value.status || (!selection.value ? t(props.modelCatalog ? '请在更多中选择可用的实时模型。' : '请先在对话的模型选择器选一个支持图像的模型。')
    : selection.value.external ? t('实时模式使用所选模型 {0}。屏幕画面和识别文字会发送至 OpenCode Go；麦克风音频留在本机。', { 0: selection.value.label })
    : t('实时模式使用所选模型 {0}，会开启整屏共享和麦克风。', { 0: selection.value.label }))))
const panelLabel = computed(() => t(showDebugTimeline ? '实时时间轴' : '实时模式'))
const eventLabels = { listen:'语音', screen:'画面', understood:'理解', respond:'回应', system:'系统' }

function close() {
  if (settingsOpen.value) { closeSettings(); return }
  panel.value = false
  trigger.value?.focus()
}
function onEscape(event: KeyboardEvent) {
  const picker = (event.target as HTMLElement | null)?.closest('[data-core-model-thinking-menu]')
  if (picker?.querySelector('button[aria-expanded="true"]')) return
  event.stopPropagation()
  close()
}
function closeSettings(focus = true) {
  if (settingsSaving.value) return
  ++settingsRevision
  settingsOpen.value = false
  if (focus) more.value?.focus()
}
async function openSettings() {
  if (!props.requestRpc || phase.value === 'stopping') return
  if (settingsOpen.value) { closeSettings(); return }
  const current = ++settingsRevision
  panel.value = false
  settingsOpen.value = true
  void refreshModels()
  settingsLoaded.value = false
  settingsLoading.value = true
  settingsError.value = ''
  draftRules.value = ''
  try {
    const result = await props.requestRpc('settings.get', {namespace:settingsNamespace})
    if (current !== settingsRevision) return
    const value = result.value as {constraints?: unknown} | undefined
    draftRules.value = typeof value?.constraints === 'string' ? value.constraints : ''
    settingsLoaded.value = true
  } catch {
    if (current === settingsRevision) settingsError.value = t('无法读取实时模式设置。')
  } finally {
    if (current === settingsRevision) {
      settingsLoading.value = false
      if (settingsLoaded.value && !props.modelCatalog) void nextTick(() => rulesInput.value?.focus())
    }
  }
}
async function saveRules() {
  if (!props.requestRpc || !settingsLoaded.value || settingsSaving.value || draftRules.value.length > constraintsLimit) return
  settingsSaving.value = true
  settingsError.value = ''
  let saved = false
  try {
    await props.requestRpc('settings.update', {namespace:settingsNamespace,value:{constraints:draftRules.value}})
    saved = true
  } catch {
    settingsError.value = t('无法保存实时模式设置。')
  } finally { settingsSaving.value = false }
  if (saved) closeSettings()
}
async function request(action: 'start' | 'stop') {
  const model = selection.value
  if (!controller || pending.value === action || (action === 'start' && (!model || !state.value.enabled || ongoing.value))) return
  const restoreFocus = Boolean(dock.value?.contains(document.activeElement))
  const requestRevision = ++revision
  panel.value = true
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
  if (settingsOpen.value) closeSettings(false)
  if (props.modelCatalog && state.value.enabled && !selection.value) { void openSettings(); return }
  if (!state.value.enabled || !selection.value || ongoing.value || panel.value) panel.value = !panel.value
  else void request('start')
}
function time(at: number) { return Number.isFinite(at) ? new Date(at).toLocaleTimeString() : '' }
</script>

<template>
  <Teleport v-if="controller && availableHere" :to="footerTarget ?? 'body'" :disabled="!inFooter">
  <div ref="dock" class="rt-mode" :class="{ 'rt-mode--footer': inFooter, 'rt-mode--floating': floating }" @pointerdown.stop @keydown.esc="onEscape">
    <div class="rt-controls" :data-phase="phase" role="group" :aria-label="t('实时模式')">
      <button v-if="!ongoing" ref="trigger" type="button" class="rt-entry" :aria-expanded="panel" :aria-controls="panelId"
        :disabled="settingsSaving" :title="!state.enabled || !selection || selection.external ? details : t('实时模式')" @click.stop="clickEntry">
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
        <button type="button" class="rt-toggle" :aria-pressed="speechEnabled"
          :title="t(speechEnabled ? '关闭语音播报' : '开启语音播报')"
          :aria-label="t(speechEnabled ? '关闭语音播报' : '开启语音播报')"
          @click.stop="toggleSpeech">
          <Volume2 v-if="speechEnabled" :size="15" aria-hidden="true" />
          <VolumeX v-else :size="15" aria-hidden="true" />
        </button>
      </template>
      <span v-else-if="ongoing" class="rt-phase-glyph" role="status" :aria-label="phase === 'starting' ? details : caption" :title="phase === 'starting' ? details : caption">
        <LoaderCircle :size="13" aria-hidden="true" />
      </span>
      <button v-if="ongoing" ref="finish" class="rt-stop" type="button" :disabled="phase === 'stopping'" @click.stop="request('stop')">
        <Square :size="11" fill="currentColor" aria-hidden="true" />
        <span>{{ t('结束') }}</span>
      </button>
      <button v-if="requestRpc" ref="more" type="button" class="rt-more" :disabled="phase === 'stopping'" :aria-expanded="settingsOpen" :aria-controls="settingsId"
        :aria-label="t('实时模式设置')" :title="t('实时模式设置')" @click.stop="openSettings">
        <Menu :size="15" :stroke-width="1.55" aria-hidden="true" />
      </button>
    </div>
    <section v-if="panel && phase !== 'active'" :id="panelId" class="rt-panel" :aria-label="panelLabel">
      <header>
        <strong>{{ panelLabel }}</strong>
      </header>
      <p class="rt-status" :role="failure || state.error ? 'alert' : 'status'">{{ details }}</p>
      <ol v-if="showDebugTimeline && timeline.length" class="rt-timeline">
        <li v-for="event in timeline" :key="event.id">
          <span class="rt-event-kind">{{ t(eventLabels[event.kind]) }}</span>
          <span class="rt-event-label">{{ event.label }}</span>
          <time>{{ time(event.at) }}</time>
        </li>
      </ol>
      <div v-if="!ongoing && state.enabled && selection" class="rt-choices">
        <button type="button" class="rt-start" @click.stop="request('start')">{{ t('进入实时模式') }}</button>
      </div>
    </section>
    <form v-if="settingsOpen" :id="settingsId" class="rt-panel rt-settings" :aria-label="t('实时模式设置')" @submit.prevent="saveRules">
      <div v-if="modelCatalog" class="rt-model-preference">
        <CoreModelThinkingMenu
          model-only
          thinking-mode=""
          :model-aria-label="t('实时模式模型')"
          :model-value="selection?.id || ''"
          :model-options="modelOptions"
          :model-loading="modelLoading || modelCatalogLoading"
          :catalog-view="modelView"
          @update:catalog-view="modelView = $event"
          @update:model-value="selectRealtimeModel"
        />
        <p v-if="ongoing" class="rt-settings-note">{{ t('所选模型下次进入生效。') }}</p>
        <p v-if="selection?.external" class="rt-settings-note">{{ t('屏幕画面和识别文字会发送至 OpenCode Go；麦克风音频留在本机。') }}</p>
        <p v-if="modelError" class="rt-status" role="alert">{{ modelError }}</p>
      </div>
      <label class="rt-settings-title" :for="rulesId">{{ t('全局约束') }}</label>
      <p class="rt-settings-note">{{ t('实时模式下一次模型请求生效，不影响普通聊天。') }}</p>
      <p v-if="settingsLoading" role="status" class="rt-status">{{ t('加载中') }}</p>
      <textarea v-else-if="settingsLoaded" :id="rulesId" ref="rulesInput" v-model="draftRules" rows="4"
        :disabled="settingsSaving" :maxlength="constraintsLimit" :placeholder="t('留空使用默认行为')" />
      <p v-if="settingsError" class="rt-status" role="alert">{{ settingsError }}</p>
      <div class="rt-setting-actions">
        <button type="button" :disabled="settingsSaving" @click="closeSettings()">{{ t('取消') }}</button>
        <button type="submit" class="rt-start" :disabled="!settingsLoaded || settingsSaving || draftRules.length > constraintsLimit">{{ t('保存') }}</button>
      </div>
    </form>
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
  border-radius: 999px; background: color-mix(in srgb, currentColor 3%, transparent);
}
.rt-mode--floating .rt-controls { background: var(--theme-surface, Canvas); }
.rt-entry, .rt-stop, .rt-start, .rt-toggle, .rt-more, .rt-setting-actions button {
  display: inline-flex; gap: 5px; align-items: center; border: 0; border-radius: 5px;
  background: transparent; color: inherit; font: inherit; font-size: 12px; white-space: nowrap;
  padding: 4px 7px; cursor: pointer; line-height: 1.35;
}
.rt-mode :is(.rt-entry,.rt-stop,.rt-start,.rt-toggle,.rt-more,.rt-setting-actions button):hover { background: color-mix(in srgb, currentColor 10%, transparent); }
.rt-mode :is(button,textarea):focus-visible { outline: 2px solid currentColor; outline-offset: 1px; }
.rt-mode button:disabled { opacity: .55; cursor: default; }
.rt-toggle { justify-content: center; width: 29px; height: 27px; padding: 0; }
.rt-toggle[aria-pressed="true"] { background: color-mix(in srgb, currentColor 8%, transparent); }
.rt-toggle[aria-pressed="false"] { opacity: .70; }
.rt-entry {
  flex: 1; gap: 0; min-height: calc(var(--entry-size) - 2px); padding: 0 10px 0 0;
  border-radius: 999px;
}
.rt-entry-icon { width: calc(var(--entry-size) - 2px); display: grid; place-items: center; flex: none; }
.rt-entry-wave { display: block; }
.rt-entry-separator { width: 1px; height: 11px; margin-inline-end: 7px; background: color-mix(in srgb, currentColor 28%, transparent); }
.rt-more { position: relative; flex: 0 0 30px; justify-content: center; padding: 0; height: 28px; border-radius: 0 999px 999px 0; }
.rt-more::before { content: ''; position: absolute; inset-inline-start: 0; inset-block-start: 50%; width: 1px; height: 11px; transform: translateY(-50%); background: color-mix(in srgb, currentColor 23%, transparent); }
.rt-more[aria-expanded="true"] { background: color-mix(in srgb, currentColor 10%, transparent); }
.rt-controls > .rt-toggle { width: 31px; height: 28px; border-radius: 999px; }
.rt-stop { position: relative; flex: 1; justify-content: center; min-height: 28px; padding-inline: 8px 10px; border-radius: 0 999px 999px 0; }
.rt-stop:not(:last-child) { border-radius: 5px; }
.rt-stop::before { content: ''; position: absolute; inset-inline-start: 0; inset-block-start: 50%; width: 1px; height: 11px; transform: translateY(-50%); background: color-mix(in srgb, currentColor 28%, transparent); }
.rt-phase-glyph { flex: 1; display: grid; place-items: center; color: currentColor; }
.rt-phase-glyph svg { animation: rt-dock-spin .85s linear infinite; }
@keyframes rt-dock-spin { to { transform: rotate(1turn); } }
@media (prefers-reduced-motion: reduce) { .rt-phase-glyph svg { animation: none; } }
.rt-off { font-size: 10px; margin-inline-start: 2px; }
.rt-panel {
  position: absolute; top: calc(100% + 8px); right: 0; z-index: 40; width: min(350px, calc(100vw - 28px));
  max-height: min(55vh, 390px); overflow: auto; box-sizing: border-box;
  color: var(--theme-text, CanvasText); background: var(--theme-surface, Canvas);
  border: 1px solid color-mix(in srgb, currentColor 18%, transparent); border-radius: 10px;
  padding: 12px; font-size: 12px; line-height: 1.5; text-align: left;
}
.rt-mode--footer .rt-panel {
  bottom: calc(100% + 8px); top: auto;
  width: min(300px, calc(var(--left-visible-width, 340px) - 2 * var(--sidebar-inline-padding, 16px)), calc(100vw - 28px));
}
.rt-mode--floating .rt-panel { bottom: calc(100% + 8px); top: auto; left: 0; right: auto; }
.rt-panel header { display: flex; justify-content: space-between; align-items: center; font-size: 13px; }
.rt-status { margin: 5px 0 9px; overflow-wrap: anywhere; }
.rt-timeline { list-style: none; padding: 0; margin: 0; }
.rt-timeline li { display: grid; grid-template-columns: auto minmax(0,1fr) auto; align-items: baseline; gap: 8px; padding: 6px 0; border-top: 1px solid color-mix(in srgb, currentColor 14%, transparent); }
.rt-event-kind { font-weight: 600; }
.rt-event-label { overflow-wrap: anywhere; }
.rt-timeline time { font-size: 10px; font-variant-numeric: tabular-nums; }
.rt-start { border: 1px solid color-mix(in srgb, currentColor 23%, transparent); }
.rt-settings { color: var(--theme-main-text, CanvasText); background: var(--theme-main-solid, Canvas); }
.rt-settings-title { font-weight: 650; }
.rt-model-preference { margin-bottom: 10px; }
.rt-settings-note { margin: 4px 0 9px; opacity: .72; }
.rt-settings textarea {
  box-sizing: border-box; resize: vertical; width: 100%; min-height: 68px; max-height: 40vh;
  border-radius: 7px; border: 1px solid color-mix(in srgb, currentColor 18%, transparent);
  padding: 7px 8px; background: color-mix(in srgb, currentColor 4%, transparent); color: inherit; font: inherit;
}
.rt-setting-actions { display: flex; justify-content: flex-end; gap: 6px; margin-top: 8px; }
.rt-setting-actions .rt-start { border: 1px solid color-mix(in srgb, currentColor 23%, transparent); }
</style>
