# 实时模式的共享屏幕

Windows 版只有一个采集点。主窗口用 Tauri 的 `realtime_screen_start` 选定当前整块显示器，并经已有的本机模型桥发起会话。Core 的 `NativeScreen` 周期采样，主 Agent 请求、显式看屏、键鼠定位以及窗口显示验证都复用同一个采样器。有效期内的帧直接复用，后台与按需取帧共享同一个在途采样；动作投递后只允许使用动作之后的新帧。静止图的完整 JPEG 不重复编码。工具的结构/文字回执可以留在历史，旧画面不会随历史重复发给模型。读屏不占用键鼠控制。

每张 Windows 帧保存画面像素尺寸、显示设备、物理原点与宽高、有效 DPI 比例、捕获开始时间、以及采样前后一致的前台 HWND/PID、窗口矩形、类名和本机输入时间。采集覆盖整屏，无裁剪。模型 JPEG 与对应的坐标变换同源；Windows 的控制和无障碍树都按物理像素换算，不把系统 DPI 再乘一遍。窗口、输入、DPI 或显示器变化时，不会给旧图塞进新的窗口身份。只有真实采样时身份一致的视图能产生可操作 ID，投递前仍核对当前窗口及坐标命中目标。浏览器或较老客户端上传的 JPEG 只有观察用途，不会变成 Windows 坐标。关闭共享、止手、用户接管不变，输入和图像继续分流。

## 删除边界

- 正式 `create_core_agent_http_app` 在暴露 `/api/core/realtime` 前始终绑定 `RealtimeMainAgent`。过去只有测试手动不绑工厂才跑的 `WATCH/KEEP/SHOW`、`ACT/STEP` 独立编排、不再活跃的镜头裁剪和旧 OpenCode Go 独立转发已经移除；不会回退到旧循环。进入只等采集和语音就绪，不预热模型。
- 普通模型选择器、已配置 OpenCode Go 的标准 Agent 路由、工具的结构化参数校验、Windows 应用/窗口工具和本机输入停止由正式链使用，继续保留。浏览器选整屏、兼容只读 JPEG（包括早期组合上传）仍在。Windows 已不通过前端上传图像。
- 消费者验证：`core/tests/test_realtime_shared_wire.py` 通过实际本机 API 与实际 HTTP 模型封包，使用隔离 headless Edge 的截图和点击；Windows 物理桌面/麦克风和公网模型不在这个用例内。`core/tests/test_realtime_capture.py` 覆盖几何、同一坐标的不同显示器、DPI/窗口变化、共用采样、异步关闭。旧 WATCH 专用用例不算入新路径覆盖。
