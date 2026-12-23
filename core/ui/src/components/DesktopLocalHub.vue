<script lang="ts">
export interface HubModel {
  id: string; name: string; repo: string; quant: string; purpose: 'chat' | 'code' | 'light'; ticket: string
  bytes: number; downloadBytes: number; engineBytes: number; diskNeedBytes: number
  backend: 'vulkan' | 'cpu'; context: number; threads: number; temperature: number; gpuLayers: string
  contextNative?: number; contextMax?: number; contextOptions?: number[]; memoryWarning?: string
  vramNeedMiB: number; ramNeedMiB: number; available: boolean; cached: boolean
  reason: '' | 'conflict' | 'memory' | 'unknown' | 'disk' | 'engine_disk'
}
</script>

<script setup lang="ts">
// (只验证所选版本的公开元数据；一键操作严格绑定显示的下载量与配置。)
import { computed, nextTick, onUnmounted, ref, useId, watch } from 'vue'
import { Check, ChevronDown, Cloud, CloudOff, Download, LoaderCircle, Power, RefreshCw, SlidersHorizontal, Sparkles } from 'lucide-vue-next'
import { splitNative } from '@/split/native'
import { t } from '@/i18n/index'
import SundaySwitch from '@/components/SundaySwitch.vue'

const props = defineProps<{
  items: HubModel[]
  preview?: boolean
  disabled?: boolean
  preferred?: string
  mirrored?: boolean
  error?: string
}>()
const emit = defineEmits<{
  deploy: [item: HubModel, mirror: boolean, context: number]
  refresh: []
}>()
type Purpose = 'fit' | 'all' | HubModel['purpose']
type Connection = 'checking' | 'online' | 'offline' | 'denied' | 'mismatch' | 'limited'
const filter = ref<Purpose>('fit')
const initial = props.items.find(x => x.id === props.preferred)
if (!props.items.some(x => x.available) || (initial && !initial.available)) filter.value = 'all'
const hero = ref<HTMLElement>()
const selected = ref(initial?.id || '')
const context = ref('0')
const chosenContext = computed(() => Number(context.value) || pick.value?.context || 0)
const ctx = (n: number) => n % 1024 === 0 ? (n / 1024) + 'K' : n.toLocaleString() + ' token'
const mirror = ref(!!props.mirrored)
const expanded = ref(false)
const allRows = ref(!!initial)
const connection = ref<Connection>('checking')
const ink = useId()
const labels = computed(() => ({
  fit: t('适合本机'), chat: t('通用'), code: t('编程'), light: t('轻量'), all: t('全部'),
}))
const filters: Purpose[] = ['fit', 'chat', 'code', 'light', 'all']
const matches = (item: HubModel, kind: Purpose) => kind === 'all' || (item.available && (kind === 'fit' || item.purpose === kind))
const items = computed(() => props.items.filter(x => matches(x, filter.value)))
const pick = computed(() => items.value.find(x => selected.value === x.id) || items.value[0])
const recommended = computed(() => pick.value?.available && chosenContext.value >= 32768 &&
  !pick.value.memoryWarning && !Number(context.value) && pick.value.id === items.value[0]?.id)
watch(() => pick.value?.id, () => { context.value = '0' })
const probeText = computed(() => ({
  checking: t('正在连接'), online: t('版本已核对'), offline: t('未连接'),
  limited: t('请求受限'), denied: t('无法访问'), mismatch: t('版本不符'),
})[connection.value])
const reason = computed(() => ({
  conflict: t('已有同名文件或目录异常，请更改文件夹。'),
  memory: t('可用内存或系统提交额度不足，请先关闭闲置应用。'),
  unknown: t('无法读取内存余量，请刷新后重新检查。'),
  disk: t('模型磁盘空间不足，请更改文件夹。'),
  engine_disk: t('运行组件或临时目录所在磁盘空间不足。'),
  '': '',
})[pick.value?.reason ?? ''])
const blocked = computed(() => !pick.value?.available || (!pick.value.cached && ['denied', 'mismatch', 'limited'].includes(connection.value)))
const size = (n: number) => n >= 1e9 ? (n / 1e9).toFixed(1) + ' GB' : Math.ceil(n / 1e6) + ' MB'
const memory = (mib: number) => (mib / 1024).toFixed(1) + ' GiB'
const visible = computed(() => filter.value === 'all' || allRows.value ? items.value : items.value.slice(0, 4))
function select(id: string) {
  selected.value = id
  void nextTick(() => hero.value?.scrollIntoView?.({ block: 'nearest' }))
}
function choose(kind: Purpose) {
  filter.value = kind
  selected.value = ''
  allRows.value = false
}
watch(() => props.items, () => {
  if (!items.value.length && props.items.length) choose(props.items.some(x => x.available) ? 'fit' : 'all')
})
let seq = 0
async function probe() {
  const current = ++seq
  if (props.preview || !pick.value) return
  connection.value = 'checking'
  try {
    const result = await splitNative<{ hubStatus: Connection }>('native_local_models', {
      action: 'hub_status', model: pick.value.id, mirror: mirror.value,
    })
    if (current === seq) connection.value = result.hubStatus || 'offline'
  } catch {
    if (current === seq) connection.value = 'offline'
  }
}
watch([() => pick.value?.id, mirror], probe, { immediate: true })
onUnmounted(() => { seq++ })
</script>

