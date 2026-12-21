# Sunday 桌面模型目录与协议验收（2026-12-13）

user:“让Astra ultra去做模型协议适配，覆盖市面上已知的所有provider，可参考opencode有多少个供应商”+(固定公开基线，分别记账可配置、可路由、模拟和真实回执。)

## 有哪些选择？

[OpenCode 官方说明](https://opencode.ai/docs/providers/)指向 [models.dev](https://models.dev/api.json)。本次固定 v1 快照为 **330 个供应商 ID、10,098 个模型条目**。ID 可指同一厂商的地区、代理、套餐或别名，不是独立公司数量。原始导出 SHA-256：`288fd220416e907cf0a70d70bd7c819838c121db269fd690aaceaca11dd752b6`。另核对[上游源码](https://github.com/anomalyco/models.dev/tree/7ec34aa48b1d5ab947103903b9b4c90c30aa0bb1/providers)共 339 个提供方定义；以下 9 个不在当次 v1，未计入上述分母：butler、decisionmodels、elevenlabs、google-ai-plan、klingai、openai-chatgpt、openai-codex、turion、typesafe。两者是不同口径，不能将相近名称预设加总当作支持数。

- **326/330 个上游 ID 有独立入口**：318 个新目录预设＋8 个保留的手工预设（anthropic、commandcode、deepseek、openai、opencode、opencode-go、zhipuai、sambanova）。
- **桌面共 332 个模板**：上述 326 个＋原有 6 个独立方案（xfyun-coding、command-code-free、groq-free、google-gemini-free、cloudflare-workers-ai-free、openrouter-free）。另保留自定义入口。这里只统计桌面首次配置和设置页，不是 SundayM 独立配置页。
- **新目录 8,266 个可选模型项**：Chat 7,766、Responses 344、Messages 132、Gemini 24。过滤非文本、已废弃、非本线路、缺关键规格等项目；不把 8 家手工预设、Azure 私有部署、其他 SDK 能力加进新目录模型数。5,706 项声明可输入图像，不能等同真实图片识别验收；autarcho、meragpt 无声明支持工具的候选，Azure 依部署而定。
- 选择精确模型时保留该型号本身的协议、能力与参数。Azure 只创建用户填写的部署；SAP 单部署只创建所选型号。模型经网关转发时不根据品牌名强行切到原厂协议。变更供应商协议会清除旧供应商映射，但手动指定协议的模型仍优先于供应商。

## 初次接入选哪些模型

user:“优选一些模型启用，其他默认不启用”+(只给新连接少量默认项，保留整个可搜索目录和手工选择。)

- 首次引导和设置页使用同一规则。仅为用户添加的那一个供应商启用 **0–2 个**。222 个模板选两个，96 个选一个，13 个没有合适的默认项、须手选，另一个 Azure 要填真实部署名。未添加的供应商不联网、不注册。OpenCode Go 默认是 DeepSeek V4.1 Flash、GLM 5.3 Flash；OpenRouter 默认是 DeepSeek V4.1 Flash、Claude Sonnet 5.5。
- 新目录只从上游声明可调用工具、上下文至少 16,384、输出上限至少 4,096 的型号中选，排除预览版和专用任务型号。优先通用轻快系列，备选取不同系列；同等条件按标准线路、推理、图片、长上下文、发行日期和 ID 决定。原有 14 个手工模板独立维护，沿用原首选并裁剪到最多两款；不代表实测排名、价格或账户授权。
- 8,266 个新目录项和 269 个原有预设项仍可在引导或设置中搜索（按线路计，不去同名）。手选的模型优先，最多保留原第一项作备选。新增目录项可在该供应商的“添加模型”中搜索；已有记录直接用开关，不重复添加。Azure 与 SAP 按具体部署接入。改地址或协议时解除原目录关联。自定义型号仍可手输。
- 目录刷新不会重写已有配置。引导重试不覆盖已保存的同名模型、手动修改或现有会话选择。环境导入以用户指定的型号为准，已有同一供应商同一 ID 的条目不重复写入。

## 原 8 个特殊身份及路线

| 上游 ID | 已做与边界 | 依据 |
|---|---|---|
| merge-gateway | 已接。使用官方 OpenAI 兼容 /v1/openai，不拿 AI SDK 私有入口当 Chat 接口。 | [Merge](https://docs.merge.dev/merge-gateway/get-started) |
| google-vertex-anthropic | 已接。配置项目、区域、发布商 anthropic、有效访问令牌；模型写进路径，版本写在正文；非流式 rawPredict，流式 streamRawPredict。 | [Google](https://docs.cloud.google.com/gemini/platform/models/partner-models/claude/use-claude) |
| sap-ai-core | 已接。只覆盖有 Responses 的 GPT 基础模型部署。填写运行中部署的完整 URL、AI-Resource-Group、当前 XSUAA access token 和对应型号。POST 到部署的 /responses；不是 Harmonized Orchestration，也不自动发现部署或续签。 | [SAP](https://help.sap.com/docs/sap-ai-core/generative-ai/responses-api) |
| watsonx | 已接。托管 Chat Completions，区域域名后加 /ml/v1，正文指定项目 ID，使用有效的 IBM IAM access token；不把长期 API key 当 token，不做自动刷新、空间模式或 Model Gateway。 | [IBM API](https://cloud.ibm.com/docs/apis/watsonx-ai#chat-completions)、[IAM](https://cloud.ibm.com/docs/iam?topic=iam-iamtoken_from_apikey) |
| azure-cognitive-services | 归并至 Azure v1 的实际资源地址与部署名，不是另一个独立接入。不能把 98 个公开模型名都配置成用户租户内可用的部署。 | [Microsoft](https://learn.microsoft.com/en-us/azure/foundry/openai/latest) |
| perplexity | 不将旧 Sonar 列表当现役 Chat 模型；另有 perplexity-agent 的 Responses 线路，不保证原 ID 兼容。 | [Perplexity](https://github.com/perplexityai/api-platform-developers/blob/main/skills/migrate-sonar-to-agent-api/SKILL.md) |
| github-copilot | 未接为模型。官方 Copilot SDK 授权并与独立运行时交互，运行时自己发起模型轮次、执行流程、回调宿主工具；不是静态密钥搭配公开模型 API。可另建外部 Agent 会话桥，不能把 GitHub Models 凭据或非公开服务令牌当 Copilot。 | [授权](https://docs.github.com/en/copilot/how-tos/copilot-sdk/auth/authenticate)、[事件](https://docs.github.com/en/copilot/how-tos/copilot-sdk/features/streaming-events) |
| gitlab | 未接为模型。Duo Chat 有自己的资源/上下文；官方 duo acp 运行独立 Agent。工具状态和审批通知不是 Sunday 接管原生模型调用的工具参数与回填协议。需独立的 ACP 客户端、会话状态、授权、取消和工具桥。 | [Duo API](https://docs.gitlab.com/api/chat/)、[Duo CLI](https://docs.gitlab.com/user/gitlab_duo_cli/use/#use-the-gitlab-duo-cli-in-an-acp-client)、[ACP](https://agentclientprotocol.com/protocol/v1/prompt-turn) |

其他云端也只承诺表内路线：[AWS](https://docs.aws.amazon.com/bedrock/latest/userguide/inference-chat-completions.html)只覆盖 Bedrock Mantle 兼容入口的 API Key Bearer，不含 SigV4 或 Converse；[Google Vertex](https://docs.cloud.google.com/gemini/platform/resources/locations)仅手动访问令牌，不含 ADC 自动更新；[Cloudflare](https://developers.cloudflare.com/changelog/post/2026-05-21-rest-api/)针对支持的默认路由，不保证任意自建网关。所有短令牌均只填令牌本体，到期须刷新。不支持 /models 的专用路由标成“未验证”而非已联网通过。

## 核验与复现

在项目根目录使用带类型剥离功能的 Node，以及已配置的 Sunday 开发环境。使用实际冻结文件，不要拿当天实时导出替代；生成器对未经审核的新哈希主动拒绝。清单路径必须是新文件，包含公开地址和合成租户参数，没有账户凭据。

```powershell
python -B scripts/generate-provider-directory.py .\api.json --check
$env:SUNDAY_PROVIDER_WIRE_MANIFEST = Join-Path $env:TEMP ("sunday-wire-" + [guid]::NewGuid() + ".json")
node --experimental-strip-types scripts/provider-wire-manifest.mjs $env:SUNDAY_PROVIDER_WIRE_MANIFEST
$env:PYTHONPATH = (Resolve-Path core/src).Path
python -B -m pytest -q core/tests/test_provider_catalog_wire.py core/tests/test_provider_first_use.py --allow-dirty
Push-Location core/ui
node node_modules/vitest/vitest.mjs run tests/provider-directory.test.ts tests/provider-starters.test.ts tests/provider-preset-defaults.test.ts tests/onboarding-first-screen.test.ts tests/provider-directory-browser.test.ts tests/provider-template-directory-integration.test.ts tests/provider-template-entry.test.ts
Pop-Location
```

- 精选改动后，桌面双入口 43 项检查，覆盖 8,266 个新模型项的选择及提交参数，包含作用域、部署与不交叉污染。静态检查通过的范围为本次目录及其配置入口类型。
- 359 个代表性模板×协议（Chat 308、Responses 25、Messages 22、Gemini 4，按协议显式选样，不依赖精选排序）使用桌面真实提交函数生成配置，经配置操作写入隔离目录，经 Sunday 正式路由发往模拟 HTTP。验证非流式、SSE、用量、工具及工具回填。本轮另有 4 项基础协议、8 个文本/图片处理、2 个编辑/地址和 3 个首次接入/重试/导入回归，共 376 项。这些断言不是 326 家实际受理请求的证明，尤其不保证第三方对具体可选字段、思考、工具或多模态的支持。
- 首版协议适配时，真实上游仅 OpenCode Go 的 DeepSeek V4.1 Flash。沿用已有本地授权，经正常配置路由，不复制密钥；合成工具请求与回填各 1 次 HTTP 200，首轮工具参数、次轮流式正文、两轮用量与结束均符合。该对照未收到独立思考事件，未向外发送图片或用户资料。未碰运行中的 DEV。
