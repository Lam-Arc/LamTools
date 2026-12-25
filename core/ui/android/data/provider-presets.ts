import * as catalogs from './provider-model-snapshots.ts'
import type { PublishedModel } from './provider-model-snapshots.ts'

export type ProviderPresetGroup = 'standard' | 'free'

export type ProviderPresetModel = {
  modelId: string
  modelIdAliases?: readonly string[]
  displayName: string
  contextWindow: number
  maxOutputTokens: number
  upstreamMaxOutputTokens?: number
  enabled?: boolean
  thinkingSupported: boolean
  thinkingBudget: number
  temperature: number
  extra?: Record<string, unknown>
}

export type ProviderPreset = {
  id: string
  label: string
  name: string
  group: ProviderPresetGroup
  apiType: string
  baseUrl: string
  adapterProfile: string
  apiKeyUrl?: string
  docsUrl?: string
  /** Official upstream model-list endpoint and its latest model ID snapshot. */
  modelCatalogUrl?: string
  modelCatalogIds?: readonly string[]
  /** Some OpenAI-compatible APIs require an account-specific base URL. */
  baseUrlEditable?: boolean
  extra?: Record<string, unknown>
  defaultApiKey?: string
  defaultModelId: string
  models: ProviderPresetModel[]
}

export const PROVIDER_PRESET_GROUP_LABELS: Record<ProviderPresetGroup, string> = {
  standard: '标准模型',
  free: 'Free',
}

/** Keep upstream reasoning/request mappings model-specific on mixed gateways. */
export function providerPresetModelExtra(model: ProviderPresetModel): Record<string, unknown> {
  const extra = { ...(model.extra || {}) }
  if (typeof extra.adapter_profile_id === 'string' && extra.adapter_profile_id) return extra
  const id = model.modelId.toLowerCase()
  if (id.includes('deepseek')) extra.adapter_profile_id = 'deepseek-chat'
  else if (id.includes('qwen') || id.includes('qwq')) extra.adapter_profile_id = 'qwen'
  else if (id.includes('glm') || id.includes('chatglm')) extra.adapter_profile_id = 'glm'
  return extra
}

// user:“输出不要填最大输出，配置为最大输出的一半”+(保留上游硬上限，预设保存半额，并限制思考预算。)
function publishedModels(rows: readonly PublishedModel[], enabledIds: readonly string[], nativeMessages = false): ProviderPresetModel[] {
  const enabled = new Set(enabledIds)
  return rows.map(([modelId, displayName, contextWindow, upstreamMaxOutputTokens, inputs, reasoning, protocol]) => {
    const maxOutputTokens = Math.floor(upstreamMaxOutputTokens / 2)
    const adaptiveThinking = /^claude-(?:(?:opus|sonnet)-4-[6789]|(?:opus|sonnet|haiku|fable|mythos)-5)(?:-|$)/.test(modelId)
    const profile = protocol === 'responses' ? 'openai-responses'
      : protocol === 'messages' || nativeMessages ? (adaptiveThinking ? 'anthropic-adaptive' : 'anthropic-messages')
      : protocol === 'generate-content' ? 'gemini' : undefined
    return {
      modelId, displayName, contextWindow, maxOutputTokens, upstreamMaxOutputTokens,
      enabled: enabled.has(modelId),
      thinkingSupported: reasoning,
      thinkingBudget: reasoning ? Math.min(8_192, Math.floor(maxOutputTokens / 2)) : 0,
      temperature: 0.7,
      extra: {
        capability: inputs.some(input => input !== 'text') ? 'multimodal' : 'text',
        input_modalities: [...inputs],
        ...(profile ? { adapter_profile_id: profile } : {}),
        ...(nativeMessages ? { adapter_profile_override: { auth: 'x-api-key', endpoint: '/messages' } } : {}),
      },
    }
  })
}

export function providerPresetModelPayload(model: ProviderPresetModel, defaultModelId: string) {
  const extra = providerPresetModelExtra(model)
  return {
    provider_id: '',
    model_id: model.modelId,
    display_name: model.displayName,
    context_window: model.contextWindow,
    max_output_tokens: model.maxOutputTokens,
    thinking_supported: model.thinkingSupported,
    thinking_budget: model.thinkingBudget,
    temperature: model.temperature,
    enabled: model.enabled !== false,
    is_default: model.enabled !== false && model.modelId === defaultModelId,
    capability: extra.capability === 'multimodal' ? 'multimodal' as const : 'text' as const,
    extra,
  }
}

