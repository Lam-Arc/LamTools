<script setup>
// user:“目录这种属于是必要信息吧 为什么要藏起来”+(保存位置永远写在新建下载下面，点一次就能改，不再有「留空以保持默认」)。
import { computed, nextTick, reactive, ref, watch } from "vue";
import DownloadJoinReceipt from "../../../../../../../ui/src/components/DownloadJoinReceipt.vue";
import { downloadReceipt } from "../../../../../../../ui/src/transfer/downloadHandoff";
import UiSelect from "../../../../../../../ui/src/components/UiSelect.vue";
import { Download, ArrowDownToLine, File, Pause, Play, X, ChevronDown, ChevronUp, FolderOpen, ShieldCheck, ArrowUp, Settings2, Link, Check, LoaderCircle } from "lucide-vue-next";
import { bytes, rate, taskLabel, proxyIsHealthy } from "./session.mjs";
import SundaySegmented from "../../../../../../../ui/src/components/SundaySegmented.vue";
import { t } from "../../../../../../../ui/src/i18n/index.ts";
// user:“重做这个界面 UI，完全重做”+(文件任务沿用既有 EasyNet 操作，只统一信息层级、控件与组件下载的视觉配方)。
const props = defineProps({ session: Object, focus: Object });
const adding = ref(false), accepted = ref(null), taskList = ref(null);
const focusedTask = computed(() => props.session.tasks.find(task => task.gid === props.focus?.gid));
const tab = ref("active"),
  url = ref(""),
  filename = ref(""),
  hash = ref(""),
  route = ref("auto"),
  advanced = ref(false),
  connections = ref(8),
  speed = ref(0),
  dragging = ref(false),
  expanded = ref(""),
  editingDir = ref(false),
  savingDir = ref(false),
  dirDraft = ref("");
watch([() => props.focus, () => focusedTask.value?.gid], async ([focus, gid]) => {
  if (!focus || !gid) return;
  // The same download row and actions are reused even if the task is already complete.
  tab.value = "all";
  expanded.value = gid;
  await nextTick();
  if (props.focus !== focus) return;
  const row = [...(taskList.value?.querySelectorAll("[data-task]") || [])].find(el => el.dataset.task === gid);
  row?.scrollIntoView?.({ block: "nearest" });
}, { immediate: true, flush: "post" });
const acceptedTask = computed(() => {
  if (!accepted.value) return null;
  const current = props.session.tasks.find(task => task.gid === accepted.value.gid);
  return downloadReceipt(current) || accepted.value;
});
const connectionOptions = [1, 2, 4, 8, 16].map((value) => ({ value: String(value), label: String(value) }));
const speedOptions = computed(() => [
  { value: "0", label: t("不限速") },
  { value: "1048576", label: "1 MB/s" },
  { value: "5242880", label: "5 MB/s" },
  { value: "10485760", label: "10 MB/s" },
]);
const routeOptions = computed(() => [
  { value: "auto", label: t("自动（跟随加速）") },
  { value: "direct", label: t("直接连接") },
  { value: "proxy", label: t("当前代理"), disabled: !proxyIsHealthy(props.session.state?.proxy) },
]);
const pendingLimits = reactive({});
const globalConcurrency = ref("3"),
  globalRetries = ref("5"),
  globalLimit = ref("0"),
  settingsOpen = ref(false),
  savingSettings = ref(false);
