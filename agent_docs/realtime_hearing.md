# Windows 实时听觉开发交接

这条分支以公开标签 `v0.4.6`（`af72a734`）为起点。第一次提交 `bcf9e5c` 对应原有的 12 文件接入补丁。后续提交是本轮新增的运行、容错和验证工作。没有替换安装版，没有改动默认模型供应商或使用设备的授权。

## 从哪里接手

- 干净的 0.4.6 源码可直接在独立目录检出本分支。第一次提交的父版本和交接方的本地提交标识不同，原补丁在公开标签上可以直接应用，12 个结果文件统一换行后与原补丁的源码快照一致。
- 已有初版接入的工作副本先检查 `git status`，保留原有未提交工作。仅提取 `bcf9e5c` 之后的增量。在目标目录用 `git apply --check` 检查，避免重复套用初版。以下命令从本分支的仓库根目录运行，输出位置可自行选择。

```powershell
git diff --binary --output=../hearing-increment.patch bcf9e5c HEAD
git diff --binary --output=../hearing-full.patch af72a734 HEAD
```

- 新版 Sunday 需要移植。对照公开 `v0.4.14` 的原有文件，第一版补丁在五个文件不能直接应用。以 0.4.6 为共同基准进行文件级三方合并预检时，当前分支涉及的十份既有文件中有五份需要处理冲突，见下表。仅核对源码，未构建新版。
- 回退时退出独立工作树，切回原版本。需要在已应用补丁的独立副本撤销时，先对同一份补丁运行 `git apply -R --check`，无冲突再用 `git apply -R`。不改写共享分支历史。测试档案与源码分开保存。

|移植位置|应保留的行为|
|---|---|
|`core/src/lamtools_core/local_models/dictation.py`|保留新版采集和调试路径，新增原生端点来源、元数据校验和应答容量。|
|`core/src/lamtools_core/local_models/realtime.py`|保留新版输入消费语义，把 `hearing` 交给接收方。按原文字数回执，去重不依赖标注后长度。|
|`core/src/lamtools_core/local_models/realtime_agent.py`|保留新版运行中接收引导、等待响应及确认机制。按新版消息结构传递已标注的正文，停止检测仍读原文。不要将旧版 `whole_turn` 参数直接塞到新版边界字段。|
| `core/desktop/src/realtimeSession.ts` | 保留新版分动作错误提示、超时与中止语义。需要在错误被包装前识别接收回执正文时的断连，只有同一原生输入能按原序号重试。 |
| `core/desktop/tests/realtime-session.test.mjs` | 文件末尾各自新增了用例，保留两组，更新开始会话的来源断言，并复查新版语音播报行为。 |

## 原生端点和说话人

实时会话的 `begin` 请求指定 `turns=true` 和 `boundarySource=stt_native_endpoint`。普通听写仍走原路径。只在引擎 `is_endpoint()` 且有文字时发一对 `stt_commit` 和 `stt_turn_end`。尾静音参数为 0.48 秒，实际等待另测。语音活动、标点、身份切换、固定时长、手动结束都不能触发提交。结束时允许显示尾句。原文、落盘和字符偏移不带身份标签或双竖线。

`speechNode.hearing` 包含 `start_ms`、`end_ms`、`boundary` 和 `spans`。分段时间单调，所有分段的文字拼接必须严格等于原文。标签为用户、其他人、未确定。注册人未必在对助手说话。低置信标签保留，`supported` 仅反映局部投票一致。每次提交只使用截至该端点的可见窗口，最多保留前一段末尾 720 ms 的上下文参与归属判断。已提交的结果保持不变。声纹计算与出字并行，最多一包在途。普通草稿不用等声纹，原生端点和结束尾句会等到当前包处理完毕，重开会话也先等旧任务结束。两个会话声纹中心还未齐备时，跳过无法产生有效确认的辅助窗口计算，保留时间位置。连续的未确定窗口最多补两个，前后各需两个同一身份的连续窗口，已知的不同身份不跨越。

原生回执与原文的 Unicode 码点数一致。客户端同一时间只传一个输入，遇到连接中断或超时时仅对带身份的原生输入用原序号重试一次。服务端只保留最近一份请求的摘要和回执，同序号且内容相同时返回原回执，旧消息不会二次入队。桌面控制器收到正确回执后才向原有字幕组件发带身份和 `||` 的显示事件。字幕组件沿用原有长度、动画和可见性限制。控制器传输上限为每次 16,000 个码点，不通过切段规避上限。

无档案、档案不可用或声纹计算失败时仍返回原文，以未确定标示。发生设备或听写进程故障后开启新会话，丢失的音频无法恢复。离线回放支持同速、同长、同步的播放参考，追踪最多 400 ms 的时延。桌面保留 WebView 消回声请求。普通麦克风没有同步参考时不会启用这个数字抵消器。

原有的停止操作检测仍按整段原文匹配，旁人的短促停止语也可能影响正在执行的任务。身份估计只提供上下文，没有新增指令过滤或唤醒词。

## 最短回放路径

