<script setup lang="ts">
// (在模型目录内看计划、选本机文件、启动与停止；只保存用户实际选中的一个模型。)
import { computed, nextTick, onMounted, onUnmounted, ref, useId, watch } from 'vue'
import { ArrowLeft, ArrowRight, Check, ChevronDown, Cpu, Download, FileBox, FolderOpen, LoaderCircle, Monitor, Power, RefreshCw, Wrench } from 'lucide-vue-next'
import { t } from '@/i18n/index'
import { splitNative } from '@/split/native'
import SundaySegmented from '@/components/SundaySegmented.vue'
import SundayProgress from '@/components/SundayProgress.vue'
import SundaySwitch from '@/components/SundaySwitch.vue'
import UiSelect from '@/components/UiSelect.vue'
import DesktopLocalHub, { type HubModel } from '@/components/DesktopLocalHub.vue'
import type { CoreSettingsModel, CoreSettingsProvider, CoreSettingsProviderPayload } from '@/components/model-catalog/types'

type Engine = 'strata' | 'llama' | 'external'
type Mode = Engine | 'hub'
type Item = { ref: string; name: string; engine: Engine; hf?: string; tide?: boolean; custom?: boolean }
type Live = Item & { model: string; port: number; context: number; maxOutputTokens?: number; temperature?: number; backend?: string; capability?: "multimodal" }
type Plan = { name: string; engine: Engine; ticket: string; gb: number; free: number; context: number;
              engineMissing?: boolean; bundledVision?: boolean; warnings: string[]; backend?: string; folder?: string; bytes?: number;
               contextNative?: number | null; contextMax?: number | null; contextOptions?: number[]; requestedContext?: number; recommendedContext?: number;
               tideImport?: boolean; launchIssue?: string }
type Device = { gpu?: string; ramMiB?: number; ramFreeMiB?: number; vramMiB?: number; vramFreeMiB?: number }
type State = { disk?: { path: string; free: number; unavailable?: boolean; media?: string }; device?: Device;
               hub?: HubModel[] | null; cpuOnly?: boolean;
               tideCompact?: { available: boolean; canImport?: boolean; context: number; minFreeMiB: number; message: string };
               loading?: { engine: Engine; name: string; context: number; hf?: string; backend?: string; tide?: boolean; custom?: boolean }
               check?: { state: 'running' | 'unsupported' | 'error' | 'passed'; durationMs?: number } | null
               busy: boolean; enabled: boolean; active: Live | null; saved: Item[]; error: string;
               plan: Plan | null; phase?: string; progress?: number; elapsedSeconds?: number; cancelled?: boolean; items?: string[] }
const props = withDefaults(defineProps<{
  models?: CoreSettingsModel[]
  providers?: CoreSettingsProvider[]
  initialProvider?: CoreSettingsProvider
  embedded?: boolean
  firstRun?: boolean
  preview?: boolean
  save?: (payload: CoreSettingsProviderPayload & { onboarding_request_id?: string }, existingId?: string) => Promise<void>
}>(), { models: () => [], providers: () => [] })
const emit = defineEmits<{ close: []; saved: [] }>()
const closeButton = ref<HTMLButtonElement>()
const initialEngine = props.initialProvider?.extra?.local_runtime
// (新后端可用时默认显示本机推荐，保留已有服务与文件导入入口。)
const initialHF = String(props.initialProvider?.extra?.local_ref || '').startsWith('hf-')
const mode = ref<Mode>(initialEngine === 'llama' || initialEngine === 'external' ? initialEngine : 'strata')
const hubKey = ref(initialHF ? String(props.initialProvider?.extra?.local_ref).slice(3) : '')
const hubMirror = ref(false)
const backend = ref('vulkan')
const tier = ref('Compact')
let unlistenTide: (() => void) | undefined
const tideCompact = computed(() => tier.value === 'Compact' && state.value.tideCompact?.available === true)
const canImportTide = computed(() => tier.value === 'Compact' &&
  (state.value.tideCompact?.canImport === true || tideCompact.value))
const port = ref(initialEngine === 'external' ? props.initialProvider?.base_url?.match(/:(\d+)\/v1$/)?.[1] || '8080' : '8080')
const state = ref<State>({ busy: false, enabled: true, active: null, plan: null, saved: [], error: '' })
const serviceIds = ref<string[]>([])
const selected = ref('')
const error = ref('')
const pending = ref(false)
const saving = ref(false)
const inFlight = computed(() => saving.value || pending.value)
const supportsHub = computed(() => props.preview || Array.isArray(state.value.hub))
const modes = computed(() => [
  ...(supportsHub.value ? [{ value: 'hub', label: t('智能推荐') }] : []),
  { value: 'strata', label: supportsHub.value ? 'Qwen4' : t('部署千问') },
  { value: 'llama', label: t('导入 GGUF') },
  { value: 'external', label: t('连接服务') },
])
const working = computed(() => ({
  hf_download: t('正在下载并校验模型'), hf_check: t('正在校验本机模型'),
  component: t('下载运行组件'), verify: t('正在校验并准备组件'), plan: t('检查部署方案'),
  load: t('正在加载模型'), strata: t('Strata 正在下载或加载模型'),
  engine: t('下载显卡引擎'), weights: t('准备模型文件'), check_weights: t('正在校验本机模型'),
} as Record<string, string>)[state.value.phase || ''] || t('正在准备'))
const measured = computed(() => ['component', 'engine', 'weights', 'hf_check', 'hf_download'].includes(state.value.phase || ''))
// (慢盘校验没有可用百分比；从后端任务起点计时，离开再回来也不清零。)
const elapsed = computed(() => {
  const seconds = state.value.elapsedSeconds ?? 0
  if (seconds < 5) return ''
  return [Math.floor(seconds / 60), seconds % 60].map(n => String(n).padStart(2, '0')).join(':')
})
const endpoint = computed<Live | null>(() => {
  const live = state.value.active
  if (live) return live
  if (mode.value !== 'external' || !serviceIds.value.includes(selected.value)) return null
  return { model: selected.value, name: selected.value, port: Number(port.value), context: 0, engine: 'external' as const, ref: '' }
})
const baseUrl = computed(() => endpoint.value ? 'http://127.0.0.1:' + endpoint.value.port + '/v1' : '')
const boundProviders = computed(() => props.providers.filter(p => endpoint.value
  && p.extra?.local_runtime === endpoint.value.engine
  && (endpoint.value.engine === 'external' ? p.base_url === baseUrl.value
    : p.extra?.local_ref === endpoint.value.ref && p.base_url?.startsWith('http://127.0.0.1:'))))