<template>
  <section class="hub" data-hub :aria-label="t('智能推荐')">
    <div class="hub-row hub-source">
      <div class="hub-inline" data-hub-connection role="status">
        <Cloud v-if="connection === 'online' || preview" :size="16" aria-hidden="true" />
        <LoaderCircle v-else-if="connection === 'checking'" :size="15" class="sunday-spin" aria-hidden="true" />
        <CloudOff v-else :size="16" aria-hidden="true" />
        <span>{{ mirror ? 'hf-mirror.com' : 'Hugging Face' }}</span>
        <span v-if="pick && !preview" class="hub-muted">{{ probeText }}</span>
        <button v-if="pick && !preview" class="hub-retry" type="button" :aria-label="t('重新连接')" :disabled="disabled || connection === 'checking'" @click="probe">
          <RefreshCw :size="13" />
        </button>
      </div>
      <SundaySwitch v-model="mirror" data-hub-mirror size="sm" :disabled="preview || disabled" :label="t('使用 hf-mirror.com 镜像')">
        {{ mirror ? t('使用镜像') : t('使用 hf-mirror.com 镜像') }}
      </SundaySwitch>
    </div>
    <template v-if="pick">
      <header ref="hero" class="hub-hero" :class="'hub-hero--' + pick.purpose">
        <svg class="hub-art" viewBox="0 0 290 210" aria-hidden="true">
          <defs>
            <linearGradient :id="ink" x1="0" y1="0" x2="1" y2="1">
              <stop stop-color="var(--hub-a)" /><stop offset=".53" stop-color="var(--hub-b)" />
              <stop offset="1" stop-color="var(--hub-c)" />
            </linearGradient>
          </defs>
          <g :stroke="'url(#' + ink + ')'" fill="none" stroke-width="1.25">
            <path v-for="i in 42" :key="i" d="M 54,108 C 54,39 151,15 191,69 S 214,173 144,166 S 54,151 54,108 Z"
              :transform="'rotate(' + (i * 4.15 - 56) + ' 142 108) translate(' + i * .45 + ' 0) scale(' + (.71 + i * .008) + ')'"/>
          </g>
        </svg>
        <div class="hub-caption">
          <div class="hub-inline hub-kicker"><Sparkles v-if="recommended" :size="14" />
            {{ recommended ? t('本机推荐') : labels[pick.purpose] }} · {{ pick.quant }}
          </div>
          <h2>{{ pick.name }}</h2>
          <span class="hub-engine">{{ !Number(context) ? (pick.backend === 'vulkan' ? 'GPU · Vulkan' : 'CPU') + ' · ' : '' }}{{ ctx(chosenContext) }} {{ t('上下文') }}</span>
          <button type="button" data-hub-start class="btn btn--primary" :disabled="disabled || preview || blocked"
            @click="emit('deploy', pick, mirror, Number(context))">
            <Download v-if="pick.downloadBytes" :size="15" aria-hidden="true" /><Power v-else :size="15" aria-hidden="true" />
            {{ !pick.available ? t('暂不适合') : pick.downloadBytes ? t('下载并启动') + ' · ' + size(pick.downloadBytes) : t('启动') }}
          </button>
        </div>
      </header>
      <p v-if="error" role="alert" class="hub-row">
        {{ error }}<button type="button" class="btn btn--quiet" :disabled="disabled" @click="emit('refresh')">{{ t('刷新') }}</button>
      </p>
      <p v-else-if="reason" role="alert">{{ reason }}</p>
      <p v-else-if="!pick.cached && ['offline', 'limited', 'denied', 'mismatch'].includes(connection)" class="hub-note">
        {{ mirror ? t('当前显示本地清单，可切回 Hugging Face 重试。') : t('当前显示本地清单，可切换到 hf-mirror.com 重试。') }}
      </p>
      <label v-if="pick.contextOptions?.length" class="hub-context hub-inline">
        <span>{{ t('分配上下文') }}</span>
        <select v-model="context" data-hub-context :disabled="disabled">
          <option value="0">{{ t('自动') }} · {{ ctx(pick.context) }}</option>
          <option v-for="n in pick.contextOptions" :key="n" :value="String(n)">{{ ctx(n) }}</option>
        </select>
      </label>
      <p v-if="pick.contextNative">
        {{ t('原生') }} {{ ctx(pick.contextNative) }}
        <template v-if="pick.contextMax && pick.contextMax > pick.contextNative"> · {{ t('可扩展至') }} {{ ctx(pick.contextMax) }}</template>
      </p>
      <p v-if="chosenContext < 32768">{{ t('上下文较短，不推荐用于 Agent；仍可手动使用。') }}</p>
      <p v-if="Number(context)">{{ t('手选长度将重新估算运行资源；长上下文可能改用 CPU。') }}</p>
      <p v-else-if="pick.memoryWarning">{{ t('当前可用内存低于预计需要；仍可尝试启动。') }}</p>
      <div v-if="!Number(context)" class="hub-stats" data-hub-estimates>
        <div>{{ t('模型大小') }}<strong>{{ size(pick.bytes) }}</strong></div>
        <div>{{ t('预计显存') }}<strong>{{ pick.vramNeedMiB ? memory(pick.vramNeedMiB) : t('不使用') }}</strong></div>
        <div>{{ t('预计内存') }}<strong>{{ memory(pick.ramNeedMiB) }}</strong></div>
        <button type="button" class="hub-tune" :aria-expanded="expanded" @click="expanded = !expanded">
          <SlidersHorizontal :size="14" />{{ t('参数') }}<ChevronDown :size="13" />
        </button>
      </div>
      <div v-if="expanded" class="hub-details">
        <p>{{ t('线程') }} {{ pick.threads }} · {{ t('温度') }} {{ pick.temperature }} · GPU {{ t('层数') }} {{ pick.gpuLayers === 'auto' ? t('自动') : '0' }}</p>
        <p>{{ pick.repo }} · Apache 2.0 · SHA-256</p>
        <p>{{ pick.cached ? t('本机已有文件，启动前重新校验。') : t('按固定版本下载。实际占用与驱动和输入长度有关。') }}</p>
        <p v-if="pick.backend === 'vulkan'">{{ t('内存按完整权重留量，另为驱动保留至少 1 GiB 显存。') }}</p>
        <p v-if="pick.engineBytes">{{ t('含运行组件') }} · GitHub · {{ size(pick.engineBytes) }}</p>
        <p v-if="pick.diskNeedBytes">{{ t('预计新增磁盘占用') }} · {{ size(pick.diskNeedBytes) }}</p>
      </div>
    </template>
    <p v-else-if="!preview" role="alert">{{ t('目录不可用，请重新选择。') }}</p>
    <nav v-if="items.length" class="hub-filters" :aria-label="t('筛选模型')">
      <button v-for="kind in filters" :key="kind" type="button" :data-hub-filter="kind"
        :disabled="disabled || !props.items.some(x => matches(x, kind))"
        :aria-pressed="filter === kind" @click="choose(kind)">{{ labels[kind] }}</button>
    </nav>
    <div v-if="items.length" class="hub-list">
      <button v-for="item in visible" :key="item.id" type="button" :data-hub-item="item.id"
        :aria-pressed="pick?.id === item.id" :disabled="disabled" @click="select(item.id)">
        <span class="hub-pin"><Check v-if="pick?.id === item.id" :size="14" /></span>
        <span>{{ item.name }}</span>
        <span class="hub-muted">{{ item.quant }}</span>
        <span class="hub-muted">{{ !item.available ? t('暂不适合') : item.cached ? t('本机已有') : size(item.bytes) }}</span>
      </button>
      <button v-if="visible.length < items.length" type="button" class="hub-more" data-hub-more @click="allRows = true">
        {{ t('查看更多') }}<ChevronDown :size="13" />
      </button>
    </div>
  </section>
