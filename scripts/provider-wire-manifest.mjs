// user:“做模型协议适配”+(用桌面真实提交参数建立本地可重放的验收清单，无凭据、无联网。)
// node --experimental-strip-types scripts/provider-wire-manifest.mjs <output.json>
import { writeFileSync } from 'node:fs'
import { PROVIDER_PRESETS } from '../core/ui/src/data/provider-presets.ts'
import { withProviderPresetModels } from '../core/ui/src/data/providerSetup.ts'
import { directorySnapshot } from '../core/ui/src/data/provider-directory.ts'

const [, , dest] = process.argv
if (!dest) throw new Error('provide a new .json output path')
const rows = new Map(directorySnapshot.rows.map(row => [row[0], row]))
const protocols = { chat: 'openai-chat-completions', messages: 'anthropic-messages', responses: 'openai-responses', gemini: 'gemini' }
const endpoints = { chat: '/chat/completions', responses: '/responses', messages: '/messages' }
const replacements = { AWS_REGION: 'us-east-1', GOOGLE_VERTEX_ENDPOINT: 'aiplatform.googleapis.com', LOCATION: 'global',
  DATABRICKS_HOST: 'workspace.example.invalid', NEON_AI_GATEWAY_BASE_URL: 'https://example.invalid' }
function localAddress(address) {
  return address.replace(/\{(\w+)\}/g, (_, k) => replacements[k] ?? 'fixture')
}
function expected(p, m, root) {
  const native = rows.get(p.id)
  const opencode = ['opencode-zen', 'opencode-go'].includes(p.id)
  const model_id = m.model_id
  let wire = 'chat'
  if (native) {
    wire = p.id === 'azure' ? 'responses' : native[5].find(entry => entry[0] === model_id)[6]
  } else if (p.id === 'openai') wire = 'responses'
  else if (p.id === 'anthropic') wire = 'messages'
  else if (opencode) {
    if (/^gpt-/.test(model_id)) wire = 'responses'
    if (/^claude-/.test(model_id)) wire = 'messages'
    if (/^gemini-/.test(model_id)) wire = 'gemini'
    root = root.replace(/\/v1$/, { messages: '/anthropic/v1', gemini: '/google/v1beta' }[wire] ?? '/openai/v1')
  }
  if (p.id === 'google-vertex-anthropic') {
    const path = root + '/models/' + model_id
    return { model_id, protocol: protocols.messages, url: path + ':rawPredict', stream_url: path + ':streamRawPredict', auth: 'Bearer' }
  }
  const auth = p.id === 'azure' ? 'api-key' : p.id === 'google' ? 'x-goog-api-key'
    : wire === 'messages' && !opencode ? 'x-api-key' : 'Bearer'
  const url = root + (wire === 'gemini' ? '/models/' + encodeURIComponent(model_id) + ':generateContent' : endpoints[wire])
  const stream_url = wire === 'gemini' ? url.replace(':generateContent', ':streamGenerateContent?alt=sse') : url
  return { model_id, protocol: protocols[wire], url, stream_url, auth, session_header: opencode }
}
const sections = PROVIDER_PRESETS.map(p => {
  const base_url = localAddress(p.baseUrl)
  // user:“优选一些模型启用，其他默认不启用”+(覆盖协议用显式点选，不把测试型号设成产品默认。)
  const byProtocol = new Map()
  const ids = p.deploymentRequired ? ['example-deployment']
    : [...new Set([p.defaultModelId, ...(p.directory ? p.modelCatalogIds : p.models.map(m => m.modelId))].filter(Boolean))]
  for (const id of ids) {
    const sample = expected(p, { model_id: id }, base_url.replace(/\/+$/, ''))
    if (!byProtocol.has(sample.protocol)) byProtocol.set(sample.protocol, sample)
  }
  if (!byProtocol.size) throw new Error('No selectable model for ' + p.id)
  return [...byProtocol.values()].map(sample => {
    const payload = withProviderPresetModels({
      name: p.name, api_type: p.apiType, base_url, extra: { ...p.extra, adapter_profile_id: p.adapterProfile },
    }, p, sample.model_id, p.tenantField ? 'team-a' : undefined)
    const selected = payload.models.find(m => m.model_id === sample.model_id && m.is_default && m.enabled)
    if (!selected) throw new Error('Failed to select ' + p.id + '/' + sample.model_id)
    return { payload: { ...payload, models: [selected] }, cases: [sample] }
  })
}).flat()
writeFileSync(dest, JSON.stringify(sections), { flag: 'wx' })
console.log(PROVIDER_PRESETS.length, 'presets', sections.reduce((n, section) => n + section.cases.length, 0), 'wire variants')
