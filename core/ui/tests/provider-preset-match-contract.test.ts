import { expect, it } from 'vitest'
import { inferKnownModel, inferredModelExtra } from '../src/data/provider-presets'

it('suggests parameters but not the native request protocol for a foreign namespace on the same provider', () => {
  const known = inferKnownModel('replica-fixture/claude-sonnet-5-5', 'https://api.anthropic.com/v1')
  expect(known).toBeDefined()
  expect(known?.contextWindow).toBeGreaterThan(0)
  expect(inferredModelExtra(known!)).toEqual({})
})

it('keeps the native request protocol on an exact ID and base URL', () => {
  const known = inferKnownModel('claude-sonnet-5-5', ' HTTPS://API.ANTHROPIC.COM/v1/ ')
  expect(known?.providerMatch).toBe(true)
  expect(inferredModelExtra(known!)).toEqual({
    adapter_profile_id: 'anthropic-adaptive',
    adapter_profile_override: { auth: 'x-api-key', endpoint: '/messages' },
  })
})

it.each([
  'CLAUDE-SONNET-5-5',
  'claude_sonnet_5_5',
  'claude-sonnet-5-5:free',
])('uses spelling and gateway normalization only for capability and limit hints: %s', id => {
  const known = inferKnownModel(id, 'https://api.anthropic.com/v1')
  expect(known).toMatchObject({
    providerMatch: false,
    thinkingSupported: true,
    extra: { capability: 'multimodal' },
  })
  expect(known?.maxOutputTokens).toBeGreaterThan(0)
  expect(known?.extra).not.toHaveProperty('adapter_profile_override')
  expect(known?.extra).not.toHaveProperty('adapter_profile_id')
  expect(inferredModelExtra(known!)).toEqual({})
})

it('keeps a declared alias strong only for its full ID on the declaring provider', () => {
  const direct = 'https://api.deepseek.com'
  const exact = inferKnownModel('deepseek-v4.1-flash', direct)
  expect(exact?.providerMatch).toBe(true)
  expect(inferredModelExtra(exact!)).toEqual({ adapter_profile_id: 'deepseek-chat' })

  const spoofedNamespace = inferKnownModel('replica-fixture/deepseek-v4.1-flash', direct)
  expect(spoofedNamespace).toMatchObject({ providerMatch: false, maxOutputTokens: 196_608 })
  expect(inferredModelExtra(spoofedNamespace!)).toEqual({})

  const customProvider = inferKnownModel('deepseek-v4.1-flash', 'https://model-fixture.invalid/v1')
  expect(customProvider?.providerMatch).toBe(false)
  expect(inferredModelExtra(customProvider!)).toEqual({})
})

it('retains the model adapter for a real, fully qualified catalog ID', () => {
  const known = inferKnownModel('Qwen/Qwen3.8-Max', 'https://api.commandcode.ai/provider/v1')
  expect(known?.providerMatch).toBe(true)
  expect(inferredModelExtra(known!)).toEqual({ adapter_profile_id: 'qwen' })
})

it('does not treat another path on the same host as the same provider', () => {
  const known = inferKnownModel('deepseek-v4.1-flash', 'https://opencode.ai/inference/GO/v1')
  expect(known).toMatchObject({ providerMatch: false, maxOutputTokens: 192_000 })
  expect(inferredModelExtra(known!)).toEqual({})
})
