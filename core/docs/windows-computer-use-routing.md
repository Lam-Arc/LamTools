# Windows Computer Use: target window vs. system input

This is Sunday’s native Windows implementation, not a bundle of DSH or a port of its JavaScript REPL. Ordinary and realtime sessions dispatch input through the same Computer Use tool. The embedded browser is a different surface, not how an external browser is controlled.

## Upstream comparison

Reference: DeepSeek Harness [Windows CUA at dsh-v0.3.0-rc.4](https://github.com/deepseek-ai/deepseek-harness/tree/dsh-v0.3.0-rc.4/packages/computer-use/cua-windows), pinned revision `22a53e17f6b4c38096bfa655da76c46f2f9887b3`; [license](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.3.0-rc.4/LICENSE): MIT, Copyright (c) 2026 DeepSeek. No DeepSeek source, binary, dependency or license-bearing code excerpt is distributed in this change.

* [Input.cs](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.3.0-rc.4/packages/computer-use/cua-windows/native/entry/Input.cs) and [Windows.cs](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.3.0-rc.4/packages/computer-use/cua-windows/native/entry/Windows.cs) separate application/window selection, background message delivery and actual foreground activation. Posted combinations need not reproduce hardware modifier state.
* [WindowCapture.cs](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.3.0-rc.4/packages/computer-use/cua-windows/native/entry/WindowCapture.cs) and [AccessibilityActions.cs](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.3.0-rc.4/packages/computer-use/cua-windows/native/entry/AccessibilityActions.cs) separate visual observation from semantics. Sunday reuses its existing window capture and UI Automation provider rather than deploying DSH's .NET helper.
* The official RC uses system input for typing, pasting and scrolling. Sunday additionally supports targeted Unicode window messages and background vertical/horizontal wheel delivery when the app accepts them. It does not claim that a game or a Raw Input application will process a posted message.

Release comparison: local 0.4.3 `453c93e396f6`; public [`ee052671c727`](https://github.com/Lam-Arc/LamTools/commit/ee052671c7276c2b1da18b975b90cf6ac19b80b3). The ordinary dispatcher, Win32 implementation and realtime desktop dispatcher have identical Git blob IDs at those two base revisions.

## How to use it

1. **Normal conversation.** Use `snapshot` to find a window ID and, optionally, UIA controls. A `screenshot(target="window",window_id=…)` captures that window through PrintWindow without raising it and binds its image coordinates to it. If capture fails, no screenshot of an unrelated covering window is substituted. Apps with protected or unpainted surfaces may return unusable pixels. For the actual visible display use a monitor/screen screenshot instead; a screen coordinate with no bound target selects the window underneath it.
2. **Ordinary window actions.** `click`, `type`, `key`, `scroll`, `drag` default to background; an explicit `window_id` applies to that action. Mouse recipients are determined by descending the target's own child-window hierarchy, even if another app covers it. A click with a left single-click UIA ref first uses the provider's action; reading a ref to locate a scroll or drag is not an action on that element. For an actual writable UIA field, `type(ref=…,mode="set_value",text=…)` **replaces** its entire value without focusing it; an empty string clears it. Default `type` **inserts**, it does not intentionally replace a selected field's complete contents.
3. **Real desktop / game.** Use `background=false` when real keyboard state, a system pointer or actual clipboard paste is required. System input can move the pointer. A named focus request is only reported as verified if Windows actually gives that window the foreground. If Windows declines, input is not sent to the unrelated foreground application. There is no fake Alt key, forced input-queue attachment or automatic retry with system input.
4. **Realtime.** Without `window_ref`, the shared-screen tool keeps its ordinary real-desktop behavior. For a listed shared-display window, `realtime_desktop(window_ref=…,action=…)` uses the same background dispatcher, with coordinates in the **shared image**. `realtime_screen(window_ref=…)` reports which window/bounds the shared image refers to; it does not extend screen-sharing consent to a capture of hidden contents. Existing user stop, sharing scope and takeover behavior remain in force.

For scroll, positive vertical steps mean up; positive horizontal steps mean right. The [WM_MOUSEWHEEL](https://learn.microsoft.com/windows/win32/inputdev/wm-mousewheel) and [WM_MOUSEHWHEEL](https://learn.microsoft.com/windows/win32/inputdev/wm-mousehwheel) messages carry **signed desktop** coordinates, not client coordinates. Downs, ups and mouse moves use recipient-relative client coordinates. No buttons or modifiers are invented for a wheel action.

**Receipts:** `metadata.input_receipt` gives the actual route, intended window and destination HWND where applicable. `queued` means Windows accepted a window message, `dispatched` means the provider/system accepted the call; neither means the application performed the requested task. `verified` is reserved for an observed result such as confirmed foreground or value readback. A failed or ambiguous action is not automatically replayed. A target app may still choose to activate itself or prompt the user in response to input.

## Acceptance

`python core/scripts/verify_window_routing.py --output-dir <fresh directory>` uses an isolated, non-input Windows desktop, an external Edge/Chrome test profile, a native message witness, and a local page that reports its own state. No foreground SendInput, desktop switching, installation or public release. The production tool routes the actions; DOM telemetry is used only to check their effects.

On Windows at 148% scale, an external Edge window at (459,266) measured 1480×1066. The page recorded one click and the exact string `Sunday-window-qa-42`. A nested pane moved 285.135 CSS px vertically and 300 CSS px horizontally; document offsets stayed (0,0). A separate native child received `WM_MOUSEWHEEL=-240` and `WM_MOUSEHWHEEL=+240` at screen point (486,330) with zero modifier bits. An untouched editor remained empty. On a second run, passive sampling of the machine's actual input desktop found that both the system pointer and foreground window remained unchanged on 28/28 samples (29/29 on a subsequent run after the keyboard-recipient change). Nothing was injected into that desktop. The external Edge UIA tree returned 175 nodes but no test-field/action refs on this isolated desktop, so those results prove the coordinate path, not a semantic Chromium action. This check is not acceptance of the physical user's foreground on the same desktop, a live game, or a full microphone-to-Bilibili realtime round.

**Public-site check.** A separate isolated Edge instance opened the unmodified public Bilibili home page. The normal Sunday tool session captured the external window, posted one vertical scroll and captured it again; an independent read-only observer measured the document at 0 and then 400 CSS px. The actual user's desktop had the same foreground window and cursor throughout 24 passive samples. No login, message, social action, foreground injection or forced focus was involved. A further WinForms check on the isolated desktop exposed only the root UIA pane, not usable Button/Edit references: no real-provider Invoke or SetValue is claimed from these runs.

**适用范围。** 指定窗口后，点击、输入、滚动都不会偷偷改走真实键鼠。不接受后台消息的应用（包括部分游戏）仍需显式选用前台控制。Windows 收到了消息，不代表应用已经执行；要用画面或应用状态确认。普通会话在真实 B 站首页验证过后台滚动；没有用麦克风或游戏在用户正在操作的桌面上做验收。

## 后续验证：窗口被其它程序盖住时

对同一个窗口、同一个屏幕点，无遮挡时 Edge 的内层面板能双向滚动；另一进程的窗口盖住该点后，网页不再收到滚轮事件，即使 Windows 回执仍说消息已入队。[Chromium 的 Windows 滚轮路由](https://chromium.googlesource.com/chromium/src/+/cd62a08a1f19284f582f630db407d62dcdb3d201/ui/base/win/mouse_wheel_util.cc)会按点重新查找最上面的窗口。因此仅正确投递 HWND 和坐标不能保证后台滚动。

现在对被盖住的目标，先在该窗口自己的无障碍树内找到支持所需轴的最内层滚动容器；只调用它的 [ScrollPattern](https://learn.microsoft.com/en-us/dotnet/api/system.windows.automation.scrollpattern.scroll)，并回读该容器的位置。首次发现可以等窗口按需准备无障碍树；只重查接口，不重复发动作。没有此接口时可用同一目标的标准 Win32 滚动条。到边界不会误滚外层；两种接口都没有就明确报告，不向挡住它的应用转发滚轮。普通和实时工具共用这个实现；控件的一步不保证等于鼠标滚轮的某个像素数。

- **真实工作桌面，默认外部 Edge**：后台按钮由 0 到 1，输入框准确收到 Sunday-window-qa-42。该轮动作期间 45 次采样，原前台窗口与实际鼠标未变；旧滚动路线的内外位移均为零。这次实测直接触发了修复。
- **同一主桌面，修正后**：默认 Edge 暴露了外层 Document 和内层 Group 两个双轴滚动容器。内层纵向回读 0 → 3.9281%。随后前台窗口发生变化，按约定停止，没有重新夺取前台；不能据此认定横向已验，亦不能判定是谁切了前台。临时测试窗口已关闭，没有读取原前台窗口内容。
- **独立 Windows 桌面、真实遮挡**：测试专用 Edge 开启完整无障碍树后，实际内层面板纵向 285.135 → 404.730 CSS px、横向 300 → 419.595 CSS px，外层两轴保持 0；没有产生额外网页滚轮事件。该设置只用于证明受支持的接口，不改变普通浏览器或用户设置。独立标准 Win32 子窗口也实际达成横向 0 → 4、纵向 0 → 3，父窗未移动。
- 未验证用户在前台编辑器真实打字的同时执行整套双轴动作，也未把系统输入、游戏、实时语音全链算作上述测试的一部分。某个应用对后台输入是否可用仍取决于该应用公开的接口与行为。

## 不动系统鼠标不等于不抢前台

在真实输入桌面，先等 Edge 加载，再让临时编辑器正常取得前台。被编辑器遮挡时，目标窗口截图仍准确；窗口从 (474,222) / 1347×925 移到 (562,267) / 1251×863 后仍可按窗口定位。在旧的普通坐标点击路线中，目标按钮 0 → 1，同时前台**变成 Edge**，不是鼠标指针移动：动作期间 21 次约 4.5 毫秒间隔采样中，位置、显隐、形状均未变。故不能用“没有调用 SetForegroundWindow”证明应用不会自行激活。

显式选定非前台窗口时，单击如命中具有唯一主操作的控件，优先走窗口自己的 UI Automation InvokePattern。找不到该操作才用普通目标窗口消息；明确告诉调用方目标应用可能自行激活。若主操作已投递但结果不明，不再补发第二次点击。不拦截任意坐标或引入特定应用识别。给可编辑字段完整赋值可用目标控件的 `type(ref,mode="set_value")`；它不等同于在指定插入点追加文本。未改游戏或真实前台输入路径。

独立桌面还实际测试了未登录的 **ChatGPT 网页**：后台输入框可写入 QA 并通过退格清空（没有发送），页面横滚 0 → 211.49 CSS 像素，纵向内容没有溢出；不能据此声称测了原生 ChatGPT。用 Windows 原厂 BUTTON/EDIT 的独立编辑器中，目标被挡或移动并改尺寸仍能取得正确窗口画面；按钮 0 → 1、可输入指定文字，EDIT 纵向 0 → 3 行，横向滚动位置 0 → 40。实际用户移动鼠标时的端到端延迟、显示面板像素级闪烁和 Sunday 的虚拟指针动画都不由 GetCursorInfo 的静止采样证明。
