# Windows 实时听觉开发交接

这条分支以公开标签 `v0.4.6`（`af72a734`）为起点。第一次提交 `bcf9e5c` 对应原有的 12 文件接入补丁。后续包含听觉运行、容错和验证工作，以及单独提交的 Android 构建修复。没有替换安装版，没有改动默认模型供应商或使用设备的授权。

## 离线对照实验

要比较同一段混音换登记人之后的转写，见[目标说话人实验](hearing_target.md)。其中包括公开材料、按说话人划分的训练与评测、CPU 推理和目前仍会误认旁人的条件。实验脚本独立运行，保留桌面全员转写路径。

## 从哪里接手

- 干净的 0.4.6 源码可直接在独立目录检出本分支。第一次提交的父版本和交接方的本地提交标识不同，原补丁在公开标签上可以直接应用，12 个结果文件统一换行后与原补丁的源码快照一致。
- 已有初版接入的工作副本先检查 `git status`，保留原有未提交工作。仅提取 `bcf9e5c` 之后的增量。在目标目录用 `git apply --check` 检查，避免重复套用初版。以下命令从本分支的仓库根目录运行，输出位置可自行选择。

```powershell
$voice = @(".", ":(exclude)core/android-host/**", ":(exclude)core/android-runtime/**", ":(exclude)core/ui/android/**")
git diff --binary --full-index --output=../hearing-phase2.patch a4fa4440 HEAD -- @voice
git diff --binary --full-index --output=../hearing-increment.patch bcf9e5c HEAD -- @voice
git diff --binary --full-index --output=../hearing-full.patch af72a734 HEAD -- @voice
```

- 上面三条只提取 Windows 听觉及验证文件，按工作副本当前状态选一份。已完整接入上一轮 `a4fa4440` 听觉代码时用 `phase2`，已含 12 个初版文件时用 `increment`，干净 `v0.4.6` 用 `full`。Android 构建修改留在原分支，不要求合作者一并采用。
- 已接入 `8d881b8e` 时，在本分支运行 `git diff --binary --full-index --output=../hearing-offline.patch 8d881b8e HEAD -- @voice`，一起取得多麦与单麦实验工具、测试和说明。`$voice` 使用上面的排除列表。
- 已接入 `75ebd4e7` 时，运行 `git diff --binary --full-index --output=../hearing-mono.patch 75ebd4e7 HEAD -- @voice`，取得其后的单麦工具、登记与回放检查、测试和说明。
- 已接入 `0aede7c9` 时，运行 `git diff --binary --full-index --output=../hearing-enrollment.patch 0aede7c9 HEAD -- @voice`，只取之后的增量。两条命令沿用上面的 `$voice` 变量。
- 新版 Sunday 需要移植。对照公开 `v0.4.14` 的原有文件，第一版补丁在五个文件不能直接应用。以 0.4.6 为共同基准进行文件级三方合并预检时，Windows 听觉改动所涉及的十份既有文件中有五份需要处理冲突，见下表。仅核对源码，未构建新版。
- 回退时退出独立工作树，切回原版本。需要在已应用补丁的独立副本撤销时，先对同一份补丁运行 `git apply -R --check`，无冲突再用 `git apply -R`。不改写共享分支历史。测试档案与源码分开保存。

|移植位置|应保留的行为|
|---|---|
|`core/src/lamtools_core/local_models/dictation.py`|保留新版采集和调试路径，新增原生端点来源、元数据校验和应答容量。|
|`core/src/lamtools_core/local_models/realtime.py`|保留新版输入消费语义，把 `hearing` 交给接收方。按原文字数回执，去重不依赖标注后长度。|
|`core/src/lamtools_core/local_models/realtime_agent.py`|保留新版运行中接收引导、等待响应及确认机制。按新版消息结构传递已标注的正文，停止检测仍读原文。不要将旧版 `whole_turn` 参数直接塞到新版边界字段。|
| `core/desktop/src/realtimeSession.ts` | 保留新版分动作错误提示、超时与中止语义。需要在错误被包装前识别接收回执正文时的断连，只有同一原生输入能按原序号重试。 |
| `core/desktop/tests/realtime-session.test.mjs` | 文件末尾各自新增了用例，保留两组，更新开始会话的来源断言，并复查新版语音播报行为。 |

## 原生端点和说话人

