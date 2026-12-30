<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import { Activity, ChevronLeft, ChevronRight, Check, Download, ExternalLink, MessageSquareMore, Network, Pause, Play, Power, Settings } from 'lucide-vue-next'
import { services, type TrayServices } from './bridge'
import { traySections, type TrayAction, type TrayData, type TrayLayout, type TraySection, type TrayTheme } from './model'

const props = defineProps<{ services?: TrayServices }>()
const host = props.services ?? services
const data = shallowRef<TrayData | null>(null)
const theme = ref<TrayTheme>()
const section = ref<TraySection | null>(null)
const geometry = shallowRef<TrayLayout>()
const error = ref('')
const busy = ref('')
const primary = ref<HTMLElement>()
const secondary = ref<HTMLElement>()
const root = ref<HTMLElement>()
const focused = ref(false)
const icons = { sessions: MessageSquareMore, proxy: Network, downloads: Download }
const realtime = computed(() => busy.value === 'realtime' ? (data.value?.realtime === 'active' ? '关闭中' : '开启中') : ({ idle: '未开启', active: '已开启', starting: '开启中', stopping: '关闭中', unavailable: '—', error: '未开启' }[data.value?.realtime ?? 'unavailable']))
const values = computed(() => ({
  sessions: data.value ? String(data.value.sessions.length) : '—',
  proxy: data.value?.proxy ? (data.value.proxy.running ? data.value.proxy.node || '已连接' : '未连接') : '—',
  downloads: data.value?.downloads ? String(data.value.downloads.length) : '—',
}))
const submenuStyle = computed(() => {
  const g = geometry.value
  return g ? { left: g.secondaryX + 'px', top: g.secondaryY + 'px', width: g.secondaryWidth + 'px', maxHeight: Math.min(g.maxHeight, 310) + 'px' } : undefined
})
const mainStyle = computed(() => {
  const g = geometry.value
  return g ? { left: g.primaryX + 'px', top: g.primaryY + 'px', width: g.primaryWidth + 'px' } : undefined
})
const back = computed(() => Boolean(section.value && geometry.value?.side === 'inside'))
let stop: (() => void) | undefined
let lastDpr = typeof window !== 'undefined' ? window.devicePixelRatio : 1
function onResize() {
  if (window.devicePixelRatio === lastDpr) return
  lastDpr = window.devicePixelRatio
  if (visible) void relayout().catch(() => undefined)
}
let mounted = true, visible = false, requestInFlight = false
let refreshTimer: ReturnType<typeof setInterval> | undefined
let hoverTimer: ReturnType<typeof setTimeout> | undefined
let generation = 0, layoutRevision = 0, dataRevision = 0

function focusRows(panel: HTMLElement | undefined): HTMLElement[] {
  return [...(panel?.querySelectorAll<HTMLElement>('button:not([disabled])') || [])]
}
async function relayout() {
  const revision = ++layoutRevision
  await nextTick()
  const row = section.value && primary.value?.querySelector<HTMLElement>('[data-section="' + section.value + '"]')
  const height = section.value && secondary.value ? Math.min(secondary.value.scrollHeight, 310) : 0
  const plan = await host.layout(row ? row.offsetTop : null, height || 0)
  if (revision === layoutRevision && mounted) geometry.value = plan
}

async function refresh() {
  if (!visible || busy.value || requestInFlight) return
  requestInFlight = true
  const version = generation
  const revision = dataRevision
  const current = section.value
  try {
    const result = await host.request(current)
    if (mounted && version === generation && revision === dataRevision && visible && current === section.value) {
      data.value = result.data
      theme.value = result.data.theme
      error.value = ''
      if (current) void relayout().catch(() => undefined)
    }
  } catch {
    if (version === generation && visible && !data.value) error.value = '内容暂未就绪'
  } finally {
    requestInFlight = false
    if (visible && mounted && (current !== section.value || version !== generation)) void refresh()
  }
}

async function submenu(target: TraySection | null, keyboard = false) {
  if (hoverTimer) clearTimeout(hoverTimer)
  const previous = section.value
  section.value = target
  if (!target) geometry.value = undefined
  if (target !== previous) {
    await relayout().catch(() => undefined)
    if (!visible || target !== section.value) return
    void refresh()
  }
  if (!keyboard) return
  await nextTick()
  if (target) focusRows(secondary.value)[0]?.focus()
  else if (previous) primary.value?.querySelector<HTMLElement>('[data-section="' + previous + '"]')?.focus()
}

