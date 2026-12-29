# 只听登记人的普通话转写实验

本页给想在 Windows 上重做模型实验的开发者。现有[实时听觉与回放](realtime_hearing.md)继续保留所有人的发言。下面的脚本只读文件，不开麦、不联网、不加载现有用户的档案，也不会把文字交给助手。要退出实验，直接停用脚本即可。

**适用范围。** 在单声道录音中，用另一条独立录音指定想听谁。每次整段离线解码。没有登记人的场景仍会输出旁人的话，尤其是两名旁人同时说话时。不要用这个输出验证身份、触发操作、替换原声或丢弃朋友的上下文。

## 先看测到了什么

对照双方都是同一目标说话人模型的 CPU 导出，一方使用按下文精度加载的原参数，另一方在登记分支上微调。两者共用权重加载时的半精度舍入、预处理、登记音、波形、贪心解码和评分。基线与桌面内置的全员识别器是两套模型。

| 条件 | 项目 | 基线 | 微调后 |
| --- | --- | ---: | ---: |
| 登记人独说 | 编辑次数 / 704 字 | 474 | 72 |
| 两人等响 | 编辑次数 / 362 字 | 61 | 39 |
| 登记人响 6 dB | 编辑次数 / 177 字 | 34 | 4 |
| 登记人轻 6 dB | 编辑次数 / 165 字 | 35 | 26 |
| 只有一名旁人 | 有误出字的录音数 / 48 条 | 24 | 1 |
| 只有两名旁人 | 有误出字的录音数 / 24 条 | 24 | 10 |
| 数字静音 | 有误出字的录音数 / 6 条 | 0 | 0 |

只有一名旁人时，误出的字数从 85 降到 6。只有两名旁人时，从 297 降到 137。静音由预处理直接返回空串。

在有登记人说话的 96 条里，整条完全一致从 18 条增至 55 条。逐例比较全部 174 条的增删替换次数，候选改善 111 条，持平 50 条，退步 13 条，无推理失败。空参考时每个输出字都是插入。文字先做 Unicode 大小写折叠，再保留字母与数字。没有根据人名、预期文字或时间标注提示模型。

同一台 Windows 测试机上，两模型均加载后，各用一个 CPU 推理线程，逐例轮换先后顺序。包含特征提取和解码，排除读文件、建登记特征及加载模型。基线中位数 104.8 毫秒，第 95 百分位 149.9 毫秒，微调后分别为 105.8 和 158.1 毫秒。最慢一次分别为 445.0 和 182.5 毫秒。每个文件启动一次进程还要加上加载时间，实测一次 6.485 秒的文件在候选上含加载共约 3.39 秒。不能据此估算开麦时的等待时间。

