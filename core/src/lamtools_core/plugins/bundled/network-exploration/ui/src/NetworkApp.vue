<script setup>
// user:“你应当设计的是一个高级、简洁、现代的网络工具界面”+(独立、克制的网络控制台：数据行优先，不做卡片堆)。
// user:“设置里面什么叫留空以保持默认目录？目录这种属于是必要信息吧 为什么要藏起来”+(凡是有默认值的地方都直接写出来)。
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import {
  Gauge, Zap, Globe,
  Network,
  Home,
  Download,
  Activity,
  Settings2,
  RefreshCw,
  X,
} from "lucide-vue-next";
import { useNetwork, bytes } from "./session.mjs";
import { t } from "../../../../../../../ui/src/i18n/index.ts";
import HomeView from "./HomeView.vue";
import TransferView from "./TransferView.vue";
import InterconnectView from "./InterconnectView.vue";
import DiagnoseView from "./DiagnoseView.vue";
import DashboardView from "./DashboardView.vue";
import ProxyView from "./ProxyView.vue";
import ProxyWorkspaceView from "./ProxyWorkspaceView.vue";
import SettingsView from "./SettingsView.vue";
const props = defineProps({ context: { type: Object, required: true } });
const downloadFocus = ref(null);
function focusDownload(event) { downloadFocus.value = event.detail || null; }
const s = useNetwork(props.context),
  report = ref(null);
const items = [
  { id: "overview", title: "概览", icon: Home, component: HomeView },
  { id: "proxy", title: "代理", icon: Globe, component: ProxyView },
  { id: "acceleration", title: "加速", icon: Zap, component: DashboardView },
  { id: "transfer", title: "下载", icon: Download, component: TransferView },
  { id: "devices", title: "互联", icon: Network, component: InterconnectView },
  { id: "diagnose", title: "诊断", icon: Activity, component: DiagnoseView },
];
const settingsItem = { id: "settings", title: "设置", icon: Settings2, component: SettingsView };
const navItems = items;
const SECTIONS = [
  { id: "network", title: "网络与 DNS" },
  { id: "connections", title: "连接" },
  { id: "security", title: "防护" },
  { id: "advanced", title: "高级与记录" },
];
const documentPageId = props.context.pageId;
const directPageId = ["transfer", "devices", "diagnose", "acceleration", "proxy", "network-dns", "connections", "security", "advanced"].includes(documentPageId)
  ? documentPageId
  : null;
