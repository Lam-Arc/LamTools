# 本地 GGUF 上下文

在模型目录的「本地部署」中，自动推荐按可用内存与显存、模型权重及 KV 估算尽量选择适合 Agent 的上下文。用户可以改选模型支持的长度，内存估算不是禁用条件；已有的实际资源耗尽保护仍然有效。低于 32K 标为不推荐用于 Agent，仍可用于聊天或特定任务。

- Qwen3 4B/8B/32B 的目录固定 GGUF：原生 32768，厂商文档给出 YaRN 131072；仅当选择超过原生时传固定 YaRN 参数，并按所选择的长度选择扩展倍数。Qwen3 0.6B/1.7B 与目录中的 Qwen2.5-Coder-7B GGUF 按 32768。SmolLM2 两款原生 8192。以上与 Tide、Strata 的字段和启动完全独立。
- 自选 GGUF 只读它自己的 GGUF v2/v3 元数据，不凭文件名猜模型，也不会比照其他 GGUF 套扩展参数。若文件自带 llama.cpp 支持的缩放，保留其配置。未声明可用上限时可留空，交给引擎按模型配置；也可给引擎有效的自定义上下文参数。一些混合或递归模型无法精确估 KV，占用以引擎实际为准。
- 启动一槽 llama.cpp，使用拥有的本机服务返回的单槽 n_ctx，显示并提供给模型目录和 Agent 配置；例如引擎对齐后可能高于输入数值。旧注册 ID/模型文件保持不变；原来硬编码的历史 8K 不视为用户偏好，新手选长度可复用。活动期间以运行值为准，旧会话启动或恢复时也不沿用过期 8K 压缩参数。停止后保留旧配置中最后一次手工保存的值。
- 输出预算按实际窗口预留一部分，最多 16384，用以保留大部分上下文给系统提示、工具与历史。这个值不是上下文上限。

依据：[Qwen3 4B GGUF](https://huggingface.co/Qwen/Qwen3-4B-GGUF?local-app=llama.cpp)、[Qwen3 8B GGUF](https://huggingface.co/Qwen/Qwen3-8B-GGUF?local-app=llama.cpp)、[Qwen3 32B GGUF](https://huggingface.co/Qwen/Qwen3-32B-GGUF?local-app=llama.cpp)、[钉版 llama.cpp b13171 服务参数与 /props](https://github.com/ggml-org/llama.cpp/blob/b13171/tools/server/README.md)。

没有给第三方改版模型承诺 128K：如 abliterated 文件自带 32768 上限且无扩展元数据，就按该文件的 32K 处理。音色、设备、运行中的模型配置与安装不变。
