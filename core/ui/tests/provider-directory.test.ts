// user:“覆盖市面上已知的所有provider，可参考opencode有多少个供应商”+(按冻结的 OpenCode 上游目录验收，不能将非聊天、专有身份或失效产品冒充成功。)
import { describe, expect, it } from 'vitest'
import { presetWithDefaultModel, PROVIDER_PRESETS, inferKnownModel, providerPresetModelPayload } from '@/data/provider-presets'
import { withProviderPresetModels } from '@/data/providerSetup'
import { directorySnapshot } from '@/data/provider-directory'
const get = (id: string) => PROVIDER_PRESETS.find(p => p.id === id)!
const payload = (id: string, selected?: string) => {
  const p = get(id)
  return withProviderPresetModels({
    name: p.name, api_type: p.apiType, base_url: p.baseUrl,
    extra: { adapter_profile_id: p.adapterProfile, ...p.extra },
  }, p, selected, p.tenantField ? 'team-a' : undefined)
}

describe('desktop model directory', () => {
  it('accounts for each published ID exactly once and keeps curated profiles intact', () => {
    const ids = directorySnapshot.rows.map(row => row[0])
    const all = [...ids, ...Object.keys(directorySnapshot.curated), ...Object.keys(directorySnapshot.excluded)]
    expect(all).toHaveLength(330)
    expect(new Set(all).size).toBe(330)
    expect(new Set(PROVIDER_PRESETS.map(p => p.id)).size).toBe(PROVIDER_PRESETS.length)
    expect(ids.length).toBeGreaterThan(290)
    for (const id of Object.values(directorySnapshot.curated)) expect(get(id)).toBeDefined()
    for (const id of Object.keys(directorySnapshot.excluded)) expect(get(id)).toBeUndefined()
    for (const id of ['github-copilot', 'gitlab', 'perplexity', 'azure-cognitive-services']) expect(get(id)).toBeUndefined()
    expect(get('opencode-go').baseUrl).toBe('https://opencode.ai/inference/go/v1')
    expect(get('deepseek').defaultModelId).toBe('deepseek-flash')
    expect(get('openrouter-free').defaultModelId).toBe('openrouter/free')
  })
  it('does not enable or save the entire upstream directory or inject credentials', () => {
    for (const [id] of directorySnapshot.rows) {
      const p = get(id)
      expect(p.defaultApiKey, id).toBeUndefined()
      expect(p.baseUrl, id).toMatch(/^(?:https:\/\/|http:\/\/(?:127\.0\.0\.1|localhost):|\{[A-Z_]+\}\/)/)
      expect(p.baseUrl, id).not.toMatch(/[@?#]/)
      if (p.baseUrl.includes('{')) expect(p.baseUrlEditable, id).toBe(true)
      if (p.deploymentRequired) continue
      const models = payload(id).models!
      expect(models.filter(m => m.is_default), id).toHaveLength(p.defaultModelId ? 1 : 0)
      expect(models.filter(m => m.enabled).length, id).toBeLessThanOrEqual(2)
      for (const model of p.models) {
        const data = providerPresetModelPayload(model, p.defaultModelId)
        expect(data.extra.adapter_profile_id, id).toBeTruthy()
        expect(data.max_output_tokens, id).toBe(Math.floor(model.upstreamMaxOutputTokens! / 2))
        expect(data.max_output_tokens, id).toBeGreaterThan(0)
        expect(data.thinking_budget, id).toBeLessThanOrEqual(data.max_output_tokens)
      }
    }
  })
  it('chooses protocol from the endpoint and manifest, not a vendor name in the model id', () => {
    const p = get('openrouter')
    expect(p.baseUrl).toBe('https://openrouter.ai/api/v1')
    const id = p.modelCatalogIds!.find(id => id.startsWith('anthropic/'))!
    const model = inferKnownModel(id, p.baseUrl)!
    expect(model.modelId).toBe(id)
    expect(model.extra?.adapter_profile_id).toBe('openai-compatible')
    expect(inferKnownModel(model.modelId, p.baseUrl)?.providerMatch).toBe(true)
    expect(inferKnownModel(model.modelId, 'https://other.invalid')?.extra?.adapter_profile_id).toBeUndefined()
    expect(get('google').apiType).toBe('gemini')
    expect(get('merge-gateway').baseUrl).toBe('https://api-gateway.merge.dev/v1/openai')
    expect(get('google-vertex-anthropic').extra?.adapter_profile_override).toMatchObject({
      transport: 'vertex-anthropic', auth: 'bearer',
    })
    expect(get('xai').adapterProfile).toBe('openai-responses')
    expect(get('minimax').models[0].extra?.adapter_profile_override).toMatchObject({ endpoint: '/messages', auth: 'x-api-key' })
    expect(get('mistral').baseUrl).toBe('https://api.mistral.ai/openai/v1')
    expect(get('cohere').baseUrl).toBe('https://api.cohere.ai/compatibility/v1')
    expect(get('amazon-bedrock').extra?.adapter_profile_override).toMatchObject({ auth: 'bearer' })
  })
  it('keeps tenant scope separate from both URL and credential, isolates a single SAP deployment', () => {
    const p = get('sap-ai-core')
    const base = { name: p.name, api_type: p.apiType, base_url: p.baseUrl, extra: p.extra }
    expect(p.tenantField).toBe('sap-resource-group')
    expect(() => withProviderPresetModels(base, p)).toThrow()
    expect(() => withProviderPresetModels(base, p, undefined, 'rg\r\nX: other')).toThrow()
    expect(payload('sap-ai-core').extra?.adapter_profile_override).toMatchObject({
      transport: 'sap-responses', resource_group: 'team-a',
    })
    expect(payload('sap-ai-core').models).toHaveLength(1)
    expect(get('watsonx').tenantField).toBe('watsonx-project')
    expect(payload('watsonx').extra?.adapter_profile_override).toMatchObject({
      transport: 'watsonx-chat', project_id: 'team-a',
    })
  })
  it('requires the actual Azure deployment name; tenant endpoints never imply global model IDs', () => {
    const azure = get('azure')
    expect(azure.deploymentRequired).toBe(true)
    expect(azure.extra?.adapter_profile_override).toMatchObject({ auth: 'api-key' })
    expect(() => payload('azure', '  ')).toThrow()
    const configured = payload('azure', '  my-deployment  ')
    expect(configured.models).toHaveLength(1)
    expect(configured.models![0]).toMatchObject({ model_id: 'my-deployment', enabled: true, is_default: true })
    expect(get('google-vertex').extra?.adapter_profile_override).toMatchObject({ auth: 'bearer' })
  })
})

it('selects an exact model from its provider, not an unrelated gateway, without mutating defaults', () => {
  const p = get('openrouter')
  const chosen = p.modelCatalogIds!.find(id => id.startsWith('anthropic/') && !p.models.some(m => m.modelId === id))!
  const selected = presetWithDefaultModel(p, chosen)
  expect(selected.defaultModelId).toBe(chosen)
  expect(selected.models.find(m => m.modelId === chosen)).toMatchObject({
    enabled: true, extra: { adapter_profile_id: 'openai-compatible' },
  })
  expect(selected.models.filter(m => m.enabled)).toHaveLength(2)
  expect(p.models.some(m => m.modelId === chosen)).toBe(false)
  expect(presetWithDefaultModel(p, 'not-a-model')).toBe(p)
  expect(presetWithDefaultModel(get('azure'), 'unknown')).toBe(get('azure'))
  const curated = get('openai')
  const disabled = curated.models.find(m => m.enabled === false)!
  const updated = presetWithDefaultModel(curated, disabled.modelId)
  expect(updated.defaultModelId).toBe(disabled.modelId)
  expect(updated.models.find(m => m.modelId === disabled.modelId)?.enabled).toBe(true)
  expect(disabled.enabled).toBe(false)
})

it('materializes each indexed model with the exact endpoint-specific settings', () => {
  const bad: string[] = []
  let n = 0
  for (const [id, , , , , rows] of directorySnapshot.rows) {
    const base = get(id)
    for (const [modelId, , ctx, max, inputs, reasoning, wire, tools] of rows) {
      const selected = presetWithDefaultModel(base, modelId)
      const models = withProviderPresetModels({
        name: base.name, api_type: base.apiType, base_url: base.baseUrl,
        extra: { adapter_profile_id: base.adapterProfile, ...base.extra },
      }, selected, undefined, selected.tenantField ? 'team-a' : undefined).models!
      const picked = models.filter(m => m.is_default && m.enabled)
      const [item] = picked
      const profile = String(item?.extra?.adapter_profile_id)
      const allowed = { chat: ['openai-compatible', 'glm', 'kimi', 'qwen'], messages: ['anthropic-messages', 'anthropic-adaptive'],
        responses: ['openai-responses'], gemini: ['gemini'] }
      if (picked.length !== 1 || item?.model_id !== modelId || item.context_window !== ctx ||
          item.max_output_tokens !== Math.floor(max / 2) || item.thinking_supported !== reasoning ||
          !allowed[wire].includes(profile) || item.extra?.tool_call !== tools ||
          String(item.extra?.input_modalities) !== String(inputs) || models.length > 5) {
        bad.push(id + ':' + modelId)
      }
      n++
    }
  }
  expect(n).toBe(8266)
  expect(bad).toEqual([])
})
