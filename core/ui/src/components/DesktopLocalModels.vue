<script setup lang="ts">
import ErrorFeedback from '@/components/ErrorFeedback.vue'
// (在模型目录内看计划、选本机文件、启动与停止；只保存用户实际选中的一个模型。)
import { computed, nextTick, onMounted, onUnmounted, ref, useId, watch } from 'vue'
import { ArrowLeft, ArrowRight, Check, ChevronDown, Cpu, Download, FileBox, FolderOpen, LoaderCircle, Monitor, Power, RefreshCw, Wrench } from 'lucide-vue-next'
import { t } from '@/i18n/index'
import { splitNative } from '@/split/native'
import SundaySegmented from '@/components/SundaySegmented.vue'
import SundayProgress from '@/components/SundayProgress.vue'
import '@/styles/download-join.css'
import DownloadJoinReceipt from '@/components/DownloadJoinReceipt.vue'
import { downloadReceipt, requestLocalModelDownload, type DownloadReceipt } from '@/transfer/downloadHandoff'
import SundaySwitch from '@/components/SundaySwitch.vue'
import UiSelect from '@/components/UiSelect.vue'
import DesktopLocalAcquisition, { type Recommendation, type LibraryRecord } from '@/components/DesktopLocalAcquisition.vue'
import DesktopLocalLibrary from '@/components/DesktopLocalLibrary.vue'
import DesktopLocalHub, { type HubModel } from '@/components/DesktopLocalHub.vue'
import type { CoreSettingsModel, CoreSettingsModelPayload, CoreSettingsProvider, CoreSettingsProviderPayload } from '@/components/model-catalog/types'

type Engine = 'strata' | 'llama' | 'external'
type Mode = Engine | 'hub'
type Item = { ref: string; name: string; engine: Engine; hf?: string; tide?: boolean; custom?: boolean; context?: number }
type Live = Item & { model: string; port: number; context: number; maxOutputTokens?: number; temperature?: number; backend?: string; capability?: "text" | "multimodal" }
type Plan = { name: string; engine: Engine; ticket: string; gb: number; free: number; context: number;
              engineMissing?: boolean; bundledVision?: boolean; visionEnabled?: boolean; mmproj?: string; warnings: string[]; backend?: string; folder?: string; bytes?: number;
               contextNative?: number | null; contextMax?: number | null; contextOptions?: number[]; requestedContext?: number; recommendedContext?: number;
               tideImport?: boolean; launchIssue?: string; dependencies?: { name: string; bytes: number; state: 'present' | 'missing' | 'imported' }[]; components?: { name: string; bytes: number; state: 'present' | 'missing' }[] }
type Device = { gpu?: string; ramMiB?: number; ramFreeMiB?: number; vramMiB?: number; vramFreeMiB?: number }
type State = { disk?: { path: string; free: number; unavailable?: boolean; media?: string }; device?: Device;
               hub?: HubModel[] | null; cpuOnly?: boolean; recommendations?: Recommendation[];
               tideCompact?: { available: boolean; canImport?: boolean; context: number; minFreeMiB: number; message: string };
               loading?: { engine: Engine; name: string; context: number; hf?: string; backend?: string; tide?: boolean; custom?: boolean }
               check?: { state: 'running' | 'unsupported' | 'error' | 'passed'; durationMs?: number } | null
               busy: boolean; enabled: boolean; active: Live | null; saved: Item[]; error: string; errorDiagnostic?: string;
               transfer?: DownloadReceipt | null;
               assetProgress?: { completedBytes: number; totalBytes: number } | null;
               connectionStatus?: 'owned' | 'foreign' | 'not_listening' | 'unknown' | null; connectionIssue?: string;
               plan: Plan | null; retryable?: boolean; failedModel?: {name:string;engine:Engine;context:number} | null; phase?: string; progress?: number; elapsedSeconds?: number; cancelled?: boolean; items?: string[]; capabilities?: Record<string,"text"|"multimodal"> }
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
const hasLoaded = ref(false)
const showSources = ref(false)
const chatOpening = ref(false)
const mode = ref<Mode>(initialEngine === 'llama' || initialEngine === 'external' ? initialEngine : 'strata')
const hubKey = ref(initialHF ? String(props.initialProvider?.extra?.local_ref).slice(3) : '')
const hubMirror = ref(false)
const backend = ref('vulkan')
const tier = ref('Compact')
let unlistenTide: (() => void) | undefined
let unlistenLibrary: (() => void) | undefined
const tideCompact = computed(() => tier.value === 'Compact' && state.value.tideCompact?.available === true)
const canImportTide = computed(() => tier.value === 'Compact' &&
  (state.value.tideCompact?.canImport === true || tideCompact.value))
const port = ref(initialEngine === 'external' ? props.initialProvider?.base_url?.match(/:(\d+)\/v1$/)?.[1] || '8080' : '8080')
const state = ref<State>({ busy: false, enabled: true, active: null, plan: null, saved: [], error: '',
  ...(props.preview ? {recommendations:[
    {id:'tide-compact', name:'Qwen4-35B-A3B · Compact v3',repo:'strata-engine/Qwen4-35B-A3B-Strata',quant:'Compact v3',purpose:'chat',context:262144,backend:'tide',bytes:15262613504,filename:'',revision:''},
    {id:'deepseek',name:'DeepSeek R1 Distill 7B',repo:'deepseek/preview',quant:'Q4_K_M',purpose:'reasoning',context:65536,backend:'vulkan',bytes:4683073504,filename:'',revision:''},
    {id:'llama',name:'Llama 3.1 8B Instruct',repo:'meta-llama/preview',quant:'Q4_K_M',purpose:'chat',context:32768,backend:'vulkan',bytes:4920739232,filename:'',revision:''}
  ]} : {})})