const PAGE_STORAGE = "easynet:page";
const section = ref("network");
const SECTION_ALIASES = {
  "network-dns": "network",
  network: "network",
  connections: "connections",
  traffic: "connections",
  security: "security",
  advanced: "advanced",
  settings: "network",
};
function requestedPage() {
  try {
    const value = sessionStorage.getItem(PAGE_STORAGE);
    sessionStorage.removeItem(PAGE_STORAGE);
    if (!value) return "overview";
    if (value === "home") return "overview";
    if (SECTION_ALIASES[value]) {
      section.value = SECTION_ALIASES[value];
      return "settings";
    }
    return items.some((item) => item.id === value) ? value : "overview";
  } catch {
    return "overview";
  }
}
const page = ref(directPageId ? "overview" : requestedPage());
function target(id) {
  if (items.some((item) => item.id === id)) return { page: id };
  if (id === "home") return { page: "overview" };
  if (SECTION_ALIASES[id]) return { page: "settings", section: SECTION_ALIASES[id] };
  return { page: "overview" };
}
function show(id) {
  if (directPageId) {
    // Cross-links open the corresponding workspace tab; no second internal navigation rail.
    props.context.openPage?.(id === "network" ? "network-dns" : id);
    return;
  }
  const next = target(id);
  page.value = next.page;
  if (next.section) section.value = next.section;
  s.notice = "";
  s.error = "";
}
function openSettings(id) {
  if (id === "proxy" || id === "acceleration") return show(id);
  page.value = "settings";
  if (id) section.value = SECTION_ALIASES[id] || id;
}
function quickPage(event) {
  if (directPageId) return;
  const id = event.detail?.page;
  if (typeof id === "string" && id) show(id);
}
const directSection = directPageId === "network-dns" ? "network" : directPageId;
const current = computed(() => {
  if (directPageId) {
    const item = items.find((entry) => entry.id === directPageId);
    const setting = SECTIONS.find((entry) => entry.id === directSection);
    const title = directPageId === "diagnose" ? "网络检查" : directPageId === "proxy" ? "代理"
      : item?.title || setting?.title;
    return { ...(item || settingsItem), title: t(title || settingsItem.title) };
  }
  return page.value === "settings" ? settingsItem : items.find((item) => item.id === page.value) || items[0];
});
const descriptions = {
  overview: "查看当前线路，管理代理和下载。",
  proxy: "为使用代理的连接选择订阅和节点。",
  acceleration: "管理应用内线路和 Windows 代理。",
  devices: "查看局域网设备和可用服务。",
  diagnose: "逐步检查域名解析、连接和网站响应。",
  network: "查看网络信息和 DNS，测试域名匹配。",
  connections: "查看应用正在使用的连接。",
  security: "管理应用的联网权限与限速。",
  advanced: "管理定时检查，查看操作记录。",
};
const description = computed(() => descriptions[directSection || (page.value === "settings" ? section.value : page.value)]);
function diagnostic(value) {
  if (directPageId) {
    show("diagnose");
    return;
  }
  report.value = value;
  page.value = "diagnose";
}
// user:“实时速率和累计流量必须区分”+(顶栏只放会变的三个数，累计与口径留在概览里说明)。
const liveDown = computed(() => Number(s.state?.traffic?.download || 0));
const liveUp = computed(() => Number(s.state?.traffic?.upload || 0));
const liveDelay = computed(() => {
  const node = s.proxy?.proxies?.[s.proxy?.proxies?.Auto?.now] || null;
  return Number(node?.history?.at(-1)?.delay || 0);
});
onMounted(() => {
  window.addEventListener("sunday:network-plugin-page", quickPage);
  if (directPageId === "transfer") window.addEventListener("sunday:download-focus", focusDownload);
});
onBeforeUnmount(() => {
  window.removeEventListener("sunday:network-plugin-page", quickPage);
  window.removeEventListener("sunday:download-focus", focusDownload);
});
</script>
<template>
  <ProxyWorkspaceView v-if="directPageId === 'proxy'" :session="s" />
  <div v-else class="nx-app nx2" :class="{ 'nx2--direct': directPageId, 'nx2--downloads': directPageId === 'transfer' }" :data-easynet-page="directPageId || 'network'" :aria-busy="Boolean(s.busy)">
    <aside v-if="!directPageId" class="nx2-rail">
      <div class="nx2-brand" title="EasyNet"><Gauge :size="19" :stroke-width="1.8" /><span>EasyNet</span></div>
      <nav aria-label="网络工具">
        <button
          v-for="item in navItems"
          :key="item.id"
          class="nx2-rail-item"
          :class="{ 'is-active': page === item.id }"
          :data-page="item.id"
          :aria-current="page === item.id ? 'page' : undefined"
          :aria-label="item.title"
          :title="item.title"
          @click="show(item.id)"
        >
          <component :is="item.icon" :size="18" :stroke-width="1.7" /><span>{{ item.title }}</span>
        </button>
      </nav>
      <button
        class="nx2-rail-item nx2-rail-settings"
        :class="{ 'is-active': page === 'settings' }"
        data-settings
        :aria-current="page === 'settings' ? 'page' : undefined"
        aria-label="设置" title="设置"
        @click="openSettings()"
      >
        <Settings2 :size="18" :stroke-width="1.7" /><span>设置</span>
      </button>
    </aside>

    <div class="nx2-main">
      <h1 v-if="directPageId === 'transfer'" class="download-sr-only">{{ current.title }}</h1>
      <header v-if="directPageId !== 'transfer'" class="nx2-top">
        <div class="en-heading">
          <h1>{{ current.title }}</h1>
          <p v-if="description">{{ t(description) }}</p>
        </div>
        <div class="nx2-top-live" aria-label="实时网络数据">
          <span>↓ <b>{{ bytes(liveDown) }}/s</b></span>
          <span>↑ <b>{{ bytes(liveUp) }}/s</b></span>
          <span v-if="liveDelay">线路 <b>{{ liveDelay }} ms</b></span>
          <button
            class="nx2-icon"
            :disabled="Boolean(s.busy)"
            aria-label="刷新网络状态"
            title="刷新"
            @click="s.refresh()"
          >
            <RefreshCw :size="14" />
          </button>
        </div>
      </header>

      <p v-if="s.connectionError" class="nx2-banner nx2-banner--error" role="alert">
        与服务断开，正在重试。<button class="nx2-link" @click="s.refresh()">立即重试</button>
      </p>
      <p v-else-if="s.error || s.notice" class="nx2-banner" :class="{ 'nx2-banner--error': s.error }" :role="s.error ? 'alert' : 'status'">
        {{ s.error || s.notice }}
        <button class="nx2-icon" aria-label="关闭提示" @click="(s.error = ''), (s.notice = '')"><X :size="13" /></button>
      </p>

      <main class="nx2-body">
        <Transition v-if="s.state" name="nx-page" mode="out-in">
          <component
            :is="current.component"
            :key="page"
            :session="s"
            :report="report"
            :section="directSection || section"
            :sections="SECTIONS"
            :standalone="Boolean(directPageId)"
            v-bind="directPageId === 'transfer' ? { focus: downloadFocus } : {}"
            @navigate="show"
            @diagnostic="diagnostic"
            @settings="openSettings"
            @section="section = $event"
          />
        </Transition>
        <div v-else class="nx2-loading" aria-live="polite">
            <p>正在读取网络状态…</p>
            <button v-if="s.connectionError" class="nx2-link" @click="s.refresh()">重新连接</button>
        </div>
      </main>
    </div>
  </div>
</template>