### 轻声发言和回执

Windows 实时会话收到含文字的临时听写时，即使音量很低，语音活动检测还没确认有人说话，也能先显示草稿。草稿本身不会压低播放音量或把文字发给助手。引擎撤回草稿时清除旧文字。长时间没有新文字或明显声音时关闭预览，重复的相同草稿不会反复打开字幕。手动静音会让静音前仍在途的临时结果失效。

只有服务确认收到原生发言后才显示带身份和 `||` 的提示。下一句已经开始时，上一句的回执保留原身份，不替换新草稿。听写请求失败或积压排空时，已提交的发言仍可收到回执，结束尾句不会作为新请求发出。设备断开或持续五秒收不到音频时，实时模式仍会退出，需要重新进入。

在 `core/ui` 运行 `npm run test:contract -- tests/windows-realtime-controller.test.ts tests/desktop-subtitle-link.test.ts tests/dictation-presentation.test.ts --maxWorkers 1 --no-file-parallelism` 可复查上述字幕和回执时序。这些测试模拟音频和服务响应。测量现场延迟还需分别记录采集、识别、字幕绘制、原生停顿与助手响应。

### 提交和身份约定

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

### 稳定底噪对照

对同一份 16 kHz WAV 分别运行上面的命令和加上 `--steady-noise` 的命令，可试验四个频带的保守衰减。每 10 ms 使用先前数据确定的增益，最多参考过去 800 ms。开头 320 ms 和不足 160 ms 的最后一包保持原声。计时包括前处理，识别器继续独立决定是否提交。默认不启用。该实验单独使用，不能同时选择麦克风、48 kHz 输入或同步回放参考。稳定元音和轻声也可能被削弱，不能替代说话人分离或回声抵消。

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

## 对比长登记音中的典型片段

如果较长的独白会让系统把朋友的声音归给本人，可以另外建一份候选档案。保留原有目录。用同样的录音、同一版模型和另一份未参与登记的验证录音做对照。

```powershell
$candidate = Join-Path $env:HEARING_TEST_ROOT 'representative'
$newProfile = Join-Path $candidate 'Sunday/hearing-profile-v1'
python -B -m lamtools_voice.hearing_profile --assets "$env:HEARING_ASSETS" --models "$env:HEARING_MODELS" --output "$newProfile" --target "$env:REG1" "$env:REG2" "$env:REG3" --background "$env:CONTRAST" --representative
if ($LASTEXITCODE) { throw '候选登记失败' }
foreach ($root in @($env:HEARING_TEST_ROOT, $candidate)) {
    python -B core/scripts/hearing_replay.py --assets "$env:HEARING_ASSETS" --wav "$env:HEARING_WAV" --profile-root "$root" --require-profile --real
    if ($LASTEXITCODE) { throw '回放未完整使用指定档案，本次比较作废' }
}
```

`--require-profile` 仅用于指定了 `--profile-root` 的 WAV 文件回放。缺少可用档案、跟踪中途失效、空文件、读取不足或中断都会导致该次比较失败。它不保证每句话都能认出人。普通回放不加此项时，若出现 `No usable enrollment`，所有人都标为未确定，不能据此比较档案。

两份档案都可以加 `--voice-range`，对比时两边的选项要一致。命令不会切换日常使用的档案。回退时继续使用原来的 `--profile-root`。新参数只在登记阶段生效，不需要给朋友注册，不新增实时模型或固定等待。启用补听时，身份判断变化可能改变补听次数。已有档案不会自行改变。

每路声纹分别使用 1.28 秒窗口。原登记要求、质量检查及旁人对照不变。候选方法按一个本人窗口与全部本人窗口的余弦相似度中位数排序，同分时保留录音顺序。选择最靠前的五个窗口，权重按 4、3、2、1、1 分配。总权重仍由本人和对照各占一半。这样会减少少见声线的影响，也容易漏掉和常用声线不同的短回应。

### 这次具体测到了什么