export function inferredModelExtra(model: InferredModel): Record<string, unknown> {
  // Protocol overrides are safe only on the provider whose model card supplied them.
  if (!model.providerMatch) return {}
  const { adapter_profile_id, adapter_profile_override } = providerPresetModelExtra(model)
  return {
    ...(adapter_profile_id ? { adapter_profile_id } : {}),
    ...(adapter_profile_override ? { adapter_profile_override } : {}),
  }
}

export const PROVIDER_PRESETS: ProviderPreset[] = [
  {
    id: 'openai',
    label: 'OpenAI',
    name: 'OpenAI',
    group: 'standard',
    apiType: 'openai',
    baseUrl: 'https://api.openai.com/v1',
    adapterProfile: 'openai-responses',
    defaultModelId: 'gpt-6.2-sol',
    models: publishedModels(catalogs.openAI, ['gpt-6.2-sol', 'gpt-6.1-terra', 'gpt-6-luna', 'gpt-5.4-mini']),
  },
  {
    id: 'anthropic',
    label: 'Claude / Anthropic',
    name: 'Anthropic',
    group: 'standard',
    apiType: 'anthropic',
    baseUrl: 'https://api.anthropic.com/v1',
    adapterProfile: 'anthropic-messages',
    defaultModelId: 'claude-sonnet-5-5',
    models: publishedModels(catalogs.anthropic, ['claude-sonnet-5-5', 'claude-haiku-5-5', 'claude-opus-5-5'], true),
  },
  {
    id: 'deepseek',
    label: 'DeepSeek',
    name: 'DeepSeek',
    group: 'standard',
    apiType: 'openai',
    baseUrl: 'https://api.deepseek.com',
    adapterProfile: 'deepseek-chat',
    defaultModelId: 'deepseek-flash',
    // https://api-docs.deepseek.com/quick_start/pricing/
    models: publishedModels([
      ['deepseek-flash', 'DeepSeek V4.1 Flash', 1_000_000, 393_216, ['text', 'image'], true],
      ['deepseek-v4-pro', 'DeepSeek V4 Pro', 1_000_000, 393_216, ['text'], true],
    ], ['deepseek-flash', 'deepseek-v4-pro']).map(model =>
      model.modelId === 'deepseek-flash' ? { ...model, modelIdAliases: ['deepseek-v4.1-flash'] } : model,
    ),
  },
  {
    id: 'zhipu',
    label: '智谱 GLM',
    name: '智谱 GLM',
    group: 'standard',
    apiType: 'openai',
    baseUrl: 'https://open.bigmodel.cn/api/paas/v4',
    adapterProfile: 'openai-chat',
    defaultModelId: 'glm-5.3',
    models: publishedModels(catalogs.zhipu, ['glm-5.3', 'glm-5.3-flash', 'glm-5v-turbo']),
  },
  {
    id: 'xfyun-coding',
    label: '讯飞 Coding',
    name: '讯飞 MaaS',
    group: 'standard',
    apiType: 'openai',
    baseUrl: 'https://maas-coding-api.cn-huabei-1.xf-yun.com/v2',
    adapterProfile: 'xfyun-coding-plan',
    defaultModelId: 'astron-code-latest',
    // The plan publishes a shared recommended configuration. Per-route ceilings are not disclosed.
    models: [
      ['astron-code-latest', 'Astron Code Latest'],
      ['xsparkx2', 'Spark X2'],
      ['xsparkx2agent', 'Spark-X2-Agent'],
      ['xsparkx2flash', 'Spark-X2-Flash'],
      ['xopglm5', 'GLM-5'],
      ['xopglm51', 'GLM-5.1'],
      ['xopglm52', 'GLM-5.2'],
      ['xopglmv47flash', 'GLM-4.7-Flash'],
      ['xopkimik26', 'Kimi-K2.6'],
      ['xopkimik25', 'KIMI-K2.5'],
      ['xminimaxm25', 'MiniMax-M2.5'],
      ['xopdeepseekv32', 'DeepSeek-V3.2'],
      ['xopdeepseekv4pro', 'DeepSeek-V4-Pro'],
      ['xopdeepseekv4flash', 'DeepSeek-V4-Flash'],
      ['xopdeepseekv4flash0731', 'DeepSeek-V4-Flash-0731'],
      ['xopqwen36v35b', 'Qwen3.6-35B-A3B'],
      ['xopqwen35v35b', 'Qwen3.5-35B-A3B'],
      ['xop3qwencodernext', 'Qwen3-Coder-Next-FP8'],
      ['xopqwen35397b', 'Qwen3.5-397B-A17B'],
    ].map(([modelId, displayName]) => ({
      modelId, displayName, enabled: modelId === 'astron-code-latest',
      contextWindow: 92_160, maxOutputTokens: 16_384,
      thinkingSupported: true, thinkingBudget: 8_192, temperature: 0.7,
      extra: { adapter_profile_id: 'xfyun-coding-plan', capability: 'text' },
    })),
  },
  {
    id: 'opencode-zen',
    label: 'OpenCode Zen',
    name: 'OpenCode Zen',
    group: 'standard',
    apiType: 'openai',
    baseUrl: 'https://opencode.ai/inference/v1',
    adapterProfile: 'openai-chat',
    apiKeyUrl: 'https://opencode.ai/auth',
    docsUrl: 'https://opencode.ai/docs/console/models/',
    modelCatalogUrl: 'https://opencode.ai/inference/v1/models',
    modelCatalogIds: catalogs.opencodeZenIds,
    defaultModelId: 'deepseek-v4.1-flash',
    models: publishedModels(catalogs.opencodeZen, ['deepseek-v4.1-flash', 'gpt-6.2-sol', 'claude-sonnet-5-5', 'glm-5.3-flash']),
  },
  {
    id: 'opencode-go',
    label: 'OpenCode Go',
    name: 'OpenCode Go',
    group: 'standard',
    apiType: 'openai',
    baseUrl: 'https://opencode.ai/inference/go/v1',
    adapterProfile: 'openai-chat',
    apiKeyUrl: 'https://opencode.ai/auth',
    docsUrl: 'https://opencode.ai/docs/console/go/',
    modelCatalogUrl: 'https://opencode.ai/inference/go/v1/models',
    modelCatalogIds: catalogs.opencodeGoIds,
    defaultModelId: 'deepseek-v4.1-flash',
    models: publishedModels(catalogs.opencodeGo, ['deepseek-v4.1-flash', 'mimo-v2.6-flash', 'glm-5.3-flash', 'gpt-6-luna']),
  },
  {
    id: 'command-code',
    label: 'Command Code',
    name: 'Command Code',
    group: 'standard',
    apiType: 'openai',
    baseUrl: 'https://api.commandcode.ai/provider/v1',
    adapterProfile: 'openai-chat',
    apiKeyUrl: 'https://commandcode.ai/settings/keys',
    docsUrl: 'https://commandcode.ai/docs/provider',
    modelCatalogUrl: 'https://api.commandcode.ai/provider/v1/models',
    modelCatalogIds: catalogs.commandCodeIds,
    defaultModelId: 'deepseek/deepseek-v4.1-flash',
    models: publishedModels(catalogs.commandCode, ['deepseek/deepseek-v4.1-flash', 'Qwen/Qwen3.8-Max', 'z-ai/glm-5.3-flash']),
  },
  {
    id: 'command-code-free',
    label: 'Command Code Free',
    name: 'Command Code Free',
    group: 'free',
    apiType: 'openai',
    baseUrl: 'https://api.commandcode.ai/provider/v1',
    adapterProfile: 'openai-chat',
    apiKeyUrl: 'https://commandcode.ai/settings/keys',
    docsUrl: 'https://commandcode.ai/docs/provider',
    defaultModelId: 'stealth/glyph-cluster:free',
    models: publishedModels(catalogs.commandCodeFree, ['stealth/glyph-cluster:free']),
  },
  {
    id: 'sambanova-free',
    label: 'SambaNova Cloud',
    name: 'SambaNova Cloud',
    group: 'standard',
    apiType: 'openai',
    baseUrl: 'https://api.sambanova.ai/v1',
    adapterProfile: 'openai-chat',
    apiKeyUrl: 'https://cloud.sambanova.ai/',
    docsUrl: 'https://docs.sambanova.ai/docs/en/get-started/api-keys-urls',
    defaultModelId: 'gpt-oss-120b',
    models: publishedModels(catalogs.sambaNova, ['gpt-oss-120b', 'MiniMax-M3.1-Flash']),
  },
  {
    id: 'groq-free',
    label: 'Groq Free',
    name: 'Groq',
    group: 'free',
    apiType: 'openai',
    baseUrl: 'https://api.groq.com/openai/v1',
    adapterProfile: 'openai-chat',
    apiKeyUrl: 'https://console.groq.com/keys',
    docsUrl: 'https://console.groq.com/docs/openai',
    defaultModelId: 'openai/gpt-oss-120b',
    models: publishedModels(catalogs.groq, ['openai/gpt-oss-120b', 'openai/gpt-oss-20b', 'qwen/qwen3.8-27b']),
  },
  {
    id: 'google-gemini-free',
    label: 'Google Gemini Free',
    name: 'Google Gemini',
    group: 'free',
    apiType: 'openai',
    baseUrl: 'https://generativelanguage.googleapis.com/v1beta/openai/',
    adapterProfile: 'openai-chat',
    apiKeyUrl: 'https://aistudio.google.com/apikey',
    docsUrl: 'https://ai.google.dev/gemini-api/docs/openai',
    defaultModelId: 'gemini-3.8-flash',
    models: publishedModels(catalogs.gemini, ['gemini-3.8-flash', 'gemini-3.5-flash-lite']),
  },
  {
    id: 'cloudflare-workers-ai-free',
    label: 'Cloudflare Workers AI',
    name: 'Cloudflare Workers AI',
    group: 'standard',
    apiType: 'openai',
    baseUrl: 'https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1',
    baseUrlEditable: true,
    adapterProfile: 'openai-chat',
    apiKeyUrl: 'https://dash.cloudflare.com/profile/api-tokens',
    docsUrl: 'https://developers.cloudflare.com/workers-ai/configuration/open-ai-compatibility/',
    defaultModelId: '@cf/openai/gpt-oss-120b',
    models: publishedModels(catalogs.cloudflare, ['@cf/openai/gpt-oss-120b', '@cf/google/gemma-4-26b-a4b-it']),
  },
  {
    id: 'openrouter-free',
    label: 'OpenRouter Free',
    name: 'OpenRouter',
    group: 'free',
    apiType: 'openai',
    baseUrl: 'https://openrouter.ai/api/v1',
    adapterProfile: 'openai-chat',
    apiKeyUrl: 'https://openrouter.ai/settings/keys',
    docsUrl: 'https://openrouter.ai/docs/api-reference/overview',
    defaultModelId: 'openrouter/free',
    // The free router chooses a model per request, so it has no fixed context or output ceiling.
    models: [{
      modelId: 'openrouter/free', displayName: 'Free Models Router', contextWindow: 0,
      maxOutputTokens: 4_096, thinkingSupported: false, thinkingBudget: 0, temperature: 0.7,
      enabled: true, extra: { capability: 'multimodal', dynamic_catalog: true },
    }],
  },
]


