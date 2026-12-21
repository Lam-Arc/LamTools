<script setup>
import { computed, ref, useId, watch } from 'vue'
import { Activity, ArrowDown, ArrowLeftRight, ArrowUp, ChevronRight, Component, Download, Globe, Laptop, Layers, MapPin, Network, Power, RefreshCw, Rss, Settings, Wifi, Zap, Check, X } from 'lucide-vue-next'
import { t, uiLanguage } from '../../../../../../../ui/src/i18n/index.ts'
import UiSelect from '../../../../../../../ui/src/components/UiSelect.vue'
import ImportProfile from './ImportProfile.vue'
import { bytes, nodeLabel } from './session.mjs'
import { buildWave, latencyStrength, localAddress, namedRegion, nodeDelay, readProxyTraffic, routeView, selectorGroups, traceNode } from './proxyPresentation.mjs'
import { jp, sg, hk, us } from './proxy-flags/flags.mjs'

const props = defineProps({ session: { type: Object, required: true } })
const emit = defineEmits(['navigate'])
const modes = [
  { id: 'rule', label: '规则', icon: Layers, description: '按规则分流访问流量（推荐）' },
  { id: 'global', label: '全局', icon: Globe, description: '送入 Easy Net 的连接统一使用全局线路。' },
  { id: 'direct', label: '直连', icon: ArrowLeftRight, description: '送入 Easy Net 的连接直接访问，不经订阅节点。' },
]
const regions = [
  { id: 'all', title: '全部' }, { id: 'asia', title: '亚洲' }, { id: 'america', title: '美洲' },
]
const icons = Object.fromEntries(Object.entries({ jp, sg, hk, us }).map(([country, svg]) => [country, 'data:image/svg+xml,' + encodeURIComponent(svg)]))
const opening = ref(false), subscriptionsOpen = ref(false), groupName = ref(''), region = ref('all'), query = ref('')
const checkedDelays = ref(Object.create(null))
const samples = ref([])
const gradient = 'proxy-speed-' + useId().replace(/[^a-z0-9_-]/gi, '')
const status = computed(() => props.session.state?.proxy)
const saved = computed(() => !!status.value?.config_saved)
const running = computed(() => !!status.value?.running)
const connecting = computed(() => ['proxy.start', 'proxy.stop'].includes(props.session.busy))
const healthy = computed(() => running.value && status.value?.healthy !== false)
const table = computed(() => props.session.proxy?.proxies || {})
const mode = computed(() => props.session.proxy?.mode || null)
const groups = computed(() => selectorGroups(table.value, mode.value))
const groupOptions = computed(() => groups.value.map(([name]) => ({ value: name, label: name })))
const selectedGroup = computed(() => groups.value.find(([name]) => name === groupName.value)?.[1])
watch([groups, mode], ([entries, nextMode], [, priorMode] = []) => {
  if (priorMode !== undefined && priorMode !== nextMode && entries.length) groupName.value = entries[0][0]
  else if (!entries.some(([name]) => name === groupName.value)) groupName.value = entries[0]?.[0] || ''
}, { immediate: true })
watch(groupName, () => { region.value = 'all'; query.value = '' })
const subscriptions = computed(() => props.session.state?.subscriptions || [])
const activeSubscription = computed(() => subscriptions.value.find(row => row.active) || null)
const showSmallSearch = computed(() => !!query.value || (selectedGroup.value?.all?.length || 0) > 8)
const local = computed(() => localAddress(props.session.interfaces))
const route = computed(() => routeView({ running: healthy.value, mode: mode.value, proxies: table.value, selectedGroup: groupName.value }))
const flagFor = name => icons[namedRegion(name).flag] || null
const routeFlag = computed(() => route.value.type === 'node' ? flagFor(route.value.name) : null)
function displayNode(name) { return name === 'DIRECT' || name === 'REJECT' ? t(nodeLabel(name)) : name }
const routeName = computed(() => {
  if (route.value.name) return displayNode(route.value.name)
  return t(route.value.type === 'pending' ? '正在读取节点…' : '未连接')
})
const routeSub = computed(() => route.value.type === 'node' ? t('出口 IP 未检测') :
  t(({ direct: '不经过订阅节点', blocked: '此选中线路会阻止连接', pending: '等待代理返回线路信息' })[route.value.type] || '开启代理后加载线路'))
