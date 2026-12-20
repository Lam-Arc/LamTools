// user:“可交互式网络工具界面，不需要太专业”+(常用操作直接可用，专业参数收起，真实状态以图表和列表呈现)。
import { afterEach, expect, it, vi } from "vitest";
import { mount, flushPromises } from "@vue/test-utils";
import UiSelect from "../src/components/UiSelect.vue";
import NetworkApp from "../../src/lamtools_core/plugins/bundled/network-exploration/ui/src/NetworkApp.vue";
import QuickPanel from "../../src/lamtools_core/plugins/bundled/network-exploration/ui/src/QuickPanel.vue";
import { networkStore } from "../../src/lamtools_core/plugins/bundled/network-exploration/ui/store.mjs";
import {
  uptime,
  useNetwork,
} from "../../src/lamtools_core/plugins/bundled/network-exploration/ui/src/session.mjs";
const mounted = [];
afterEach(() => {
  for (const view of mounted.splice(0)) view.unmount();
  vi.useRealTimers();
  document.body.replaceChildren();
  sessionStorage.clear();
});
const state = () => ({
  revision: 4,
  controller_pid: 45678,
  settings: { mode: "local", sample_seconds: 5 },
  proxy: { running: true, config_saved: true },
  traffic: {
    download: 2097152,
    upload: 1048576,
    received: 10000000,
    sent: 5000000,
  },
  history: [
    { download: 1024, upload: 512 },
    { download: 2048, upload: 1024 },
  ],
  reports: [],
  events: [],
  downloads: [{ gid: "abc", filename: "project.zip", status: "active" }],
  rules: [],
  transactions: [],
  automations: [],
});
// user:“代理和高级网络设置置于设置页”+(设置仍保留高级项，常用代理和加速有独立入口)。
async function openPage(view, section) {
  await view.get(`[data-page="${section}"]`).trigger("click");
  await flushPromises();
}
async function setup(overrides = {}, systemProxy = {}) {
  const snapshot = { ...state(), ...overrides };
  const rpc = vi.fn(async (method) => {
    if (method.endsWith(".system.inspect")) return systemProxy;
    if (method.endsWith(".status")) return snapshot;
    if (method.endsWith(".interfaces"))
      return {
        interfaces: [
          {
            index: 4,
            name: "Ethernet",
            ipv4: ["192.168.1.5"],
            dns: ["1.1.1.1"],
          },
        ],
      };
    if (method.endsWith(".proxy.inspect"))
      return {
        mode: "rule",
        proxies: {
          Auto: { type: "Selector", now: "Tokyo", all: ["Tokyo", "Singapore"] },
          Tokyo: { type: "Shadowsocks", history: [{ delay: 26 }] },
          Singapore: { type: "Shadowsocks", history: [{ delay: 58 }] },
        },
      };
    if (method.endsWith(".transfer.list"))
      return {
        tasks: [
          {
            gid: "abc",
            status: "active",
            totalLength: "1000",
            completedLength: "500",
            downloadSpeed: "100",
          },
        ],
      };
    if (method.endsWith(".accelerator.start"))
      return { running: true, port: 49152 };
    if (method.endsWith(".diagnose"))
      return {
        report: {
          id: "new",
          target: "github.com",
          failures: 0,
          checks: [
            { stage: "DNS", ok: true, ms: 12 },
            { stage: "TCP", ok: true, ms: 20 },
            { stage: "TLS / HTTP", ok: true, status: 200, ms: 48 },
          ],
        },
      };
    return {};
  });
  const view = mount(NetworkApp, {
    props: {
      context: {
        rpc,
        visible: true,
        signal: new AbortController().signal,
        onVisibilityChange: () => () => {},
      },
    },
  });
  mounted.push(view);
  await flushPromises();
  return { view, rpc };
}
it("puts download, acceleration and proxy on the overview as working stations", async () => {
  // user:“用户最关心最常用的东西有没有放在首页？比如下载/加速/代理”+(三件事都在首屏，且都能直接操作)。
  const { view } = await setup();
  expect(
    view.findAll("[data-home-block]").map((row) => row.attributes("data-home-block")),
  ).toEqual(["acceleration", "proxy", "transfer"]);
  expect(view.find("[data-home-download]").exists()).toBe(true);
  expect(view.find("[data-acceleration]").exists()).toBe(true);
  expect(view.find("[data-home-proxy]").exists()).toBe(true);
  expect(view.find("[data-network-strip]").exists()).toBe(true);
  expect(view.text()).not.toContain("45678");
  expect(view.find("textarea").exists()).toBe(false);
  expect(view.find("pre").exists()).toBe(false);
});
it("writes live numeric values into the header", async () => {
  // user:“实时速率和累计流量必须区分”+(顶栏只放会变的上传/下载与线路延迟)。
  const { view } = await setup();
  await flushPromises();
  const live = view.get(".nx2-top-live").text();
  expect(live).toContain("2.0 MB/s");
  expect(live).toContain("1.0 MB/s");
  expect(live).toContain("26 ms");
});
it("keeps proxy, acceleration and downloads directly reachable from the left navigation", async () => {
  const { view } = await setup();
  expect(
    view.findAll("[data-page]").map((button) => button.attributes("data-page")),
  ).toEqual(["overview", "proxy", "acceleration", "transfer", "devices", "diagnose"]);
  expect(view.text()).toContain("概览");
  expect(view.text()).toContain("互联");
  expect(view.text()).toContain("诊断");
  expect(view.find("[data-settings]").exists()).toBe(true);
});
it("navigates from the overview shortcuts", async () => {
  const { view } = await setup();
  await view.get('[data-home-open="devices"]').trigger("click");
  await flushPromises();
  expect(view.get('[data-page="devices"]').attributes("aria-current")).toBe("page");
  await view.get('[data-page="overview"]').trigger("click");
  await flushPromises();
  await view.get('[data-home-open="transfer"]').trigger("click");
  await flushPromises();
  expect(view.get('[data-page="transfer"]').attributes("aria-current")).toBe("page");
});
it("saves a subscription while connected by reconnecting automatically", async () => {
  // user:“添加不了订阅”“把操作傻瓜化”+(保存时自动断开并重连，不要求用户先手动关闭代理)。
  const { view, rpc } = await setup({ accelerator: { running: true, port: 49152 } });
  await openPage(view, "proxy");
  const add = view
    .findAll("button")
    .find((button) => button.text().includes("更新订阅"));
  await add.trigger("click");
  await flushPromises();
  await view
    .get('input[aria-label="订阅链接"]')
    .setValue("https://example.com/sub");
  await view.get("[data-profile-import] form").trigger("submit");
  await flushPromises();
  const methods = rpc.mock.calls.map(([method]) => method);
  expect(methods).not.toContain("easynet.accelerator.stop");
  expect(methods).toContain("easynet.proxy.stop");
  expect(rpc).toHaveBeenCalledWith("easynet.proxy.config", {
    subscription: "https://example.com/sub",
  });
  expect(methods).toContain("easynet.proxy.start");
  expect(view.text()).toContain("订阅已更新，线路已重新连接");
});
it("selects real nodes from a list without asking the user for group names", async () => {
  const { view, rpc } = await setup();
  await openPage(view, "proxy");
  await view.get('[data-node="Singapore"]').trigger("click");
  await flushPromises();
  expect(rpc).toHaveBeenCalledWith("easynet.proxy.select", {
    group: "Auto",
    name: "Singapore",
  });
  expect(view.find('input[name="group"]').exists()).toBe(false);
});
it("measures a line group and switches to the fastest reachable node", async () => {
  // user:“继续进行网络工具插件的开发”+(线路页一键测速并选择最快可达线路，不要求用户逐条点刷新)。
  const { view, rpc } = await setup();
  const original = rpc.getMockImplementation();
  rpc.mockImplementation(async (method, params) =>
    method.endsWith(".proxy.optimize")
      ? {
          group: params.group,
          selected: "Tokyo",
          delay: 26,
          tested: 2,
          candidates: [
            { name: "Tokyo", delay: 26 },
            { name: "Singapore", delay: 58 },
          ],
          changes_system: false,
        }
      : original(method, params),
  );
  await openPage(view, "proxy");
  await view.get("[data-optimize]").trigger("click");
  await flushPromises();
  expect(rpc).toHaveBeenCalledWith("easynet.proxy.optimize", {
    group: "Auto",
  });
  expect(view.text()).toContain("已自动选择 Tokyo");
  expect(view.text()).toContain("26 ms");
});
it("keeps the current line when no measured node is reachable", async () => {
  const { view, rpc } = await setup();
  const original = rpc.getMockImplementation();
  rpc.mockImplementation(async (method, params) =>
    method.endsWith(".proxy.optimize")
      ? {
          group: params.group,
          selected: null,
          tested: 2,
          candidates: [
            { name: "Tokyo", error: "超时" },
            { name: "Singapore", error: "超时" },
          ],
          changes_system: false,
        }
      : original(method, params),
  );
  await openPage(view, "proxy");
  await view.get("[data-optimize]").trigger("click");
  await flushPromises();
  expect(view.text()).toContain("没有可用线路，已保留当前选择");
  expect(
    rpc.mock.calls.filter(([method]) => method.endsWith(".proxy.select")),
  ).toHaveLength(0);
});
it("starts a download with the chosen parallel count and speed limit", async () => {
  // user:“旁边就是配置项，比如并行数量、下载限速”+(开始下载时一并提交，不需要二次设置)。
  const { view, rpc } = await setup();
  await view.get('[data-page="transfer"]').trigger("click");
  await flushPromises();
  await view.get('input[name="url"]').setValue("https://example.com/file.zip");
  await view.get(".download-composer__footer button[aria-expanded]").trigger("click");
  await flushPromises();
  view.get("[data-transfer-connections]").getComponent(UiSelect).vm.$emit("update:modelValue", "4");
  view.get("[data-transfer-speed]").getComponent(UiSelect).vm.$emit("update:modelValue", "5242880");
  await view.get("[data-download-drop]").trigger("submit");
  await flushPromises();
  expect(rpc).toHaveBeenCalledWith(
    "easynet.transfer.add",
    expect.objectContaining({
      url: "https://example.com/file.zip",
      connections: 4,
      bytes_per_second: 5242880,
    }),
  );
});
it("accepts a link dropped into the download box", async () => {
  // user:“通过一个链接或者拖拽放进来之后，点‘开始下载’”+(拖入链接直接填入，不要求先点新建)。
  const { view } = await setup();
  await view.get('[data-page="transfer"]').trigger("click");
  await flushPromises();
  await view.get("[data-download-drop]").trigger("drop", {
    dataTransfer: {
      getData: (type) =>
        type === "text/plain" ? "https://example.com/dropped.zip" : "",
    },
  });
  await flushPromises();
  expect(view.get('input[name="url"]').element.value).toBe(
    "https://example.com/dropped.zip",
  );
});
it("pauses a download directly from its row", async () => {
  const { view, rpc } = await setup();
  await view.get('[data-page="transfer"]').trigger("click");
  await flushPromises();
  await view.get('[data-task-action="pause"]').trigger("click");
  await flushPromises();
  expect(rpc).toHaveBeenCalledWith("easynet.transfer.action", {
    gid: "abc",
    action: "pause",
  });
  expect(view.text()).toContain("project.zip");
});
it("turns a web address into a readable diagnostic result", async () => {
  const { view, rpc } = await setup();
  await view.get('[data-page="diagnose"]').trigger("click");
  await flushPromises();
  await view.get('input[name="target"]').setValue("https://github.com/");
  await view.get("[data-diagnose-form]").trigger("submit");
  await flushPromises();
  expect(rpc).toHaveBeenCalledWith(
    "easynet.diagnose",
    expect.objectContaining({ target: "github.com" }),
  );
  expect(view.text()).toContain("检查通过");
  expect(view.find("pre").exists()).toBe(false);
});
it("only enables the proxy switch after a subscription is saved", async () => {
  // user:“代理的功能挺简单的”+(没有订阅时不给一个点了必然失败的开关)。
  const { view } = await setup({
    proxy: { running: false, config_saved: false },
  });
  await openPage(view, "proxy");
  expect(view.get("[data-proxy-switch] input[role=switch]").attributes("disabled")).toBeDefined();
});
it("toggles the proxy directly from the home block", async () => {
  // user:“三个块分别是加速代理下载的快捷操作”+(代理块直接开关连接，不要求先跳到代理页)。
  const { view, rpc } = await setup();
  await view.get('[data-home-proxy] input').setValue(false);
  await flushPromises();
  expect(rpc).toHaveBeenCalledWith("easynet.proxy.stop", {});
  expect(view.get('[data-page="overview"]').attributes("aria-current")).toBe(
    "page",
  );
});
it("sends a home proxy block without a subscription to the proxy page", async () => {
  const { view, rpc } = await setup({
    proxy: { running: false, config_saved: false },
  });
  // 没订阅时不给按不动的开关，入口就是那个「添加订阅」按钮本身。
  await view.get('[data-home-block="proxy"] [data-home-proxy]').trigger("click");
  await flushPromises();
  expect(view.get('[data-page="proxy"]').attributes("aria-current")).toBe("page");
  expect(rpc.mock.calls.map(([method]) => method)).not.toContain(
    "easynet.proxy.start",
  );
});
it("starts a download from the home block with a filename derived from the link", async () => {
  // user:“三个块分别是加速代理下载的快捷操作”+(下载块粘贴链接即可开始，不要求先打开下载页)。
  const { view, rpc } = await setup();
  await view
    .get("[data-home-download] input")
    .setValue("https://example.com/files/My%20Mod.zip?download=1");
  await view.get("[data-home-download]").trigger("submit");
  await flushPromises();
  expect(rpc).toHaveBeenCalledWith(
    "easynet.transfer.add",
    expect.objectContaining({
      url: "https://example.com/files/My%20Mod.zip?download=1",
    }),
  );
  expect(view.get("[data-home-download] input").element.value).toBe("");
});
it("starts local acceleration from the home page without a subscription", async () => {
  // user:“就像是用 watt toolkit 一样，点一下‘一键加速’”“本机加速的意思就是本机加速选线路的事儿，去代理里面”+(首页一键加速只启动本机加速器，不要求订阅，也不跳走)。
  const { view, rpc } = await setup({
    proxy: { running: false, config_saved: false },
  });
  await view.get("[data-acceleration] input").setValue(true);
  await flushPromises();
  expect(view.get('[data-page="overview"]').attributes("aria-current")).toBe(
    "page",
  );
  expect(rpc).toHaveBeenCalledWith("easynet.accelerator.start", {});
  expect(rpc.mock.calls.map(([method]) => method)).not.toContain("easynet.system.apply");
  expect(rpc.mock.calls.map(([method]) => method)).not.toContain(
    "easynet.proxy.start",
  );
});
it("leaves a saved but inactive proxy off when acceleration starts", async () => {
  // user:“加速和代理要不要改成智能进行”+(已有订阅也不擅自启动代理或写入系统设置)。
  const { view, rpc } = await setup({
    proxy: { running: false, config_saved: true },
  });
  await view.get("[data-acceleration] input").setValue(true);
  await flushPromises();
  const methods = rpc.mock.calls.map(([method]) => method);
  expect(methods).not.toContain("easynet.proxy.start");
  expect(methods).toContain("easynet.accelerator.start");
  expect(rpc.mock.calls.map(([method]) => method)).not.toContain("easynet.system.apply");
});
it("runs local acceleration from the acceleration page without a subscription", async () => {
  // user:“本机加速层 你学习一下呗…它该抄就抄”+(加速页只做本机加速，不需要订阅，也没有线路模式切换)。
  const { view, rpc } = await setup({
    proxy: { running: false, config_saved: false },
  });
  await openPage(view, "acceleration");
  expect(view.find("[data-acceleration-mode]").exists()).toBe(false);
  expect(view.find("[data-line-select]").exists()).toBe(false);
  await view.get('[data-acceleration] input').setValue(true);
  await flushPromises();
  expect(rpc).toHaveBeenCalledWith("easynet.accelerator.start", {});
  expect(rpc.mock.calls.map(([method]) => method)).not.toContain("easynet.system.apply");
});
it("keeps line switching on the proxy page instead of the acceleration page", async () => {
  // user:“加速页里头不用分什么线路加速，本机加速的意思就是本机加速选线路的事儿，去代理里面”+(加速页不再选线路，线路选择只在代理页)。
  const { view, rpc } = await setup();
  expect(view.get('[data-page="overview"]').attributes("aria-current")).toBe(
    "page",
  );
  expect(view.find("[data-acceleration]").exists()).toBe(true);
  await view.get("[data-acceleration] input").setValue(true);
  await flushPromises();
  expect(rpc.mock.calls.map(([method]) => method)).not.toContain("easynet.system.apply");
  await openPage(view, "acceleration");
  expect(view.text()).toContain("管理代理");
  expect(view.find("[data-node]").exists()).toBe(false);
  expect(view.find("[data-line-select]").exists()).toBe(false);
  await openPage(view, "proxy");
  await view.get('[data-node="Singapore"]').trigger("click");
  await flushPromises();
  expect(rpc).toHaveBeenCalledWith("easynet.proxy.select", {
    group: "Auto",
    name: "Singapore",
  });
});
it("formats the real proxy uptime for the home page", () => {
  // user:“样式示例：不必照抄，只是方向”+(连接时长来自控制器启动时刻，不是伪造的计时)。
  const now = Date.parse("2026-10-25T12:00:00Z");
  expect(uptime("2026-10-25T10:58:59Z", now)).toBe("01:01:01");
  expect(uptime("", now)).toBe("");
  expect(uptime("not-a-date", now)).toBe("");
});
it("keeps an unfinished download link when background statistics refresh", async () => {
  const { view, rpc } = await setup();
  await view.get('[data-page="transfer"]').trigger("click");
  await flushPromises();
  await view
    .get('input[name="url"]')
    .setValue("https://example.com/my-file.zip");
  rpc.mockImplementationOnce(async () => ({
    ...state(),
    traffic: { download: 4096, upload: 0 },
  }));
  await networkStore.refresh();
  await flushPromises();
  expect(view.get('input[name="url"]').element.value).toBe(
    "https://example.com/my-file.zip",
  );
});
it("keeps local acceleration running when the user cancels the system change", async () => {
  const { view, rpc } = await setup({ accelerator: { running: true, port: 49152 } });
  await openPage(view, "acceleration");
  const original = rpc.getMockImplementation();
  rpc.mockImplementation(async (method, params) =>
    method.endsWith(".system.apply")
      ? { cancelled: true }
      : original(method, params),
  );
  await view.findAll("button").find(b => b.text().includes("用于 Windows")).trigger("click");
  await flushPromises();
  expect(rpc).toHaveBeenCalledWith("easynet.system.apply", {kind:"proxy", server:"127.0.0.1:49152"});
  expect(view.get("[data-acceleration] input").element.checked).toBe(true);
  expect(view.text()).toContain("已取消操作");
});
it("opens the page requested by a quick pill", async () => {
  // user:“右侧栏…三行 3 个胶囊…易交互”+(侧栏胶囊可以直接落到下载页，不用先开首页再点导航)。
  sessionStorage.setItem("easynet:page", "transfer");
  const { view } = await setup();
  expect(view.get('[data-page="transfer"]').attributes("aria-current")).toBe(
    "page",
  );
  expect(sessionStorage.getItem("easynet:page")).toBeNull();
});
it("renders three quick pills with direct actions", async () => {
  const rpc = vi.fn(async (method) => {
    if (method.endsWith(".status")) return state();
    if (method.endsWith(".system.inspect")) return { enabled: 0, server: "" };
    if (method.endsWith(".proxy.inspect"))
      return {
        mode: "rule",
        proxies: {
          Auto: {
            type: "Selector",
            now: "Tokyo",
            all: ["Tokyo", "Singapore"],
          },
          Tokyo: { type: "Shadowsocks", history: [{ delay: 26 }] },
          Singapore: { type: "Shadowsocks", history: [{ delay: 58 }] },
        },
      };
    if (method.endsWith(".accelerator.start"))
      return { running: true, port: 49152 };
    return {};
  });
  const view = mount(QuickPanel, {
    props: {
      context: {
        rpc,
        visible: true,
        signal: new AbortController().signal,
        onVisibilityChange: () => () => {},
      },
    },
  });
  mounted.push(view);
  await flushPromises();
  expect(
    view.findAll("[data-quick]").map((pill) => pill.attributes("data-quick")),
  ).toEqual(["acceleration", "proxy", "download"]);
  await view.get('[data-quick-action="acceleration"]').trigger("click");
  await flushPromises();
  expect(rpc.mock.calls.map(([method]) => method)).not.toContain("easynet.system.apply");
  view.get("[data-network-quick-node]").getComponent(UiSelect).vm.$emit("update:modelValue", "Singapore");
  await flushPromises();
  expect(rpc).toHaveBeenCalledWith("easynet.proxy.select", {
    group: "Auto",
    name: "Singapore",
  });
  await view.get('[data-quick-action="proxy"]').trigger("click");
  await flushPromises();
  expect(rpc).toHaveBeenCalledWith("easynet.proxy.stop", {});
  await view
    .get('[data-quick="download"] input')
    .setValue("https://example.com/file.zip");
  await view.get('[data-quick="download"] form').trigger("submit");
  await flushPromises();
  expect(rpc).toHaveBeenCalledWith(
    "easynet.transfer.add",
    expect.objectContaining({
      url: "https://example.com/file.zip",
    }),
  );
});
it("opens the proxy page when the quick proxy has no subscription", async () => {
  const rpc = vi.fn(async (method) => {
    if (method.endsWith(".status"))
      return { ...state(), proxy: { running: false, config_saved: false } };
    if (method.endsWith(".system.inspect")) return { enabled: 0, server: "" };
    return {};
  });
  const view = mount(QuickPanel, {
    props: {
      context: {
        rpc,
        visible: true,
        signal: new AbortController().signal,
        onVisibilityChange: () => () => {},
      },
    },
  });
  mounted.push(view);
  await flushPromises();
  const opened = vi.fn();
  window.addEventListener("sunday:open-plugin-page", opened);
  await view.get('[data-quick-action="proxy"]').trigger("click");
  expect(opened).toHaveBeenCalledTimes(1);
  expect(opened.mock.calls[0][0].detail).toEqual({ plugin: "easynet", id: "proxy" });
  expect(sessionStorage.getItem("easynet:page")).toBeNull();
  window.removeEventListener("sunday:open-plugin-page", opened);
});
it("stops quick-panel polling when the window becomes hidden", async () => {
  vi.useFakeTimers();
  let visible = true;
  const listeners = new Set();
  const rpc = vi.fn(async (method) =>
    method.endsWith(".status") ? state() : {},
  );
  const context = {
    rpc,
    get visible() {
      return visible;
    },
    signal: new AbortController().signal,
    onVisibilityChange(callback) {
      listeners.add(callback);
      return () => listeners.delete(callback);
    },
  };
  const view = mount(QuickPanel, { props: { context } });
  mounted.push(view);
  await flushPromises();
  const before = rpc.mock.calls.filter(([method]) =>
    method.endsWith(".status"),
  ).length;
  visible = false;
  for (const listener of listeners) listener(false);
  await vi.advanceTimersByTimeAsync(15000);
  expect(
    rpc.mock.calls.filter(([method]) => method.endsWith(".status")).length,
  ).toBe(before);
});