// user:“模型与供应商那里不需要设计，原版就行”+(只替换独立本地模型工作区；保留供应商、旧核心及首次配置原入口。)
const useWorkspace = computed(() => !props.initialProvider && !props.firstRun && Array.isArray(state.value.recommendations))
const workspaceView = ref<'acquire'|'library'>('acquire')
const library = ref<LibraryRecord[]>([])
const libraryLoading = ref(false), libraryError = ref(''), librarySelected = ref('')
const libraryConfiguration = ref(false), registrationWanted = ref(false)
let libraryTimer: ReturnType<typeof setTimeout> | undefined
let libraryStarted = false
async function refreshLibrary() {
  if (!useWorkspace.value || props.preview || libraryLoading.value || disposed) return
  libraryLoading.value = true
  try {
    const result = await splitNative<{library:LibraryRecord[]}>('native_local_models',{action:'library_status'})
    if(disposed)return
    library.value=result.library
    libraryError.value=''
    if(!libraryStarted){
      libraryStarted=true
      if(library.value.length||state.value.active||state.value.busy)workspaceView.value='library'
    }
  } catch(e){libraryError.value=e instanceof Error?e.message:String(e)}
  finally{
    libraryLoading.value=false
    clearTimeout(libraryTimer)
    if(!disposed)libraryTimer=setTimeout(()=>void refreshLibrary(),library.value.some(x=>x.acquisition==='downloading'||x.migration?.state==='moving')?1100:5000)
  }
}
function acquired(refs:string[]){
  librarySelected.value=refs[0]||''
  workspaceView.value='library'
  void refreshLibrary()
}
const managedRefs = computed(() => props.providers.map(x=>String(x.extra?.local_ref||'')).filter(Boolean))
const libraryRuntimeVisible = computed(() => !!(state.value.active||state.value.busy||state.value.plan||state.value.retryable))
function configureLibrary(item:LibraryRecord){
  workspaceView.value='library'
  librarySelected.value=item.ref
  if(state.value.active){error.value=t('请先停止当前模型，再修改部署配置。');return}
  libraryConfiguration.value=true
  registrationWanted.value=true
  changeMode(item.engine==='strata'?'strata':'llama')
  void send('library_configure',{requestData:{ref:item.ref, ...(item.backend?{backend:item.backend}:{})}})
}
function startLibrary(item:LibraryRecord) {
  workspaceView.value='library'; librarySelected.value=item.ref; registrationWanted.value=true; libraryConfiguration.value=false
  startSaved({ref:item.ref,name:item.name,engine:item.engine==='strata'?'strata':'llama',context:item.context})
}
async function connectModels(p:number, ids:string[], capabilities:Record<string,"text"|"multimodal"> = {}){
  if(!props.save)return
  const base='http://127.0.0.1:'+p+'/v1'
  const existing=props.providers.find(x=>x.extra?.local_runtime==='external'&&x.base_url===base)
  const known=new Set(props.models.filter(x=>x.provider_id===existing?.id).map(x=>x.model_id))
  const models=ids.flatMap<CoreSettingsModelPayload>(id=>{
    const saved=props.models.find(x=>x.provider_id===existing?.id&&x.model_id===id)
    if(known.has(id)){
      if(!saved||!capabilities[id]||saved.capability===capabilities[id])return []
      return [{...saved,model_record_id:saved.id,provider_id:existing!.id,model_id:id,
        display_name:saved.display_name||id,context_window:saved.context_window??0,max_output_tokens:saved.max_output_tokens??4096,
        temperature:saved.temperature??.2,thinking_supported:saved.thinking_supported??false,thinking_budget:saved.thinking_budget??0,
        extra:saved.extra||undefined,capability:capabilities[id]}]
    }
    return [{provider_id:existing?.id||'',model_id:id,display_name:id,context_window:0,max_output_tokens:4096,temperature:.2,thinking_supported:false,thinking_budget:0,enabled:true,capability:capabilities[id]||'text',is_default:false}]
  })
  const payload={name:t('本地服务')+' · '+p,api_type:'openai-compatible',base_url:base,extra:{adapter_profile_id:'openai-compatible',local_runtime:'external'},models}
  try{
    if(existing){for(const model of models)await props.save({...payload,models:[model]},existing.id)}
    else if(models.length)await props.save(payload)
    const connected=library.value.find(x=>x.engine==='external'&&x.port===p&&ids.includes(x.model||x.name))
    acquired(connected?[connected.ref]:[])
  }catch(e){error.value=e instanceof Error?e.message:String(e);workspaceView.value='library'}
}
async function useExternal(item:LibraryRecord){
  if(!item.port||!item.model)return
  try{
    const result=await splitNative<State>('native_local_models',{action:'discover',port:item.port})
    if(!result.items?.includes(item.model))throw new Error(t('服务的模型列表已改变，请重新检测。'))
    await connectModels(item.port,[item.model],result.capabilities)
    const selected={engine:'external',model:item.model,ref:'',port:item.port}
    await new Promise<void>((resolve,reject)=>{
      if(window.dispatchEvent(new CustomEvent('sunday:local-model-chat',{detail:{item:selected,resolve,reject},cancelable:true})))reject(new Error(t('当前页面无法打开对话，请在模型目录中选择此模型。')))
    })
  }catch(e){error.value=e instanceof Error?e.message:String(e)}
}
watch(useWorkspace,yes=>{if(yes)void refreshLibrary()})
const tideVision = ref(true)
const serviceIds = ref<string[]>([])
const selected = ref('')
const error = ref('')
// A management transport failure is not a model lifecycle event.
const statusError = ref('')
const pending = ref(false)
const saving = ref(false)
const inFlight = computed(() => saving.value || pending.value || chatOpening.value)
const supportsHub = computed(() => props.preview || Array.isArray(state.value.hub))
const modes = computed(() => [
  ...(supportsHub.value ? [{ value: 'hub', label: t('智能推荐') }] : []),
  { value: 'strata', label: supportsHub.value ? 'Qwen4' : t('部署千问') },
  { value: 'llama', label: t('导入 GGUF') },
  { value: 'external', label: t('连接服务') },
])
const transfer = computed(() => downloadReceipt(state.value.transfer))
const transferAction = computed(() => ['waiting', 'active'].includes(transfer.value?.status || '') ? 'pause' : ['paused','recoverable'].includes(transfer.value?.status || '') ? 'resume' : null)
const transferPaused = computed(() => ['paused', 'recoverable'].includes(transfer.value?.status || ''))
const working = computed(() => transferPaused.value ? t('下载已暂停') : ({
  hf_download: t('正在下载模型'), hf_check: t('正在校验本机模型'), source_probe: t('正在选择下载来源'),
  component: t('下载运行组件'), verify: t('正在校验并准备组件'), plan: t('检查部署方案'),
  load: t('正在加载模型'), strata: t('Strata 正在下载或加载模型'),
  engine: t('下载显卡引擎'), weights: t('准备模型文件'), check_weights: t('正在校验本机模型'),
} as Record<string, string>)[state.value.phase || ''] || t('正在准备'))
const measured = computed(() => typeof state.value.progress === 'number' && Number.isFinite(state.value.progress) &&
  ['component', 'engine', 'weights', 'hf_check', 'hf_download'].includes(state.value.phase || ''))