// The Android guest has a curated catalog, not the desktop's expanded directory.
// Shared onboarding still needs the same explicit selection contract for models
// in that catalog; do not admit unknown entries or enable unsupported providers.
export function presetWithDefaultModel(preset: ProviderPreset, modelId: string): ProviderPreset {
  if (!modelId || modelId === preset.defaultModelId) return preset
  const existing = preset.models.find(item => item.modelId === modelId)
  if (!existing) return preset
  const models = preset.models.map(item => {
    if (item === existing) return { ...item, enabled: true }
    if (item.enabled && item.modelId !== preset.defaultModelId) return { ...item, enabled: false }
    return item
  })
  return { ...preset, defaultModelId: modelId, models }
}

// user:“最好别看命名，去看 iD”+(保留版本号和具体变体，只规整 ID 的常用写法。)
function normalizeModelId(value: string): string {
  return value.trim().toLowerCase().replace(/[\s_]+/g, '-')
    .replace(/(^|\/)deepseek-?v?(\d+(?:\.\d+)?)-?flash(?=$|[:-])/, '$1deepseek-v$2-flash')
}

interface InferredModel extends ProviderPresetModel {
  /** Whether the parameters and request profile were verified for this exact provider. */
  providerMatch: boolean
}

export function inferKnownModel(modelId: string, baseUrl = ''): InferredModel | undefined {
  const id = normalizeModelId(modelId)
  if (!id) return undefined
  const unwrapped = id.replace(/(?::(?:free|nitro|floor|online)|-free)$/, '')
  const url = baseUrl.trim().replace(/\/+$/, '').toLowerCase()
  const scopedModels = PROVIDER_PRESETS
    .filter(preset => url && preset.baseUrl.replace(/\/+$/, '').toLowerCase() === url)
    .flatMap(preset => preset.models)
  const catalogModels = PROVIDER_PRESETS.flatMap(preset => preset.models)
    .filter(model => model.upstreamMaxOutputTokens)

  for (const candidateId of new Set([id, unwrapped])) {
    const findById = (models: ProviderPresetModel[]) => models.find(model => normalizeModelId(model.modelId) === candidateId)
    const modelKey = candidateId.split('/').at(-1)
    const findByModelKey = (models: ProviderPresetModel[]) => models.find(model =>
      normalizeModelId(model.modelId).split('/').at(-1) === modelKey,
    )
    const scoped = findById(scopedModels) ?? findByModelKey(scopedModels)
      ?? scopedModels.find(model => model.modelIdAliases?.some(alias => normalizeModelId(alias) === modelKey))
    if (scoped) return { ...scoped, providerMatch: candidateId === id }
    const known = findById(catalogModels) ?? findByModelKey(catalogModels)
    if (known) return { ...known, providerMatch: false }
  }
  return undefined
}
