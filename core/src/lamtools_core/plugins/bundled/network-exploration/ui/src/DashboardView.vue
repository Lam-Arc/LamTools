<script setup>
// user:“整个 easynet 与其相关界面重新设计”+(加速页也改成状态行 + 事实行，不再用大字卡和大标题)。
import { computed } from "vue";
import { Power, ChevronRight } from "lucide-vue-next";
import SundaySwitch from "../../../../../../../ui/src/components/SundaySwitch.vue";
import SpeedChart from "./SpeedChart.vue";
import { dateLabel, proxyIsHealthy } from "./session.mjs";
const props = defineProps({ session: Object });
const emit = defineEmits(["navigate", "diagnostic"]);
const active = computed(() => Boolean(props.session.accelerated));
// user:“尤其是代理、加速和下载的关系”+(仅允许恢复当前仍由 EasyNet 管理的代理，外部代理保留。)
const canRestore = computed(() => props.session.systemAccelerated &&
  props.session.ownedProxy?.request?.server === props.session.systemProxy?.server);
const systemActionReady = computed(() => active.value && props.session.systemProxyReady &&
  (canRestore.value || (!props.session.systemProxy?.enabled && !props.session.ownedProxy)));
const proxyHealthy = computed(() => !props.session.connectionError && proxyIsHealthy(props.session.state?.proxy));
const automaticRoute = computed(() => ({
  accelerator: "本机加速", proxy: "订阅代理", system: "系统代理", general: "通用代理", direct: "直接连接",
})[props.session.state?.routes?.automatic] || "由系统选择");
const resources = computed(() => {
  const kind = props.session.state?.routes?.distribution?.kind;
  if (kind === "accelerator") return "本机加速";
  if (kind === "proxy") return "订阅代理";
  return ({ direct: "直接连接", system: "系统代理", general: "通用代理" })[kind] || "按通用设置自动选择";
});
const events = computed(() => [...(props.session.state?.events || [])].reverse().slice(0, 4));
async function oneClick() {
  await props.session.toggleAcceleration();
}
</script>
<template>
  <div class="nx2-page" data-easynet-section="acceleration">
    <!-- user:“按照这个思路，其他页面也一样处理一下”+(加速就是开没开：和首页同一个开关、同一种形状，不在这里换成另一种控件)。 -->
    <section class="nx2-station nx-accel-control" data-acceleration-station>
      <div class="nx2-station-top">
        <span class="nx2-station-icon" :class="{ 'is-on': active }"><Power :size="18" :stroke-width="1.8" /></span>
        <span class="nx2-station-title">应用内加速<small class="nx2-row-hint">{{ active ? "已开启" : "未开启" }}</small></span>
        <SundaySwitch
          data-acceleration
          label="本机加速"
          :model-value="active"
          :disabled="Boolean(session.busy) || session.systemAccelerated"
          @update:model-value="oneClick"
        />
      </div>
      <p class="nx2-station-state">自动下载和支持的资源会优先使用本机加速。指定直连或代理的任务保持原选择。</p>
    </section>
    <section class="en-path" aria-label="加速线路">
      <div><span>自动下载</span><strong>{{ automaticRoute }}</strong></div>
      <div><span>加速连接失败时</span><strong>{{ active && proxyHealthy ? "代理已就绪，按任务回退" : "订阅代理未作为备用" }}</strong></div>
      <button class="en-link" @click="emit('navigate', 'proxy')">管理代理<ChevronRight :size="15" /></button>
    </section>
    <section class="nx2-group">
      <header class="nx2-group-head"><h2>资源下载</h2></header>
      <div class="nx2-row nx2-row--cols">
        <span class="nx2-row-label">语音包与更新</span>
        <span class="nx2-row-value">{{ resources }}</span>
        <span class="nx2-row-hint">通用设置中的代理和例外优先。自动线路不可用时可回退直连。</span>
      </div>
    </section>
    <section class="nx2-station">
      <div class="nx2-station-top">
        <span class="nx2-station-title">Windows 系统代理</span>
        <button class="btn en-action btn--secondary" data-system-scope :disabled="Boolean(session.busy) || !systemActionReady" @click="session.toggleSystemAcceleration()">
          {{ canRestore ? "恢复原设置" : "用于 Windows" }}
        </button>
      </div>
      <p class="nx2-station-state">{{ !session.systemProxyReady ? "无法读取系统设置" : canRestore ? "系统正在使用加速。请先恢复原设置，再关闭应用内加速。" : session.systemProxy?.enabled ? "保留现有系统代理。" : session.ownedProxy ? "系统设置已变化，请在 Windows 中检查代理。" : !active ? "请先开启应用内加速。" : "点击后，遵循系统代理的其他应用也会使用本机端口。" }}</p>
    </section>

    <!-- 网速图自己带标题与数值，外面不再套一层重复标题。 -->
    <SpeedChart :history="session.state?.history || []" :traffic="session.state?.traffic" />

    <section class="nx2-group">
      <header class="nx2-group-head"><h2>最近活动</h2><button class="nx2-link" @click="emit('navigate', 'advanced')">查看记录<ChevronRight :size="12" /></button></header>
      <div v-if="events.length" class="nx2-rows">
        <div v-for="(event, index) in events" :key="index" class="nx2-row">
          <span class="nx2-row-value">{{ event.message }}</span>
          <span class="nx2-row-hint">{{ dateLabel(event.time) }}</span>
        </div>
      </div>
      <p v-else class="nx2-empty-line">还没有事件。</p>
    </section>
  </div>
</template>
