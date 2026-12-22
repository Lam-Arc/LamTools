# Sunday Windows 安装窗口 · 套色

这是 Inno Setup 自己的安装窗口，不是启动器。一个 x86 Win32/GDI+ 视图嵌在 `TWizardForm` 中，首屏以真实 `AppVersion` 为主数字。写入时，窗口底色和文字随 Inno 的 `CurInstallProgressChanged` 从左到右套色；正常准备阶段沿用同一个窗口，未拿到总量时不显示百分比；遇到需要用户处理的占用或错误时，交还原生页面。到达 `wpFinished` 后才显示完成页。没有模拟进度，也没有为了动画延迟安装。

- 运行 `core/desktop/installer/build-installer.ps1` 时会使用 Visual Studio C++ 和 Windows SDK 编译 `SundayInkUi.dll`（静态 CRT）。发布包内含该 DLL，Inno 只将其解到临时目录加载。仅为了显示此窗口，不会安装 WebView、.NET 或 VC++ 运行库。
- 路径选择、选项、确认、取消、错误和重启提示由 Inno 负责。三个阶段的关闭按钮固定在右上；工作时右下另有“取消”，两者都走原生取消流程。开始和完成按钮调用原来的安装事务，视图不复制应用文件、不关闭应用，也不改卸载身份或数据保留规则。
- 正常启动时跟随 Windows 的应用主题；键盘可用 Tab / Shift+Tab、Enter、Space 和 Esc。高对比度启动、`/NOSTYLE` 和 `/VERYSILENT` 不加载视图；`/SILENT` 保留 Inno 原有可见进度的语义。
- 外部 DLL 接口见 `InkUi.h`，Stage 及回调的映射见 `../SundayWizardUi.iss`。原生页面临时恢复时，只复原视图接管过的边框属性，绝不能还原过期的可见/启用状态。
- 验收用一个单独的测试安装身份和临时安装目录跑同一份安装脚本。仅调整 `/DIR` **不能**隔离已有安装的卸载登记；不要拿现用 Sunday 覆盖测试候选。