const delay = computed(() => route.value.type === 'node' ? nodeDelay(table.value, route.value.name, checkedDelays.value) : null)
const traffic = computed(() => healthy.value ? readProxyTraffic(status.value) : null)
const wave = computed(() => buildWave(samples.value))
watch([() => props.session.state, running, () => status.value?.started_at], ([snapshot, on, started], [oldSnapshot, wasOn, oldStarted] = []) => {
  if (!on) { samples.value = []; checkedDelays.value = Object.create(null); return }
  if (!wasOn || oldStarted !== started) samples.value = []
  // Each entry is one existing backend status reply. No interpolation across unavailable sampling.
  if (snapshot !== oldSnapshot) samples.value = [...samples.value, readProxyTraffic(snapshot?.proxy)?.down ?? null].slice(-30)
}, { immediate: true })
const rows = computed(() => (selectedGroup.value?.all || []).map(name => {
  const end = traceNode(table.value, name)
  const area = namedRegion(end || name)
  return { name, end: end && end !== name ? end : null, ...area, icon: icons[area.flag] || null, delay: nodeDelay(table.value, name, checkedDelays.value) }
}).filter(row => (region.value === 'all' || row.region === region.value) &&
  (!query.value.trim() || (row.name + ' ' + (row.end || '')).toLowerCase().includes(query.value.trim().toLowerCase()))))
function localTime(value) {
  if (!value) return ''
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return ''
  return new Intl.DateTimeFormat(uiLanguage.value, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }).format(parsed)
}
const subscriptionUpdated = computed(() => localTime(activeSubscription.value?.saved_at))
const speed = value => value == null ? '—' : bytes(value) + '/s'
function signalHint(value) { return value == null ? t('未测速') : t('按延迟估算，第 {level} 档', { level: latencyStrength(value) }) }
async function testNode(name) {
  const result = await props.session.run('proxy.delay', { name })
  if (result?.delay != null) checkedDelays.value = { ...checkedDelays.value, [name]: result.delay }
}
async function optimize() {
  const result = await props.session.optimizeNode(groupName.value)
  if (!result) return
  const measured = Object.fromEntries((result.candidates || []).filter(row => Number(row.delay) > 0).map(row => [row.name, row.delay]))
  checkedDelays.value = { ...checkedDelays.value, ...measured }
}
async function setSubscription(row) {
  const result = await props.session.run('proxy.subscriptions', { action: 'activate', id: row.id })
  if (result && !result.cancelled) {
    subscriptionsOpen.value = false
    checkedDelays.value = Object.create(null)
    samples.value = []
    await props.session.loadProxy()
  }
}
async function removeSubscription(row) {
  await props.session.run('proxy.subscriptions', { action: 'remove', id: row.id })
}
</script>