function hover(target: TraySection | null) {
  if (hoverTimer) clearTimeout(hoverTimer)
  if (focused.value || target === section.value) return
  hoverTimer = setTimeout(() => void submenu(target), target ? 125 : 140)
}
function cancelHover() { if (hoverTimer) clearTimeout(hoverTimer) }
function onKey(event: KeyboardEvent) {
  focused.value = true
  cancelHover()
  const target = event.target as HTMLElement
  const inside = Boolean(secondary.value?.contains(target))
  const toMenu = geometry.value?.side === 'left' ? 'ArrowLeft' : 'ArrowRight'
  const toRoot = toMenu === 'ArrowLeft' ? 'ArrowRight' : 'ArrowLeft'
  const selected = target.dataset?.section as TraySection | undefined
  if (event.key === 'Escape' || (inside && event.key === toRoot)) {
    event.preventDefault()
    if (section.value) void submenu(null, true)
    else void host.close()
  } else if (!inside && selected && (event.key === toMenu || event.key === 'Enter' || event.key === ' ')) {
    event.preventDefault(); void submenu(selected, true)
  } else if (['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) {
    event.preventDefault()
    const items = focusRows(inside ? secondary.value : primary.value)
    const i = items.indexOf(target)
    const j = event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1
      : i < 0 ? (event.key === 'ArrowDown' ? 0 : items.length - 1)
      : (i + items.length + (event.key === 'ArrowDown' ? 1 : -1)) % items.length
    items[j]?.focus()
  }
}
async function act(action: TrayAction) {
  if (busy.value) return
  ++dataRevision
  busy.value = action.type
  error.value = ''
  const version = generation
  try {
    const result = await host.request(section.value, action)
    if (version !== generation || !visible) return
    if (result.reveal) await host.reveal()
    else {
      data.value = { ...result.data,
        proxy: action.type === 'realtime' ? data.value?.proxy || null : result.data.proxy,
        downloads: action.type === 'realtime' ? data.value?.downloads || null : result.data.downloads,
      }
      theme.value = result.data.theme
    }
  } catch {
    if (version === generation) error.value = '操作未完成，请重试'
  } finally { busy.value = '' }
}
function open() { void host.reveal() }
function quit() { void host.quit() }
function visibility(want: boolean) {
  ++generation
  visible = want
  if (refreshTimer) clearInterval(refreshTimer)
  cancelHover()
  section.value = null
  geometry.value = undefined
  focused.value = false
  if (want) {
    error.value = ''
    void nextTick(() => {
      root.value?.focus({ preventScroll: true })
      void relayout().catch(() => undefined)
    })
    void refresh()
    refreshTimer = setInterval(refresh, 1200)
  }
}
onMounted(async () => {
  const unlisten = await host.onVisibility(visibility, value => { theme.value = value })
  if (!mounted) { unlisten(); return }
  stop = unlisten
  window.addEventListener('resize', onResize)
  const initial = await host.painted()
  if (initial) theme.value = initial
  if (props.services) visibility(true)
})
onBeforeUnmount(() => {
  mounted = false
  stop?.()
  window.removeEventListener('resize', onResize)
  ++generation
  if (refreshTimer) clearInterval(refreshTimer)
  cancelHover()
})
</script>

<template>
  <div ref="root" class="tray-root" :class="{ 'tray-preview': props.services }" :data-theme="theme" tabindex="-1"
    @keydown="onKey" @pointermove="focused = false" @contextmenu.prevent>
    <section ref="primary" class="tray-surface tray-main" :style="mainStyle" :class="{ 'tray-offstage': back }" aria-label="托盘菜单">
      <button type="button" class="tray-row" @pointerenter="hover(null)" @click="open">
        <ExternalLink class="tray-icon" aria-hidden="true" /><span>打开</span><ChevronRight class="tray-tail-icon" aria-hidden="true" />
      </button>
      <button type="button" class="tray-row" :aria-pressed="data?.realtime === 'active'" :aria-busy="busy === 'realtime'" @pointerenter="hover(null)" @click="act({ type: 'realtime' })">
        <Activity class="tray-icon" aria-hidden="true" /><span>实时模式</span><span class="tray-value">{{ realtime }}</span>
      </button>
      <template v-for="item in traySections" :key="item.id">
        <div v-if="item.id === 'proxy'" class="tray-rule" aria-hidden="true"></div>
        <button type="button" class="tray-row" :data-section="item.id" :aria-expanded="section === item.id" :aria-controls="section === item.id ? 'tray-submenu' : undefined"
          @pointerenter="hover(item.id)" @click="submenu(item.id, true)">
          <component :is="icons[item.id]" class="tray-icon" aria-hidden="true" /><span>{{ item.title }}</span><span class="tray-value">{{ values[item.id] }}</span>
        </button>
      </template>
      <div class="tray-rule" aria-hidden="true"></div>
      <div class="tray-footer">
        <button type="button" class="tray-row" @pointerenter="hover(null)" @click="act({ type: 'settings' })"><Settings class="tray-icon" aria-hidden="true" /><span>设置</span></button>
        <button type="button" class="tray-row" @pointerenter="hover(null)" @click="quit"><Power class="tray-icon" aria-hidden="true" /><span>退出</span></button>
      </div>
    </section>
    <section v-if="section" id="tray-submenu" ref="secondary" class="tray-surface tray-sub"
      :class="{ 'tray-awaiting-layout': !geometry }" :style="submenuStyle" :aria-label="traySections.find(item => item.id === section)?.title" @pointerenter="cancelHover">
      <button v-if="back" type="button" class="tray-secondary-row" @click="submenu(null, true)"><ChevronLeft class="tray-tail-icon" aria-hidden="true" />返回</button>
      <template v-if="section === 'sessions'">
        <div v-if="!data?.sessions.length" class="tray-empty">{{ data ? '暂无正在运行的会话' : '正在读取会话…' }}</div>
        <div v-else class="tray-sub-scroll">
          <button v-for="session in data.sessions" :key="session.id" type="button" class="tray-secondary-row" :title="session.title" @click="act({ type: 'session', id: session.id })">
            <span class="tray-live-dot" aria-label="运行中"></span><span class="tray-ellipsis">{{ session.title }}</span><ChevronRight class="tray-tail-icon" aria-hidden="true" />
          </button>
        </div>
        <div class="tray-rule" aria-hidden="true"></div>
        <button type="button" class="tray-secondary-row tray-manage" @click="act({ type: 'all-sessions' })">查看全部<ChevronRight class="tray-tail-icon" aria-hidden="true" /></button>
      </template>
      <template v-else-if="section === 'proxy'">
        <button type="button" class="tray-secondary-row tray-proxy-toggle" role="switch" :aria-checked="data?.proxy?.running ?? false" :aria-disabled="!data?.proxy || !!busy"
          @click="data?.proxy && act({ type: 'proxy', enabled: !data.proxy.running })">
          <span>代理</span><span class="tray-switch" :data-on="data?.proxy?.running" aria-hidden="true"></span>
        </button>
        <div class="tray-rule" aria-hidden="true"></div>
        <div v-if="!data?.proxy?.nodes.length" class="tray-empty">{{ data?.proxy ? (data.proxy.running ? '暂无可切换的节点' : '代理未连接') : data ? '暂时无法读取代理' : '正在读取代理…' }}</div>
        <div v-else class="tray-sub-scroll">
          <button v-for="node in data.proxy.nodes" :key="node.name" type="button" class="tray-secondary-row tray-node" :aria-pressed="node.selected" :title="node.name" @click="act({ type: 'node', group: data!.proxy!.group, name: node.name })">
            <Check v-if="node.selected" class="tray-tail-icon" aria-hidden="true" /><span v-else aria-hidden="true"></span>
            <span class="tray-ellipsis">{{ node.name }}</span><span class="tray-value">{{ node.delay === null ? '—' : node.delay + ' ms' }}</span>
          </button>
        </div>
        <div class="tray-rule" aria-hidden="true"></div>
        <button type="button" class="tray-secondary-row tray-manage" @click="act({ type: 'manage-proxy' })">代理管理<ChevronRight class="tray-tail-icon" aria-hidden="true" /></button>
      </template>
      <template v-else>
        <div v-if="!data?.downloads?.length" class="tray-empty">{{ data?.downloads ? '暂无进行中的下载' : data ? '暂时无法读取下载' : '正在读取下载…' }}</div>
        <div v-else class="tray-sub-scroll">
          <div v-for="job in data.downloads" :key="job.gid" class="tray-download">
            <div class="tray-download-copy">
              <div><span class="tray-ellipsis" :title="job.name">{{ job.name }}</span><span class="tray-value">{{ job.percent === null ? '—' : job.percent + '%' }}</span></div>
              <progress :aria-label="job.name" max="100" :value="job.percent ?? undefined"></progress>
            </div>
            <button type="button" class="tray-mini" :aria-label="(job.status === 'paused' ? '继续 ' : '暂停 ') + job.name"
              @click="act({ type: 'download', gid: job.gid, action: job.status === 'paused' ? 'resume' : 'pause' })">
              <Play v-if="job.status === 'paused'" class="tray-tail-icon" aria-hidden="true" /><Pause v-else class="tray-tail-icon" aria-hidden="true" />
            </button>
          </div>
        </div>
        <div class="tray-rule" aria-hidden="true"></div>
        <button type="button" class="tray-secondary-row tray-manage" @click="act({ type: 'manage-downloads' })">管理下载<ChevronRight class="tray-tail-icon" aria-hidden="true" /></button>
      </template>
    </section>
    <p v-if="error" class="tray-error" role="status" :style="{ left: (geometry?.primaryX ?? 10) + 8 + 'px', top: (geometry?.primaryY ?? 10) + 167 + 'px' }">{{ error }}</p>
  </div>
</template>

<style src="./tray-menu.css" scoped></style>
