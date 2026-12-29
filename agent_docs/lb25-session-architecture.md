# LB25 – 1+N+T 会话架构

## 核心目标
- 1：唯一、固定的个人助手 Sunday。不是新建一套 Agent，而是特殊项目内的一条持久会话。保留完整的普通工具及 Shell，通过已有 API/Skill 调度项目会话。长期用户目标、跨项目事项、自动化、信箱由 1 协调。
- N：原有项目会话，独立上下文、完整工具，用户直接访问。按需与 1 使用已有信箱，不强制汇报；持久协作不属于 T。
- T：用户直接调用的专项 AI 小工具，快速短链路，不进入会话列表，不创建持久会话，不使用通用 Shell/Agent Loop，不向 1/N 注入记忆。现有实时专用运行时仍然独立；未绑定 Ping 直接流式模型问答，绑定后仍发至明确的原会话。退出停止任务并清理瞬态状态。不删除现有历史。

## 实现边界
- 固定身份由本机 workspace ID 确定，而不是显示名称，启动幂等初始化；普通项目和原有历史不迁移、不覆盖。
- 禁止创建/删除/改名固定会话，禁止特殊项目中新增普通会话，覆盖 HTTP 与 live RPC 入口。
- conversation Skill 八个操作：protagonist、status、submit、guide、pause、resume、stop、mail。使用现有 API key 和现有 LiveTurnService，消息键去重、以准确 turn ID 控制，信箱持久化、无自动编造用户消息。
- 1/N 共享原有工具和项目/全局记忆机制，T 无独立长期记忆。没有新增 Agent Tool 或 MCP。
- Ping 继承已使用的聊天模型，若截图与模型能力不兼容则解释原因，不把截图悄悄发送给另一供应商；待产品决定是否提供独立的 Ping 模型选择。
- 独立工作区、不同设备的 1 不会擅自合并，跨用户/设备 Agent 建联由 LB24 单独处理。

## 验收
- 核心回归：83 通过、1 跳过；新增真实 Core HTTP 生命周期测试验证会话、信箱、提交/引导/暂停/恢复/停止、直连模型、无会话历史。模型接口使用测试替身，不消耗用户额度。
- 最新 UI 专项 51/51：进入固定 Sunday、非会话流式渲染、退出取消、手机列表、Ping 截图。
- 桌面/Android production renderer 构建；完整 UI 基线存在既有三项 sidebar 测试失败，与原分支相同。
- UI 打样：真实 Core + 编译后的实际 Vue renderer，独立样例数据；桌面/手机适配尺寸、Ping 卡片。原生 Tauri IPC 使用测试替身，非实体 Android、非 Constant 验收。
- 初版界面发现固定入口层级、手机标题错误归属、Ping 暂态提示和功能状态不足；已修正。
- 暂不发布、不更新 Constant。用户确认 UI 后，需在实际 Dev/Windows 与实体 Android 上验证真实模型、固定会话及 Ping 关闭行为，才进入发布门禁。

## 1 mode correction
- Sunday (1) has no chat/work selector; every ordinary protagonist turn uses the existing full work tool profile with normal session permissions. N retains first-message mode selection; T is unchanged. Legacy chat values cannot restrict the fixed protagonist across new turns or continuation.
- Verification: 16 focused Core tests (including real WebSocket turn with an isolated stub model; 1/N mode and tool counts), 32 UI tests, both production renderer builds, and real isolated desktop/mobile renderer mode-visibility checks passed. Not physical Android/installed desktop acceptance.

## 0.4.13 integration and user-path checks (2026-12-25)
- Integrated the exact published 0.4.13 source baseline (67db2cde) into the LB25 candidate; no modification to Constant or release tags. The fixed protagonist lookup now uses the same deterministic workspace identity as creation and reads one session, rather than enumerating unrelated project history. Real HTTP regression fails before and passes after the change.
- 103 Core regressions passed (one skipped) on the merged source; the new lookup regression and three existing LB25 HTTP tests all passed after the fix. 51 UI regressions and both production renderer builds passed.
- Upgrade rehearsal: ran actual 0.4.13 Core HTTP to create a synthetic legacy database (four projects, three sessions including a project named Sunday and original messages). Reopened the same DB through LB25 twice: all original projects, session IDs/titles and message payloads matched exactly; one fixed personal Sunday home/session existed, and its ID remained unchanged across restart.
- Real Vue renderer and isolated Core HTTP through Playwright (desktop 1440×900, mobile 412×892): Sunday has no chat/work selector; project sessions retain both. Existing permission mode remains separate. T quick-answer card with real fetch/NDJSON to isolated Core and a controlled stub provider: visible first fragment in 90ms (fixture only; not a real model benchmark), closing promptly cancelled the provider generator, a second run completed, and the entire durable session-list response remained unchanged. Neither physical phone acceptance nor real GPU/provider timing is asserted.

## Identity and icon restraint (2026-12-26)

- Do not repeat the Sunday brand icon throughout the interface. Where a Sunday identity cue is genuinely useful, prefer an abstract, lightweight line version rather than the full icon.
- Distinguish 1, n and t by layout, typography, interaction and state transitions first; avoid decorative identity marks.
- The four-leaf interaction graphic is not the Sunday brand logo. Do not conflate or replace the two.

## 0.4.14 restrained implementation and QA (2026-12-26)
- Integrated published 0.4.14 source (24933f50). Preserve existing visual system, layout, components, and N workflow. Fixed Sunday uses restrained text identity and compact live progress; expanding reveals the original details. Decisions, questions, pause, and failures remain visible. T preserves immediate streaming, copy/cancel/finish, and narrow-screen safe-area behavior. No global redesign or new agent tool.
- 41 focused UI regressions passed; 49 Core regressions passed, one skipped. Both production renderer builds passed. Actual Vue renderer + isolated real Core HTTP/WS with a controlled test provider: personal session can send, expand progress, and finish; project session retains expanded live detail and finishes. Desktop and mobile viewport evidence saved separately. This is not native Windows or physical Android acceptance, nor a real-model latency benchmark.
- Next: independently package/launch the exact candidate for native acceptance without changing installed Constant or publishing. No release until approved.
- Native 0.4.14 candidate: rebuilt actual Rust Host and frozen Python Core with exact 2,805 renderer files verified byte-for-byte; REST/WS smoke passed and independent Core started twice with the same unique protagonist ID and correct unconfigured quick-model 422. Stage: independent native-0414, no installation or public release. First packaging attempt detected stale embedded renderer and was rebuilt sequentially before staging. Physical native window and Android device acceptance remain outstanding.

- Frozen upgrade rehearsal from the 0.4.14 release Core to the 0.4.14 LB25 candidate (both native executables): with synthetic legacy data and a shared isolated LAMTOOLS_PROJECTS_ROOT representing an in-place upgrade, all four existing projects and three sessions (including a normal project named Sunday) and exact original message payloads were retained across upgrade and restart. The single protagonist identity remained stable. Separate installation directories without a shared projects root create a new fallback MyProject by design; this explains the initial fixture divergence, not lost data. Evidence: native-0414/migration-proof.json. No live user data or windows exercised.
