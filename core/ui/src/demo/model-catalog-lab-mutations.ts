import type { Ref } from 'vue'
import type { CoreSettingsModel, CoreSettingsModelGroup, CoreSettingsProvider } from '@/components/model-catalog/types'

// Shared memory-only fixture. Neither entry can invoke a real provider.
export function createCatalogMutations(models: Ref<CoreSettingsModel[]>, providers: Ref<CoreSettingsProvider[]>, groups: Ref<CoreSettingsModelGroup[]>, statuses: Record<string, Record<string, unknown>>, checkFailure: () => void) {
const persistCatalog = async (operation: string, payload: Record<string, unknown>) => {
  checkFailure()
  if (operation === 'create-provider') {
    const id = 'demo-provider-' + crypto.randomUUID()
    providers.value = [...providers.value, {
      id,
      name: String(payload.name || id),
      api_type: String(payload.api_type || 'openai'),
      base_url: String(payload.base_url || ''),
      has_api_key: Boolean(payload.api_key),
      extra: (payload.extra as Record<string, unknown>) || {},
    }]
    if (Array.isArray(payload.models)) {
      for (const model of payload.models) {
        await persistCatalog('create-model', { ...model, provider_id: id })
      }
      if (payload.model_group_name) {
        const group = groups.value.find(item => item.name === payload.model_group_name)
        const members = models.value.filter(model => model.provider_id === id).map(model => model.id)
        if (group) groups.value = groups.value.map(item => item.id === group.id ? { ...item, model_ids: [...new Set([...item.model_ids, ...members])] } : item)
        else groups.value.push({ id: 'demo-group-' + crypto.randomUUID(), name: String(payload.model_group_name), model_ids: members, revision: 1 })
      }
    }
    statuses[id] = { state: payload.api_key ? 'ok' : 'missing_key', detail: '隔离模拟连接', latency_ms: 0, http_status: 0, model_count: 0, checked_at: new Date().toISOString() }
    return
  }
  if (operation === 'update-provider') {
    providers.value = providers.value.map(provider => provider.id === payload.provider_id
      ? { ...provider, name: String(payload.name || provider.name), base_url: String(payload.base_url || provider.base_url), api_type: String(payload.api_type || provider.api_type), has_api_key: Boolean(payload.api_key || provider.has_api_key), extra: (payload.extra as Record<string, unknown>) || {} }
      : provider)
    if (payload.api_key && typeof payload.provider_id === 'string') statuses[payload.provider_id] = { state: 'ok', detail: '隔离模拟连接', latency_ms: 0, http_status: 200, model_count: models.value.filter(model => model.provider_id === payload.provider_id).length, checked_at: new Date().toISOString() }
    return
  }
  if (operation === 'create-model' || operation === 'update-model') {
    const id = String(payload.model_record_id || `${payload.provider_id}-${payload.model_id}`)
    const next = {
      id,
      provider_id: String(payload.provider_id || ''),
      provider_name: providers.value.find(provider => provider.id === payload.provider_id)?.name || '',
      model_id: String(payload.model_id || ''),
      display_name: String(payload.display_name || ''),
      context_window: Number(payload.context_window || 0),
      max_output_tokens: Number(payload.max_output_tokens || 0),
      temperature: Number(payload.temperature || 0),
      thinking_supported: Boolean(payload.thinking_supported),
      thinking_budget: Number(payload.thinking_budget || 0),
      capability: String(payload.capability || ''),
      notes: String(payload.notes || ''),
      enabled: payload.enabled !== false,
      is_default: Boolean(payload.is_default),
      pricing: payload.pricing as Record<string, number> | undefined,
      extra: (payload.extra as Record<string, unknown>) || {},
    }
    models.value = [...models.value.filter(model => model.id !== id).map(model => next.is_default ? { ...model, is_default: false } : model), next]
    return
  }
  if (operation === 'set-model-group-members') {
    groups.value = groups.value.map(group => group.id === payload.group_id
      ? { ...group, model_ids: payload.model_ids as string[] }
      : group)
    return
  }
  if (operation === 'create-model-group') {
    groups.value = [...groups.value, { id: 'demo-group-' + crypto.randomUUID(), name: String(payload.name || ''), model_ids: [], revision: 1 }]
    return
  }
  if (operation === 'update-model-group') {
    groups.value = groups.value.map(group => group.id === payload.group_id
      ? { ...group, name: String(payload.name || group.name) }
      : group)
    return
  }
  throw new Error('体验站尚未模拟此操作')
}

function deleteModel(id: string) {
  models.value = models.value.filter(model => model.id !== id)
  groups.value = groups.value.map(group => ({ ...group, model_ids: group.model_ids.filter(member => member !== id) }))
}
function deleteProvider(id: string) {
  for (const model of models.value.filter(model => model.provider_id === id)) deleteModel(model.id)
  providers.value = providers.value.filter(provider => provider.id !== id)
  delete statuses[id]
}
  return { persistCatalog, deleteModel, deleteProvider }
}