const registered = computed(() => {
  const ids = new Set(boundProviders.value.map(p => p.id))
  return props.models.find(m => !m.catalog_alias_of && ids.has(m.provider_id || '') && m.model_id === endpoint.value?.model)
})
const duplicate = computed(() => !!registered.value && (
  endpoint.value?.capability !== 'multimodal' || registered.value.capability === 'multimodal'
))
const externalProviderId = computed(() => endpoint.value?.engine === 'external' ? boundProviders.value[0]?.id : undefined)
const plan = computed(() => state.value.plan)
const importContext = ref('')
watch(() => plan.value?.ticket, () => { importContext.value = String(plan.value?.requestedContext || '') })
const importTokens = computed(() => Number(importContext.value))
const importContextValid = computed(() => importContext.value === '' ||
  (Number.isInteger(importTokens.value) && importTokens.value > 0 &&
    (!plan.value?.contextMax || importTokens.value <= plan.value.contextMax)))
const ctx = (n: number) => n % 1024 === 0 ? (n / 1024) + 'K' : n.toLocaleString() + ' token'
// (状态来自当前实例，不用固定机器参数模拟可用空间。)
const current = computed(() => state.value.active || state.value.loading || plan.value)
const currentIsCustom = computed(() => state.value.active?.custom ?? state.value.loading?.custom ?? plan.value?.tideImport ?? false)
const engine = computed(() => current.value?.engine || mode.value)
const managedFolder = computed(() => engine.value === 'strata' || mode.value === 'hub')
const browsing = computed(() => mode.value === 'hub' && !current.value && !state.value.busy)
const folder = computed(() => plan.value?.folder || (managedFolder.value ? state.value.disk?.path : ''))
const volume = computed(() => folder.value?.match(/^[A-Za-z]:/)?.[0])
const useMirror = ref(false)
watch(() => plan.value?.ticket, () => { useMirror.value = false })
const folderOpen = ref(false)
watch([folder, () => plan.value?.ticket], () => { folderOpen.value = false })
const diskFree = computed(() => plan.value?.free ?? state.value.disk?.free)
const gauges = computed(() => {
  const d = state.value.device
  const entries: { label: string; free: number; total: number }[] = []
  function addGauge(label: string, free?: number, total?: number) {
    if (free != null && total && free >= 0 && free <= total) entries.push({ label, free, total })
  }
  addGauge(t('可用显存'), d?.vramFreeMiB, d?.vramMiB)
  addGauge(t('可用内存'), d?.ramFreeMiB, d?.ramMiB)
  return entries
})
const checking = computed(() => state.value.check?.state === 'running')
const toolMessage = computed(() => ({
  passed: t('工具调用通过'),
  running: t('正在验证工具调用'),
  unsupported: t('未通过工具测试，仍可用于对话。'),
  error: t('检测未完成，请稍后重试。'),
})[state.value.check?.state || 'running'])
const accent = useId()
const title = computed(() => {
  if (engine.value === 'external') return t('本地服务')
  if (engine.value === 'strata') return currentIsCustom.value && current.value?.name ? current.value.name : 'Qwen4'
  return current.value?.name || 'GGUF'
})
const version = computed(() => current.value?.name.split(' ').at(-1) || tier.value)
const isTideShown = computed(() => state.value.active?.tide === true || state.value.loading?.tide === true || plan.value?.tideImport === true || (!current.value && tideCompact.value))
const cacheLabel = computed(() => engine.value === 'llama' ? 'llama.cpp' : (isTideShown.value ? 'Tide' : 'Strata'))
const meters = (mib: number) => (mib / 1024).toFixed(1)

const bytes = (gb: number) => gb >= 1 ? gb.toFixed(1) + ' GB' : Math.ceil(gb * 1000) + ' MB'
const amount = computed(() => plan.value?.gb ? bytes(plan.value.gb) :
  (plan.value?.tideImport ? t('模型配套已在本机') : t('无需下载模型')))
