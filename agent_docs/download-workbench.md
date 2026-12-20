# 下载工作台：视觉、接口与验收

user:“6Astra max 重做这个界面 UI，完全重做，按照最优秀的前端设计来做”+(下载页真实组件重做，保留后台与任务身份，不借 UI 改动另建下载引擎)。

## 视觉与复用

- 面向工作台而非网络仪表盘：标题与背景下载说明，应用/组件，文件队列。去掉下载路由重复的网络速率顶栏；文件真实速度留在列表上方。
- 一套任务行：36px 图标、任务名/版本、阶段/容量、真实百分比、尾部操作。窄窗使用28px图标与换行，长文件名不能挤掉控制。
- `download-workbench.css`：`.download-section` / `.download-row` / `.download-row__meta` / `.download-row__progress` / `.download-composer` / `.download-options`。
- 颜色只衍生自 `--theme-main-{background,text,border,subtle-background}`、`--theme-control-{solid,text,background}`、`--theme-composer-{background,text}`。主按钮遵循 Sunday 主控件反色；错误用原有 `--red`，焦点用原有 `--blue`。
- 字体与尺寸使用 `--font-sans`、`--type-*`、`--radius*`、`--interaction-*`、`--dur-*`。不创建第二套品牌色。
- 控件：`.btn`、`SundaySegmented`、`UiSelect`；文件详情/更多选项/设置使用明确展开状态与可访问名称。原生 `<progress>` 承载可读进度，未知总量/校验/解包不伪造百分比。

## 实际编辑边界（给 EasyNet Rust/UI 并行工作）

| 所属 | 文件 | 责任 |
| --- | --- | --- |
| 原生宿主 | `core/ui/src/components/CoreSplitPluginPage.vue` | 仅下载路由工作台壳与单滚动 |
| 原生任务 | `core/ui/src/components/ManagedDownloads.vue` | 四类现有任务的展示、原始调用与状态读取 |
| 沙箱桥 | `core/ui/src/components/PluginDocumentFrame.vue`、`plugins/downloadDocumentLayout.ts` | 现有握手口上的有界高度通知、主题token传入 |
| 共享样式 | `core/ui/src/styles/download-workbench.css` | 下载页行式配方，供新代理/加速页复用合适部分 |
| EasyNet UI | `.../network-exploration/ui/src/TransferView.vue` | 文件任务展示与既有操作 |
| EasyNet 壳 | `.../ui/src/NetworkApp.vue`、`src/page.mjs`、`browser.mjs` | transfer隐藏重复顶栏、导入共享CSS、回报内容高度 |
| 构建物 | `.../ui/page.mjs`、`style.css` | 由源文件构建，勿单独手改 |

Rust 重构可替换内部实现，但请保持以下接口/数据语义，避免再次做另一版下载页。

### 文件任务（既有契约，未新增权限）

- 会话：`state`、`tasks`、`busy`、`error`、`notice`；`run(method, params, successCopy?)`、`loadTasks()`、`refresh()`、`pickDirectory()`、`openFile(path)`。
- `transfer.add`：url、可选filename/directory、connections、route、sha256、可选bytes_per_second。原有默认值与验证继续由后台负责。
- `transfer.action`：gid，action=`pause` / `resume` / `cancel` / `first` / `limit`；限速附bytes_per_second。recoverable继续调用 `transfer.recover` 后 resume。
- `transfer.verify`：gid；`settings.update`：revision+settings.download（directory/concurrency/max_tries/bytes_per_second）。
- 展示字段：gid、filename、source、status、completedLength、totalLength、downloadSpeed、directory/path、errorText。status保持active/waiting/paused/recoverable/complete/error/removed等现值。
- 暂停/继续/取消只在后台本来支持的任务状态显示；工坊训练不能被误当成可取消的下载。
- 沙箱仍不启用 `allow-forms`。新建下载的按钮与输入框 Enter 显式触发同一个 `add()`，不依赖浏览器的原生表单导航。此问题是在真实 Edge iframe 操作中发现的，单纯组件 `submit` 测试不能覆盖。

### 官方四类任务（宿主专有，未交给 sandbox）

- `native_dictation`：status/install/cancel_install；`native_read_aloud`：status/install/cancel_install、workshop_download_status/workshop_download_prepare/workshop_cancel_prepare。
- `update.status` / `update.check` / `update.download` / `update.cancel` / `update.install`。不新增自动启动/安装行为，不改变原入口。
- 各入口读取同一后台任务；本页不会为显示进度重复启动。原生下载只具备停止时，按钮明确叫“停止”，不伪称无损暂停。

### 单滚动消息

`{type:'sunday:document-height', height:number}` 是纯布局事件，不是 RPC。只在宿主明确 `contentHeight`、当前路由 `easynet:transfer`、当前已验证 challenge 的 MessagePort 生效；只接受160..40000之间有限整数。断开的旧port、其他route、无效高度不生效。iframe仍是 `allow-scripts allow-downloads`，无same-origin、无新operations。

`CoreSplitPluginPage` 以页面签名key重新挂载文档，切页释放旧会话。超过40000px的极大队列用有界内部滚动保留可达性，正常列表只滚动宿主。

## 已完成的验证

- Windows Edge，真正编译后的桌面UI + 真正sandbox入口，不是独立静态图；任务值为隔离夹具模拟数据，所有截图明确标注。
- 设置→语音启动STT→更多→下载→文件暂停/继续/取消→返回语音设置仍45%；安装调用只有1次。
- 1280、620、420px；420px宿主/子页宽度412，scrollWidth412，无横向溢出。设置展开/收起时iframe高度随内容恢复。
- 真实键盘ArrowRight切换文件筛选；中文/英文、浅色、系统高对比、减少动态效果；长文件名、失败、空列表、校验、解包、训练；原生连接中断后按钮禁用，恢复后再次可用。
- 9个针对性组件/契约测试文件、18个用例通过，包括当前端口/旧端口边界、非法高度、切页、原生阶段与按钮/Enter；类型检查有197条已有诊断，与b376837基线按checkout路径规范化后逐行相同，没有新增。
- 补做真实文件链路：从现有安装只读复制 controller 与 aria2，另建配置、端口及下载目录，不接入用户服务。aria2与仓库记录的校验值一致；通过同一个编译后的下载入口下载本机16MiB样本，暂停1.2秒字节数不增长，继续后文件字节数与SHA-256一致，页面校验返回值，再建第二项并取消。此项只证明文件下载操作；官方模型/更新任务状态仍为模拟值。
- 未做发布、Constant更新或真实模型大包下载。录屏不是此轮终验条件；截图来源于完成交互验收的真实编译UI。