// user:“修”+(恢复系统代理失败时保留加速服务，避免把电脑留在无效代理端口)。
it("only lets the Windows button restore a matching EasyNet change", async () => {
  const server = "127.0.0.1:49152";
  const { view, rpc } = await setup({
    accelerator: { running: true, port: 49152 },
    transactions: [{ id: "owned", request: { kind: "proxy", server }, status: "applied" }],
  }, { enabled: 1, server });
  await openPage(view, "acceleration");
  const restore = view.get("[data-system-scope]");
  expect(restore.element.disabled).toBe(false);
  await restore.trigger("click");
  await flushPromises();
  expect(rpc).toHaveBeenCalledWith("easynet.system.restore", { id: "owned" });
  expect(rpc.mock.calls.map(([method]) => method)).not.toContain("easynet.accelerator.stop");
});
it("leaves externally changed Windows settings alone", async () => {
  const { view, rpc } = await setup({
    accelerator: { running: true, port: 49152 },
    transactions: [{ id: "owned", request: { kind: "proxy", server: "127.0.0.1:49152" }, status: "applied" }],
  }, { enabled: 1, server: "127.0.0.1:3128" });
  await openPage(view, "acceleration");
  expect(view.get("[data-system-scope]").element.disabled).toBe(true);
  expect(rpc.mock.calls.map(([method]) => method)).not.toContain("easynet.system.restore");
});
it("keeps acceleration running when system restoration fails", async () => {
  const { rpc } = await setup({
    accelerator: { running: true, port: 49152 },
    transactions: [
      { id: "owned", request: { kind: "proxy", server: "127.0.0.1:49152" }, status: "applied" },
    ],
  });
  const original = rpc.getMockImplementation();
  rpc.mockImplementation(async (method, params) => {
    if (method.endsWith(".system.inspect"))
      return { enabled: 1, server: "127.0.0.1:49152" };
    if (method.endsWith(".system.restore")) throw new Error("恢复失败");
    return original(method, params);
  });
  const consumer = mount({
    setup() {
      return { session: useNetwork({ rpc, visible: true }) };
    },
    template: "<div />",
  });
  mounted.push(consumer);
  await flushPromises();
  await consumer.vm.session.loadSystemProxy();
  await consumer.vm.session.toggleAcceleration();
  expect(consumer.vm.session.error).toContain("恢复 Windows 代理");
  await consumer.vm.session.toggleSystemAcceleration();
  await flushPromises();
  expect(rpc).toHaveBeenCalledWith("easynet.system.restore", {
    id: "owned",
  });
  expect(rpc.mock.calls.map(([method]) => method)).not.toContain(
    "easynet.accelerator.stop",
  );
  expect(consumer.vm.session.error).toBe("恢复失败");
});