// (慢盘校验没有可用百分比；从后端任务起点计时，离开再回来也不清零。)
const progressValue = computed(() => {
  if (!state.value.busy) return null
  const aggregate = state.value.assetProgress
  if (aggregate && aggregate.totalBytes > 0) return Math.min(100, Math.floor(aggregate.completedBytes * 100 / aggregate.totalBytes))
  const current = transfer.value
  if (current?.totalBytes && current.completedBytes != null) return Math.min(100, Math.floor(current.completedBytes * 100 / current.totalBytes))
  return measured.value ? Math.max(0, Math.min(100, state.value.progress!)) : null
})
const stageProgressLabel = computed(() => state.value.assetProgress?.totalBytes ? t('模型文件总进度') : transfer.value?.totalBytes ? t('当前文件') : t('当前阶段'))
const transferAmount = computed(() => {
  const x = transfer.value
  return x?.totalBytes && x.completedBytes != null
    ? bytes(x.completedBytes / 1e9) + ' / ' + bytes(x.totalBytes / 1e9) : ''
})
const showDependencies = ref(false)
const librarySearch = ref('')
const savedModels = computed(() => state.value.saved.filter(x => !librarySearch.value.trim() || x.name.toLowerCase().includes(librarySearch.value.trim().toLowerCase())))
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
  !endpoint.value?.capability || registered.value.capability === endpoint.value.capability
))
const externalProviderId = computed(() => endpoint.value?.engine === 'external' ? boundProviders.value[0]?.id : undefined)
const plan = computed(() => state.value.plan)
const componentBytes = computed(() => (plan.value?.components || []).filter(f => f.state === 'missing').reduce((sum, f) => sum + f.bytes, 0))
watch(() => plan.value?.ticket, () => { showDependencies.value = false })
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
const engine = computed(() => state.value.failedModel?.engine || current.value?.engine || mode.value)
const managedFolder = computed(() => engine.value === 'strata' || mode.value === 'hub')
const lastSaved = computed(() => state.value.saved.find(x=>x.ref===props.initialProvider?.extra?.local_ref) || state.value.saved[0] || null)
const failedStage = computed(() => !!state.value.retryable && !state.value.active && !state.value.busy)
const returnStage = computed(() => !!lastSaved.value && !showSources.value && !state.value.retryable && !current.value && !state.value.busy && (!props.initialProvider || lastSaved.value?.ref===props.initialProvider?.extra?.local_ref) && !props.firstRun && state.value.enabled)
const browsing = computed(() => mode.value === 'hub' && !current.value && !state.value.busy && !state.value.retryable && !returnStage.value)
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
  if (state.value.retryable) return state.value.failedModel?.name || t('本地模型')
  if (returnStage.value) return lastSaved.value?.name || ''
  if (state.value.active || state.value.loading || plan.value) return current.value?.name || ''
  if (engine.value === 'external') return t('本地服务')
  if (engine.value === 'strata') return currentIsCustom.value && current.value?.name ? current.value.name : 'Qwen4'
  return current.value?.name || 'GGUF'
})
const version = computed(() => current.value?.name.split(' ').at(-1) || tier.value)
const isTideShown = computed(() => state.value.active?.tide === true || state.value.loading?.tide === true || plan.value?.tideImport === true || (!current.value && tideCompact.value))
const cacheLabel = computed(() => engine.value === 'llama' ? 'llama.cpp' : (isTideShown.value ? 'Tide' : 'Strata'))
const meters = (mib: number) => (mib / 1024).toFixed(1)

const bytes = (gb: number) => gb >= 1 ? gb.toFixed(1) + ' GB' : gb > 0 && gb < .001 ? (gb * 1e6).toFixed(0) + ' KB' : Math.ceil(gb * 1000) + ' MB'
const amount = computed(() => plan.value?.gb ? (plan.value.tideImport && plan.value.gb >= 1 ? plan.value.gb.toFixed(2) + ' GB' : bytes(plan.value.gb)) :
  (plan.value?.tideImport ? '0 MB' : t('无需下载模型')))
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
  showSources.value = true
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
function startSaved(item: Item) {
  const switching = !!state.value.active
  changeMode(item.hf ? 'hub' : item.engine)
  void send(switching ? 'switch_saved' : 'start_saved', { reference: item.ref })
}
function refreshHub(cpu = !!state.value.cpuOnly) {
  void send('hub_refresh', { backend: cpu ? 'cpu' : 'auto' })
}

function queueRefresh() {
  clearTimeout(timer)
  if (!disposed && (state.value.busy || state.value.active || statusError.value)) {
    timer = setTimeout(() => void send('status'), state.value.busy || checking.value ? 850 : 6500)
  }
}

async function send(action: string, args: Record<string, unknown> = {}) {
  if (props.preview || inFlight.value || disposed) return
  const sequence = ++revision
  clearTimeout(timer)
  const refreshing = action === 'status' && !!(state.value.busy || state.value.active || statusError.value)
  if (!refreshing) {
    pending.value = true
    if (action !== 'status') error.value = ''
  }
  try {
    const result = await splitNative<State>('native_local_models', { action, ...args })
    if (sequence !== revision || result.cancelled || disposed) return
    state.value = result
    if(useWorkspace.value)void refreshLibrary()
    hasLoaded.value = true
    statusError.value = ''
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
    const message = e instanceof Error ? e.message : String(e)
    if (action === 'status') statusError.value = message
    else error.value = message
  } finally {
    if (!refreshing) pending.value = false
    if (sequence === revision) queueRefresh()
  }
}

