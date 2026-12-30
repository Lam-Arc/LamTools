// user:“常用功能放在首页 切梯子/网络加速”+(首页与各功能页共享真实状态，常用开关调用既有审批接口)。
import {
  computed,
  onBeforeUnmount,
  onMounted,
  reactive,
  ref,
  shallowRef,
  watch,
} from "vue";
import { networkStore, bytes } from "../store.mjs";
import { useSubscriptionJobs } from "./subscriptionJobs.mjs";
export { bytes };
export const proxyIsHealthy = (status) => status?.running === true &&
  (status.healthy === true || (status.healthy == null && status.traffic != null));
export const rate = (value) => (value == null ? "—" : `${bytes(value)}/s`);
export const taskLabel = (state) =>
  ({
    active: "下载中",
    waiting: "等待中",
    paused: "已暂停",
    complete: "已完成",
    removed: "已取消",
    error: "下载失败",
    recoverable: "待恢复",
  })[state] || "状态未知";
export const dateLabel = (value) =>
  value
    ? new Date(value).toLocaleString("zh-CN", {
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
      })
    : "刚刚";
export const nodeLabel = (name) =>
  name === "DIRECT"
    ? "直接连接"
    : name === "REJECT"
      ? "阻止连接"
      : name || "尚未选择线路";