const portValid = computed(() => /^[1-9]\d{3,4}$/.test(port.value) && Number(port.value) >= 1024 && Number(port.value) <= 65535)
let timer: ReturnType<typeof setTimeout>
let disposed = false
let revision = 0
let requestId = ''
watch(port, () => {
  revision++
  serviceIds.value = []
  selected.value = ''
  error.value = ''
})
watch(() => [baseUrl.value, endpoint.value?.model], () => { requestId = '' })

function changeMode(value: string) {
  mode.value = value as Mode
  state.value.plan = null
  state.value.error = ''
  error.value = ''
  serviceIds.value = []
  selected.value = ''
  revision++
}

function install(item: HubModel, mirror: boolean, context = 0) {
  if (!item.available || inFlight.value || !browsing.value) return
  hubKey.value = item.id
  hubMirror.value = mirror
  void send('hub_deploy', { model: item.id, ticket: item.ticket, mirror, ...(context ? { context } : {}) })
}
function refreshHub(cpu = !!state.value.cpuOnly) {
  void send('hub_refresh', { backend: cpu ? 'cpu' : 'auto' })
}

function queueRefresh() {
  clearTimeout(timer)
  if (!disposed && (state.value.busy || state.value.active)) {
    timer = setTimeout(() => void send('status'), state.value.busy || checking.value ? 850 : 6500)
  }
}

async function send(action: string, args: Record<string, unknown> = {}) {
  if (props.preview || inFlight.value || disposed) return
  const sequence = ++revision
  clearTimeout(timer)
  const refreshing = action === 'status' && !!(state.value.busy || state.value.active)
  if (!refreshing) {
    pending.value = true
    error.value = ''
  }
  try {
    const result = await splitNative<State>('native_local_models', { action, ...args })
    if (sequence !== revision || result.cancelled || disposed) return
    state.value = result
    if (props.initialProvider && action === 'status' && sequence === 1 && !result.busy) state.value.plan = null
    if (!result.enabled) mode.value = 'external'
    else if (result.active?.hf || result.loading?.hf) {
      mode.value = 'hub'
      hubKey.value = result.active?.hf || result.loading?.hf || hubKey.value
    }
    else if (current.value && action !== 'discover') mode.value = current.value.engine
    else if (sequence === 1 && supportsHub.value && (initialHF || (!props.initialProvider && !result.tideCompact?.available))) mode.value = 'hub'
    if (result.plan?.engine === 'strata' && !result.plan.tideImport) tier.value = version.value
    if (result.items) {
      state.value.plan = null
      serviceIds.value = result.items
      selected.value = result.items[0] || ''
    }
  } catch (e) {
    if (disposed || sequence !== revision) return
    if (action === 'discover') { serviceIds.value = []; selected.value = '' }
    if (action === 'status') state.value.active = null
    error.value = e instanceof Error ? e.message : String(e)
  } finally {
    if (!refreshing) pending.value = false
    if (sequence === revision) queueRefresh()
  }
}

async function add() {
  const item = endpoint.value
  if (props.preview || !props.save || !item || duplicate.value || inFlight.value) return
  clearTimeout(timer)
  revision++
  saving.value = true
  error.value = ''
  try {
    if (item.engine === 'external') {
      const refreshed = await splitNative<State>('native_local_models', { action: 'discover', port: item.port })
      if (disposed) return
      if (!refreshed.items?.includes(item.model)) {
        serviceIds.value = []
        selected.value = ''
        throw new Error(t('服务的模型列表已改变，请重新检测。'))
      }
    }
    await props.save({
      name: item.engine === 'external' ? t('本地服务') + ' · ' + item.port
        : (item.engine === 'strata' ? 'Strata' : 'llama.cpp') + ' · ' + item.name,
      api_type: 'openai-compatible', base_url: baseUrl.value,
      extra: { adapter_profile_id: 'openai-compatible', local_runtime: item.engine, local_ref: item.ref },
      models: [{ provider_id: externalProviderId.value || '', model_id: item.model, display_name: item.name,
        context_window: item.context, max_output_tokens: item.engine === 'llama' ? (item.maxOutputTokens ?? Math.min(16384, Math.max(1, Math.floor(item.context / 8)))) : 4096,
        temperature: item.temperature ?? 0.2, thinking_supported: item.tide === true, thinking_budget: 0, enabled: true,
        capability: item.capability === 'multimodal' ? 'multimodal' : 'text', is_default: !!props.firstRun, ...(item.tide ? { extra: { adapter_profile_id: 'qwen' } } : {}) }],
      ...(props.firstRun ? { onboarding_request_id: requestId ||= crypto.randomUUID() } : {}),
    }, externalProviderId.value)
    if (!disposed) emit('saved')
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e)
  } finally { saving.value = false; queueRefresh() }
}

onMounted(() => {
  if (!props.preview) {
    void send('status')
    void import('@tauri-apps/api/event').then(({ listen }) => listen('sunday-tide-model', () => {
      if (!disposed) void send('status')
    })).then(stop => { if (disposed) stop(); else unlistenTide = stop }).catch(() => {})
    void nextTick(() => closeButton.value?.focus())
  }
})
onUnmounted(() => { disposed = true; clearTimeout(timer); unlistenTide?.() })
</script>