<template>
  <div class="nx-app proxy-workspace" data-easynet-page="proxy" data-easynet-section="proxy" :aria-busy="Boolean(session.busy)">
    <aside class="px-rail">
      <div class="px-brand"><Component :size="32" :stroke-width="1.8" fill="currentColor" aria-hidden="true" /><b>Sunday</b></div>
      <div class="px-app-mark">
        <span class="px-app-icon"><Wifi :size="31" :stroke-width="2.25" aria-hidden="true" /></span>
        <div><b>Easy Net</b><small>{{ t('网络代理管理') }}</small></div>
      </div>
      <nav class="px-nav" :aria-label="t('Easy Net 导航')">
        <button type="button" aria-current="page"><Network :size="25" aria-hidden="true" /><span>{{ t('代理') }}</span></button>
        <button type="button" data-proxy-go="transfer" @click="emit('navigate', 'transfer')"><Download :size="25" aria-hidden="true" /><span>{{ t('下载') }}</span></button>
        <button type="button" data-proxy-go="network-dns" :title="t('网络与 DNS')" @click="emit('navigate', 'network-dns')"><Settings :size="26" aria-hidden="true" /><span>{{ t('设置') }}</span></button>
      </nav>
    </aside>

    <main class="px-main">
      <header class="px-header">
        <div><h1>{{ t('代理') }}</h1><p>{{ t('连接由你掌控') }}</p></div>
        <button class="px-power" type="button" data-proxy-switch role="switch" :aria-checked="running" :aria-label="t('代理连接')"
          :class="{ 'is-connected': healthy }" :disabled="!saved || Boolean(session.busy) || Boolean(session.connectionError)"
          :title="t('仅控制 Easy Net 本地代理，不会自动修改 Windows 系统代理。')" @click="session.toggleProxy()">
          <Power :size="34" :stroke-width="2.2" aria-hidden="true" />
          <b>{{ t(connecting ? '切换中…' : healthy ? '已连接' : running ? '代理未就绪' : '未连接') }}</b>
        </button>
      </header>
      <p v-if="session.connectionError || session.error || session.notice" class="px-message" :role="session.connectionError || session.error ? 'alert' : 'status'">
        {{ session.connectionError ? t('与服务断开，正在重试。') : session.error || session.notice }}
        <button v-if="session.connectionError" type="button" class="px-text" @click="session.refresh()">{{ t('立即重试') }}</button>
        <button v-else type="button" class="px-icon-action" :aria-label="t('关闭提示')" @click="(session.error = ''), (session.notice = '')"><X :size="17" /></button>
      </p>

      <section class="px-card px-path" :aria-label="t('代理连接路径')">
        <div class="px-flow" :data-route-kind="route.type">
          <div class="px-node px-node--client">
            <Laptop :size="43" :stroke-width="1.55" aria-hidden="true" />
            <div><strong>{{ t('本机') }}</strong><small dir="auto" data-proxy-local-address>{{ local || t(session.interfacesReady ? '暂无地址' : '正在读取…') }}</small></div>
          </div>
          <span class="px-dotted" aria-hidden="true"><i v-for="i in 6" :key="i"></i><ChevronRight :size="20" :stroke-width="3" /></span>
          <div class="px-node px-node--out" :class="{ 'is-active': route.type === 'node' }">
            <img v-if="routeFlag" :src="routeFlag" class="px-path-flag" alt="" />
            <Network v-else :size="38" :stroke-width="1.7" aria-hidden="true" />
            <div><strong :title="routeName" data-proxy-route-name>{{ routeName }}</strong><small data-proxy-route-sub>{{ routeSub }}</small></div>
          </div>
          <span class="px-dotted" aria-hidden="true"><i v-for="i in 6" :key="i"></i><ChevronRight :size="20" :stroke-width="3" /></span>
          <div class="px-node px-node--internet">
            <Globe :size="43" :stroke-width="1.65" aria-hidden="true" />
            <strong>Internet</strong>
          </div>
        </div>
        <div class="px-path-footer">
          <div class="px-wave">
            <svg v-if="wave" viewBox="0 0 640 42" preserveAspectRatio="none" role="img" :aria-label="t('代理下载速度波形')" data-proxy-wave>
              <defs><linearGradient :id="gradient" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#6b44ff" stop-opacity=".23"/><stop offset="1" stop-color="#6b44ff" stop-opacity=".02"/></linearGradient></defs>
              <template v-for="segment in wave" :key="segment.d">
                <path :d="segment.area" :fill="'url(#' + gradient + ')'" />
                <path :d="segment.d" stroke="#7253f3" stroke-width="1" vector-effect="non-scaling-stroke" fill="none" />
              </template>
            </svg>
            <span v-else class="px-wave-empty"><Activity :size="17" aria-hidden="true" />{{ t(healthy ? '正在收集代理流量…' : '代理未连接，未采样') }}</span>
          </div>
          <div class="px-rates" :aria-label="t('实时代理流量')">
            <span><ArrowDown :size="22" aria-hidden="true" /><b data-proxy-down>{{ speed(traffic?.down) }}</b></span>
            <span><ArrowUp :size="22" aria-hidden="true" /><b data-proxy-up>{{ speed(traffic?.up) }}</b></span>
          </div>
        </div>
      </section>

      <dl class="px-card px-metrics">
        <div><MapPin :size="27" aria-hidden="true" /><div><dt>{{ t('公网出口位置') }}</dt><dd :title="t('节点名称不是公网出口位置')">{{ t('未检测') }}</dd></div></div>
        <div><Zap :size="26" aria-hidden="true" /><div><dt>{{ t('延迟') }}</dt><dd data-proxy-current-delay :class="{ 'px-green': delay && delay <= 90 }">{{ delay == null ? '—' : delay + ' ms' }}</dd></div></div>
        <div><ArrowDown :size="26" aria-hidden="true" /><div><dt>{{ t('下载（实时）') }}</dt><dd>{{ speed(traffic?.down) }}</dd></div></div>
        <div><ArrowUp :size="26" aria-hidden="true" /><div><dt>{{ t('上传（实时）') }}</dt><dd>{{ speed(traffic?.up) }}</dd></div></div>
      </dl>

      <div class="px-lower">
        <section class="px-card px-node-list">
          <header class="px-nodes-heading"><h2>{{ t('节点选择') }}</h2>
            <div class="px-filters" role="group" :aria-label="t('按节点名称中的地区筛选')">
              <button v-for="item in regions" :key="item.id" type="button" :data-proxy-region="item.id" :aria-pressed="region === item.id" @click="region = item.id">{{ t(item.title) }}</button>
            </div>
          </header>
          <div v-if="showSmallSearch" class="px-node-controls">
            <input v-model="query" type="search" :placeholder="t('搜索线路')" :aria-label="t('搜索线路')" @keydown.esc.prevent.stop="query = ''" />
          </div>
          <div class="px-node-head">
            <div class="px-node-column">
              <span>{{ t('节点') }}</span>
              <UiSelect v-if="groups.length > 1" class="px-group-inline" :model-value="groupName" :options="groupOptions" data-proxy-group :aria-label="t('线路分组')" :menu-min-width="135" @update:model-value="groupName = $event" />
            </div>
            <span>{{ t('延迟') }}</span><span>{{ t('信号') }}</span>
            <button v-if="selectedGroup?.all?.length" type="button" class="px-icon-action" data-optimize :title="t(session.busy === 'proxy.optimize' ? '测速中…' : '选择最快')" :aria-label="t('选择最快')" :disabled="Boolean(session.busy)" @click="optimize"><Zap :size="18" /></button>
          </div>

          <div class="px-node-rows">
            <div v-for="row in rows" :key="row.name" class="px-choice-row" :class="{ 'is-selected': selectedGroup?.now === row.name }">
              <button class="px-choice" type="button" :data-node="row.name" :aria-pressed="selectedGroup?.now === row.name"
                :disabled="!healthy || Boolean(session.busy)" @click="session.selectNode(groupName, row.name)">
                <span class="px-choice-label">
                  <span class="px-radio"></span>
                  <img v-if="row.icon" class="px-flag" :src="row.icon" alt="" />
                  <span v-else class="px-flag px-flag--unknown"><Globe :size="15" aria-hidden="true" /></span>
                  <span class="px-node-title" :title="row.end ? row.name + ' → ' + row.end : row.name">
                    <strong>{{ displayNode(row.name) }}</strong><small v-if="row.end">{{ displayNode(row.end) }}</small>
                  </span>
                </span>
                <span class="px-delay" :class="{ 'px-green': row.delay && row.delay <= 90 }">{{ row.delay == null ? t('未测速') : row.delay + ' ms' }}</span>
                <span class="px-signal" :title="signalHint(row.delay)" :aria-label="signalHint(row.delay)"><i v-for="level in 4" :key="level" :class="{ 'is-filled': level <= latencyStrength(row.delay) }"></i></span>
                <span class="px-check"><Check v-if="selectedGroup?.now === row.name" :size="25" :stroke-width="2.1" aria-hidden="true" /></span>
              </button>
              <button type="button" class="px-icon-action px-test-delay" :class="{ 'px-test-delay--selected': selectedGroup?.now === row.name }" :aria-label="t('测试 {node} 的延迟', {node:row.name})"
                :title="t('测速')" :disabled="Boolean(session.busy)" @click="testNode(row.name)"><RefreshCw :size="16" /></button>
            </div>
            <p v-if="!rows.length" class="px-empty" role="status">{{ t(!session.state ? '正在读取网络状态…' :
                !running ? '开启代理后加载线路' : !healthy ? '代理未就绪' : region !== 'all' || query ? '没有匹配的线路' : '当前分组没有可选线路') }}</p>
          </div>
        </section>

        <div class="px-side">
          <section class="px-card px-mode">
            <h2>{{ t('路由模式') }}</h2>
            <div class="px-modes" data-proxy-mode role="group" :aria-label="t('代理模式')">
              <button v-for="item in modes" :key="item.id" type="button" :data-proxy-route-mode="item.id"
                :disabled="!healthy || Boolean(session.busy)" :aria-pressed="mode === item.id" @click="session.setMode(item.id)">
                <component :is="item.icon" :size="27" :stroke-width="1.75" aria-hidden="true" />{{ t(item.label) }}
              </button>
            </div>
            <p>{{ t(modes.find(item => item.id === mode)?.description || '开启代理后可切换路由模式。') }}</p>
          </section>
          <section class="px-card px-subscriptions" data-proxy-subscription>
            <header><Rss :size="27" aria-hidden="true" /><h2>{{ t('订阅管理') }}</h2></header>
            <div class="px-subscription-current">
              <div>
                <div class="px-subscription-label"><strong>{{ t('我的订阅') }}</strong>
                  <small v-if="activeSubscription" data-active-subscription :title="activeSubscription.host">{{ activeSubscription.host }}</small>
                </div>
                <small v-if="subscriptionUpdated">{{ t('更新于 {time}', { time: subscriptionUpdated }) }}</small>
                <small v-else-if="saved">{{ t('本地导入的配置') }}</small>
                <small v-else>{{ t('还没有订阅') }}</small>
              </div>
              <div class="px-sub-actions">
                <button v-if="subscriptions.length" class="px-text" type="button" :aria-expanded="subscriptionsOpen" @click="subscriptionsOpen = !subscriptionsOpen">{{ t('切换') }}</button>
                <button type="button" class="px-outline" data-proxy-import :aria-expanded="opening" :disabled="Boolean(session.busy)" @click="opening = !opening">
                  <RefreshCw :size="24" :stroke-width="1.8" aria-hidden="true" />{{ t(saved ? '更新' : '添加订阅') }}
                </button>
              </div>
            </div>
            <ul v-if="subscriptionsOpen" class="px-sub-list">
              <li v-for="row in subscriptions" :key="row.id">
                <b>{{ row.host }}</b><small v-if="row.saved_at">{{ localTime(row.saved_at) }}</small><span v-if="row.active">{{ t('当前') }}</span>
                <button v-else class="px-text" type="button" :disabled="Boolean(session.busy)" @click="setSubscription(row)">{{ t('切换') }}</button>
                <button class="px-text" type="button" :disabled="Boolean(session.busy)" @click="removeSubscription(row)">{{ t('删除') }}</button>
              </li>
            </ul>
            <ImportProfile v-if="opening" :session="session" @close="opening = false; checkedDelays = Object.create(null)" />
          </section>
        </div>
      </div>
    </main>
  </div>
</template>
