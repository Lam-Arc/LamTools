import { expect, it } from 'vitest'
import { inferKnownModel, providerPresetModelPayload, PROVIDER_PRESETS } from '@/data/provider-presets'

// user:“输出不要填最大输出，配置为最大输出的一半…仅启用常用模型”+(所有预设和保存载荷校验半额输出与启用状态。)
it('ships half-output budgets and an enabled default in each nonempty preset', () => {
  for (const provider of PROVIDER_PRESETS) {
    const enabled = provider.models.filter(model => model.enabled !== false)
    expect(enabled.length, provider.id).toBeLessThanOrEqual(2)
    if (!provider.models.length) continue
    expect(enabled.some(model => model.modelId === provider.defaultModelId), provider.id).toBe(true)
    for (const model of provider.models) {
      const payload = providerPresetModelPayload(model, provider.defaultModelId)
      expect(payload.enabled).toBe(model.enabled)
      if (model.upstreamMaxOutputTokens) {
        expect(payload.max_output_tokens, model.modelId).toBe(Math.floor(model.upstreamMaxOutputTokens / 2))
      }
      expect(payload.thinking_budget).toBeLessThanOrEqual(payload.max_output_tokens)
    }
  }
  const go = PROVIDER_PRESETS.find(preset => preset.id === 'opencode-go')!
  const flash = go.models.find(model => model.modelId === 'deepseek-v4.1-flash')!
  expect(go.defaultModelId).toBe(flash.modelId)
  expect(go.models.some(model => model.enabled === false)).toBe(true)
  expect(flash).toMatchObject({
    enabled: true, contextWindow: 1_000_000, upstreamMaxOutputTokens: 384_000, maxOutputTokens: 192_000,
    extra: { capability: 'multimodal' },
  })
})

// user:“5.3 flash，呃 Gemini 的 3.8 和 4，Kimi 的那些”+(主流系列各用实际的版本 ID 核对上下文、输出、多模态和推理。)
it.each([
  ['z-ai/glm-5.3-flash', '', 1_048_576, 65_536],
  ['models/gemini-3.8-flash', 'https://generativelanguage.googleapis.com/v1beta/openai/', 1_048_576, 32_768],
  ['google/gemini-4-argon', 'https://opencode.ai/inference/go/v1', 1_048_576, 32_768],
  ['gemini-4-carbon', 'https://opencode.ai/inference/v1', 1_048_576, 32_768],
  ['moonshotai/kimi-k2.7-code', 'https://opencode.ai/inference/go/v1', 262_144, 131_072],
  ['moonshotai/kimi-k3.1-pro:free', '', 1_048_576, 524_288],
  ['Qwen/Qwen3.8-Max', 'https://opencode.ai/inference/v1', 262_144, 65_536],
  ['Qwen/Qwen4-Max', 'https://opencode.ai/inference/go/v1', 1_000_000, 131_072],
] as const)('fills model parameters for %s', (id, url, contextWindow, maxOutputTokens) => {
  expect(inferKnownModel(id, url)).toMatchObject({
    contextWindow, maxOutputTokens, thinkingSupported: true, extra: { capability: 'multimodal' },
  })
})

// user:“最好别看命名，去看 iD”+(用模型 ID 匹配常见网关包装，并保留有区别的版本。)
it('recognizes canonical model IDs and gateway wrappers without matching display names', () => {
  for (const id of ['DeepSeek4.1flash', 'DeepSeek-V4.1 flash', 'deepseek-ai/DeepSeek-V4.1-Flash', 'gateway/deepseek-v4.1-flash:free']) {
    expect(inferKnownModel(id)).toMatchObject({ contextWindow: 1_000_000, maxOutputTokens: 192_000, extra: { capability: 'multimodal' } })
  }
  expect(inferKnownModel('deepseek-ai/DeepSeek-V4.1-Flash', 'https://opencode.ai/inference/go/v1/'))
    .toMatchObject({ maxOutputTokens: 192_000, providerMatch: false })
  expect(inferKnownModel('deepseek-v4.1-flash', 'https://api.deepseek.com'))
    .toMatchObject({ maxOutputTokens: 196_608, providerMatch: true })
  expect(inferKnownModel('deepseek/deepseek-v4.1-flash-fast'))
    .toMatchObject({ modelId: 'deepseek/deepseek-v4.1-flash-fast' })
  for (const id of ['deepseek-v4.18-flash', 'deepseek-v41-flash', 'deepseek-v4.1-flash-unknown', 'DeepSeek V4.1 Flash 1017']) {
    expect(inferKnownModel(id)).toBeUndefined()
  }
})