async function add(openChat = false) {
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
        capability: (item.engine === 'external' ? state.value.capabilities?.[item.model] : item.capability) === 'multimodal' ? 'multimodal' : 'text', is_default: !!props.firstRun, ...(item.tide ? { extra: { adapter_profile_id: 'qwen' } } : {}) }],
      ...(props.firstRun ? { onboarding_request_id: requestId ||= crypto.randomUUID() } : {}),
    }, externalProviderId.value)
    if (disposed) return false
    if (!openChat) emit('saved')
    return true
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e)
    return false
  } finally { saving.value = false; queueRefresh() }
}
watch(() => state.value.active?.ref, async ref => {
  if(useWorkspace.value && ref && registrationWanted.value && props.save && !duplicate.value){
    registrationWanted.value=false
    await add(true)
  }
})
async function startChat() {
  const item = endpoint.value
  if (!item || props.preview || props.firstRun || inFlight.value || (duplicate.value && registered.value?.enabled === false)) return
  if (!duplicate.value && !await add(true)) return
  chatOpening.value = true
  error.value = ''
  try {
    await new Promise<void>((resolve, reject) => {
      const detail = { item: { engine: item.engine, model: item.model, ref: item.ref, port: item.port }, resolve, reject }
      const event = new CustomEvent('sunday:local-model-chat', { detail, cancelable: true })
      if (window.dispatchEvent(event)) reject(new Error(t('当前页面无法打开对话，请在模型目录中选择此模型。')))
    })
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e)
  } finally { chatOpening.value = false; queueRefresh() }
}

