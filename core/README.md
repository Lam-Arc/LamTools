# LamTools Core SDK

第一版：通用协议、类型、基础接口。不包含业务实现。

## 模块

| 模块 | 说明 |
|---|---|
| `llm` | LLM 请求/响应/流式事件/工具调用协议、客户端协议、system 合并/usage 归一化 |
| `tool` | 工具定义/调用/结果/权限协议、ToolRegistry |
| `event` | 统一事件 envelope、EventSink/EventLog 协议、InMemoryEventLog |
| `prompt` | Prompt 片段/组装协议、BasePromptAssembler |
| `mem` | 记忆 entry/query/hit 协议、store/recall/budget 协议 |
| `guardrail` | 检查/判定/策略/管线协议 |
| `runtime` | 运行状态/步骤/循环状态/完成验证协议 |
| `kernel` | Core Loop Kernel：共享主循环骨架、RuntimeKit 协议、LoopPolicy、LoopDecision |

## 当前范围

- **后端 SDK**（`src/lamtools_core`）：协议层 + Core Loop Kernel + HTTP 路由 + 应用工厂
- **前端 UI Core**（`ui/src`）：WorkspaceShell、SessionSidebar、ChatThread、ComposerBar、RuntimePanel、SettingsShell

## 新成员接入

新成员（LamEditor/LamMate/LamButler 等）接入 Core 的最小清单见 [docs/new-member-core-onboarding.md](docs/new-member-core-onboarding.md)。

## 通用 Agent 程序工具 `run_code`

这是 Core Agent 的工具，不是桌面插件，也不会启动第二个 Agent。用类 Python 的数据语法做计算、保留变量、串联本回合可用的工具。无需另装 Python 或 Node。普通对话、子 Agent 和实时会话分别保有自己的内存，不能借用彼此的工具或变量。

例如，当前工作区的 `number.txt` 内容是 `7`。第一次调用可传：

```json
{"tools":["read_file"],"source":"r = tool(\"read_file\", {\"path\":\"number.txt\"})\nn = int(r[\"content\"])\nn"}
```

同一会话下一轮只需 `{"source":"n * 6"}`，结果为 `42`。普通会话可组合已启用的 `read_file`、`list_dir`、`search_files`、`search_content`，以及原桌面任务中已选窗口的 `computer_use`；实时会话使用本来就在它工具表内的接口。一次调用只使用 `tools` 列出的能力，仍走各自的宿主工具处理。脚本不提供操作系统、网络或直接 Python 接口。

- **生命周期**：普通变量在多轮间保留，不代表脚本在后台继续跑。会话结束、显式 `reset`、空闲回收或 Core 重启后，检查 `state_reset` 与 `generation`；若不应在新环境继续，可传上一轮的 `expected_generation`。已完成的工具动作不会自动重放。
- **窗口和输入**：`window_ref` 只代表原桌面任务的那个窗口；`app_ref` 仅列这次已经绑定的窗口。关窗或结束原任务后，旧引用不能操作新窗。截图结果保留文件引用，不把内联预览占作程序内存。输入回执区分已投递和已验证，不把投递算成应用已完成。
- **读控件**：在同一窗口的 `snapshot` 结果中保存 `snapshot_token`，下次作为 `base_snapshot` 传入。返回 `full` 就整体替换；返回 `delta` 就按新增、替换、删除及可选顺序更新。更新来自本次实际观察，不是把缺少通知当作没有变化。

## 非目标

- 不包含 Artist / Writer 业务代码、persona、专用工具
- 不包含具体 guardrail 规则或 completion verifier 实现
- 不包含 MEM store 实现

## 运行测试

```
py -3.14 -m pytest
```

## Python 版本

>=3.14
