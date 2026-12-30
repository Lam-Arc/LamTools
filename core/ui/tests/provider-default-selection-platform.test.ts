import { expect, it } from 'vitest'
import { presetWithDefaultModel, PROVIDER_PRESETS } from '@/data/provider-presets'
import { withProviderPresetModels } from '@/data/providerSetup'

// Run against both normal Vite and vite.config.android-app.ts: the latter
// loads the actual Android override at the shared module identity.
it('explicit preset selection survives the platform setup contract without changing the catalog', () => {
  const preset = PROVIDER_PRESETS.find(p => p.id === 'openai')!
  const explicit = preset.models.find(m => m.modelId !== preset.defaultModelId && m.enabled === false)!
  expect(explicit).toBeDefined()
  const before = JSON.stringify(preset)
  const chosen = presetWithDefaultModel(preset, explicit.modelId)
  expect(chosen.defaultModelId).toBe(explicit.modelId)
  expect(chosen.models.filter(m => m.enabled).map(m => m.modelId)).toEqual(
    expect.arrayContaining([explicit.modelId, preset.defaultModelId]),
  )
  expect(chosen.models.filter(m => m.enabled)).toHaveLength(2)
  const payload = withProviderPresetModels({ name: preset.name, api_type: preset.apiType, base_url: preset.baseUrl }, preset, explicit.modelId)
  expect(payload.models!.filter(m => m.is_default)).toEqual([
    expect.objectContaining({ model_id: explicit.modelId, enabled: true }),
  ])
  expect(JSON.stringify(preset)).toBe(before)
  expect(presetWithDefaultModel(preset, 'unknown-fixture-model')).toBe(preset)
  expect(() => withProviderPresetModels({ name: preset.name, api_type: preset.apiType, base_url: preset.baseUrl }, preset, 'unknown-fixture-model')).toThrow('Unknown preset model')
})