onMounted(() => {
  if (!props.preview) {
    void send('status')
    void import('@tauri-apps/api/event').then(({listen})=>listen('sunday-model-library',()=>{if(!disposed){workspaceView.value='library';void refreshLibrary()}})).then(stop=>{if(disposed)stop();else unlistenLibrary=stop}).catch(()=>{})
    void import('@tauri-apps/api/event').then(({ listen }) => listen('sunday-tide-model', () => {
      if (!disposed) void send('status')
    })).then(stop => { if (disposed) stop(); else unlistenTide = stop }).catch(() => {})
    void nextTick(() => closeButton.value?.focus())
  }
})
onUnmounted(() => { disposed = true; clearTimeout(timer); clearTimeout(libraryTimer); unlistenLibrary?.(); unlistenTide?.() })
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
    <nav v-if="useWorkspace" class="lm-workspace-tabs" aria-label="本地模型">
      <SundaySegmented :label="t('本地模型')" :model-value="workspaceView" :options="[{value:'acquire',label:t('获取模型')},{value:'library',label:t('模型库')}]" @update:model-value="v=>workspaceView=v as 'acquire'|'library'" />
      <button v-if="workspaceView==='acquire'" class="btn btn--quiet" :disabled="preview||inFlight||state.busy||!!state.active" @click="send('storage')"><FolderOpen :size="14"/>{{t('模型文件夹')}}</button>
    </nav>
    <DesktopLocalAcquisition v-if="useWorkspace&&workspaceView==='acquire'" :recommendations="state.recommendations||[]" :preview="preview" :library="library" :device="state.device" @acquired="acquired" @refresh="refreshLibrary" @connect="connectModels" @storage="send('storage')"/>
    <div v-if="!useWorkspace || (workspaceView==='library'&&libraryRuntimeVisible)" class="lm-layout">
      <div class="lm-work">
        <div v-if="statusError" class="lm-between lm-status-stale" role="status" data-local-status-error>
          <div><strong>{{ t('模型状态暂时无法刷新') }}</strong>
            <p>{{ statusError }} <ErrorFeedback area="Local models / Status" :error="statusError" /></p><p>{{ t('正在重试；此提示不代表模型已停止。') }}</p>
          </div>
          <button class="btn btn--quiet" type="button" :disabled="inFlight" @click="send('status')">{{ t('刷新') }}</button>
        </div>
        <SundaySegmented v-if="!useWorkspace && state.enabled && !state.active && !state.busy && !returnStage && !failedStage" data-local-mode :model-value="mode"
          :options="modes" :label="t('模型来源')" :disabled="inFlight" @update:model-value="changeMode" />

        <DesktopLocalHub v-if="browsing" :items="state.hub || []" :preview="preview" :preferred="hubKey"
          :mirrored="hubMirror" :disabled="inFlight" :error="error || state.error" @deploy="install" @refresh="refreshHub()" />

        <div v-else class="lm-stage" :class="{ 'lm-stage--work': state.busy, 'lm-stage--unknown': state.busy && progressValue == null, 'lm-stage--paused': transferPaused }"
          :style="{ '--lm-fill': (progressValue ?? 0) + '%' }">
          <div v-if="state.busy" class="lm-ink-layer" aria-hidden="true"></div>
          <header class="lm-hero">
          <div class="lm-heading">
            <div class="lm-line lm-kicker">
              <template v-if="statusError"><span class="lm-dot lm-dot--unknown" />{{ state.active ? t('上次状态：运行中') : t('模型状态待刷新') }}</template>
              <template v-else-if="state.active && state.connectionIssue">{{ t('暂不可用') }}</template>
              <template v-else-if="state.active"><span class="lm-dot" />{{ t('运行中') }}</template>
              <template v-else-if="state.busy"><LoaderCircle class="sunday-spin" :size="14" />{{ cacheLabel }}</template>
              <template v-else-if="failedStage">{{ t('未能完成') }}</template>
              <template v-else-if="returnStage">{{ t('最近使用') }}</template>
              <template v-else-if="!hasLoaded && !preview"><LoaderCircle class="sunday-spin" :size="14" />{{ t('正在读取设备') }}</template>
              <template v-else><Cpu :size="15" />{{ engine === 'external' ? 'OpenAI compatible' : cacheLabel }}</template>
            </div>
            <h2 :class="{ 'lm-long': title.length > 10 }">{{ title }}</h2>
            <div v-if="failedStage" class="lm-meta">{{ t('模型文件与已有下载保留') }}</div>
            <div v-else-if="returnStage" class="lm-meta">{{ lastSaved?.engine === 'llama' ? 'llama.cpp' : lastSaved?.tide ? 'Tide' : 'Strata' }}<span />{{ t('保留上次配置') }}<template v-if="lastSaved?.context"><span />{{ ctx(lastSaved.context) }}</template></div>
            <div v-else-if="engine === 'strata'" class="lm-meta">35B-A3B<span />{{ currentIsCustom ? t('本机 .strata') : isTideShown ? "Compact v3" : version }}<template v-if="!currentIsCustom"><span />{{ ctx(current?.context || (isTideShown ? 262144 : 32768)) }}</template></div>
            <div v-else-if="engine === 'llama'" class="lm-meta">
              {{ (state.active?.backend || state.loading?.backend)?.toUpperCase() || (state.active ? 'llama.cpp' : (plan?.backend || backend).toUpperCase()) }}<span />{{ current?.context ? ctx(current.context) : (plan ? t('由模型决定') : t('选择文件后识别上下文')) }}
            </div>
            <div v-else class="lm-meta">127.0.0.1<span />{{ t('此设备') }}</div>
          </div>
        </header>

        <section v-if="state.busy" class="lm-step lm-operating" :aria-busy="!transferPaused">
          <div class="lm-operation-head">
            <div>
              <div role="status"><h3>{{ working }}</h3>
              <p v-if="transfer?.filename" class="lm-file" :title="transfer.filename">{{ transfer.filename }}</p>
              <p v-if="state.assetProgress?.totalBytes">{{ t('模型文件') }} · {{ bytes(state.assetProgress.completedBytes / 1e9) }} / {{ bytes(state.assetProgress.totalBytes / 1e9) }}</p>
              <p v-if="transferAmount">{{ state.assetProgress?.totalBytes ? t('当前文件') + ' · ' : '' }}{{ transferAmount }}<template v-if="transfer?.bytesPerSecond"> · {{ bytes(transfer.bytesPerSecond / 1e9) }}/s</template></p>
              <p v-else-if="elapsed">{{ t('已用时') }} {{ elapsed }}</p>
              <span v-if="progressValue == null" class="lm-visually-hidden" role="progressbar" :aria-label="working"></span></div>
            </div>
            <div v-if="progressValue != null" class="lm-ink-number" role="progressbar" :aria-label="stageProgressLabel" :aria-valuenow="progressValue" :aria-valuemin="0" :aria-valuemax="100">
              <span>{{ progressValue }}%</span><small>{{ stageProgressLabel }}</small>
            </div>
          </div>
          <div class="lm-between">
            <p>{{ transferPaused ? t('可继续下载') : t('可以先返回，任务会在后台继续。') }}</p>
            <div class="lm-line">
              <button v-if="transferAction && transfer" class="btn btn--secondary" type="button" data-local-transfer-action :disabled="inFlight" @click="send(transferAction === 'pause' ? 'pause_transfer' : 'resume_transfer', { reference: transfer.gid })">
                {{ transferAction === 'pause' ? t('暂停下载') : t('继续下载') }}
              </button>
              <button class="btn btn--secondary" type="button" data-local-stop :disabled="inFlight" @click="send('stop')">{{ t('取消') }}</button>
            </div>
          </div>
          <DownloadJoinReceipt v-if="transfer" :key="transfer.gid" :task="transfer" :can-open="embedded && !preview" @open="requestLocalModelDownload" />
        </section>

        <section v-else-if="failedStage" class="lm-step">
          <p class="lm-error-detail" role="alert">{{ error || state.error }} <ErrorFeedback area="Local models / Deployment" :error="error || state.error" :diagnostics="error ? undefined : state.errorDiagnostic" /></p>
          <div class="lm-line">
            <button class="btn btn--primary" type="button" data-local-retry :disabled="inFlight" @click="send('retry')">{{ t('重试') }}</button>
            <button class="btn btn--quiet" type="button" :disabled="inFlight" @click="showSources = true; send('stop')">{{ t('重新选择') }}</button>
          </div>
        </section>
        <section v-else-if="state.active" class="lm-step">
          <p v-if="state.connectionIssue" role="status">{{ state.connectionIssue }} <ErrorFeedback area="Local models / Connection" :error="state.connectionIssue" /></p>
          <div class="lm-between">
            <h3>{{ t('用于 Agent') }}</h3>
            <span v-if="embedded && !firstRun && duplicate" class="lm-line lm-catalog-ready"><Check :size="15" />{{ t('已在模型目录中') }}</span>
            <button v-else type="button"  class="btn" :class="embedded && !firstRun ? 'btn--secondary' : 'btn--primary'" data-local-save :disabled="inFlight || duplicate" @click="add()">
              <Check :size="15" />{{ duplicate ? t('已在模型目录中') : t('添加到模型目录') }}
            </button>
          </div>
          <button v-if="embedded && !firstRun" class="btn btn--primary lm-chat" type="button" data-local-chat :disabled="inFlight || registered?.enabled === false || !!state.connectionIssue" @click="startChat">
            {{ duplicate ? t('开始对话') : t('添加并开始对话') }}<ArrowRight :size="16" />
          </button>
          <p v-if="state.active.engine === 'llama' && state.active.context < 32768">{{ t('上下文较短，不推荐用于 Agent；仍可手动使用。') }}</p>
          <p v-if="registered?.enabled === false">{{ t('此模型已停用。请先在模型目录中启用，再到对话里选择。') }}</p>
          <p v-else-if="duplicate">{{ embedded ? t('新会话将直接使用此模型。') : t('在对话的模型列表中选择此模型即可。') }}</p>
          <p v-else>{{ embedded ? t('添加后开始新会话，不会替换其他会话的模型。') : t('添加后，在对话的模型列表中选择它。不会替换当前模型。') }}</p>
          <div class="lm-between lm-rule">
            <p>{{ t('停止将中断当前生成，保留模型文件和配置。') }}</p>
            <button class="btn btn--secondary" type="button" data-local-stop :disabled="inFlight" @click="send('stop')">
              <Power :size="14" />{{ t('停止运行') }}
            </button>
          </div>
        </section>

        <section v-else-if="plan && mode !== 'external'" class="lm-step">
          <div class="lm-between">
            <h3>{{ plan.tideImport ? t('预计下载模型文件') : t('预计下载') }}</h3>
            <b class="lm-amount">{{ amount }}</b>
          </div>
          <div v-if="plan.components?.length" class="lm-between" data-local-component-estimate><span>{{ t('预计下载运行组件') }}</span>{{ bytes(componentBytes / 1e9) }}</div>
          <div v-if="plan.bytes" class="lm-between"><span>{{ t('原文件') }}</span>{{ bytes(plan.bytes / 1e9) }}</div>
          <div v-if="plan.tideImport" class="lm-between"><span>{{t('图像理解')}}</span>
            <SundaySwitch data-local-vision-toggle :model-value="plan.visionEnabled!==false" :label="t('启用图像理解')" size="sm" :disabled="inFlight" @update:model-value="v=>send('tide_vision_config',{requestData:{ticket:plan?.ticket,visionEnabled:v}})"/>
          </div>
          <template v-if="plan.dependencies?.length">
            <button type="button" class="btn btn--quiet lm-dependency-toggle" :aria-expanded="showDependencies" @click="showDependencies = !showDependencies">
              {{ t('下载明细') }} · {{ plan.dependencies.length + (plan.components?.length || 0) }} <ChevronDown :size="14" />
            </button>
            <div v-if="showDependencies" class="lm-dependencies">
              <div v-for="file in plan.dependencies" :key="file.name" class="lm-dependency">
                <span>{{ file.name }}</span><span>{{ bytes(file.bytes / 1e9) }}</span>
                <span>{{ file.state === 'imported' ? t('本机原文件') : file.state === 'present' ? t('本机已有，待校验') : t('需要下载') }}</span>
              </div>
              <div v-for="file in plan.components || []" :key="'component-' + file.name" class="lm-dependency">
                <span>{{ file.name }}</span><span>{{ bytes(file.bytes / 1e9) }}</span><span>{{ file.state === 'present' ? t('本机已有，待校验') : t('需要下载') }}</span>
              </div>
            </div>
          </template>
          <template v-if="plan.engine === 'llama'">
            <div class="lm-between"><span>{{ t('图像理解') }}</span>
              <button type="button" class="btn btn--quiet" :disabled="inFlight" data-local-vision-pick @click="send('gguf_projector_pick',{ticket:plan.ticket})">{{ plan.mmproj ? t('更换视觉权重') : t('选择视觉权重') }}</button>
            </div>
            <div v-if="plan.mmproj" class="lm-between"><span :title="plan.mmproj">{{plan.mmproj.split(/[\\/]/).pop()}}</span><button type="button" class="btn btn--quiet" :disabled="inFlight" data-local-vision-clear @click="send('gguf_projector_clear',{ticket:plan.ticket})">{{t('移除')}}</button></div>
            <p v-else>{{t('文本模型无需视觉权重；图像模型请选择与主模型匹配的 mmproj GGUF。')}}</p>
            <div v-if="useWorkspace&&libraryConfiguration" class="lm-between"><span>{{t('运行方式')}}</span><UiSelect :model-value="plan.backend||'cpu'" :aria-label="t('运行方式')" :menu-min-width="0" :disabled="inFlight" :options="[{value:'vulkan',label:'GPU · Vulkan'},{value:'cpu',label:'CPU'}]" @update:model-value="v=>send('library_configure',{requestData:{ref:librarySelected,backend:v,context:importContextValid?importTokens:0}})"/></div>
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
          <p v-if="plan.tideImport">{{ plan.components?.length ? t('原模型不会重新下载。本机已有的文件和运行组件待校验。') : t('原模型不会重新下载。预计大小仅含缺少的模型配套；运行组件另计，本机已有文件待校验。') }}</p>
          <p v-else-if="plan.gb || plan.engineMissing">{{ t('下载完成后继续启动。') }}</p>
          <p v-if="plan.launchIssue" role="alert">{{ plan.launchIssue }}</p>
          <p v-if="plan.gb > plan.free" role="alert">{{ t('可用空间不足') }}</p>
          <p v-for="warning in plan.warnings" :key="warning">{{ warning }}</p>
          <div class="lm-between lm-rule">
            <button type="button" class="btn btn--quiet" :disabled="inFlight" @click="send('stop')">{{ t('重新选择') }}</button>
            <button v-if="useWorkspace&&libraryConfiguration" class="btn btn--secondary" type="button" :disabled="inFlight||!importContextValid" @click="send('library_save_configuration',{requestData:{ticket:plan.ticket,context:importTokens}})">{{t('保存配置')}}</button>
            <button type="button" class="btn btn--primary" data-local-deploy :disabled="inFlight || !!plan.launchIssue || plan.gb > plan.free || (plan.engine === 'llama' && !importContextValid)" @click="send('deploy', { ticket: plan.ticket, ...(plan.engine === 'llama' ? { context: importTokens } : {}), ...(useMirror ? { mirror: true } : {}) })">
              <Download v-if="plan.gb || plan.engineMissing" :size="15" /><Power v-else :size="15" />{{ plan.tideImport ? t('准备并尝试启动') : plan.gb || plan.engineMissing ? t('加入下载') : t('启动') }}
            </button>
          </div>
        </section>

        <section v-else-if="returnStage" class="lm-step lm-return">
          <p>{{ t('继续使用上次的模型。不需要重新选择文件或配置。') }}</p>
          <div class="lm-line">
            <button class="btn btn--primary" type="button" data-local-resume :disabled="inFlight" @click="send('start_saved', { reference: lastSaved?.ref })">
              <Power :size="16" />{{ t('启动') }}
            </button>
            <button class="btn btn--quiet" type="button" data-local-new-source :disabled="inFlight" @click="showSources = true">{{ t('添加模型') }}<ArrowRight :size="15" /></button>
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
              <p>{{ t('Tide 初版 · 256K 上限。首次下载约 26.8 GB 权重，已有文件自动复用。下载完成后继续部署。') }}</p>
              <SundaySwitch v-model="tideVision" :label="t('启用图像理解（约 0.9 GB 配套权重）')" size="sm" :disabled="inFlight" />
              <button type="button" class="btn btn--primary" data-local-tide-deploy :disabled="inFlight || preview || state.disk?.unavailable" @click="send('tide_deploy',{requestData:{visionEnabled:tideVision}})">
                <Power :size="15" />{{ t('准备并启动') }}
              </button>
            </div>
            </template>
          <template v-if="canImportTide">
            <p>{{ t('也可导入 Tide 兼容的 Qwen4-35B-A3B .strata 文件。选中的模型不会覆盖官方版本。') }}</p>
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
              <button type="button" class="btn btn--primary" data-local-save :disabled="inFlight || !endpoint || duplicate" @click="add()">
                {{ duplicate ? t('已在模型目录中') : t('添加到模型目录') }}
              </button>
            </div>
            <button v-if="embedded && !firstRun" class="btn btn--primary lm-chat" type="button" data-local-chat :disabled="inFlight || !endpoint || registered?.enabled === false" @click="startChat">
              {{ duplicate ? t('开始对话') : t('添加并开始对话') }}<ArrowRight :size="16" />
            </button>
          </template>
        </section>
        </div>
        <div v-if="!browsing && !failedStage && (error || state.error)" class="lm-between" role="alert">
          <span>{{ error || state.error }} <ErrorFeedback area="Local models" :error="error || state.error" :diagnostics="error ? undefined : state.errorDiagnostic" /></span>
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
        <p v-if="browsing && state.device?.ramFreeMiB != null" class="lm-limits">{{ t('推荐基于固定硬件配置。实际兼容性以启动结果为准。') }}</p>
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

    <section v-if="!useWorkspace && state.enabled && state.saved.length" class="lm-saved lm-rule">
      <div class="lm-between"><h3>{{ t('本机模型') }} <small>{{ state.saved.length }}</small></h3>
        <p v-if="state.active && state.saved.length > 1" class="lm-switch-hint">{{ t('切换会停止当前模型') }}</p>
        <input v-if="state.saved.length > 3" v-model="librarySearch" class="lm-search-input" :placeholder="t('搜索模型')" :aria-label="t('搜索模型')" />
      </div>
      <div v-for="item in savedModels" :key="item.ref" class="lm-line">
        <component :is="item.engine === 'llama' ? FileBox : Cpu" :size="18" />
        <div class="lm-copy">{{ item.name }}<p>{{ item.engine === 'llama' ? 'llama.cpp' : item.tide ? 'Tide' : 'Strata' }}<template v-if="item.context"> · {{ ctx(item.context) }}</template></p></div>
        <span v-if="state.active?.ref === item.ref" class="lm-running">{{ t('运行中') }}</span>
        <button class="btn btn--secondary" v-else type="button" :disabled="inFlight || state.busy" :title="state.active ? t('切换将停止当前模型') : undefined" @click="startSaved(item)">{{ state.active ? t('切换') : t('启动') }}</button>
      </div>
    </section>
    </div>
    <template v-if="useWorkspace&&workspaceView==='library'">
      <p v-if="!libraryRuntimeVisible&&(error||state.error)" role="alert">{{error||state.error}} <ErrorFeedback area="Local models / Library" :error="error || state.error" :diagnostics="error ? undefined : state.errorDiagnostic" /></p>
      <DesktopLocalLibrary :items="library" :loading="libraryLoading" :error="libraryError" :active-ref="state.active?.ref" :busy="state.busy||!!state.plan||inFlight" :managed-refs="managedRefs" :selected-ref="librarySelected" @start="startLibrary" @configure="configureLibrary" @acquire="workspaceView='acquire'" @refresh="refreshLibrary" @connect="useExternal"/>
    </template>
  </section>
