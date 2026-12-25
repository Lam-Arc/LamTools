不要因为上下文窗口停止行动，达到阈值后会进行自动压缩

## 项目事实

- "core/"：主程序；"website/"：官网。
- 后端 Python/Rust 混合架构，渐进式 Rust 重构；前端 Vue/TypeScript，桌面 Tauri。
- 桌面重启：完全退出应用，在 "core/desktop/" 执行 "npm run tauri dev"。
- "scripts/dev.ps1"、"scripts/restart.ps1" 属于独立开发环境，不管理 Tauri。
- 数据："data/core.db"；配置：".lam/core/config/"；文档："agent_docs/"。

## 开发规则

1. 只考虑桌面端，完全排除移动端需求和限制。

2. 修改代码前充分理解用户需求；存在疑问时及时询问。

3. 先设计能充分证明需求达成的验收测试，先编写测试，再实现功能。

4. 仅运行本次新增的相关测试，不运行全量测试

5. 使用普通人能理解的语言与用户交流，避免技术术语。

6. 修复 Bug 时优先排查架构缺陷，优先考虑通过 Rust 重构解决根本问题。采用渐进式迁移，保留可靠的 Python 实现。

7. 修改代码时，在对应位置添加注释，格式为：
   
   "user:“用户原文”+(你理解的需求)"
   
   引用用户实际原话，并简要说明对应代码要满足的需求。

8. 执行命令时设置合理的完成条件与停止条件，不依赖超时结束。

9. user:“你应该停下的时候，只有交互轮，就是需要我跟你交互。如果不需要，就自己继续”+(能自主推进时持续执行，不以内部步骤、测试通过、汇报或上下文窗口作为等待用户的理由；只有确实需要用户信息、决定或外部操作时才等待)。


## UI 复用

user:“建立组件目录、使用说明与复用规范，让后续开发及 Agent 能快速检索、选用和组合已有组件”+(修改前检索 `agent_docs/ui_component_catalog.md`、`agent_docs/ui_inventory.md` 和 `agent_docs/ui_component_usage.md`，优先复用现有控件；新增或修改组件时更新展厅与目录。源码索引可运行 `node scripts/ui-inventory.mjs` 刷新，仍需核对实际调用与交互)。

## UI 公式化验收

新增或调整桌面界面时，在同一布局上按顺序做三部分检查。隐藏文字、模糊和灰度处理只用于验收图。

1. **引导性**。先隐藏所有文字并保留布局，只看组件、图标和排列，判断能否猜出界面的用途及从哪里开始。再恢复标题和大字，继续隐藏小字，判断第一眼能否看懂这个界面要做什么。
2. **布局的光学对齐性**。把整个界面模糊化，只看明暗色块、留白和视觉重量。检查视觉重心是否都挤在一处，以及是否有明显的单侧偏重、失衡或分布不均。调整后再看同样的模糊图，确认主区清楚、各区重量分布合理。
3. **色彩审查**。把同一布局的原图整体转成黑白灰，保留文字、图标和边缘的清晰度。只看明暗关系，检查文字和图标与背景是否容易分辨，主次操作是否有清楚的层级，相邻区域是否糊成一片，选中、禁用、错误等状态是否仍能辨认。调整后用同样的方式复查灰度图。

## Product quality and autonomous engineering

The project-wide standards for autonomous feature QA, incremental Rust performance work, first-principles product decisions, and UI are in [agent_docs/product_quality_standard.md](agent_docs/product_quality_standard.md). Apply them to every feature and bug fix; proactively audit related user journeys and record verified evidence.