使用 Windows x64、Python 3.14 x64 和已安装的 Core 依赖。以下命令在仓库根目录运行。把现有语音资源和测试 WAV 路径放入进程环境变量 `HEARING_ASSETS` 与 `HEARING_WAV`。资源目录含已校验的 `runtime-2.0.4/` 和 `mixed/`，固定版本与哈希见 `core/src/lamtools_voice/dictation_files.py`。WAV 为单声道有符号 16 位 PCM，采样率 16 或 48 kHz。先用没有个人档案的方式试跑。

```powershell
$env:PYTHONPATH = (Resolve-Path core/src).Path
$env:PYTHONUTF8 = '1'
python -B core/scripts/hearing_replay.py --assets "$env:HEARING_ASSETS" --wav "$env:HEARING_WAV" --no-profile --real
```

在交互式终端，原速回放和手动收音会先显示一行可更新的草稿。它没有身份标签，不会产生提交，重定向输出时省略。`--metrics-only` 只显示统计。用 `--reference` 传入同步播放 WAV。可加 `--multipath` 比较实验性多径抵消。该选项在两个次要相关峰连续三包稳定、且联合拟合确有改善时才使用，条件不全则退回单路径。只用合成回声验证过这些条件，漂移和真实房间仍需现场评估。只有显式选择 `--mic` 才会载入可选依赖 `sounddevice` 并尝试采集音频，支持 16 与 48 kHz。文件回放不需要麦克风，也不调用对话模型或外部工具。

## 可选的本机声纹

已有有效档案时，默认查找当前账户 `%LOCALAPPDATA%/Sunday/hearing-profile-v1`。测试使用 `--profile-root` 单独指定其上两级目录。不得把个人档案、原声或转写放入源码目录。在同一进程中使用注册与识别接口时，每次仍校验资源，使用同一份已固定的原生扩展，避免重复注册或垃圾回收后丢失结果类型。两个声纹 ONNX 模型需要另行取得授权并在本地提供，路径及哈希见 `hearing_tracker.SPEAKER_MODELS`。项目不附权重或注册数据。

更换账户后，使用原有注册流程，或用以下通用工具新建测试档案。通用工具使用三条单人独白，以及一至八条明确不含该说话人的对照语音。录音均为 16 kHz 单声道 PCM16 WAV，每条建议 12 至 30 秒，最多读取前 45 秒。训练和评测录音分离。这个简化注册方式和已有个性化档案的训练数据不同，效果需要独立评估。

```powershell
$profile = Join-Path $env:HEARING_TEST_ROOT 'Sunday/hearing-profile-v1'
python -B -m lamtools_voice.hearing_profile --assets "$env:HEARING_ASSETS" --models "$env:HEARING_MODELS" --output "$profile" --target "$env:REG1" "$env:REG2" "$env:REG3" --background "$env:CONTRAST"
python -B core/scripts/hearing_replay.py --assets "$env:HEARING_ASSETS" --wav "$env:HEARING_WAV" --profile-root "$env:HEARING_TEST_ROOT" --real
python -B core/scripts/hearing_smoke.py --assets "$env:HEARING_ASSETS" --wav "$env:HEARING_WAV" --profile-root "$env:HEARING_TEST_ROOT" --real
```

`HEARING_TEST_ROOT` 使用 Git 仓库之外的新私有目录。工具拒绝覆盖已有档案。两个模型保留原文件，`trial0/1.dat` 和 `read0/1.dat` 由当前 Windows 账户的 DPAPI 加密，生成后回读验证。独立回放只打印文本。子进程检查在临时目录短暂写入原文日志，退出时清理，核实日志顺序、重复投递、回执和停止尾句。对话队列与工具断开。

## 专项验证

安装本版本对应的 Core 测试依赖、桌面端 TypeScript 和 UI 锁定依赖后运行。以下用例不采集现场音频。

```powershell
$env:PYTHONPATH = (Resolve-Path core/src).Path
$cases = (Get-ChildItem core/tests/test_hearing_*.py).FullName
python -B -m pytest --noconftest -q $cases core/tests/test_dictation_conversation_bridge.py::test_explicit_native_boundary_source_is_selected_for_the_worker_not_other_listeners
node --test core/desktop/tests/realtime-session.test.mjs
Push-Location core/ui
try { .\node_modules\.bin\vitest.cmd run tests/windows-realtime-controller.test.ts -t 'native hearing' } finally { Pop-Location }
```

`core/scripts/hearing_dialogue.py` 使用合成文本和独立的本地 llama.cpp 测试进程，模型不得连接真实工具。只向 IPv4 回环地址发送合成对话，期望答案留在评分端。先用模型本地路径、单槽、禁用思考和外部工具的离线模式启动测试进程，将其端口填入 `HEARING_TEST_PORT`。需要鉴权时通过 `HEARING_TEST_KEY` 提供测试密钥。再运行以下命令。

```powershell
python -B core/scripts/hearing_dialogue.py --port $env:HEARING_TEST_PORT
```

每轮只记录一个打开、搜索或等待的模拟选择，动作名没有执行接口。比较每个动作的时点、顺序、目标和次数，空白会话单列。站名统一大小写、空格和常见别称，搜索词保持原样。`--variant ab` 使用同一模型比较原始提示和附带已完成操作记录的提示。操作记录只取该模型在之前各轮的实际选择。两种提示都不含期望动作、预期站点或说话对象答案。`audit_exact` 额外核对搜索站点、输出格式和带多余目标的等待动作。这个实验不覆盖真实桌面和任意生产模型。