// user:“修”+(首页与侧栏把原始参数交给统一下载服务，后台刷新也必须更新首页任务数)。
it("unified download entries leave naming and defaults to the backend", async () => {
  const { view, rpc } = await setup();
  await view
    .get("[data-home-download] input")
    .setValue("https://example.com/file%ZZ.zip");
  await view.get("[data-home-download]").trigger("submit");
  await flushPromises();
  expect(rpc).toHaveBeenCalledWith("easynet.transfer.add", {
    url: "https://example.com/file%ZZ.zip",
  });
  const quick = mount(QuickPanel, {
    props: { context: { rpc, visible: true } },
  });
  mounted.push(quick);
  await flushPromises();
  await quick
    .get('[data-quick="download"] input')
    .setValue("https://example.com/file%ZZ.zip");
  await quick.get('[data-quick="download"] form').trigger("submit");
  await flushPromises();
  expect(
    rpc.mock.calls.filter(([method]) => method.endsWith(".transfer.add")),
  ).toHaveLength(2);
  expect(
    rpc.mock.calls.filter(([method]) => method.endsWith(".transfer.add"))[1][1],
  ).toEqual({ url: "https://example.com/file%ZZ.zip" });
});
it("unified task snapshots update the home without opening downloads", async () => {
  const { view, rpc } = await setup();
  const original = rpc.getMockImplementation();
  rpc.mockImplementation(async (method, params) =>
    method.endsWith(".status")
      ? {
          ...state(),
          downloads: [
            { gid: "external", status: "active", downloadSpeed: "3145728" },
          ],
        }
      : original(method, params),
  );
  await networkStore.refresh();
  await flushPromises();
  expect(view.text()).toContain("3.0 MB/s");
});
