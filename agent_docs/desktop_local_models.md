# Sunday 桌面本地模型

(在 Sunday 内看计划、运行、调用及停止，不需要额外打开管理器。)

## 怎样使用

在 Windows x64 桌面端打开「设置 → 模型 → 本地模型」。首次配置也有同名入口。打开「智能推荐」会读取本机余量，匿名向 Hugging Face 核对所选公开版本的文件信息，不下载权重、不启动引擎、不扫描本机服务。设备信息、文件路径和账户凭据不会随查询发送。显存和内存的数字是可用量 / 总量，单位 GiB；磁盘和下载量按 GB 显示。没有读数不会填零。

- **智能推荐**：先看当前能容纳的型号，也可以筛选「通用」「编程」「轻量」，或点「全部」检查不适合的原因。展开「参数」确认量化、上下文、线程、温度、磁盘和运行组件。点击「下载并启动」即可取回固定版本、校验文件并启动本机服务；之后是否加入 Agent 模型目录由用户决定。勾选「仅用 CPU」可避开正在工作的 GPU。直连失败时，页面仍显示本地清单；可以手动改用第三方 hf-mirror.com。受限、私有或需登录的仓库不在入口中。
- **Strata**：选择 Qwen4-35B-A3B 的 Compact 或 Balanced，点「查看部署计划」。未缓存控制组件时，检查会取约 64 MB 官方控制组件，不下载模型。下载量、引擎缺失提示和磁盘空间取自本机预检。Strata 控制组件 0.1.79 在关闭识图时也会随附 893,190,144 字节视觉文件，官方预检未计入；Sunday 在本机缺少该文件时把约 0.9 GB 计入估算。首次校验已下载文件可能较慢；未提供进度时按实际耗时显示，不显示虚假的百分比。展开「模型文件夹」可核对路径。「更改」打开文件夹选择器，选择 Strata 数据根目录（内部含 models 子目录），不会搬走旧文件。切换目录会使旧计划失效。确认后才下载并启动；Hugging Face 不通时，可手动选用 hf-mirror.com 镜像，此选项仅对本次模型下载有效，校验仍由 Strata 执行。不用时点「取消」或「停止运行」。预检不是显卡推理通过。
- **GGUF**：选择 GPU（Vulkan）或 CPU，用桌面文件选择器选可信的本机 GGUF。确认后按需准备 llama.cpp，不搬动、不复制原文件。换了文件位置要重新选择。
- **已有服务**：只请求所选本机端口的 OpenAI 兼容模型列表。选择型号后保存前会复查，只启用选中的一个。需要密钥的服务用原有自定义供应商入口。这里不负责启停外部服务，也无法保证外部服务本身没有使用云端。

托管服务实际就绪后点「添加到模型目录」，在同页的「调用台」或聊天模型选择器使用。添加不改现有对话，首次引导只给空白场景设置初始选择。一次托管一个服务；退出后保留文件和配置，下次从「最近运行」重新准备，未经确认不占用显卡。

## 推荐依据与下载约束

(只展示可复核的权重来源与容量估计，确实能启动才登记为运行中。)