冻结方法后，在 [MagicData-RAMC](https://www.modelscope.cn/datasets/MagicData/A_CHINESE_CONVERSATIONAL_SPEECH_CORPUS/summary) 的两场保留对话中分别轮流登记两位说话人。每位只使用自己的独说片段作为登记音，和评分语音间隔至少 10 秒。登记音事先从同场较后部分提取，模拟已有档案。使用 [AISHELL-1](https://www.openslr.org/33/) 训练集另外 32 人提供固定的对照声音。两种方法都从同一组完整登记片段拟合，直接比较声纹计算，未启用音高扩展或文字复核。两场对话的音频末尾均补 2.4 秒静音，仍只使用原生停顿。对照双方保留同一台电脑上主识别器给出的文字和停顿时刻。只统计停顿时已经收到的音频，结束尾句不作为提交。

| 保留对话中的指标 | 原方法 | 候选方法 |
| --- | ---: | ---: |
| 归给本人的文字编辑数，参考共 748 字 | 176 | 119 |
| 已对齐旁人字中归给本人的字数 | 82 / 739 | 24 / 739 |
| 已对齐本人字中没有归给本人的字数 | 3 / 739 | 5 / 739 |
| 归为未确定的输出字数 | 116 | 7 |
| 完整命中的一至三字短句 | 5 / 6 | 4 / 6 |
| 完整命中的较长句 | 10 / 42 | 11 / 42 |

文字编辑数按各登记人分别计算增删替换后求和。角色漏识和误识先忽略身份把整场输出与原标注做一次编辑对齐，再检查对齐字的角色。插入和删除计入文字编辑数。整句按各场先筛出本人文字，要求能在时间相交的提交中连续找到原文，同一次出现只用一次。该口径允许跨过中间归给其他身份的文字。四人的编辑数分别为 58→6、71→65、30→32、17→16。净减少的 57 处中有 52 处来自一位说话人。两场没有标注到同时开口的情况。

另在 [AliMeeting](https://www.openslr.org/119/) 已用于开发的 9 场会议上做 17 种登记对照。取第一路麦克风，前 110 秒内登记，120 至 240 秒评分，保留已有对照的 16 毫秒延迟。会议的整句统计遇到其他身份的文字就断开，不能与前表的整句数字直接合并。本人文字编辑数从 2,230 降到 1,931，参考共 3,490 字。12 组改善，1 组持平，4 组退步。短句命中从 23/123 降到 20/123，较长句从 23/164 升到 24/164。两台电脑的原生停顿记录有差异，以上新旧方法均用同一台电脑的同一批提交做比较。

这两组对照均为离线回放。真实游戏、扬声器回放、不同麦克风和短答仍需单独复测。建议把原档案和候选档案放在独立位置，优先核对朋友的话有没有被误认，以及自己轻声回应时有没有漏字。保留原方法为默认值。

## 本地增强

两种增强独立生效。旧档案和只装流式模型的机器可以继续使用。无需在游戏与聊天间切换，也没有新增唤醒词。

### 扩展声纹覆盖

使用上面的注册命令并加 `--voice-range`，输出到新的私有目录。注册时对三份本人录音和背景对照分别提取原声以及上、下 2 和 4 个半音的短窗参照。重采样会同时改变音高与时长，不能替代真实耳语、距离变化或换麦克风录音。附加文件 `range-v1.dat` 使用当前 Windows 账户的 DPAPI 加密，并与本次注册的两个原声中心绑定。不能把其他人的扩展档案混用。旧档案缺少该文件、附加文件不完整或绑定不匹配时保留原声纹识别。

运行时复用当前两种声纹模型已算出的短窗向量。只有两种模型对同一个偏移量给出一致证据，得分高于所有音高的背景参照并留有余量，而且当前窗口本身和前后两侧都有支持，才考虑调整。明确标成旁人时比未确定需要更多连续证据。扩展参照改变说话人归属时只能标低置信。人声相似、真实多人重叠和回放本人录音仍有误认风险。

### 确认两项增强确实启用

在准备好下方的补听资源并完成带 `--voice-range` 的新注册后，使用同一段未参与注册的 WAV 进行对照。以下命令中的 `HEARING_TEST_ROOT` 要指向新档案所在的根目录，`HEARING_WAV` 指向测试音频。只检查配置和计时可保留 `--metrics-only`。需要逐字对照时去掉它，并把输出留在本机。

```powershell
python -B core/scripts/hearing_replay.py --assets "$env:HEARING_ASSETS" --profile-root "$env:HEARING_TEST_ROOT" --wav "$env:HEARING_WAV" --real --require-enhancements --metrics-only
```

`--require-enhancements` 仅用于 WAV 回放。缺少任一增强会在开始前失败，回放中降级会在结束时报告失败。两者均可用时，标准错误流会输出 `voice_range=on review=on review_calls=N`。最后一项计的是补听尝试次数。为零时没有触发补听，即使触发也可能保留原字。此检查不更改主程序配置。使用旧档案和不带补听资源的模型目录作为基线对照时去掉这个参数。

### 在原生停顿时补听

此功能用于已注册声纹、使用 `mixed` 的实时会话。它通过本地模型复核少量低置信汉字。没有后台下载，也无需向服务发送声音。请先核对 [模型来源和适用条款](https://www.modelscope.cn/models/iic/speech_paraformer-large_asr_nat-zh-cn-16k-common-vocab8358-tensorflow1/summary) 及 [FunASR 的模型授权说明](https://github.com/modelscope/FunASR#license)。本仓库不包含模型权重。可使用 [sherpa-onnx 的固定转换版本](https://huggingface.co/csukuangfj/sherpa-onnx-paraformer-zh-2024-03-09/tree/906992d326ebf0c5171cde675aa0902be9e5bc6c)。只取下表两个文件放在 `HEARING_ASSETS` 所指目录下新建的 `hearing-review-v1` 中，与 `mixed` 同级。原来的词表不要动。

|文件|SHA-256|
|---|---|
|model.int8.onnx|90bc03034ae1bef9575f8cc798cd1519c8be8aa9e8b458a033e32017ff4d584c|
|tokens.txt|6c0e3b35cece259829e6cb5b8d90d13db88f61ea3a2953d11898e4b2bfd7a2e2|

引擎仍负责预览和停顿。只在本轮已有非空原生结果后、首次提交前复核。只使用截至当前包的单声道音频，最多保留 6.4 秒的当前发言及前面 160 毫秒。长发言照常提交，不靠截断触发。初版声纹需有明确的本人证据。连续三个汉字置信度偏低时才请求第二个解码器。高分邻字、标点、数字和不同发言人之间的文字不做跨界替换。提问和独立短回应可能换人，句尾单个未确定字只在有连续同一人证据时尝试低置信归属。补听不能创建或消除既有独立停止信号。正文、分段、字符偏移和提交事件使用同一个最终结果，之后不再改写。

额外模型需要更多内存和初始化时间。单次额外解码最多等待 320 ms，超时或推理异常后本会话使用原结果，不积压新请求。资源缺失或校验失败时继续原路径。要关闭补听，退出听写进程，将单独的增强目录移出模型根目录再启动。要关闭扩展声纹，切回原档案或在新副本里移出附加文件。两种修改均不需要改动已安装的主模型。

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

每轮只记录一个打开、搜索或等待的模拟选择，动作名没有执行接口。比较每个动作的时点、顺序、目标和次数，空白会话单列。站名统一大小写、空格和常见别称，搜索词保持原样。`--variant ab` 使用同一模型比较原始提示和附带已完成操作记录的提示。操作记录只取该模型在之前各轮的实际选择。两种提示都不含期望动作、预期站点或说话对象答案。`audit_exact` 额外核对搜索站点、输出格式和带多余目标的等待动作。另用 `--variant background` 可将标注为其他人的每段发言置于背景引语中。此选项仅影响独立对照，按结构化角色决定哪些文字加说明，保留顺序、未确定标签和低置信标记。默认对话和字幕不启用此选项。这个实验不覆盖真实桌面和任意生产模型。

## 如何测量等待时间

给 `hearing_smoke.py` 加 `--metrics` 和一个未使用的本地文件名，即可保存统计。测试音频应为单声道、非空、16 位 PCM WAV。该检查仍会重复投递每个提交并核对去重、模拟队列和临时日志。报告不包含录音、文字、文件路径或声纹。测量只作用在本次检查的进程内，不改变应用协议。

```powershell
$report = Join-Path $env:HEARING_TEST_ROOT "paced-metrics.json"
python -B core/scripts/hearing_smoke.py --assets "$env:HEARING_ASSETS" --wav "$env:HEARING_WAV" --profile-root "$env:HEARING_TEST_ROOT" --real --metrics "$report"
```

- `--real` 按采样时钟等到每包收齐再发送。去掉它会加速回放，此时和真实日程相关的字段为空。尾包不补成整包，超时预算按各包的实际音频长度计算。
- `first_preview_audio_ms` 和 `first_preview_wall_ms` 从最近一次引擎重置或开流起算，包括发言前的静音。只有非空草稿才算预览。原生提交没有经过草稿时不会多计一次。
- `packet_send_to_response_ms` 是送入听写服务到收到答复的耗时。`native_endpoint_to_receipt_ms` 从引擎返回真实停顿到模拟队列的首次回执，包含等待同包声纹的时间。`response_to_receipt_ms` 只算收到听写答复到回执的这一段。三者都不能替代实际发话结束到助手回答的延迟。
- `send_lag_ms` 记录超过计划喂入时刻的时间，超过 160 ms 计为一段积压，恢复到 30 ms 内结束。`completion_lag_ms` 还包括当前包的处理开销。整体和每 60 秒分段列出分布及可用的父子进程资源采样。资源字段不可读时为空，采样峰值可能漏掉两个时点之间的变化。

## 三人合成对话

`core/scripts/hearing_synthetic.py` 让两次实现使用同一批声音。它仅使用 Windows 合成流或单独提供的 WAV，测试不用麦克风，不会播放语音或控制电脑。注册语料和测试语料分开。语义测试需要自行提供断开真实工具的回环模型，只在最后一步调用。不要在源码目录里存储生成的文件，尤其不要公开 `trace.json` 和 `actions.json`，它们包含文字。

需要三个不同的中文语音。生成步骤依赖可选的 Python 包 `winrt-Windows.Media.SpeechSynthesis`、`winrt-Windows.Storage.Streams`、`winrt-Windows.Foundation` 和 `winrt-Windows.Foundation.Collections`。如已备齐 `hearing_synthetic_cases.py` 指定的同名 16 kHz 单声道 PCM16 WAV，可从 `assemble` 开始。下面的三个序号依次对应注册人、同伴一和同伴二，请根据 `voices` 输出选择。使用一个新的私有工作目录，保留已生成的音频和清单，比较时改用新的 `--out` 目标。

```powershell
$tool = "core/scripts/hearing_synthetic.py"
$source = (Resolve-Path .).Path
$work = Join-Path $env:HEARING_TEST_ROOT "synthetic"
python -B $tool voices
python -B $tool render --voices 1 0 2 --out "$work\clips"
python -B $tool assemble --clips "$work\clips" --out "$work\data"
python -B $tool enroll --source $source --assets "$env:HEARING_ASSETS" --models "$env:HEARING_MODELS" --data "$work\data" --out "$work\profile"
python -B $tool replay --source $source --assets "$env:HEARING_ASSETS" --data "$work\data" --profile "$work\profile" --out "$work\registered" --label registered
python -B $tool replay --source $source --assets "$env:HEARING_ASSETS" --data "$work\data" --out "$work\unregistered" --label unregistered
python -B $tool compare "$work\registered\trace.json" "$work\unregistered\trace.json"
python -B $tool simulate --source $source --port $env:HEARING_TEST_PORT --data "$work\data" --trace "$work\registered\trace.json" --out "$work\actions.json"
```

`replay` 默认加速，可用 `--paced` 按原速回放。字错和只在匹配字符上计算的三类身份混淆分开报告，标明可对齐字数与覆盖率。换人时要求前后两种身份都匹配，允许 500 ms 时间偏差。声纹中途失效时，`profile_lost_at_ms` 记录首次退化的时刻。停止尾句的可见文字与已提交部分分开计分。

`simulate` 使用 `HEARING_TEST_KEY`（如果需要），向 127.0.0.1 上指定的端口依次发送实际识别结果和单独的参考文字对照。对照也只在观察到的端点提供此前已结束的参考发言。动作答案和目标站点只留在评分端。顺序与时机以端点所在音频时钟计算，早于参考语句结束或晚于结束 4 秒会标记。另列模型实际响应耗时。每轮只能提议一个动作，没有调用，或无法在每个请求结束后的 4 秒内给所有请求按顺序各分配一个独立端点时，单独模型评价 `ok` 为空。整条链路的 `sequence_ok` 仍记录迟到、漏做和多做等问题。动作 JSON 中的重复字段按格式错误计分。合成实验不能替代真实房间、不同麦克风和实际游戏的测试。

## 用多麦克风录音检查叠说

这是独立的 WAV 对照实验。桌面听写、声纹、原生停顿和操作权限都保持原样。工具不开麦、不发请求、不下载模型，依赖 Windows 版已用的 NumPy。只使用有权处理的本地录音，输入输出均放在源码仓库外。保留原始混音，其中有旁人的对话。

需要两路或八路同步的真实麦克风输入。声道次序、阵列、位置和房间须保持一致。录音格式为 16 kHz、16 位 PCM WAV。复制单声道、普通视频左右声道、来自两台各自计时设备的录音都不适用。先留一段本人独说，再留一段包含环境和多人声音的录音，另用不同时间的录音测试。工具分别从前两份文件开头最多取 30 秒和 110 秒，至少各有一秒，建议尽量接近上限。不要从测试段截取校准音。声学位置与人的身份分开，同一位置换了人或人走动时都可能判断错误。

在仓库根目录运行，先把环境变量 `HEARING_ARRAY_DATA` 设为已有的私有录音目录。两个命令分别生成带相同延迟的第一路原声和按注册位置处理的声音。输出文件必须是新文件。两份 WAV 均可分别作为上文原生回放的 `--wav` 输入，使用完全相同的模型和声纹。双路与八路之间的比较需要用同一份八路录音的前两路另做一组同步输入。

```powershell
$d = $env:HEARING_ARRAY_DATA
python -B core/scripts/hearing_spatial.py --wav "$d/test.wav" --first --out "$d/first.wav"
python -B core/scripts/hearing_spatial.py --wav "$d/test.wav" --solo "$d/solo.wav" --scene "$d/scene.wav" --out "$d/focus.wav"
```

两份输出都是单声道，开头有 256 个零样点。默认写出完整尾段，总长比输入多 16 毫秒。若测试要求相同包数，两个命令一起加 `--same-length`，保留开头的延迟，末尾将少 16 毫秒。时间标注同步偏移 16 毫秒。这个值只用于对齐，不含等待 160 毫秒整包和识别耗时。工具不要求实时收音，只有先前的校准片段和已经读到的数据参与当前包。

实现比较本人独说和混合声音在各频带的空间相关性，参考[复数角度中心高斯分布](https://ris.uni-paderborn.de/download/12874/12925/ICASSP_2019_Drude_Paper.pdf)的方向似然，用当前帧和上一帧的证据衰减第一路的部分频带。它不生成其他人的独立音轨。测试时分开看本人文字的增删替换、旁人误认、含本人重叠、本人独说以及旁人上下文。处理后背景变小也可能伴随本人漏字。只保留有利的识别结果会高估效果。

本工具只供离线比较。另留的两场公开会议更换了参会者，房间编号与开发样本有重复。五对等强数字混合录音的波形指标 SI-SDR 提升中位数约为双路 0.61 dB、八路 1.88 dB，均未达到预设的 3 dB。两场使用同场较早的独说片段校准，原始音频来源为 [AliMeeting](https://www.openslr.org/119/)。场地、位置及发言人变化都可能影响结果。不要用这条支路替换原声。撤回时停止使用此工具，原有听写不依赖其输出。中断或磁盘写入失败可能留下不完整的新 WAV，请换一个新文件名重测。

## 用自然对话校准单麦声纹

如果本人日常说话与注册时的独白很不一样，或身边有经常被认成自己的朋友，可以用一段有权处理的真实对话做对照。以下两个实验相互独立。校准只需原有声纹运行库。全程使用本地文件，不开麦、不提交对话、不执行动作，桌面程序保持原样。

先按上文建立普通档案。另选一份原始单声道 16 kHz PCM16 WAV，用播放器核实时间。在源码目录外保存 UTF-8 CSV。第一行固定为 `start_ms,end_ms,role`，后面每行写从录音起点计的整数毫秒、结束毫秒和身份。下面是格式片段。请按实际录音标注。

```csv
start_ms,end_ms,role
2300,4680,user
5210,7750,other
```

- 每类至少五段，按时间递增，互不重叠。每段 580 毫秒至 30 秒，所选时长合计不超过 300 秒。尽可能选不同句子，包含轻声、自然音量和语速变化。只用清楚的单人发言，跳过静音、削波、同时开口、回放本人声音和身份存疑的片段。多人混进一条标注会把错误写进新档案。
- `user` 与原档案的登记人必须相同，`other` 可包含多位旁人。工具不会核实时间标注的身份。保留另一段没有用过的录音做比较，不要用训练段证明效果。
- 用两个已有声纹模型提取短片段向量。对每一段按 560 毫秒步长取 960 和 1600 毫秒的窗口，窗口不会跨入下一段。用两类等权的正则化线性拟合重新估计本人中心与对比方向，不修改识别模型参数。原始朗读参照和已有的音高参照保留。短于或等于 960 毫秒的片段在两种窗口下会产生相同样本，拟合时两次计入，建议优先选较长的独立发言。输出记录切出的窗口数，其中包含重复与重叠。

把 `HEARING_TEST_ROOT` 设为原测试档案的根目录，`HEARING_COMPARE_ROOT` 设为另一个私有目录。`HEARING_SCENE` 和 `HEARING_MARKS` 分别指向校准 WAV 与 CSV，`HEARING_WAV` 指向另留的比较录音。资源目录与上文一致。在仓库根目录执行。

```powershell
$env:PYTHONPATH = (Resolve-Path core/src).Path
$env:PYTHONUTF8 = '1'
$prior = Join-Path $env:HEARING_TEST_ROOT 'Sunday/hearing-profile-v1'
$target = Join-Path $env:HEARING_COMPARE_ROOT 'Sunday/hearing-profile-v1'
python -B core/scripts/hearing_scene.py --assets "$env:HEARING_ASSETS" --profile "$prior" --wav "$env:HEARING_SCENE" --marks "$env:HEARING_MARKS" --output "$target"
if ($LASTEXITCODE) { throw '请先检查校准文件和输出位置' }
foreach ($root in @($env:HEARING_TEST_ROOT, $env:HEARING_COMPARE_ROOT)) {
    python -B core/scripts/hearing_replay.py --assets "$env:HEARING_ASSETS" --profile-root "$root" --wav "$env:HEARING_WAV" --real
    if ($LASTEXITCODE) { throw '回放中断' }
}
```

输出必须是全新的档案目录，不能放在原档案内。工具回读档案后才将新目录放到指定位置。只有当前 Windows 账户可以解密其中的个人参数。不要上传录音、标注、档案、听写结果。核对双方有效档案都已加载，如果原来有音高和补听资源，两次回放都可加 `--require-enhancements`。请逐句看谁说了什么、旁人误认和本人漏判。换房间、设备、用户和朋友后要重新核对。要回退，继续给回放命令传原来的 `--profile-root`。

### 一组实际校准对照

在 12 场公开 [AliMeeting](https://www.openslr.org/119/) 会议上做了 20 组第一路单麦复测，其中 8 场轮换第二位登记人。不同组可能使用同一份录音，材料已用于研究，不能视为 20 场独立盲测。原档案按每场前 110 秒内最多 30 秒的本人独说声和公开对照声建立。校准另需这一时段里标明身份的实际独说片段。剔除其他人发言及两侧各 200 毫秒，保留至少 600 毫秒的原段，不人为分段凑数。第 120 至 240 秒只用于这次对照的评分。输入与既有第一路基线一致，前置 16 毫秒静音并等长截尾。

15 组符合校准条件。两版在这 15 组的 250 次文字提交中，原文与提交时刻一致。按参考发言中点入界，把归给登记人的文字依次连接，和登记人的标注比较。3143 个参考字的增删替换从 1994 处降到 1393 处，11 组减少，2 组增加，2 组相同。另外 3 组独说片段数量不足，2 组有片段长于 30 秒，继续使用原档案。按 20 组全部计算，4207 个参考字的增删替换从 2722 处降到 2121 处。

|符合条件的 15 组|原档案|校准档案|
|---|---:|---:|
|旁人独说误认本人，100 毫秒格|1644 / 8121|219 / 8121|
|本人独说命中，100 毫秒格|3372 / 3513|3336 / 3513|
|含本人叠说时命中本人，100 毫秒格|1786 / 3578|1178 / 3578|
|本人一至三字短句完整命中|23 / 109|14 / 109|
|本人较长句完整命中|26 / 155|26 / 155|

时间格连续相关，不能当作独立发言。整句按下节相同口径统计。**校准减少了很多旁人误认，也漏掉了更多叠说和短回应。** 务必保留原档案，在自己的新录音上分开核对这两类错误。本工具需要人工标注，不会在日常听写时自动学习旁人的声纹。

## 单麦目标声音试听

若想知道从一支麦克风的混音里能单独听到多少本人声音，可另做这项实验。保留原声中的其他人和上下文。工具只生成两条时间对齐的音轨和统计，不判断说话人，不提供操作授权。请从小音量试听。

模型来自 Arbaz Siddiqui 的 [VoxLock](https://github.com/arbazsiddiqui/voxlock)，使用固定版本的 [ONNX v2 文件](https://huggingface.co/arbazsiddiqui/voxlock/tree/6a064f44eea3181d1e14bdf677667934f6c5714a/onnx/v2)。权重由 REAL-TSE 基线继续训练而来，见作者的 [NOTICE](https://huggingface.co/arbazsiddiqui/voxlock/blob/6a064f44eea3181d1e14bdf677667934f6c5714a/NOTICE) 与 [Apache 2.0 许可](https://huggingface.co/arbazsiddiqui/voxlock/blob/6a064f44eea3181d1e14bdf677667934f6c5714a/LICENSE)。本仓库不附权重，工具不会下载。独立 Python 环境中验证过 Python 3.14、NumPy 2.4.4 和 onnxruntime 1.32.0 的 CPU 版。将以下两份文件放在 `HEARING_FOCUS_MODELS` 所指的同一目录内，加载前会检查字节数和 SHA-256。

|文件|字节|SHA-256|
|---|---:|---|
|`enroll.onnx`|21023799|`81f305c9b7a32f13d1401f53bb4c6301826a607c9e807e60912f36ef1b9fae29`|
|`chunk_int8.onnx`|56560589|`c50ffdc8d723fd4f91cb08889f3d0143491f95967b705f35c444a0b4afe88172`|

把 `HEARING_SOLO` 设为另一份本人独说录音，至少三秒。工具从前 30 秒按 160 毫秒步长取能量最高的完整三秒。避免鼓掌、音乐、强噪声和别人插话。两份文件均为单声道 16 kHz PCM16 WAV。输出目录必须尚不存在，父目录需要已存在且位于源码仓库外。

```powershell
$pair = Join-Path $env:HEARING_TEST_ROOT 'listen-pair'
python -B core/scripts/hearing_focus.py --models "$env:HEARING_FOCUS_MODELS" --wav "$env:HEARING_WAV" --solo "$env:HEARING_SOLO" --out "$pair"
if ($LASTEXITCODE) { throw '请先检查模型、录音及输出目录' }
foreach ($clip in @('original.wav', 'focused.wav')) {
    python -B core/scripts/hearing_replay.py --assets "$env:HEARING_ASSETS" --profile-root "$env:HEARING_TEST_ROOT" --wav (Join-Path $pair $clip)
    if ($LASTEXITCODE) { throw '回放中断' }
}
```

两份 WAV 开头都有 384 个零样点，即 24 毫秒。默认补齐尾端，原声完整保留。需要与输入等长时加 `--same-length`，两份 WAV 都会少掉最后 24 毫秒的声音。`metrics.json` 包含处理的输入包数、耗时与削波计数。计时只覆盖带有效输入的 160 毫秒包的提取，不包含识别、入队、等待整包和说完话到回应的时间。识别器各自决定提交时刻，切勿按提交序号强行配对。

用 [AliMeeting](https://www.openslr.org/119/) 三场不同参会人的第一路做离线对照，前 110 秒内登记，第 120 至 240 秒评分。为与既有多麦对照一致，输入先补 16 毫秒并等长截尾。此处两路均用 `--same-length`，另加 24 毫秒并等长截尾。按参考段中点是否落在评测范围内统计登记人文字编辑数。整句另限完全落在评测范围内的参考段，要求在时间相交的提交中连续找到同一角色的原话，允许同次提交还有其他文字。按归属到登记人的文字计算，717 个参考字的增删替换从 400 处降到 215 处，其中一场从 59 处增到 60 处。完整命中并归给登记人的一至三字短句从 5/14 降到 2/14，较长句从 4/26 降到 0/26。部分录音中工具会保留错误的说话人。**不建议直接替换原声。** 另一个单麦说话人辅助模型的本机研究结果不属于本工具。撤回时停用本工具，按上文原始 WAV 路径回放。
