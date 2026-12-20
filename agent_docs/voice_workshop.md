# 本地音色工坊

入口：Windows Sunday，打开一条已完成的助手回复，点击朗读旁的「训练音色」。

1. 给音色取一个名字，选择同一人的清晰录音。可以在同一选择窗口选中同名 TXT 台词，也可以让 Sunday 在本机转写，核对后直接用或逐条修改。
2. 准备 10–200 段不同录音，每段约 0.75–50 秒；短而清晰的一两句最容易校对，口头停顿和语气不需要另外标注。训练前会检查静音、重复、时长及明显的录音/台词长度不匹配。
3. 点击「开始训练」。首次使用 Sunday 自动下载固定依赖，后续复用。训练条件是 Windows x64、可用 NVIDIA CUDA GPU、足够显存和模型目录空间，不需要安装系统 Python 或操作命令行。只有原生 TTS 验试听通过，音色才出现在清单中。
4. 可以试听，选择「用这个音色朗读」只会修改你自己的朗读偏好。取消或失败不会覆盖既有音色；原音频和 TXT 不会修改。素材、台词、转写和训练本身不上传。仅下载公用模型与运行环境。

实现：独立本机训练进程，训练样本形成声纹原型且仅用训练集学习，按标准化台词对不同组隔离留出样本并选择权重；输出登记为本地音色，原生朗读全量、流式都走既有 PCM 播放器。旧的独立模型约 2.2 GB/音色；共享底模格式每个音色只携带 Adapter 和声纹，底模和运行组件沿用本机同一份。

## 复核方法

- 后端：在 core 执行 python -m pytest tests/test_voice_workshop.py tests/test_training_transcript.py tests/test_studio_read_aloud.py。
- UI：执行 core/ui/tests/voice-workshop.test.ts、core/ui/tests/reply-reading.test.ts。真实素材不加到仓库。
- 试听对照只使用留出音频；训练损失是诊断信号，不能用来代替相似度、自然度或延迟听测。


## 导入已有 LoRA 音色（Windows）

在 **设置 → 语音 → 音色工坊 → 我的音色 → 导入 LoRA**，同时选中
`adapter.lora` 和 `speaker.spk`，或只选中与它们同目录的
`manifest.json`（Sunday 工坊 v2 清单）。如果拿到 ZIP，请先解压。
导入完成后音色出现在列表中；
可手动试听或设为朗读音色，导入不会改变当前音色。

只支持 Sunday 原生共享 Qwen Base 的 SNDLORA1 Adapter 与声纹。不接受
训练环境、完整 GGUF 模型或任意第三方 Adapter；导入过程不会下载或复制底模。
试听复用本机已有的同版本 Base、音频编码模型和播报组件。
