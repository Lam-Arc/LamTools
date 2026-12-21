import type { ProviderPreset } from '@/data/provider-presets.ts'
import { t } from '@/i18n/index.ts'

// user:“让Astra ultra去做模型协议适配，覆盖市面上已知的所有provider，可参考opencode有多少个供应商”+(桌面配置可声明实际协议；租户占位符不能提交给服务商)。
export const PROVIDER_API_TYPES = [
  { value: 'openai', label: 'OpenAI compatible' },
  { value: 'responses', label: 'OpenAI Responses' },
  { value: 'anthropic', label: 'Anthropic Messages' },
  { value: 'gemini', label: 'Gemini GenerateContent' },
]

export function hasProviderUrlPlaceholder(value: string): boolean {
  return /[{}<>]|%7[bd]|%3[ce]/i.test(value)
}

export function explicitManualProfile(apiType: string): string | undefined {
  if (apiType === 'responses') return 'openai-responses'
  if (apiType === 'gemini') return 'gemini'
  if (apiType === 'anthropic') return 'anthropic-messages'
  return undefined
}

// Only set protocol defaults when creating a custom connection or changing its protocol.
export function manualProfileDefaults(apiType: string, baseUrl: string) {
  const profile = explicitManualProfile(apiType)
  if (!profile) return {}
  if (apiType !== 'anthropic') return { adapter_profile_id: profile }
  const hasVersion = /\/v1\/?$/i.test(baseUrl.trim().split(/[?#]/)[0])
  return {
    adapter_profile_id: profile,
    adapter_profile_override: { auth: 'x-api-key', endpoint: hasVersion ? '/messages' : '/v1/messages' },
  }
}

// user:“同时因数量激增，UI同步重做”+(两处设置共享目录；找模型不必事先知道它在哪一家。)
function modelIds(preset: ProviderPreset) {
  if (preset.deploymentRequired) return []
  if (preset.directory && preset.modelCatalogIds) return preset.modelCatalogIds
  // user:“优选一些模型启用，其他默认不启用”+(允许搜索手选，不等于自动启用。)
  return preset.models.map(m => m.modelId)
}

export function providerBrowseOptions(presets: ProviderPreset[]) {
  return presets.map(preset => {
    const ids = modelIds(preset)
    const host = preset.baseUrl.replace(/^https?:\/\//, '').split('/')[0]
    const api = preset.directory?.protocols.join(' ') || preset.apiType
    const keywords = [preset.id, preset.label, preset.name, preset.baseUrl, api].join(' ').toLowerCase()
    const indexed = ids.map(id => id.toLowerCase())
    return {
      value: preset.id,
      label: preset.label,
      group: preset.directory ? t('更多供应商') : preset.group === 'free' ? 'Free' : t('常用'),
      secondary: hasProviderUrlPlaceholder(host) ? t('需填写接口地址') : host,
      meta: preset.deploymentRequired ? t('部署名称') : t('{0} 个模型', { 0: ids.length }),
      keywords,
      matchDetail(terms: string[]) {
        const remaining = terms.filter(term => !keywords.includes(term))
        if (!remaining.length) return
        const exact = indexed.indexOf(remaining.join(' '))
        const index = exact >= 0 ? exact : indexed.findIndex(id => remaining.every(term => id.includes(term)))
        return ids[index]
      },
    }
  })
}

export function providerModelOptions(preset?: ProviderPreset | null) {
  if (!preset) return []
  const ids = modelIds(preset)
  const starters = [preset.defaultModelId, ...preset.models.filter(m => m.enabled).map(m => m.modelId)].filter(Boolean)
  return Array.from(new Set([...starters, ...ids]), id => ({ value: id, label: id }))
}

// user:“同时因数量激增，UI同步重做”+(仅要求有租户参数的服务显示对应字段。)
export function tenantLabel(preset: ProviderPreset) {
  return preset.tenantField === 'sap-resource-group' ? 'AI-Resource-Group' : 'Project ID'
}

export function initialTenant(preset?: ProviderPreset | null) {
  return preset?.tenantField === 'sap-resource-group' ? 'default' : ''
}

export function validTenant(value: string) {
  return /^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(value)
}

export function credentialLabel(preset?: ProviderPreset | null) {
  return preset?.tenantField || preset?.id === 'google-vertex' || preset?.id === 'google-vertex-anthropic'
    ? 'Access Token' : 'API Key'
}