- 清单在 `local_models/hub.py`，不是全站任意仓库搜索。当前 10 份公开 Apache 2.0 文本 GGUF：Qwen3、Qwen2.5 Coder、SmolLM2；其中 SmolLM2 135M 为 bartowski 社区量化。升级时按 [HF 下载说明](https://huggingface.co/docs/huggingface_hub/en/guides/download) 固定完整提交号，核对公开仓库、许可、文件大小、LFS SHA-256、GGUF 兼容性和原始架构。禁止引入远程脚本或来自前端的自定义下载地址。
- 内存保守按完整权重 + FP16 KV 缓存 + 640 MiB 估算。额外留出 2 GiB 物理内存和 3 GiB 系统提交额度。已识别 NVIDIA 显存且有系统 Vulkan 加载器时，评估 GPU 自动分层，再为驱动留 1 GiB 显存；未知显卡按 CPU 评估，未知内存或提交额度不推荐。依次试 8K、4K、2K 上下文，SmolLM2 上限 4K。排序偏好能完整放入显存的模型，CPU 和机械盘降低大文件优先级，非实测跑分。
- 下载与磁盘需求不同：缓存命中只按文件大小预估，无论是否联网，均先核对哈希才加载。分别考虑权重、组件包、解压临时目录所在卷，保留 1 GiB 余量。用 Windows 卷的寻道惩罚属性估计 HDD / SSD，未知不猜。切换文件夹不搬动旧文件，权重放在所选目录的 `huggingface/<发布者>/`。
- 核对固定版本和文件哈希的请求只查所选公开型号，成功结果最多复用一分钟。429 按来源暂缓请求，不自动换镜像。瞬时连接中断最多自动续传两次，要求来源确认准确区间。取消或失败会清理本次临时部分，不会覆盖同名权重。运行时再次核对本机余量，部署过程中资源变化会保留已下载文件，需手动刷新后启动。

## Agent 如何使用

(模型加入当前目录即可选用；需要动手的任务先验证工具能力。)

1. 在「本地模型」中启动模型，点「添加到模型目录」。回到 Agent 对话打开模型选择器，选择该型号。如果之前手动停用了它，先在模型目录启用。停止服务后，对话不会切换到别的服务，也不会把这类错误当成临时故障反复重试。
2. 在托管模型运行期间，按需点「验证工具调用」。第一轮让模型请求固定的 sunday_sample 工具，应用只在内存中生成一个随机码，第二轮要求模型从工具结果读回该码。全程不读用户文件、不执行模型生成的指令。未通过不禁用普通对话；通过不代表所有工具都适用。
3. 实际 Agent 的文件与命令操作仍走原有权限机制。推理在本机不代表工具不会联网。外部服务的部署、启停与数据边界由其自身负责。

## 边界与维护

- 主窗口通过原生桥接访问本机 Core 的专用接口，独立令牌只用于控制；没有该桌面启动令牌时不注册接口。主窗口以外不提供托管能力。
- 托管服务只监听回环地址，按 Windows Job 归属判断就绪、授权与停机。模型请求使用每次启动生成的密钥，不写入供应商记录。Strata 使用临时配置目录；停止时清理该目录。外部连接不伪造密钥。端口被其他进程占用时拒绝代用。
- 组件缓存、登记表和引擎保存在 Core 配置目录的 local-models 下。Strata 数据目录默认在其 models 下，可通过目录选择器单独指定；不把临时运行密钥写入登记表。运行组件按 [Strata v0.2.30](https://github.com/Niko1221/Strata/releases/tag/v0.2.30) 和 [llama.cpp b13171](https://github.com/ggml-org/llama.cpp/releases/tag/b13171) 的发行包锁定尺寸及 SHA-256；更新时复核真实计划字段、配套文件是否计入下载量、启动参数、启停和流式输出。Strata 引擎和模型由官方控制组件管理。
- 可选：启动桌面程序前，在该进程环境中将 `SUNDAY_LOCAL_MODELS_DIR` 指向已有的独立安装根目录（含 `packages`、`components`、`models`）。只影响本地引擎、模型文件与登记表，不改变会话或供应商配置。必须是可信的本机目录；不要使用共享路径。目录不可用时禁用本次部署，不在系统盘另行下载。
- Strata 和手工导入的 GGUF 计划一次有效，10 分钟过期。智能推荐则在点击时重算并核对选择、目录和本机资源。停机会中断当前生成，不删除原有模型和目录配置。当前托管的千问四按 32K、单并发、纯文本运行，启动时关闭视觉、MTP 及额外推理预算。兼容接口未传推理字段时不会让模板默认的 high 耗尽短回复额度。其他模型的工具调用与推理块以实测为准。
- 优先把 Qwen4 放在固态硬盘上。Windows 的实际可用内存与剩余提交额度是两条不同的限制。识别到 NVIDIA 显卡且提交余额低于 20 GiB 时，采用文件映射和 1024 的分块预填充；不超过 16 GiB 且仍有 8 GiB 以上显存空闲时，额外为系统预留 2560 MiB 显存。实际分配由引擎决定。
- 托管 Strata 和智能推荐模型启动、运行时，如果剩余提交额度低于 2560 MiB 或物理内存可用量低于 1280 MiB，Sunday 会停止自己的模型实例，不调整系统页文件，不关闭其他程序。读数缺失不视为耗尽。
- 集成需同时更新 Tauri、Python Core 和前端，完全退出再重新启动；仅前端热更不够。

## 复验

在仓库根目录的 PowerShell 中，使用项目已有依赖和 Tauri 开发资源。下列测试不使用日常模型配置。

```powershell
$env:PYTHONUTF8='1'
$env:PYTHONPATH="$pwd\core\src"
$env:LAMTOOLS_HOME="$pwd\.tmp\local-models-qa"
$env:LAMTOOLS_CORE_CONFIG_ROOT="$env:LAMTOOLS_HOME\core"
$env:LAMTOOLS_PROJECTS_ROOT="$env:LAMTOOLS_HOME\projects"
python -m pytest --allow-dirty -q core/tests/test_hf_local_models.py
python -m pytest --allow-dirty -q -s core/tests/test_desktop_local_models.py core/tests/test_local_model_workspace.py
Push-Location core/ui
node node_modules/vitest/vitest.mjs run tests/hf-local-models.test.ts --pool=forks --maxWorkers=1
node node_modules/vitest/vitest.mjs run tests/desktop-local-models.test.ts tests/local-model-workspace.test.ts
Pop-Location
cargo test --manifest-path core/desktop/src-tauri/Cargo.toml --locked --offline --test local_model_bridge
Push-Location core/desktop
node node_modules/vite/bin/vite.js build
Pop-Location
```

智能推荐的实际联网复验请在独立目录中进行：选择「轻量 → SmolLM2 135M」，确认 CPU、4K、文件约 92 MB（缺少 CPU 运行包时另取约 26 MB）。点击一次「下载并启动」，等待服务就绪，加入模型目录后在「调用台」发一句测试提示，确认确有文本回包。停止，从「最近运行」复启，再停止。小模型回包不等于 Agent 工具调用验证通过。

真实发行包冒烟默认跳过。复验时先把以下三个文件放在同一个独立目录，并将环境变量 SUNDAY_LOCAL_TEST_FILES 指向该目录，再执行上面的 Python 测试。只运行两份 Strata 计划和一个 CPU 小模型，不部署 Qwen，也不选择 GPU。

- strata-control-0.1.79-windows-x86_64.zip
- llama-b13171-bin-win-cpu-x64.zip
- SmolLM2-135M-Instruct-Q4_0.gguf，SHA-256：bcc3af2849ad6095af57e9b5cd43775256efdc66e306acb529172f92d0c04b03

人工复验：选择一个小 GGUF、选 CPU，启动后保存，在调用台跑一句话；停止后原记录不能再向旧端口发送请求，重新准备后能继续生成。另在空白配置下走一次「首次配置 → 本地模型 → 偏好」，重启后不应要求填写云端密钥。

**真实千问复验（可选，实际占用显卡）**：仅在空闲时，将 SUNDAY_QWEN_TEST_ROOT 设为有完整 Qwen4-35B-A3B Compact、已缓存控制包及已安装引擎的独立 local-models 目录。不要使用正在运行的实例或日常配置。再执行：

```powershell
python -m pytest --allow-dirty -q -s core/tests/test_local_model_qwen.py
```

这项测试要求预检确认不缺权重和引擎，再启动实际模型。先从 Sunday 模型配置路由流式计算折扣并核对用量，再验证双轮工具调用，最后让 turn.start 在临时项目读取随机 CSV，逐字比较答案。只读权限控制执行边界，测试专用 loadtools.jsonc 则把 chat 模式传给模型的工具描述限制为 read_file、list_dir 两种。测试不会更改日常权限和工具设置。结束后关闭独立实例，保留模型文件。未设置该变量时只检查测试夹具，跳过真实千问调用。