</template>

<style scoped>
.hub {
  container-type: inline-size; display: grid; gap: 14px;
  grid-template-columns: minmax(0, 1fr); min-width: 0;
}
.hub :where(button:not(.btn)) { font: inherit; color: inherit; cursor: pointer; appearance: none; background: none; border: 0; }
.hub button:disabled { opacity: .47; cursor: default; }
.hub button:focus-visible { outline: 2px solid currentColor; outline-offset: 2px; }
.hub p, .hub h2 { margin: 0; }
.hub p, .hub-muted, .hub-source :deep(.sunday-switch__label) { color: var(--lm-sub); font-size: 12px; }
.hub p[role=alert] { color: var(--red, #ba4234); }
.hub-row, .hub-inline, .hub-filters, .hub-tune, .hub-retry { display: flex; align-items: center; gap: 7px; }
.hub-row, .hub-inline, .hub-filters { flex-wrap: wrap; }
.hub-row { justify-content: space-between; }
.hub-context { justify-content: space-between; color: var(--lm-ink); font-size: 13px; }
.hub-context select { font: inherit; color: inherit; background: var(--lm-card, transparent); padding: 5px 8px; border: 1px solid var(--lm-edge); border-radius: 8px; }
.hub-retry { width: 26px; height: 26px; justify-content: center; border-radius: 50%; corner-shape: round; }
.hub-hero {
  --hub-a: #9266f6; --hub-b: #4a79ef; --hub-c: #30b9ad;
  position: relative; overflow: clip; display: flex; align-items: center; isolation: isolate;
  padding: 22px clamp(20px, 5cqi, 32px); min-height: 196px; border-radius: 22px; corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: linear-gradient(113deg, color-mix(in srgb, var(--hub-a) 14%, transparent),
    color-mix(in srgb, var(--hub-b) 9%, transparent) 65%, color-mix(in srgb, var(--hub-c) 15%, transparent));
}
.hub-hero--code { --hub-a: #4782ef; --hub-b: #079383; --hub-c: #77bd76; }
.hub-hero--light { --hub-a: #c25f94; --hub-b: #e7825d; --hub-c: #edb538; }
.hub-art { position: absolute; z-index: -1; width: 56%; right: -4%; top: 50%; transform: translateY(-50%); }
.hub-caption { display: grid; justify-items: start; width: 66%; }
.hub-kicker, .hub-engine { font-size: 12px; color: var(--lm-sub); }
.hub h2 { font-size: clamp(22px, 6.4cqi, 39px); font-weight: 560; line-height: 1.2; letter-spacing: -.035em; margin: 5px 0; }
.hub .btn { font-size: 13px; border-radius: 99px; corner-shape: var(--sunday-g2-corner, superellipse(2)); gap: 7px; padding-inline: 15px; min-height: 34px; }
.hub .btn--primary { margin-top: 17px; }
.hub-stats { display: grid; align-items: center; grid-template-columns: repeat(3, minmax(0, 1fr)) auto; gap: 10px; padding: 3px 3px; }
.hub-stats div { color: var(--lm-sub); font-size: 12px; }
.hub-stats strong { font-size: 15px; display: block; font-weight: 500; color: var(--lm-ink); margin-top: 2px; }
.hub .hub-tune { color: var(--lm-sub); padding: 6px 10px; border-radius: 99px; corner-shape: var(--sunday-g2-corner, superellipse(2)); font-size: 12px; }
.hub-tune[aria-expanded=true] svg:last-child { transform: rotate(180deg); }
.hub-details { display: grid; gap: 5px; padding: 0 3px 2px; }
.hub-filters { border-top: 1px solid var(--lm-edge); padding-top: 14px; gap: 3px; }
.hub-filters button { padding: 5px 11px; font-size: 12px; color: var(--lm-sub); border-radius: 99px; corner-shape: var(--sunday-g2-corner, superellipse(2)); }
.hub .hub-filters [aria-pressed=true] { color: var(--lm-ink); background: color-mix(in srgb, var(--lm-ink) 10%, transparent); }
.hub-list { display: grid; min-width: 0; gap: 2px; }
.hub-list button { display: grid; grid-template-columns: 18px minmax(0, 1.65fr) minmax(58px, .8fr) auto; align-items: center;
  text-align: left; gap: 8px; padding: 9px 13px; min-height: 40px; border-radius: 13px; corner-shape: var(--sunday-g2-corner, superellipse(2)); font-weight: 400; }
.hub-pin { display: grid; place-items: center; }
.hub .hub-list [aria-pressed=true] { background: color-mix(in srgb, var(--lm-b) 10%, transparent); }
.hub .hub-list .hub-more { display: flex; justify-content: center; font-size: 12px; color: var(--lm-sub); }
.hub button:not(.btn):not(:disabled):hover { background: color-mix(in srgb, var(--lm-ink) 7%, transparent); }
@container (max-width: 416px) {
  .hub-hero { padding: 18px; min-height: 176px; border-radius: 17px; corner-shape: var(--sunday-g2-corner, superellipse(2)); }
  .hub-caption { width: 78%; }
  .hub-art { width: 46%; right: -9%; top: 42%; }
  .hub-filters { gap: 1px; }
  .hub-filters button { padding-inline: 7px; }
  .hub-stats { gap: 6px; }
  .hub-stats strong { font-size: 13px; }
  .hub .hub-tune { gap: 3px; padding-inline: 4px; }
  .hub-tune svg:first-child { display: none; }
  .hub-list button { padding: 8px 6px; gap: 4px; grid-template-columns: 15px minmax(0, 1.55fr) minmax(55px,.75fr) auto; font-size: 12px; }
  .hub .btn { font-size: 12px; }
}
</style>
