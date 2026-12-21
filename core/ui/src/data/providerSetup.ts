import { presetWithDefaultModel, providerPresetModelPayload, type ProviderPreset } from './provider-presets.ts'
import type { CoreSettingsProviderPayload } from '@/components/model-catalog/types'

/** Model setup belongs to the provider preset, independent of first-run UI. */
export function withProviderPresetModels(
  payload: CoreSettingsProviderPayload,
  preset: ProviderPreset,
  defaultModelId = preset.defaultModelId,
  tenantValue = '',
): CoreSettingsProviderPayload {
  // user:“做模型协议适配”+(Azure 只提交用户真实部署名称，不批量创建不可访问的模型。)
  if (preset.deploymentRequired) {
    const deployment = defaultModelId.trim()
    if (!deployment) throw new Error('Deployment name is required')
    return {
      ...payload,
      preset_id: preset.id,
      models: [providerPresetModelPayload({
        modelId: deployment, displayName: deployment, enabled: true,
        contextWindow: 0, maxOutputTokens: 4096, thinkingSupported: false,
        thinkingBudget: 0, temperature: 0.7, extra: { adapter_profile_id: preset.adapterProfile },
      }, deployment)],
    }
  }
  // user:“做模型协议适配”+(作用域随供应商保存，不能混入 API key、模型名或 URL。)
  // user:“优选一些模型启用，其他默认不启用”+(按选择取快照，预设 ID 仅用于该连接后续的本地目录检索。)
  preset = presetWithDefaultModel(preset, defaultModelId)
  if (defaultModelId && preset.defaultModelId !== defaultModelId) throw new Error('Unknown preset model')
  if (preset.directory) payload = { ...payload, extra: { ...payload.extra, model_directory_id: preset.id } }
  let models = preset.models
  if (preset.tenantField) {
    const value = tenantValue.trim()
    if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(value)) throw new Error('Invalid provider scope')
    const sap = preset.tenantField === 'sap-resource-group'
    const extra = { ...preset.extra, ...payload.extra }
    extra.adapter_profile_override = {
      ...preset.extra?.adapter_profile_override as Record<string, unknown>,
      [sap ? 'resource_group' : 'project_id']: value,
    }
    payload = { ...payload, extra }
    if (sap) {
      models = models.filter(m => m.modelId === defaultModelId)
      if (models.length !== 1) throw new Error('Select the SAP deployment model')
    }
  }
  return {
    ...payload,
    ...(preset.group === 'free' ? { model_group_name: 'Free' } : {}),
    preset_id: preset.id,
    models: models.map(model => providerPresetModelPayload(model, defaultModelId)),
  }
}