// user:“样式示例：不必照抄，只是方向”+(首页显示真实出口名称，嵌套分组继续解析到具体节点)。
export function resolveProxyNode(proxies, name, depth = 0) {
  const entry = proxies?.[name];
  if (!entry || !Array.isArray(entry.all) || !entry.now || depth > 4)
    return name;
  return resolveProxyNode(proxies, entry.now, depth + 1);
}
export function primaryNode(proxy) {
  const proxies = proxy?.proxies;
  if (!proxies) return "";
  const entries = Object.entries(proxies).filter(
    ([, node]) => Array.isArray(node.all) && node.now,
  );
  const chosen =
    entries.find(([name]) => name === "GLOBAL") ||
    entries.find(([, node]) => node.type === "Selector") ||
    entries[0];
  return chosen ? resolveProxyNode(proxies, chosen[1].now) : "";
}
// user:“样式示例：不必照抄，只是方向”+(首页计时使用控制器记录的真实启动时刻)。
export function uptime(started, now = Date.now()) {
  if (!started) return "";
  const time = new Date(started).getTime();
  if (!Number.isFinite(time)) return "";
  const seconds = Math.max(0, Math.floor((now - time) / 1000));
  return [
    Math.floor(seconds / 3600),
    Math.floor((seconds % 3600) / 60),
    seconds % 60,
  ]
    .map((value) => String(value).padStart(2, "0"))
    .join(":");
}
export function useNetwork(context) {
  const state = shallowRef(null),
    proxy = ref(null),
    interfaces = ref([]),
    interfacesReady = ref(false),
    tasks = computed(() => state.value?.downloads || []),
    systemProxy = ref(null),
    proxyLoading = ref(false),
    proxyReadError = ref("");
  const busy = ref(""),
    error = ref(""),
    notice = ref(""),
    connectionError = ref("");

  let disposed = false,
    proxyRequest;
  const rpc = async (method, params = {}) => {
    if (disposed || context.signal?.aborted) throw new Error("页面已关闭");
    const result = await context.rpc(`easynet.${method}`, params);
    if (disposed || context.signal?.aborted) throw new Error("页面已关闭");
    return result;
  };
  async function read(method, params = {}) {
    try {
      return await rpc(method, params);
    } catch (cause) {
      if (!disposed)
        error.value = cause instanceof Error ? cause.message : String(cause);
      return null;
    }
  }
  async function loadProxy() {
    if (!state.value?.proxy?.running) {
      proxy.value = null;
      proxyLoading.value = false;
      proxyReadError.value = "";
      return;
    }
    if (proxyRequest) return proxyRequest;
    proxyLoading.value = true;
    proxyRequest = rpc("proxy.inspect")
      .then((result) => {
        if (state.value?.proxy?.running) {
          proxy.value = result;
          proxyReadError.value = "";
        }
      })
      .catch((cause) => {
        if (!disposed && state.value?.proxy?.running) proxyReadError.value = "无法读取代理节点";
      })
      .finally(() => {
        proxyRequest = undefined;
        proxyLoading.value = false;
      });
    return proxyRequest;
  }
  async function loadInterfaces() {
    if (context.compact) return;
    const result = await read("interfaces");
    interfaces.value = result?.interfaces || [];
    interfacesReady.value = true;
  }
  async function loadSystemProxy() {
    const result = await read("system.inspect", { kind: "proxy" });
    systemProxy.value = result || null;
  }
  async function loadTasks() {
    // user:“修”+(所有面板刷新同一份后台快照，不维护各自的下载列表)。
    await networkStore.refresh();
  }
  async function run(method, params = {}, message = "") {
    if (busy.value) return null;
    busy.value = method;
    error.value = "";
    notice.value = "";
    try {
      const result = await rpc(method, params);
      // user:“EasyNet 开了加速，浏览器立刻用上”+(出口变化通知宿主，浏览器据此重建网络环境)。
      if (
        !result.cancelled &&
        [
          "system.apply",
          "system.restore",
          "accelerator.start",
          "accelerator.stop",
          "proxy.start",
          "proxy.stop",
        ].includes(method)
      ) {
        try {
          window.dispatchEvent(
            new CustomEvent("sunday:easynet-network-changed", { detail: { method } }),
          );
        } catch {
          // 没有 window 时不做任何事。
        }
      }
      notice.value = result.cancelled ? "已取消操作" : message;
      await networkStore.refresh();
      return result;
    } catch (cause) {
      if (!disposed)
        error.value = cause instanceof Error ? cause.message : String(cause);
      return null;
    } finally {
      if (!disposed) busy.value = "";
    }
  }
  const subscriptionView = !context.compact && (!context.pageId || ["proxy", "network"].includes(context.pageId));
  const subscription = useSubscriptionJobs(context, rpc, async () => {
    await networkStore.refresh();
    await Promise.all([loadProxy(), loadSystemProxy()]);
  }, subscriptionView);
  async function toggleProxy() {
    if (subscription.subscriptionJobRunning.value) return;

    const running = state.value?.proxy?.running;
    const result = await run(
      running ? "proxy.stop" : "proxy.start",
      {},
      running ? "已关闭代理，指定代理的下载已暂停" : "",
    );
    if (result) {
      await loadProxy();
      await loadSystemProxy();
    }
  }
  const ownedProxy = computed(() =>
    (state.value?.transactions || []).find(
      (row) => row.request?.kind === "proxy" && row.status === "applied",
    ),
  );
  // user:“尤其是代理、加速和下载的关系”+(应用内开关只管理本地监听，Windows 需要单独授权)
  const accelerated = computed(() => state.value?.routes
    ? state.value.routes.automatic === "accelerator"
    : Boolean(state.value?.accelerator?.running));
  const systemProxyReady = computed(() => systemProxy.value !== null);
  const systemAccelerated = computed(() => accelerated.value &&
    systemProxy.value?.enabled === 1 &&
    systemProxy.value.server === `127.0.0.1:${state.value.accelerator.port}`);
  async function toggleAcceleration() {
    if (busy.value) return;
    if (systemAccelerated.value) {
      error.value = "请先在加速页恢复 Windows 代理";
      return;
    }
    await run(accelerated.value ? "accelerator.stop" : "accelerator.start", {},
      accelerated.value ? "已关闭应用内加速" : "已开启应用内加速");
    await loadSystemProxy();
  }
  async function toggleSystemAcceleration() {
    if (busy.value || !systemProxyReady.value || !accelerated.value) return;
    if (systemAccelerated.value) {
      if (!ownedProxy.value || ownedProxy.value.request.server !== systemProxy.value.server) {
        error.value = "请在 Windows 设置中管理外部代理";
        return;
      }
      await run("system.restore", { id: ownedProxy.value.id }, "已恢复原来的系统代理");
    } else {
      if (systemProxy.value.enabled || ownedProxy.value) {
        error.value = "已有系统代理，请先检查当前设置";
        return;
      }
      await run("system.apply", { kind: "proxy", server: `127.0.0.1:${state.value.accelerator.port}` },
        "Windows 已使用应用内加速");
    }
    await loadSystemProxy();
  }
  async function setMode(mode) {
    if (!proxyIsHealthy(state.value?.proxy) || subscription.subscriptionJobRunning.value) return;
    const result = await run("proxy.mode", { mode }, "连接模式已更新");
    if (result) await loadProxy();
  }
  async function selectNode(group, name) {
    if (!proxyIsHealthy(state.value?.proxy) || subscription.subscriptionJobRunning.value) return;
    const result = await run(
      "proxy.select",
      { group, name },
      `已切换到 ${name}`,
    );
    if (result) await loadProxy();
  }
  // user:“继续进行网络工具插件的开发”+(自动选择只使用真实测速结果；全部失败时保留当前线路)。
  async function optimizeNode(group) {
    if (!proxyIsHealthy(state.value?.proxy) || subscription.subscriptionJobRunning.value) return null;
    const result = await run("proxy.optimize", { group });
    if (!result) return null;
    if (result.selected) {
      notice.value = `已自动选择 ${result.selected}${
        result.delay ? `（${result.delay} ms）` : ""
      }`;
      await loadProxy();
    } else {
      notice.value = "没有可用线路，已保留当前选择";
    }
    return result;
  }
  async function diagnose(target, kind = "basic") {
    let domain = target.trim();
    try {
      if (domain.includes("://")) domain = new URL(domain).hostname;
    } catch {
      error.value = "请输入正确的网址或域名";
      return null;
    }
    return run("diagnose", { target: domain, port: 443, kind });
  }
  const unsubscribe = networkStore.subscribe({
    rpc: context.rpc,
    signal: context.signal,
    visible: () => context.visible !== false,
    update(value, failure) {
      if (!disposed) {
        state.value = value;
        connectionError.value = failure || "";
      }
    },
  });
  const stopVisibility =
    context.onVisibilityChange?.(() => networkStore.visibilityChanged()) ||
    (() => {});
  watch(
    () => [state.value?.proxy?.running, state.value?.proxy?.started_at, state.value?.proxy?.healthy],
    (current, previous) => {
      if (previous && current.every((value, i) => value === previous[i])) return;
      void loadProxy();
    },
    { immediate: true },
  );
  onMounted(async () => {
    await Promise.all([
      loadSystemProxy(),
      loadInterfaces(),
    ]);
  });
  onBeforeUnmount(() => {
    disposed = true;
    unsubscribe();
    stopVisibility();
  });
  async function refresh() {
    await Promise.all([networkStore.refresh(), loadSystemProxy(), loadProxy(), loadInterfaces(), subscription.refreshSubscriptionJob()]);
  }
  return reactive({
    ...subscription,
    state,
    proxy,
    proxyLoading,
    proxyReadError,
    interfaces,
    interfacesReady,
    tasks,
    systemProxy,
    systemProxyReady,
    systemAccelerated,
    toggleSystemAcceleration,
    accelerated,
    ownedProxy,
    busy,
    error,
    notice,
    connectionError,
    run,
    read,
    // user:“支持下载完成通知、校验、快速打开文件”+(用宿主提供的 openFile 打开下载完成的文件)。
    openFile: (path) => context.openFile?.(path),
    // user:“下载路径连个浏览都没有吗”+(用宿主的原生目录选择器，不让用户手打路径)。
    pickDirectory: () => context.pickDirectory?.() ?? Promise.resolve(null),
    refresh,
    loadProxy,
    loadTasks,
    loadSystemProxy,
    toggleProxy,
    toggleAcceleration,
    setMode,
    selectNode,
    optimizeNode,
    diagnose,
  });
}
