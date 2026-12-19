# 离线音频转台词稿

训练页面选定音频后，可以在后台调用已安装的 Sunday 语音包生成一份可编辑的台词草稿。这里只读源文件并返回识别结果，不保存源音频的副本，不使用麦克风，不发送数据，也不启动训练。

```python
from lamtools_voice.training_transcript import transcribe_audio

result = await asyncio.to_thread(transcribe_audio, local_pcm_wav, models.root, pack="mixed")
draft = result["text"]
```

`models.root` 是本机模型管理器目录，含 `dictation` 子目录；中英文混合为 `mixed`，纯中文可选 `zh`。不自动下载模型。输入为本机绝对路径下的 PCM WAV，8/16/24/32 位，单或双声道，采样率 8–96 kHz，最多 30 分钟。若导入界面接收其它格式，由应用现有的本地预处理转成 PCM WAV。

结果包含 `text`（整段草稿）、`duration_ms`、`clips`（各识别段的 `start_ms`、`end_ms`、`text`）。时间为原音频坐标，按解码段而不是逐字对齐。界面可以只显示整段文本，用户修改的台词稿也不会改动音频或实时听写日志。

`ValueError` 的简码：`missing` 为本机语音包不可用，`integrity` 为校验失败，`format` 为不支持的格式或文件损坏，`too_long` 为超长，`no_speech` 为未识别到语音，`invalid` 为无效模型包类型，`unsupported` 为非 Windows，`engine`/`timeout` 为运行失败。错误不影响手工录入。

```powershell
python -m lamtools_voice.training_transcript 'C:\audio\reference.wav' --models-root 'C:\profile\.lam\core\local-models'
```

命令行只返回 JSON，既不生成训练数据副本也不训练模型。Windows 集成验收可把已有两种 PCM 测试音频及 `dictation` 目录置于 `SUNDAY_STT_IMPORT_FIXTURES` 指定目录下，再运行 `core/tests/test_training_transcript.py`。