const concurrencyOptions = computed(() => [1, 2, 3, 4, 6, 8].map((value) => ({ value: String(value), label: t("{count} 个", { count: value }) })));
const retryOptions = computed(() => [1, 3, 5, 10, 20].map((value) => ({ value: String(value), label: t("{count} 次", { count: value }) })));
const defaultDir = computed(() => props.session.state?.download_default || t("读取中"));
const customDir = computed(() => String(props.session.state?.settings?.download?.directory || ""));
const filterOptions = computed(() => [
  { value: 'active', label: t('待处理 {count}', { count: activeCount.value }) },
  { value: 'complete', label: t('已完成 {count}', { count: completeCount.value }) },
  { value: 'all', label: t('全部') },
]);
const totalSpeed = computed(() => props.session.tasks.reduce((sum, task) => sum + (Number(task.downloadSpeed) || 0), 0));
const rows = computed(() => props.session.tasks.filter((task) =>
  tab.value === "all" || (tab.value === "complete" ? task.status === "complete" : !["complete", "removed"].includes(task.status)),
));
const activeCount = computed(() => props.session.tasks.filter((task) => !["complete", "removed"].includes(task.status)).length);
const completeCount = computed(() => props.session.tasks.filter((task) => task.status === "complete").length);
watch(
  () => props.session.state?.settings?.download,
  (value) => {
    if (!value) return;
    globalConcurrency.value = String(value.concurrency ?? 3);
    globalRetries.value = String(value.max_tries ?? 5);
    globalLimit.value = String(value.bytes_per_second ?? 0);
  },
  { immediate: true, deep: true },
);
function knownTotal(task) {
  return Number(task.totalLength) > 0;
}
function progress(task) {
  return knownTotal(task) ? Math.min(100, Math.floor(100 * Number(task.completedLength || 0) / Number(task.totalLength))) : null;
}
function remaining(task) {
  if (!knownTotal(task) || Number(task.downloadSpeed) <= 0) return "";
  const seconds = (Number(task.totalLength) - Number(task.completedLength || 0)) / Number(task.downloadSpeed);
  if (!Number.isFinite(seconds) || seconds <= 0) return "";
  return seconds < 60 ? t("约 {count} 秒", { count: Math.ceil(seconds) }) : t("约 {count} 分钟", { count: Math.ceil(seconds / 60) });
}
// Per-task speed and queue position are aria2 operations, not pinned HTTP actions.
// Older aria2 rows may have no explicit backend field.
function canTuneTask(task) {
  return task.backend !== "pinned_http" && ["active", "waiting", "paused"].includes(task.status);
}
function limitOptions(task) {
  const current = task.bytes_per_second;
  if (current == null || speedOptions.value.some(({ value }) => value === String(current))) return speedOptions.value;
  return [...speedOptions.value, { value: String(current), label: rate(current) }];
}
// user:“重做这个界面 UI，完全重做”+(沙箱禁用原生form导航；用户点击/Enter显式走原有RPC，不扩大allow-forms权限)。
async function add() {
  if (adding.value || props.session.busy || !url.value.trim()) return;
  const name = filename.value.trim();
  const payload = {
    url: url.value.trim(),
    ...(name ? { filename: name } : {}),
    connections: Number(connections.value),
    route: route.value,
    sha256: hash.value.trim(),
    ...(Number(speed.value) > 0 ? { bytes_per_second: Number(speed.value) } : {}),
    ...(customDir.value ? { directory: defaultDir.value } : {}),
  };
  adding.value = true;
  accepted.value = null;
  try {
    const result = await props.session.run("transfer.add", payload);
    const task = downloadReceipt(result);
    if (!task) return;
    accepted.value = { ...task, filename: task.filename || name || undefined };
    url.value = "";
    filename.value = "";
    hash.value = "";
    await props.session.loadTasks();
  } finally {
    adding.value = false;
  }
}
function dropped(event) {
  dragging.value = false;
  const text = event.dataTransfer?.getData("text/uri-list") || event.dataTransfer?.getData("text/plain") || "";
  const link = text.split(/\r?\n/).map((line) => line.trim()).find(Boolean);
  if (!link || !/^https?:\/\//i.test(link)) {
    props.session.error = "请拖入一个 HTTP 或 HTTPS 下载链接";
    return;
  }
  url.value = link;
  props.session.notice = "链接已填入，点「加入下载」";
}
async function action(task, action) {
  // Pinned HTTP leases resume by their own stable GID; aria2 recovery restores
  // native tasks only and must not gate unrelated pinned downloads.
  if (task.backend !== "pinned_http" && task.status === "recoverable" && action === "resume") {
    const recovered = await props.session.run("transfer.recover", {});
    if (!recovered || recovered.cancelled) return;
  }
  await props.session.run("transfer.action", { gid: task.gid, action });
  await props.session.loadTasks();
}
async function limit(task, value) {
  if (pendingLimits[task.gid] || value === String(task.bytes_per_second)) return;
  pendingLimits[task.gid] = true;
  try {
    await props.session.run("transfer.action", { gid: task.gid, action: "limit", bytes_per_second: Number(value) }, "下载限速已更新");
  } finally {
    delete pendingLimits[task.gid];
  }
}
async function verify(task) {
  const result = await props.session.run("transfer.verify", { gid: task.gid });
  if (!result) return;
  if (result.verified === false) props.session.error = "文件与预期校验值不一致，请核对下载来源";
  else props.session.notice = result.verified === true ? "文件校验通过" : `文件校验值：${result.sha256}`;
}
function openFile(task) {
  const path = task.path || [task.directory, task.filename].filter(Boolean).join("\\");
  if (!path) {
    props.session.error = "还没有文件路径，稍后刷新一次";
    return;
  }
  props.session.openFile(path);
}
function startEditDir() {
  dirDraft.value = customDir.value || defaultDir.value;
  editingDir.value = true;
}
// user:“下载路径连个浏览都没有吗？你真就让用户手输啊？”+(点浏览弹出系统选择框，选完直接填进来)。
async function browseDir() {
  const picked = await props.session.pickDirectory();
  if (picked) dirDraft.value = picked;
}
async function saveDir(value) {
  if (savingDir.value) return;
  savingDir.value = true;
  try {
    const result = await props.session.run("settings.update", {
      revision: props.session.state?.revision,
      settings: { download: { directory: value } },
    }, value ? "保存位置已更新" : "已恢复默认保存位置");
    if (result && !result.cancelled) {
      await props.session.refresh();
      editingDir.value = false;
    }
  } finally {
    savingDir.value = false;
  }
}
async function saveSettings() {
  if (savingSettings.value) return;
  savingSettings.value = true;
  try {
    const result = await props.session.run("settings.update", {
      revision: props.session.state?.revision,
      settings: {
        download: {
          concurrency: Number(globalConcurrency.value),
          max_tries: Number(globalRetries.value),
          bytes_per_second: Number(globalLimit.value),
        },
      },
    }, "下载设置已保存");
    if (result) await props.session.refresh();
  } finally {
    savingSettings.value = false;
  }
}
</script>
<template>
  <section class="download-section download-files" :aria-label="t('文件下载')">
    <header class="download-section__heading">
      <h2>{{ t('文件下载') }}</h2>
      <span class="download-section__hint">{{ t('链接与浏览器文件') }}</span>
      <button type="button" class="btn btn--ghost download-icon-button" :aria-label="t('下载设置')" :title="t('下载设置')" :aria-expanded="settingsOpen" @click="settingsOpen = !settingsOpen"><Settings2 :size="16" /></button>
    </header>
    <section v-if="settingsOpen" class="download-options" data-download-settings>
      <div class="nx2-form-grid">
        <div><span>{{ t('同时下载') }}</span><UiSelect v-model="globalConcurrency" :options="concurrencyOptions" :aria-label="t('同时下载数量')" data-download-concurrency :menu-min-width="110" /></div>
        <div><span>{{ t('失败重试') }}</span><UiSelect v-model="globalRetries" :options="retryOptions" :aria-label="t('失败重试次数')" data-download-retries :menu-min-width="110" /></div>
        <div><span>{{ t('全局限速') }}</span><UiSelect v-model="globalLimit" :options="speedOptions" :aria-label="t('全局下载限速')" data-download-limit :menu-min-width="120" /></div>
        <div class="nx2-form-actions"><button type="button" class="btn btn--secondary" :disabled="savingSettings" @click="saveSettings">{{ t('保存设置') }}</button></div>
      </div>
    </section>
    <form class="download-composer" :class="{ 'is-dragging': dragging }" data-download-drop @submit.prevent="add" @dragover.prevent @dragenter.prevent="dragging = true" @dragleave="dragging = false" @drop.prevent="dropped">
      <div class="download-composer__line">
        <Link :size="16" aria-hidden="true" />
        <input v-model="url" name="url" required @keydown.enter.prevent="add" :placeholder="t('粘贴下载链接，或拖到这里')" :aria-label="t('下载链接')" />
        <button type="button" class="btn btn--primary download-action" :disabled="adding || Boolean(session.busy) || !url.trim()" @click="add"><ArrowDownToLine :size="14" />{{ adding ? t('正在提交…') : t('加入下载') }}</button>
      </div>
      <div class="download-composer__footer">
        <div class="download-destination"><FolderOpen :size="13" aria-hidden="true" /><span>{{ t('保存到') }}</span><b data-download-default :title="defaultDir">{{ defaultDir }}</b><button v-if="!editingDir" type="button" class="btn btn--ghost" data-change-directory @click="startEditDir">{{ t('更改') }}</button></div>
        <button type="button" class="btn btn--ghost" :aria-expanded="advanced" @click="advanced = !advanced">{{ t('更多选项') }}<component :is="advanced ? ChevronUp : ChevronDown" :size="12" /></button>
      </div>
      <div v-if="editingDir" class="nx2-dir-editor download-options">
        <input v-model="dirDraft" class="nx2-input" data-download-directory :aria-label="t('下载默认保存位置')" placeholder="D:\Downloads" />
        <button type="button" class="btn btn--secondary" data-browse-directory @click="browseDir">{{ t('浏览…') }}</button>
        <button type="button" class="btn btn--primary" :disabled="savingDir" @click="saveDir(dirDraft.trim())">{{ t('保存') }}</button>
        <button type="button" class="btn btn--ghost" :disabled="savingDir" @click="editingDir = false">{{ t('取消') }}</button>
        <button v-if="customDir" type="button" class="btn btn--ghost" :disabled="savingDir" @click="saveDir('')">{{ t('恢复默认') }}</button>
      </div>
      <div v-if="advanced" class="nx2-form-grid download-options">
        <label><span>{{ t('文件名') }}</span><input v-model="filename" class="nx2-input" @keydown.enter.prevent="add" :placeholder="t('自动使用链接中的文件名')" /></label>
        <div><span>{{ t('并行数量') }}</span><UiSelect :model-value="String(connections)" :options="connectionOptions" :aria-label="t('并行数量')" data-transfer-connections :menu-min-width="100" @update:model-value="connections = Number($event)" /></div>
        <div><span>{{ t('本次限速') }}</span><UiSelect :model-value="String(speed)" :options="speedOptions" :aria-label="t('下载限速')" data-transfer-speed :menu-min-width="120" @update:model-value="speed = Number($event)" /></div>
        <label><span>{{ t('SHA-256（可选）') }}</span><input v-model="hash" class="nx2-input" @keydown.enter.prevent="add" :placeholder="t('下载完成后自动校验')" /></label>
        <div><span>{{ t('线路') }}</span><UiSelect v-model="route" :options="routeOptions" :aria-label="t('下载线路')" data-transfer-route :menu-min-width="180" /></div>
      </div>
    </form>
    <div class="download-file-toolbar">
      <SundaySegmented v-model="tab" :options="filterOptions" :label="t('筛选文件下载')" />
      <span class="download-throughput"><ArrowDownToLine :size="13" aria-hidden="true" />{{ rate(totalSpeed) }}<span>{{ t('总速度') }}</span></span>
    </div>
    <DownloadJoinReceipt v-if="acceptedTask" :key="acceptedTask.gid" :task="acceptedTask" />
    <div ref="taskList" class="download-list">
      <article v-for="task in rows" :key="task.gid" class="download-row" :data-task="task.gid" :data-stage="task.status" :class="{ 'download-row--focused': focusedTask?.gid === task.gid }" :title="task.status === 'complete' ? t('双击打开文件') : ''" @dblclick="task.status === 'complete' && openFile(task)">
        <span class="download-row__icon"><File :size="19" :stroke-width="1.65" aria-hidden="true" /></span>
        <div class="download-row__body">
          <div class="download-row__title"><strong :title="task.filename">{{ task.filename || t('未命名下载') }}</strong><span v-if="task.source === 'browser'" class="download-row__version">{{ t('浏览器') }}</span></div>
          <div class="download-row__meta">
            <span class="download-state" :class="{ 'is-error': task.status === 'error' }"><Check v-if="task.status === 'complete'" :size="12" aria-hidden="true" /><Pause v-else-if="task.status === 'paused'" :size="12" aria-hidden="true" /><LoaderCircle v-else-if="task.status === 'active'" :size="12" class="download-spin" aria-hidden="true" />{{ t(taskLabel(task.status)) }}</span>
            <span>{{ bytes(task.completedLength) }}<template v-if="knownTotal(task)"> / {{ bytes(task.totalLength) }}</template><template v-else-if="!['complete','removed'].includes(task.status)"> · {{ t('总量未知') }}</template></span>
            <span v-if="task.status === 'active' && Number(task.downloadSpeed) > 0">{{ rate(task.downloadSpeed) }}<template v-if="remaining(task)"> · {{ remaining(task) }}</template></span>
            <span v-else-if="task.status === 'active' && !Number(task.completedLength)">{{ t('尚未收到数据') }}</span>
          </div>
          <div v-if="!['complete', 'removed', 'error'].includes(task.status) && (knownTotal(task) || task.status === 'active')" class="download-row__progress">
            <progress class="download-progress" :value="knownTotal(task) ? Math.min(Number(task.completedLength || 0), Number(task.totalLength)) : undefined" :max="knownTotal(task) ? Number(task.totalLength) : 1" :aria-label="task.filename || t('文件下载')" />
            <span v-if="progress(task) !== null">{{ progress(task) }}%</span>
          </div>
          <p v-if="task.status === 'error'" data-task-error class="download-error" role="alert">{{ task.errorText || t('下载失败，请检查链接或稍后重试') }}</p>
          <p v-if="task.status === 'complete'" class="download-row__path" :title="task.directory">{{ task.directory || defaultDir }}</p>
        </div>
        <div class="download-row__actions">
          <button v-if="task.status === 'active' || task.status === 'waiting'" class="btn btn--secondary download-icon-button" :aria-label="t('暂停下载')" :title="t('暂停下载')" data-task-action="pause" :disabled="Boolean(session.busy)" @click="action(task, 'pause')"><Pause :size="15" /></button>
          <button v-else-if="['paused', 'recoverable'].includes(task.status)" class="btn btn--secondary download-icon-button" :aria-label="t('继续下载')" :title="t('继续下载')" data-task-action="resume" :disabled="Boolean(session.busy)" @click="action(task, 'resume')"><Play :size="15" /></button>
          <button v-if="task.status === 'error' && task.canRetry === true" type="button" class="btn btn--secondary download-action" data-task-action="retry" :disabled="Boolean(session.busy)" @click="action(task, 'retry')"><Play :size="14" />{{ t('重试') }}</button>
          <button v-if="task.status === 'complete'" class="btn btn--secondary download-action" data-task-open @click="openFile(task)"><FolderOpen :size="14" />{{ t('打开') }}</button>
          <button v-if="['active', 'waiting', 'paused', 'recoverable'].includes(task.status)" class="btn btn--ghost download-icon-button" :aria-label="t('取消下载')" :title="t('取消下载')" :disabled="Boolean(session.busy)" data-task-action="cancel" @click="action(task, 'cancel')"><X :size="15" /></button>
          <button class="btn btn--ghost download-icon-button" data-task-toggle :aria-label="expanded === task.gid ? t('收起下载详情') : t('展开下载详情')" :title="t('下载详情')" :aria-expanded="expanded === task.gid" @click="expanded = expanded === task.gid ? '' : task.gid"><component :is="expanded === task.gid ? ChevronUp : ChevronDown" :size="14" /></button>
        </div>
        <div v-if="expanded === task.gid" class="download-row__expanded">
          <div class="download-detail-path"><span>{{ t('保存到') }}</span><b>{{ task.directory || defaultDir }}</b></div>
          <div v-if="canTuneTask(task) || task.status === 'complete'" class="download-detail-controls">
            <span v-if="canTuneTask(task)">{{ t('单任务限速') }}</span><UiSelect v-if="canTuneTask(task)" :model-value="task.bytes_per_second == null ? '' : String(task.bytes_per_second)" :placeholder="t('未读取')" :options="limitOptions(task)" :disabled="Boolean(session.busy) || Boolean(pendingLimits[task.gid])" :aria-label="t('下载速度限制')" data-transfer-task-limit :menu-min-width="120" @update:model-value="limit(task, $event)" />
            <button v-if="canTuneTask(task) && task.status === 'waiting'" class="btn btn--ghost" :disabled="Boolean(session.busy)" @click="action(task, 'first')"><ArrowUp :size="13" />{{ t('优先下载') }}</button>
            <button v-if="task.status === 'complete'" class="btn btn--ghost" @click="verify(task)"><ShieldCheck :size="13" />{{ t('校验文件') }}</button>
          </div>
        </div>
      </article>
      <div v-if="!rows.length" class="download-empty" role="status"><Download :size="24" :stroke-width="1.3" aria-hidden="true" /><div><strong>{{ tab === 'complete' ? t('还没有完成的文件') : tab === 'all' ? t('还没有下载记录') : t('当前没有进行中的文件') }}</strong><p>{{ tab === 'complete' ? t('完成的文件会保留在这里。') : t('粘贴链接，或从浏览器开始下载。') }}</p></div></div>
    </div>
  </section>
</template>