**局限。** 这 12 人未参与本次微调或选模。[上游论文的语料说明](https://arxiv.org/html/2609.33853v1)显示基座研究也用过 AISHELL 开发数据，本实验复用的保留人来自 AISHELL-1 开发集。这里衡量同语料的配对变化，结果已看过。录音是室内朗读，混音用实际波形合成。不同片段会复用同一说话人，不能把 174 条视为 174 位独立用户。另做的窄带与合成对话诊断中出现了整句漏听。重叠的自然交谈、极短应答、游戏语音、远场、真实用户与设备播放仍须独立验证。

## 准备材料

所有输入、输出和独立环境都放在仓库外。脚本不安装软件或下载数据。用可信渠道取得以下材料，保留各自的来源和许可。

- [普通话 AISHELL-1，OpenSLR 33](https://www.openslr.org/33/)，Hui Bu、Jiayu Du、Xingyu Na、Bengu Wu、Hao Zheng，2017。页面标注 Apache 2.0。完整语音归档约 14.5 GiB，解压还要额外空间。若已有原版转写及选中的 720 个 WAV，可直接使用。保留原始字节与文件名。
- [Unified-TS-ASR 权重目录](https://huggingface.co/YuCeong-May/Unified-TS-ASR/tree/060aed0fea0c2e6d5ff1931bd3ba71ce17b5cb0b/ckpt)，模型卡标注 Apache 2.0。使用 `speaker-cue-ts-asr-embedding-free` 下的 `model.pt`，保留配套的 `config.yaml`，以及 `config/tokens_kws8408.json`。本实现固定网络结构和词表，不执行配置文件，不加载别的检查点。
- 训练和恢复导出用独立的 Windows CUDA 环境。复现实测为 Python 3.9.13、PyTorch 与 torchaudio 2.5.1+cu121、NumPy 2.0.2、ONNX 1.17.0、ONNX Runtime 1.19.2、protobuf 5.29.6。以上是实验版本记录。只使用可信、受维护的隔离环境和已核验来源的权重。切换版本要重跑测试与导出对照。
- 日常离线试验只需 Python、NumPy 和 ONNX Runtime CPU。实测 Windows Python 3.14.8、NumPy 2.4.4、ONNX Runtime 1.32.0。无需给桌面应用加 PyTorch 或更改安装。

输入的 SHA-256 如下。脚本读取后会再校验。

| 文件或内容 | SHA-256 |
| --- | --- |
| 原始转写 `aishell_transcript_v0.8.txt` | `b5f33b9e0b47548e20a5ea4e504297f80df41d559133924c4e5b7b544c15b5c4` |
| `model.pt` | `79b4a1f109cbd24a4b8cb305a79c4102f013faf04fa1ba4d274f8b8a9702514e` |
| 词表 | `120321eb9b30b5f7f3b8d94fed1748f1eb9da634d123397cd8bdca7ddeb69d24` |
| 选样清单，UTF-8、LF、JSON 缩进 1 | `1644ddf2794bcd6febbe32755ea9ba8923eb6e1737510cccaf42a08112034c8b` |
| 按清单顺序拼接每个 WAV 的二进制 SHA-256 再取摘要 | `69428686425a10b87e28c8d95b1ab0d16612255001bdc1f53091a6c5e8aa0025` |

## 从源码复现

在仓库根目录使用 PowerShell。预先把 `SUNDAY_LAB` 指向已有的外部实验目录，`SUNDAY_TRAIN_PYTHON` 和 `SUNDAY_CPU_PYTHON` 指向各自解释器。假设实验目录内有 `data_aishell` 及 `ckpt` 两个目录。下列输出位置必须尚不存在。

```powershell
$lab = (Resolve-Path -LiteralPath $env:SUNDAY_LAB -ErrorAction Stop).Path
$train = $env:SUNDAY_TRAIN_PYTHON
$cpu = $env:SUNDAY_CPU_PYTHON
$text = Join-Path $lab 'data_aishell/transcript/aishell_transcript_v0.8.txt'
$wav = Join-Path $lab 'data_aishell/wav'
$weights = Join-Path $lab 'ckpt/speaker-cue-ts-asr-embedding-free/model.pt'
$tokens = Join-Path $lab 'ckpt/config/tokens_kws8408.json'
$out = Join-Path $lab 'experiment-a'
$report = Join-Path $lab 'paired-a.json'
& $cpu -B core/scripts/hearing_target_data.py $text --wav-root $wav
if ($LASTEXITCODE) { throw '请检查转写和音频' }
& $train -B -m unittest discover -s core/tests -p 'test_hearing_target*.py'
if ($LASTEXITCODE) { throw '训练环境测试失败' }
& $cpu -B -m unittest discover -s core/tests -p 'test_hearing_target*.py'
if ($LASTEXITCODE) { throw '推理环境测试失败' }
```

音频根目录支持 `train/Sxxxx/*.wav` 和 `dev/Sxxxx/*.wav` 同在的原布局，也支持只按原文件名平铺，不能混放。只传转写路径可先检查划分。仅需选中的文件名时，在仓库根目录运行以下命令，输出留在本机。

```powershell
& $cpu -B -c "from pathlib import Path; import sys; sys.path.insert(0, 'core/scripts'); from hearing_target_data import select; print(*[k + '.wav' for r in select(Path(sys.argv[1])) for k in r['files']], sep=chr(10))" $text
```

每位说话人取 6 条不同文本，前 2 条只用于登记，后 4 条用于识别。训练 96 人，开发 12 人，另留 12 人配对评分。随机种子 20261229，按人分组，全局去重规范化文本和文件摘要。训练前校验所有文件的完整性，保留组音频不进入训练和开发批次。

```powershell
$fit = @('--transcript',$text,'--wav-root',$wav,'--checkpoint',$weights,'--tokens',$tokens)
& $train -B core/scripts/hearing_target_train.py @fit --output $out
if ($LASTEXITCODE) { throw '请检查开发集曲线、运行环境与资源余量' }
$m = Get-Content -Raw -LiteralPath (Join-Path $out 'metrics.json') | ConvertFrom-Json
$base = Join-Path $out 'base.onnx'
$model = Join-Path $out 'candidate.onnx'
& $cpu -B core/scripts/hearing_target_benchmark.py --transcript $text --wav-root $wav --tokens $tokens --baseline $base --baseline-sha256 $m.base_sha256 --candidate $model --candidate-sha256 $m.model_sha256 --output $report
if ($LASTEXITCODE) { throw '请先检查失败项，不能把部分结果当作全量成绩' }
```

训练工具使用 GPU 0，定期通过 Windows 系统目录下的 `nvidia-smi.exe` 检查温度、可用显存和占用。当前工作目录或输出目录出现 `PAUSE` 时，训练循环在下一次资源检查退出。输出包含开发曲线和每次刷新的最佳小型参数文件。如果训练中断，至少有一次优于基线的完整记录，可用下列命令重新验证已保存的最优步，导出到新目录。不会恢复优化器或自动继续训练。调用时使用原实验环境和材料。

```powershell
$recovered = Join-Path $lab 'experiment-a-recovered'
& $train -B core/scripts/hearing_target_train.py @fit --recover-best $out --output $recovered
if ($LASTEXITCODE) { throw '恢复校验失败' }
```

## 用独立录音检查单次转写

只使用获得许可的本地音频。`SUNDAY_ENROLL_WAV` 和 `SUNDAY_TEST_WAV` 分别指向两段独立的单声道 16 kHz PCM16 WAV。单个文件上限 40 秒，登记音至少 1 秒，使用开头最多 5 秒。请选择登记人单独说话的片段。静音、常量或与评测波形完全相同的登记会被拒绝，脚本无法自动判断两段录音是否有局部重合。

```powershell
& $cpu -B core/scripts/hearing_target.py --model $model --model-sha256 $m.model_sha256 --tokens $tokens --enroll $env:SUNDAY_ENROLL_WAV --wav $env:SUNDAY_TEST_WAV --metrics-only
```

只核对耗时和词元数时保留 `--metrics-only`。去掉它，终端将显示原文和估算位置。时间值按编码帧中心近似计算，分数取重复帧中的最大输出概率，不能用于验证身份。请保管好录音和终端日志。摘要仅检查字节是否与指定版本一致，模型与清单仍须来自可信来源。

## 复现实验细节

- 基座 29,631,192 个参数。在 9 层登记注意力的查询、键、值和输出投影上加秩 8、倍率 2 的低秩更新，同时调整登记门和两组归一化参数，共训练 158,976 个参数。其余权重冻结。加载时按原实验先舍入到半精度，再在单精度模型中训练。导出前合并低秩更新，CPU 端无需另加载适配器。
- 训练和选模在 80 维滤组能量上混合，随机改变响度、相对起点和频带。每批 8 份输入含 4 组登记切换，包含登记人缺席。AdamW 起始配置 0.00042，80 步预热后余弦下降，权重衰减 0.018，梯度范数上限 2。模型、训练采样和开发采样种子分别是 871、473829、226600，启用 TF32。每 100 步在相同的 24 批开发样本上比较独说与双人词元错误率之和，再加两类缺席非空率之和的 0.35 倍，选最低分，平局取较早的步。
- 一次 1,800 步实验选中第 1,600 步。原环境恢复导出的两份文件均与原导出逐字节相同。基线 SHA-256 为 `12e36c969f9cc7014d1cf2dfc25292daced826bc42b5f57fd5c82b4f787ad472`，候选为 `a7492f15af5ec0e29a51063f8a6bfc6063ef74c1d1628a4cbbfdad78a064dfa6`。跨设备、驱动或依赖版本可能有数值差异，评分时读本次输出的摘要。导出时比较 3 组不同长度的合成特征，逐帧词元必须相同，最大概率绝对差不超过 0.0001。
- 配对评测直接混合波形。每两名相邻保留人组成一对，四轮响度差依次为 0、+6、−6、0 dB。两轨对齐起点，较短者补零，按各自原时长算均方根后统一缩放防削波。两人各自独说、互换登记、同一混音分别登记两人，再用下一对的一人登记同一混音，末对循环回首对。每对另有一条静音。脚本核验输入摘要，结果仅写数值、分组、模型摘要与计时，失败另计并以非零状态退出。

## 可选的轻量 CPU 导出

如果常用设备对内存和处理时间更敏感，可在实验目录再生成一份小模型。仅限上面本地生成、来源可靠的 ONNX。使用生成模型的环境，需要 NumPy、ONNX、ONNX Runtime 及 ONNX 的 protobuf 依赖。推理端不需要转换工具。原始模型保留，随时可以切回。

```powershell
$small = Join-Path $out 'compact.onnx'
& $train -B core/scripts/hearing_target_compact.py --model $model --model-sha256 $m.model_sha256 --output $small
if ($LASTEXITCODE) { throw '压缩模型导出失败' }
$smallHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $small).Hash.ToLowerInvariant()
$smallReport = Join-Path $lab 'paired-compact.json'
& $cpu -B core/scripts/hearing_target_benchmark.py --transcript $text --wav-root $wav --tokens $tokens --baseline $model --baseline-sha256 $m.model_sha256 --candidate $small --candidate-sha256 $smallHash --output $smallReport
if ($LASTEXITCODE) { throw '压缩对照失败' }
```

此处的对照是**同一个微调模型压缩前后**。原文件 123,943,765 字节，压缩后 48,385,261 字节，减少约 61%。同一套 174 条波形和登记条件下，含登记人时总编辑次数从 141 降到 119，共 1,408 个参考字。独说从 72 降至 50，等响从 39 降至 37，登记人较响时维持 4，较轻时从 26 增至 28。本人不在时仍有 11/78 条错误出字，误出字总数从 143 增至 150。全部配对中 14 条改善、12 条退步、148 条持平，未出现推理失败。该版是在开发录音上对比压缩设置后选出的候选，其他录音的误认次数可能增加。尤其不能用是否出字判断是谁在说话。

同一 Windows CPU 测试中两版模型都已加载，原模型单条耗时中位数 111.4 毫秒，第 95 百分位 163.4 毫秒，压缩版分别为 88.1 和 128.5 毫秒。计时不含采集、模型加载和语义处理。硬件和同时运行的其他程序会影响结果。

转换器校验指定文件摘要，再核对固定实验导出的 ONNX 图结构。除各浮点权重的数值以外，结构、命名、形状及常量都须匹配，导出器版本改变时可能需要重新核对兼容性。脚本按输出列分别缩放 112 个矩阵乘法的权重，使用有符号 8 位整数存储，数值限制在 −63 至 63。激活值运行时动态量化，其余算子保留原精度。可参阅 [ONNX Runtime 对缩小量化范围的说明](https://onnxruntime.ai/docs/performance/model-optimizations/quantization.html)。转换后检查输入输出接口和三组不同长度的 CPU 运算。该次导出 SHA-256 为 `4bea1fbb9dd10d90b4f3ff4718f3ddcb40f933b65ca9598c223fbf199c6ffc08`。换到其他设备时请用自己的导出摘要和测量结果。首次启用前验证准确率、旁人误认和耗时，保留原文件供回退。

## 来源与改动

模型的计算结构和参数命名依据 [Unified-TS-ASR 固定版本](https://github.com/YuCeong-May/Unified-TS-ASR/tree/098e8dff09c87f73b971f55584b09b3534ad096e) 中的登记语音模型及 FunASR 组件。本分支为单通道实验重新实现了子集，增加低秩更新、隔离选样、成对混声与缺席训练、恢复验证、单流 CPU 导出及配对测量。原代码的 [Apache 2.0 许可](licenses/Unified-TS-ASR-Apache-2.0.txt)和 [FunASR MIT 许可](licenses/FunASR-MIT.txt)随附。上游另有 CAM++ 变体，本工具不使用该变体。上游[第三方说明](https://github.com/YuCeong-May/Unified-TS-ASR/blob/098e8dff09c87f73b971f55584b09b3534ad096e/THIRD_PARTY_NOTICES.md)可供核对。本分支不分发语料、权重、登记特征或实验逐条记录。