<template>
  <section class="lm" data-local-panel :aria-label="t('本地模型')" @keydown.esc.stop="!saving && emit('close')">
    <div v-if="!embedded && !preview" class="lm-bar">
      <button ref="closeButton" class="btn btn--quiet" type="button" data-local-back :disabled="saving" @click="emit('close')">
        <ArrowLeft :size="16" aria-hidden="true" />{{ t('返回') }}
      </button>
      <span>{{ t('本地模型') }}</span>
    </div>
    <p v-if="preview">{{ t('仅预览，不会安装或启动模型。') }}</p>
    <div class="lm-layout">
      <div class="lm-work">
        <SundaySegmented v-if="state.enabled && !state.active && !state.busy" data-local-mode :model-value="mode"
          :options="modes" :label="t('模型来源')" :disabled="inFlight" @update:model-value="changeMode" />

        <DesktopLocalHub v-if="browsing" :items="state.hub || []" :preview="preview" :preferred="hubKey"
          :mirrored="hubMirror" :disabled="inFlight" :error="error || state.error" @deploy="install" @refresh="refreshHub()" />

        <header v-else class="lm-hero" :class="'lm-hero--' + engine">
          <svg class="lm-weave" viewBox="-165 -130 330 260" aria-hidden="true">
            <defs>
              <linearGradient :id="accent" x1="0" y1="0" x2="1" y2="1">
                <stop stop-color="var(--lm-a)" />
                <stop offset=".53" stop-color="var(--lm-b)" />
                <stop offset="1" stop-color="var(--lm-c)" />
              </linearGradient>
            </defs>
            <g :stroke="'url(#' + accent + ')'" fill="none" stroke-width="1.15">
              <ellipse v-for="i in 60" :key="i" cx="0" cy="0" rx="98" ry="50"
                :transform="'rotate(' + i * 6 + ') translate(37 0) rotate(' + i * 3 + ')'" />
            </g>
          </svg>
          <div class="lm-heading">
            <div class="lm-line lm-kicker">
              <template v-if="state.active"><span class="lm-dot" />{{ t('运行中') }}</template>
              <template v-else-if="state.busy"><LoaderCircle class="sunday-spin" :size="14" />{{ cacheLabel }}</template>
              <template v-else><Cpu :size="15" />{{ engine === 'external' ? 'OpenAI compatible' : cacheLabel }}</template>
            </div>
            <h2 :class="{ 'lm-long': title.length > 10 }">{{ title }}</h2>
            <div v-if="engine === 'strata'" class="lm-meta">35B-A3B<span />{{ currentIsCustom ? t('本机 .strata') : isTideShown ? "Compact v3" : version }}<template v-if="!currentIsCustom"><span />{{ (current?.context || (isTideShown ? 262144 : 32768)) / 1024 }}K</template></div>
            <div v-else-if="engine === 'llama'" class="lm-meta">
              {{ (state.active?.backend || state.loading?.backend)?.toUpperCase() || (state.active ? 'llama.cpp' : (plan?.backend || backend).toUpperCase()) }}<span />{{ current?.context ? ctx(current.context) : (plan ? t('由模型决定') : t('选择文件后识别上下文')) }}
            </div>
            <div v-else class="lm-meta">127.0.0.1<span />{{ t('此设备') }}</div>
          </div>
        </header>

        <section v-if="state.busy" class="lm-step" role="status">
          <div class="lm-between">
            <h3>{{ working }}</h3>
            <span v-if="measured">{{ state.progress }}%</span>
            <span v-else-if="elapsed" aria-hidden="true">{{ elapsed }}</span>
          </div>
          <SundayProgress :label="working" :value="state.progress" :max="100" :indeterminate="!measured" />
          <div class="lm-between">
            <p>{{ t('可以先返回，任务会在后台继续。') }}</p>
            <button class="btn btn--secondary" type="button" data-local-stop :disabled="inFlight" @click="send('stop')">{{ t('取消') }}</button>
          </div>
        </section>

        <section v-else-if="state.active" class="lm-step">
          <div class="lm-between">
            <h3>{{ t('用于 Agent') }}</h3>
            <button type="button" class="btn btn--primary" data-local-save :disabled="inFlight || duplicate" @click="add">
              <Check :size="15" />{{ duplicate ? t('已在模型目录中') : t('添加到模型目录') }}
            </button>
          </div>
          <p v-if="state.active.engine === 'llama' && state.active.context < 32768">{{ t('上下文较短，不推荐用于 Agent；仍可手动使用。') }}</p>
          <p v-if="registered?.enabled === false">{{ t('此模型已停用。请先在模型目录中启用，再到对话里选择。') }}</p>
          <p v-else-if="duplicate">{{ t('在对话的模型列表中选择此模型即可。') }}</p>
          <p v-else>{{ t('添加后，在对话的模型列表中选择它。不会替换当前模型。') }}</p>
          <div class="lm-between lm-rule">
            <p>{{ t('停止将中断当前生成，保留模型文件和配置。') }}</p>
            <button class="btn btn--secondary" type="button" data-local-stop :disabled="inFlight" @click="send('stop')">
              <Power :size="14" />{{ t('停止运行') }}
            </button>
          </div>
        </section>

        <section v-else-if="plan && mode !== 'external'" class="lm-step">
          <div class="lm-between">
            <h3>{{ plan.tideImport ? t('准备本机 .strata') : t('预计下载') }}</h3>
            <b class="lm-amount">{{ amount }}</b>
          </div>
          <div v-if="plan.bytes" class="lm-between"><span>{{ t('原文件') }}</span>{{ bytes(plan.bytes / 1e9) }}</div>
          <template v-if="plan.engine === 'llama'">
            <label class="lm-between">
              <span>{{ t('分配上下文（token）') }}</span>
              <input v-model.trim="importContext" type="number" :min="1" :max="plan.contextMax || undefined"
                :placeholder="plan.recommendedContext ? String(plan.recommendedContext) : t('由模型决定')" :list="plan.contextOptions?.length ? 'ctx-' + accent : undefined" data-local-context :disabled="inFlight" />
              <datalist v-if="plan.contextOptions?.length" :id="'ctx-' + accent">
                <option v-for="n in plan.contextOptions" :key="n" :value="n">{{ ctx(n) }}</option>
              </datalist>
            </label>
            <p v-if="plan.contextNative">{{ t('原生') }} {{ ctx(plan.contextNative) }}
              <template v-if="plan.contextMax && plan.contextMax > plan.contextNative"> · {{ t('可扩展至') }} {{ ctx(plan.contextMax) }}</template>
            </p>
            <p v-else>{{ t('此文件未声明上下文；留空由引擎决定，启动后显示实际值。') }}</p>
            <p v-if="(importTokens || plan.context) > 0 && (importTokens || plan.context) < 32768">{{ t('上下文较短，不推荐用于 Agent；仍可手动使用。') }}</p>
            <p v-if="!importContextValid" role="alert">{{ t('请输入模型支持的正整数 token 数。') }}</p>
          </template>
          <p v-if="plan.bundledVision">{{ t('含约 0.9 GB 的视觉配套文件，本次只启用文本。') }}</p>
          <p v-if="plan.engineMissing">{{ t('另需下载显卡引擎，大小未计入上方估算。') }}</p>
          <div v-if="plan.engine === 'strata' && !plan.tideImport && plan.gb > 0" class="lm-between">
            <p>{{ t('无法连接 Hugging Face 时，可优先使用 hf-mirror.com 镜像。') }}</p>
            <SundaySwitch v-model="useMirror" data-local-mirror size="sm" :disabled="inFlight" :label="t('优先使用镜像')" />
          </div>
          <p v-if="plan.tideImport">{{ t('原模型不会重新下载。只在需要时准备运行组件与模型配套。') }}</p>
          <p v-if="plan.launchIssue" role="alert">{{ plan.launchIssue }}</p>
          <p v-if="plan.gb > plan.free" role="alert">{{ t('可用空间不足') }}</p>
          <p v-for="warning in plan.warnings" :key="warning">{{ warning }}</p>
          <div class="lm-between lm-rule">
            <button type="button" class="btn btn--quiet" :disabled="inFlight" @click="send('stop')">{{ t('重新选择') }}</button>
            <button type="button" class="btn btn--primary" data-local-deploy :disabled="inFlight || !!plan.launchIssue || plan.gb > plan.free || (plan.engine === 'llama' && !importContextValid)" @click="send('deploy', { ticket: plan.ticket, ...(plan.engine === 'llama' ? { context: importTokens } : {}), ...(useMirror ? { mirror: true } : {}) })">
              <Download v-if="plan.gb || plan.engineMissing" :size="15" /><Power v-else :size="15" />{{ plan.tideImport ? t('准备并尝试启动') : plan.gb || plan.engineMissing ? t('下载并启动') : t('启动') }}
            </button>
          </div>
        </section>

        <section v-else-if="mode === 'strata'" class="lm-step">
          <div class="lm-between">
            <h3>{{ t('模型版本') }}</h3>
            <SundaySegmented v-model="tier" :label="t('模型版本')" :disabled="inFlight"
              :options="[{ value:'Compact', label:'Compact' }, { value:'Balanced', label:'Balanced' }]" />
          </div>
          <p>{{ tier === 'Compact' ? t('占用更小，适合先在这台电脑上试用。') : t('使用更高精度的权重，需要更多空间。') }}</p>
          <!-- (默认推荐的 Compact 不用先生成计划或另装管理器。) -->
          <template v-if="tideCompact">
            <p v-if="state.disk?.media === 'hdd'" data-local-tide-storage-note>{{ t('当前模型盘是机械硬盘，Tide 冷启动可能超时。建议先将模型文件夹选在 SSD。') }}</p>
            <div class="lm-between lm-rule">
              <p>{{ t('Tide 初版 · 256K 上限。首次下载约 26.8 GB 权重，已有文件自动复用。') }}</p>
              <button type="button" class="btn btn--primary" data-local-tide-deploy :disabled="inFlight || preview || state.disk?.unavailable" @click="send('tide_deploy')">
                <Download :size="15" />{{ t('下载并部署') }}
              </button>
            </div>
            <p>{{ t('也可导入 Tide 兼容的 Qwen4-35B-A3B .strata 文件。选中的模型不会覆盖官方版本。') }}</p>
          </template>
          <template v-if="canImportTide">
            <p v-if="!tideCompact">{{ state.tideCompact?.message }}</p>
            <div class="lm-between">
              <button type="button" class="btn btn--secondary" data-local-tide-drop :disabled="inFlight || preview || state.disk?.unavailable" @click="send('tide_drop_zone')">
                <FileBox :size="15" />{{ t('拖入 .strata 文件') }}
              </button>
              <button type="button" class="btn btn--quiet" data-local-tide-select :disabled="inFlight || preview || state.disk?.unavailable" @click="send('tide_select')">
                <FolderOpen :size="15" />{{ t('选择本机文件') }}
              </button>
              <button type="button" class="btn btn--quiet" data-local-plan :disabled="inFlight || preview || state.disk?.unavailable" @click="send('plan', { model: tier })">
                {{ t('用原版 Strata') }}
              </button>
            </div>
          </template>
          <div v-if="!canImportTide" class="lm-between lm-rule">
            <p>{{ t('检查不下载模型。缺少 Strata 组件时需下载约 64 MB。') }}</p>
            <button type="button" class="btn btn--primary" data-local-plan :disabled="inFlight || preview || state.disk?.unavailable" @click="send('plan', { model: tier })">
              {{ t('查看部署计划') }}<ArrowRight :size="15" />
            </button>
          </div>
        </section>

        <section v-else-if="mode === 'llama'" class="lm-step">
          <div class="lm-between">
            <h3>{{ t('运行方式') }}</h3>
            <UiSelect v-model="backend" :aria-label="t('运行方式')" :menu-min-width="0" :disabled="inFlight"
              :options="[{ value: 'vulkan', label: 'GPU · Vulkan' }, { value: 'cpu', label: 'CPU' }]" />
          </div>
          <p>{{ t('直接读取本机 GGUF，不复制原文件。请选择可信来源的模型。') }}</p>
          <div class="lm-between lm-rule">
            <p>{{ t('首次启动需下载运行组件。') }}</p>
            <button type="button" class="btn btn--primary" data-local-import :disabled="inFlight || preview" @click="send('import', { backend })">
              <FolderOpen :size="15" />{{ t('选择 GGUF') }}
            </button>
          </div>
        </section>

        <section v-else-if="mode === 'external'" class="lm-step">
          <div class="lm-line lm-ports">
            <button v-for="item in [['8080', 'Strata / llama.cpp'], ['1234', 'LM Studio'], ['11434', 'Ollama']]" :key="item[0]" type="button"
              class="btn btn--quiet" :aria-pressed="port === item[0]" :disabled="inFlight" @click="port = item[0]">{{ item[1] }}</button>
          </div>
          <div class="lm-between">
            <label class="lm-line lm-address">127.0.0.1 : <input v-model.trim="port" :disabled="saving" data-local-port :aria-label="t('端口')" inputmode="numeric" maxlength="5"
              @keydown.enter.prevent="portValid && send('discover', { port: Number(port) })" /></label>
            <button type="button" class="btn" :class="serviceIds.length ? 'btn--secondary' : 'btn--primary'" data-local-discover :disabled="inFlight || !portValid || preview" @click="send('discover', { port: Number(port) })">
              <RefreshCw :size="14" />{{ t('检测模型') }}
            </button>
          </div>
          <p>{{ t('仅查询本机的模型列表。请确认服务可信，模型实际在本地运行。') }}</p>
          <template v-if="serviceIds.length">
            <UiSelect v-model="selected" :aria-label="t('模型')" :options="serviceIds.map(m => ({ value: m, label: m }))" :menu-min-width="0" :disabled="inFlight" directory :search-placeholder="t('搜索模型 ID')" />
            <div class="lm-between lm-rule">
              <p>{{ t('仅添加所选型号，不切换当前对话。') }}</p>
              <button type="button" class="btn btn--primary" data-local-save :disabled="inFlight || !endpoint || duplicate" @click="add">
                {{ duplicate ? t('已在模型目录中') : t('添加到模型目录') }}
              </button>
            </div>
          </template>
        </section>
        <div v-if="!browsing && (error || state.error)" class="lm-between" role="alert">
          <span>{{ error || state.error }}</span>
          <button v-if="state.busy || !state.active" class="btn btn--quiet" type="button" @click="send('status')">{{ t('刷新') }}</button>
        </div>
      </div>

      <aside class="lm-aside">
        <section v-if="state.enabled" class="lm-device" data-local-device>
          <div class="lm-between">
            <h3 class="lm-line"><Monitor :size="16" />{{ t('此设备') }}</h3>
            <button v-if="browsing" type="button" class="btn btn--quiet" data-hub-refresh
              :disabled="inFlight || preview" @click="refreshHub()"><RefreshCw :size="13" />{{ t('刷新') }}</button>
          </div>
          <strong v-if="state.device?.gpu">{{ state.device.gpu }}</strong>
          <p v-else-if="!gauges.length && !pending">{{ t('未获取到设备信息') }}</p>
          <div v-for="gauge in gauges" :key="gauge.label" class="lm-gauge">
            <div class="lm-between"><span>{{ gauge.label }}</span>{{ meters(gauge.free) }} / {{ meters(gauge.total) }} GiB</div>
            <SundayProgress :label="gauge.label" :value="gauge.free" :max="gauge.total" />
          </div>
          <div v-if="browsing" class="lm-between">
            <span>{{ t('仅用 CPU') }}</span>
            <SundaySwitch size="sm" data-hub-cpu :model-value="!!state.cpuOnly" :disabled="inFlight || preview"
              :label="t('仅用 CPU')" @update:model-value="refreshHub" />
          </div>
          <div v-if="folder || plan" class="lm-location">
            <div class="lm-between">
              <button v-if="folder" type="button" class="btn btn--quiet" :aria-expanded="folderOpen" @click="folderOpen = !folderOpen">
                <FolderOpen :size="15" />{{ plan?.engine === 'llama' ? t('运行组件目录') : t('模型文件夹') }} · {{ volume || t('此设备') }}
                <ChevronDown :size="13" />
              </button>
              <button v-if="managedFolder && !state.active && !state.busy" type="button" class="btn btn--secondary" data-local-storage
                :disabled="inFlight || preview" @click="send('storage')">{{ t('更改') }}</button>
            </div>
            <p v-if="folderOpen">{{ folder }}</p>
            <p v-if="managedFolder && state.disk?.unavailable" role="alert">{{ t('目录不可用，请重新选择。') }}</p>
            <p v-else-if="diskFree != null">
              {{ t('磁盘可用') }} · {{ bytes(diskFree) }}
              <template v-if="managedFolder && state.disk?.media === 'hdd'"> · HDD</template>
              <template v-if="managedFolder && state.disk?.media === 'ssd'"> · {{ t('估计为 SSD') }}</template>
            </p>
            <p v-if="browsing && state.disk?.media === 'hdd'">{{ t('机械硬盘可以使用，改用 SSD 可缩短加载时间。') }}</p>
            <p v-if="folderOpen && managedFolder">{{ t('更改目录不会移动已有模型。') }}</p>
          </div>
        </section>
        <p v-if="browsing && state.device?.ramFreeMiB != null" class="lm-limits">{{ t('推荐基于当前可用资源。实际兼容性以启动结果为准。') }}</p>
        <section class="lm-tools">
          <h3 class="lm-line"><Wrench :size="16" />{{ t('Agent 工具调用') }}</h3>
          <template v-if="state.active">
            <div v-if="state.check" class="lm-line" role="status" :data-local-check="state.check.state">
              <Check v-if="state.check.state === 'passed'" :size="16" />
              <LoaderCircle v-if="checking" :size="15" class="sunday-spin" />
              {{ toolMessage }}<span v-if="state.check.durationMs && state.check.state === 'passed'">· {{ (state.check.durationMs / 1000).toFixed(1) }} s</span>
            </div>
            <p>{{ t('用随机样本验证模型能否调用工具并读回结果，不读取你的文件。') }}</p>
            <button type="button" class="btn btn--secondary" data-local-verify :disabled="inFlight || checking" @click="send('verify')">
              {{ state.check && !checking ? t('重新检测') : t('验证工具调用') }}
            </button>
          </template>
          <p v-else>{{ t('加入模型目录后即可在 Agent 对话中选择。是否能使用工具取决于模型。') }}</p>
        </section>
      </aside>
    </div>

    <section v-if="!state.busy && !state.active && !plan && state.enabled && state.saved.length" class="lm-saved lm-rule">
      <h3>{{ t('最近运行') }}</h3>
      <div v-for="item in state.saved" :key="item.ref" class="lm-line">
        <component :is="item.engine === 'llama' ? FileBox : Cpu" :size="18" />
        <div class="lm-copy">{{ item.name }}<p>{{ item.engine === 'llama' ? 'llama.cpp' : 'Strata' }}</p></div>
        <button class="btn btn--secondary" type="button" :disabled="inFlight" @click="changeMode(item.hf ? 'hub' : item.engine); send('prepare', { reference: item.ref })">{{ t('准备启动') }}</button>
      </div>
    </section>
  </section>
