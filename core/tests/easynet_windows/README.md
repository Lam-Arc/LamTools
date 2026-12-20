# EasyNet Windows 隔离验收

基线为 Sunday b3768376449ce5097d66afee87de3c2ceac52561。以下命令从独立工作树根目录运行。需要已安装的 Rust 工具链、UI 依赖、Python 项目依赖、psutil、Playwright Chromium 和与仓库收据匹配的引擎。EASYNET_TEST_ENGINES 可指向含两个 exe 的只读目录。测试只复制到临时目录。若 17890 被占用，两个代理测试会跳过，请核对执行结果。避免在 Windows 编译时同时运行控制器测试。

~~~powershell
$env:PYTHONPATH=(Resolve-Path core/src).Path
$env:PYTHONUTF8='1'
$plugin=(Resolve-Path core/src/lamtools_core/plugins/bundled/network-exploration).Path
$env:SUNDAY_NETWORK_UI_OUTDIR=Join-Path $plugin controller/target/ui
Push-Location "$plugin/controller"
cargo build --locked --offline
cargo test --locked --offline route
cargo test --locked --offline regression_
Pop-Location
Push-Location core/tests/easynet_windows
python -m unittest accept_routes -v
Pop-Location
Push-Location core/ui
node node_modules/vite/bin/vite.js build --config vite.config.network-plugin.ts
Pop-Location
python core/tests/easynet_windows/accept_ui.py
~~~

## 验收层次

* Rust 用例检查显式选择、旧任务迁移、订阅规则、加速回退、错误恢复和端口归属。失效快照夹具在解密阶段失败，不写系统代理。
* accept_routes 启动真实控制器、Mihomo 和 aria2。仅本机回环传 2 MiB 夹具，核对同一 GID、Range、SHA-256、重复移交、恢复幂等和进程退出。更新走 distribution.download_file 的续传入口。语音使用模拟 HTTP 传输，验证显式代理失败不直连、自动回退、绕过名单和已有前缀。宿主生命周期使用临时根目录。
* accept_ui 构建后的插件通过 mount 和原始 index.html、browser.mjs、MessageChannel 进入。Chromium 无头运行，页面资源仅来自测试拦截器。status 和应用内加速启停连接临时 Rust 实例。网卡、系统状态、节点、下载拒绝为夹具。覆盖 375 和 1240 像素、深浅主题、键盘导航、订阅展开、搜索清空、错误保留输入、独立页面与设置入口。截图在 controller/target/ui。
* 此处不安装更新、不连接真实订阅、不写用户网络配置、不运行正在使用的桌面。没有覆盖公网吞吐量、完整 Tauri 宿主、真实 Windows 授权、读屏软件或发布包。构建出的 page.mjs 和控制器保持在 target 下。与下载页合并后须按常规构建重新生成插件资源。

## 对照结果

* 原有 Mihomo 规则注入让 github.com 的 REJECT 变为 Fixture。相同配置现在第一条仍为 REJECT。
* 代理中途停用原先给出 aria2 错误 1。现在暂停指定代理的任务，未连接时拒绝继续，恢复后沿用原 GID 和断点。
* 停止订阅曾读取另一个端口的无效快照并报告凭据格式错误。现在保持该快照原状。停止对应加速器仍会检查快照并在失败时保留监听。
* 节点筛选到八条以下曾销毁输入框。现在筛选零条后可继续输入，Escape 恢复完整列表。

下载页继续使用既有 transfer.add/action/recover/verify/list、settings.update、status.downloads。浏览器重复移交返回原任务时额外提供 reused。status.routes 仅描述本机可用出口，宿主的显式代理和例外仍优先。没有跨身份、跨目标或跨校验值合并任务。

## 合版复验

用正式脚本重新生成插件并核验两个引擎。以下命令在已有相应依赖、引擎和离线 Cargo 缓存时运行。独立编译桌面前端到 .build/compiled，避免写入已安装目录。若共用 node_modules 的目录联接使 Vite 无法解析依赖，给本地临时 Vite 配置中的 resolve 加上 preserveSymlinks。

~~~powershell
$env:PYTHONPATH=(Resolve-Path core/src).Path
$env:PYTHONUTF8='1'
$env:CARGO_NET_OFFLINE='true'
$env:npm_config_offline='true'
$plugin="core/src/lamtools_core/plugins/bundled/network-exploration"
python scripts/prepare-network-plugin.py
Push-Location core/desktop
node node_modules/vite/bin/vite.js build --outDir ../../.build/compiled
Pop-Location
git archive -o .build/baseline.zip b3768376449ce5097d66afee87de3c2ceac52561 "$plugin/controller"
Expand-Archive .build/baseline.zip .build/base
cargo build --offline --locked --manifest-path ".build/base/$plugin/controller/Cargo.toml" --target-dir .build/baseline-target
python core/tests/easynet_windows/accept_upgrade.py
python core/tests/easynet_windows/accept_combined.py
~~~

* accept_upgrade 在临时目录内交替启动旧版与新版可执行文件，验证旧版回写后再次升级时采样周期、并行数和关闭加速的选择。旧版本身仍执行原来的启动策略。旧版不保留未知顶层字段，新版把加速偏好写入可往返的 settings 对象，读取时提取，不允许通过 settings.update 修改。
* 另一个用例仅在测试中显式传入本地加速与直连两个候选，以免回环绕过规则掩盖中断。传输过程中关闭真实加速端口，要求同一文件以非零 Range 续传并核对摘要。
* accept_combined 用无头 Chromium 从桌面菜单打开下载，加载正式插件文档和真实消息端口。FastAPI 测试宿主只在回环监听。语音和更新的原生状态、注册清单及应用服务为夹具，文件下载走插件操作分发、NetworkRuntime、发布构建的 Rust 控制器、Mihomo 和 aria2。禁用真实外部请求。检查窄宽布局和沙箱权限，Enter 启动，停用代理后同一任务暂停，恢复代理后从界面继续、校验，再用鼠标新建并取消。截图写入 .build/host-*.png。未启动 Tauri 或实际安装应用、语音及更新。