</template>

<style scoped>
.lm {
  --lm-ink: var(--mc-text, var(--theme-main-text, currentColor));
  --lm-sub: color-mix(in srgb, var(--lm-ink) 69%, transparent);
  --lm-edge: color-mix(in srgb, var(--lm-ink) 13%, transparent);
  --lm-paper: var(--theme-model-ink-base, #F9F6F0);
  --lm-tint: var(--theme-model-ink-fill, #E8BCCC);
  --lm-paper-text: var(--theme-model-ink-text, #30242B);
  --lm-paper-accent: var(--theme-model-ink-accent, #74415C);
  --lm-a: #a68cff;
  --lm-b: #6287f3;
  --lm-c: #43cdbb;
  display: grid;
  container-type: inline-size;
  grid-template-columns: minmax(0, 1fr);
  align-content: start;
  gap: 22px;
  width: min(100%, 1180px);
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
.lm-workspace-tabs { display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:12px; }
.lm-bar { color: var(--lm-sub); }
.lm-status-stale { border-bottom: 1px solid var(--lm-edge); padding-bottom: 12px; color: var(--lm-sub); }
.lm-status-stale strong { color: var(--lm-ink); font-weight: 550; }
.lm-status-stale p { margin: 4px 0; }
.lm-dot--unknown { background: var(--lm-sub); }
.lm .btn { gap: 6px; font-size: 13px; border-radius: 100px; corner-shape: var(--sunday-g2-corner, superellipse(2)); min-height: 34px; padding-inline: 14px; }
.lm button:focus-visible, .lm input:focus-visible { outline: 2px solid currentColor; outline-offset: 2px; }
.lm-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(210px, .34fr);
  grid-template-areas: "work device" "library library";
  align-items: start;
  gap: clamp(28px, 4cqi, 48px);
}
.lm-work, .lm-aside, .lm-step, .lm-tools, .lm-gauge, .lm-device, .lm-location, .lm-saved {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 14px;
  min-width: 0;
}
.lm-work { gap: 22px; grid-area: work; }
.lm-aside { grid-area: device; }
.lm-saved { grid-area: library; }
.lm-work > .sunday-segmented { justify-self: start; }
.lm :deep(.sunday-segmented) { border-radius: 22px; corner-shape: var(--sunday-g2-corner, superellipse(2)); }
.lm :deep(.sunday-segmented__indicator), .lm :deep(.sunday-segmented__item) { border-radius: 20px; corner-shape: var(--sunday-g2-corner, superellipse(2)); }
.lm :deep(.sunday-segmented__item) { font-weight: 450; }
.lm-between p { flex: 1 1 172px; }
.lm-between :deep(.ui-select) { width: min(100%, 180px); }
.lm-rule { border-top: 1px solid var(--lm-edge); margin-top: 6px; padding-top: 20px; }
.lm-stage {
  position: relative; isolation: isolate; overflow: clip;
  display: grid; gap: 22px; align-content: center;
  min-height: 320px; padding: clamp(20px, 4cqi, 38px);
  border-radius: 42px; corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: var(--lm-paper); color: var(--lm-paper-text);
}
.lm-stage p, .lm-stage .lm-kicker { color: color-mix(in srgb, var(--lm-paper-text) 76%, transparent); }
.lm-stage--work { min-height: 345px; }
.lm-stage > :not(.lm-ink-layer) { position: relative; z-index: 1; min-width: 0; }
.lm-ink-layer { position: absolute; z-index: 0; inset: 0; background: var(--lm-tint); clip-path: inset(0 calc(100% - var(--lm-fill, 0%)) 0 0); transition: clip-path 420ms cubic-bezier(.22,.61,.36,1); pointer-events: none; }
.lm-stage--unknown .lm-ink-layer { background: linear-gradient(105deg, transparent 0%, var(--lm-tint) 50%, transparent 100%); clip-path: none; width: 80%; opacity: .48; animation: lm-ink-drift 5.4s ease-in-out infinite alternate; }
.lm-stage--paused .lm-ink-layer { animation-play-state: paused; }
@keyframes lm-ink-drift { from { transform: translateX(-75%); } to { transform: translateX(100%); } }
.lm-hero { display: grid; min-width: 0; align-items: center; }
.lm-heading { width: 100%; min-width: 0; }
.lm-heading h2 { font-size: clamp(30px, 5.3cqi, 56px); font-weight: 520; line-height: 1.12; letter-spacing: -.04em; margin: 10px 0 11px; overflow-wrap: anywhere; }
.lm-heading h2.lm-long { font-size: clamp(23px, 3.2cqi, 36px); text-wrap: balance; letter-spacing: -.025em; line-height: 1.18; }
.lm-kicker { letter-spacing: .03em; }
.lm-dot, .lm-meta > span { width: 7px; height: 7px; border-radius: 50%; corner-shape: round; background: var(--green, #459869); }
.lm-meta { gap: 4px 9px; font-size: 13px; }
.lm-meta > span { width: 3px; height: 3px; background: currentColor; opacity: .6; }
.lm-operation-head { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 18px; align-items: end; }
.lm-operation-head h3 { font: 400 clamp(24px, 3.7cqi, 35px)/1.25 SimSun, "Noto Serif CJK SC", serif; margin-bottom: 10px; letter-spacing: 0; }
.lm-operation-head p { font: 400 13px/1.65 "Microsoft YaHei UI", sans-serif; }
.lm-ink-number { font: 400 clamp(39px, 7cqi, 74px)/.94 "Times New Roman", serif; letter-spacing: -.05em; text-align: right; color: var(--lm-paper-text); white-space: nowrap; }
.lm-ink-number small { display: block; font: 400 11px/1.6 "Microsoft YaHei UI", sans-serif; letter-spacing: 0; margin-top: 8px; }
.lm-catalog-ready { font-size: 12px; color: color-mix(in srgb, var(--lm-paper-text) 70%, transparent); }
.lm-chat { justify-self: start; min-height: 42px !important; }
.lm-return .btn--primary { min-height: 42px; }
.lm-operating .btn { font-family: "Microsoft YaHei UI", sans-serif; }
.lm-stage .btn--primary { color: var(--lm-paper); background: var(--lm-paper-accent); border-color: transparent; }
.lm-stage .btn--secondary { color: var(--lm-paper-text); border-color: color-mix(in srgb, var(--lm-paper-text) 28%, transparent); background: transparent; }
.lm-stage .btn--quiet { color: var(--lm-paper-text); }
.lm-stage .lm-rule { border-color: color-mix(in srgb, var(--lm-paper-text) 16%, transparent); }
.lm-stage .lm-file { overflow-wrap: anywhere; }
.lm-error-detail { white-space: pre-wrap; max-height: 12em; overflow: auto; }
.lm-visually-hidden { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
.lm-stage :deep(.download-join) { background: transparent; color: var(--lm-paper-text); border: 0; border-top: 1px solid color-mix(in srgb, var(--lm-paper-text) 16%, transparent); border-radius: 0; padding: 12px 0 0; }
.lm-stage :deep(.download-join__icon) { background: none; }
.lm-stage :deep(.download-join__name) { display: none; }
.lm-dependencies { display: grid; gap: 0; }
.lm-dependency { display: grid; grid-template-columns: minmax(0, 1fr) auto auto; align-items: center; gap: 10px; border-top: 1px solid color-mix(in srgb, var(--lm-paper-text) 16%, transparent); padding: 10px 0; font-size: 12px; }
.lm-dependency-toggle { justify-self: start; }
@media (prefers-reduced-motion: reduce) { .lm-ink-layer { transition: none; } .lm-stage--unknown .lm-ink-layer { animation: none; transform: translateX(10%); } }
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
.lm-switch-hint { margin-right: auto !important; flex: 1 1 auto; text-align: right; }
.lm-saved .lm-line { gap: 14px; border-top: 1px solid var(--lm-edge); padding: 12px 0; }
.lm-saved h3 { font-size: 18px; }
.lm-saved h3 small { color: var(--lm-sub); font-size: 12px; font-weight: 400; }
.lm-saved .lm-search-input { width: min(175px, 45%); }
.lm-running { color: var(--green, #459869); }
.lm-copy { flex: 1 1 120px; min-width: 0; }

@container (max-width: 800px) {
  .lm-layout { grid-template-columns: minmax(0, 1fr); grid-template-areas: 'work' 'library' 'device'; gap: 22px; }
  .lm-aside { border: 0; padding-left: 0; gap: 18px; }
  .lm-device { gap: 12px; padding-top: 18px; border-top: 1px solid var(--lm-edge); }
  .lm-tools { padding-top: 18px; }
  .lm-work { gap: 16px; }
  .lm-heading { width: 100%; }
  .lm-meta { font-size: 12px; gap: 3px 7px; }
}
@container (max-width: 405px) {
  .lm-work > .sunday-segmented { justify-self: stretch; width: 100%; }
  .lm-work > .sunday-segmented :deep(.sunday-segmented__item) { flex: 1 1 auto; padding-inline: 6px; font-size: 11px; }
  .lm-stage { min-height: 260px; padding: 20px; border-radius: 30px; }
  .lm-operation-head { grid-template-columns: minmax(0,1fr); }
  .lm-ink-number { text-align: left; }
  .lm-dependency { grid-template-columns: minmax(0,1fr) auto; }
  .lm-dependency > span:last-child { grid-column: 1 / -1; }
  .lm-meta { font-size: 11px; gap: 3px 5px; }
  .lm-between .btn--primary { flex: 1 1 auto; }
  .lm-rule { margin: 0; padding-top: 14px; }
}
</style>