</template>

<style scoped>
.lm {
  --lm-ink: var(--mc-text, var(--theme-main-text, currentColor));
  --lm-sub: color-mix(in srgb, var(--lm-ink) 69%, transparent);
  --lm-edge: color-mix(in srgb, var(--lm-ink) 13%, transparent);
  --lm-a: #a68cff;
  --lm-b: #6287f3;
  --lm-c: #43cdbb;
  display: grid;
  container-type: inline-size;
  grid-template-columns: minmax(0, 1fr);
  align-content: start;
  gap: 22px;
  width: min(100%, 990px);
  margin-inline: auto;
  color: var(--lm-ink);
  overflow-wrap: anywhere;
  font-size: 13px;
  line-height: 1.55;
  padding-bottom: 16px;
  font-variant-numeric: tabular-nums;
}
.lm h2, .lm h3, .lm p { margin: 0; }
.lm h3 { font-size: 14px; font-weight: 550; letter-spacing: .01em; }
.lm p { color: var(--lm-sub); font-size: 12px; line-height: 1.65; }
.lm svg { flex: none; }
.lm-bar, .lm-between, .lm-line, .lm-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  min-width: 0;
  gap: 8px;
}
.lm-bar, .lm-between { justify-content: space-between; }
.lm-bar { color: var(--lm-sub); }
.lm .btn { gap: 6px; font-size: 13px; border-radius: 100px; corner-shape: var(--sunday-g2-corner, superellipse(2)); min-height: 34px; padding-inline: 14px; }
.lm button:focus-visible, .lm input:focus-visible { outline: 2px solid currentColor; outline-offset: 2px; }
.lm-layout {
  display: grid;
  grid-template-columns: minmax(0, 1.75fr) minmax(266px, 1fr);
  align-items: start;
  gap: clamp(28px, 4cqi, 48px);
}
.lm-work, .lm-aside, .lm-step, .lm-tools, .lm-gauge, .lm-device, .lm-location, .lm-saved {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 14px;
  min-width: 0;
}
.lm-work { gap: 22px; }
.lm-work > .sunday-segmented { justify-self: start; }
.lm :deep(.sunday-segmented) { border-radius: 22px; corner-shape: var(--sunday-g2-corner, superellipse(2)); }
.lm :deep(.sunday-segmented__indicator), .lm :deep(.sunday-segmented__item) { border-radius: 20px; corner-shape: var(--sunday-g2-corner, superellipse(2)); }
.lm :deep(.sunday-segmented__item) { font-weight: 450; }
.lm-between p { flex: 1 1 172px; }
.lm-between :deep(.ui-select) { width: min(100%, 180px); }
.lm-rule { border-top: 1px solid var(--lm-edge); margin-top: 6px; padding-top: 20px; }
.lm-hero {
  position: relative;
  isolation: isolate;
  display: flex;
  align-items: center;
  min-height: clamp(152px, 21cqi, 208px);
  padding: clamp(16px, 3.2cqi, 34px);
  overflow: hidden;
  border-radius: 22px;
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: linear-gradient(115deg, color-mix(in srgb, var(--lm-a) 15%, transparent),
    color-mix(in srgb, var(--lm-b) 11%, transparent) 62%, color-mix(in srgb, var(--lm-c) 17%, transparent));
}
.lm-hero--llama { --lm-a: #46b6c9; --lm-b: #319a7e; --lm-c: #aad466; }
.lm-hero--external { --lm-a: #ed8375; --lm-b: #db81ba; --lm-c: #9981fa; }
.lm-heading { position: relative; width: 58%; z-index: 1; }
.lm-heading h2 { font-size: clamp(32px, 5.4cqi, 58px); font-weight: 600; line-height: 1.12; letter-spacing: -.045em; margin: 10px 0 11px; }
.lm-heading h2.lm-long { font-size: clamp(17px, 2.6cqi, 26px); letter-spacing: -.015em; line-height: 1.25; }
.lm-kicker { color: var(--lm-sub); letter-spacing: .015em; }
.lm-dot, .lm-meta > span { width: 7px; height: 7px; border-radius: 50%; corner-shape: round; background: var(--green, #459869); }
.lm-meta { gap: 4px 9px; font-size: 13px; }
.lm-meta > span { width: 3px; height: 3px; background: var(--lm-sub); }
.lm-weave { position: absolute; width: 56%; height: auto; right: -3%; top: 50%; transform: translateY(-50%) rotate(-18deg); }
.lm-amount { font-size: 20px; font-weight: 550; }
.lm-aside { padding-left: clamp(26px, 4cqi, 42px); border-left: 1px solid var(--lm-edge); gap: 24px; }
.lm-device { gap: 17px; }
.lm-device strong { font-size: 14px; font-weight: 500; }
.lm-gauge { gap: 8px; font-size: 12px; }
.lm-gauge span { color: var(--lm-sub); }
.lm-gauge .sunday-progress { height: 5px; }
.lm-gauge :deep(.sunday-progress__fill) { background: color-mix(in srgb, var(--lm-b) 67%, var(--lm-ink)); }
.lm-gauge + .lm-gauge :deep(.sunday-progress__fill) { background: color-mix(in srgb, var(--lm-c) 68%, var(--lm-ink)); }
.lm-location { gap: 5px; }
.lm-location .btn, .lm-ports .btn { padding: 3px 10px; min-height: 28px; font-size: 12px; }
.lm-location .btn--quiet { margin-left: -10px; }
.lm-location button[aria-expanded=true] svg:last-child { transform: rotate(180deg); }
.lm-limits { margin-top: -9px; }
.lm-tools { border-top: 1px solid var(--lm-edge); padding-top: 22px; gap: 12px; }
.lm-tools .btn { justify-self: start; }
.lm-tools [data-local-check=passed] svg { color: var(--green, #459869); }
.lm-ports [aria-pressed=true] { background: color-mix(in srgb, var(--lm-ink) 12%, transparent); }
.lm-address { flex-wrap: nowrap; }
.lm input { background: transparent; color: inherit; font: inherit; border: 1px solid var(--lm-edge); border-radius: 10px; corner-shape: var(--sunday-g2-corner, superellipse(2)); width: 74px; height: 33px; padding: 0 8px; }
.lm [role=alert] { color: var(--red, #ba4234); }
.lm-saved .lm-line { gap: 14px; }
.lm-copy { flex: 1 1 120px; min-width: 0; }

@container (max-width: 660px) {
  .lm-layout { grid-template-columns: minmax(0, 1fr); gap: 22px; }
  .lm-aside { border: 0; padding-left: 0; gap: 18px; }
  .lm-device { gap: 12px; padding-top: 18px; border-top: 1px solid var(--lm-edge); }
  .lm-tools { padding-top: 18px; }
  .lm-work { gap: 16px; }
  .lm-heading { width: 64%; }
  .lm-weave { width: 53%; right: -7%; }
  .lm-meta { font-size: 12px; gap: 3px 7px; }
}
@container (max-width: 405px) {
  .lm-work > .sunday-segmented { justify-self: stretch; width: 100%; }
  .lm-work > .sunday-segmented :deep(.sunday-segmented__item) { flex: 1 1 auto; padding-inline: 6px; font-size: 11px; }
  .lm-hero { min-height: 132px; border-radius: 17px; corner-shape: var(--sunday-g2-corner, superellipse(2)); }
  .lm-heading { width: 73%; }
  .lm-weave { width: 52%; right: -13%; }
  .lm-meta { font-size: 11px; gap: 3px 5px; }
  .lm-between .btn--primary { flex: 1 1 auto; }
  .lm-rule { margin: 0; padding-top: 14px; }
}
</style>
