
import { t } from '@/i18n/index.ts'
/** Product-level reasoning controls. Provider parameter names stay in Core's adapter profiles. */
export type CoreThinkingMode = 'off' | 'light' | 'medium' | 'high' | 'xhigh' | 'max'

export type CorePermissionPreset = 'ask' | 'auto' | 'full_access'

export const CORE_PERMISSION_PRESET_LABELS: Record<CorePermissionPreset, string> = {
  get ask() { return t('询问') },
  get auto() { return t('自动') },
  get full_access() { return t('完全访问') },
}

// user:“工具权限是改成 123 级”+(输入框与设置页共用操作免问线说明)。
export const CORE_PERMISSION_PRESET_DESCRIPTIONS: Record<CorePermissionPreset, string> = {
  get ask() { return t("自动放行 1 级操作，2、3 级操作请求批准") },
  get auto() { return t("自动放行到 2 级，3 级操作仍请求批准") },
  get full_access() { return t("自动放行到 3 级，仍受能力上限与硬禁止限制") },
}

export function normalizeCorePermissionPreset(
  value: unknown,
  fallback: CorePermissionPreset = 'ask',
): CorePermissionPreset {
  return value === 'ask' || value === 'auto' || value === 'full_access' ? value : fallback
}

export function corePermissionPresetLabel(value: unknown): string {
  return CORE_PERMISSION_PRESET_LABELS[normalizeCorePermissionPreset(value)]
}

export type CoreReasoningLevelDeclaration =
  | string
  | { id?: string; value?: string; level?: string; label?: string; name?: string }

export interface CoreExecutionModelSource {
  id?: string
  provider_id?: string
  catalog_provider_id?: string
  catalog_alias_of?: string
  model_id?: string
  display_name?: string
  enabled?: boolean
  thinking_supported?: boolean
  thinking_budget?: number
  reasoning_off_supported?: boolean
  /** The ladder this model itself declares; empty/absent keeps the product ladder. */
  reasoning_levels?: CoreReasoningLevelDeclaration[] | null
  context_window?: number
  max_output_tokens?: number
}

export type CoreModelCatalogView = 'group' | 'provider'

export interface CoreExecutionModelGroupSource {
  id: string
  name?: string
  model_ids?: string[]
}

export interface CoreExecutionProviderSource {
  id?: string
  name?: string
  base_url?: string
}

export interface CoreSelectOption {
  value: string
  label: string
  selectedLabel?: string
  aliasValues?: string[]
  group?: string
  groupKey?: string
  disabled?: boolean
}

export interface CoreThinkingModeOption {
  value: CoreThinkingMode
  label: string
}

export interface CoreThinkingPayload {
  reasoning_level: CoreThinkingMode
}

export type CoreThinkingLabels = Record<CoreThinkingMode, string>

export const CORE_THINKING_LABELS: CoreThinkingLabels = {
  get off() { return t('thinking.off') },
  get light() { return t('轻') },
  get medium() { return t('中') },
  get high() { return t('高') },
  get xhigh() { return t('超高') },
  get max() { return t('极高') },
}

export const CORE_THINKING_BUDGETS: Record<Exclude<CoreThinkingMode, 'off'>, number> = {
  light: 2_048,
  medium: 4_096,
  high: 8_192,
  xhigh: 12_288,
  max: 16_384,
}

const CORE_THINKING_MODE_ALIASES: Record<string, CoreThinkingMode> = {
  off: 'off',
  none: 'off',
  disabled: 'off',
  light: 'light',
  low: 'light',
  minimal: 'light',
  medium: 'medium',
  high: 'high',
  xhigh: 'xhigh',
  xh: 'xhigh',
  max: 'max',
  ultra: 'max',
}

/** Return the canonical mode for a known name, or null when the name is unknown. */
export function coerceCoreThinkingMode(value: unknown): CoreThinkingMode | null {
  return CORE_THINKING_MODE_ALIASES[String(value ?? '').trim().toLowerCase()] ?? null
}

export function normalizeCoreThinkingMode(value: unknown, fallback: CoreThinkingMode = 'off'): CoreThinkingMode {
  return coerceCoreThinkingMode(value) ?? fallback
}

export function selectCoreExecutionModel<T extends CoreExecutionModelSource>(
  models: T[],
  selectedModelId: string,
  defaultModel: T | null,
): T | null {
  if (selectedModelId) {
    const selected = models.find((model) => model.id === selectedModelId)
    if (selected) return selected
  }
  return defaultModel
}

export function coreModelDisplayLabel(model: CoreExecutionModelSource | null | undefined): string {
  if (!model) return ''
  return String(model.display_name || model.model_id || model.id || '')
}

export const MANAGED_LOCAL_PROVIDER_ID = 'sunday:managed-local'

export function catalogProviderId(model: CoreExecutionModelSource): string {
  return model.catalog_provider_id || model.provider_id || ''
}

export function catalogModelAliases(models: CoreExecutionModelSource[]): Map<string, string> {
  return new Map(models.flatMap(model =>
    model.id && model.catalog_alias_of ? [[model.id, model.catalog_alias_of] as const] : [],
  ))
}

export function coreModelOptionMatches(option: CoreSelectOption, value: string): boolean {
  return option.value === value || option.aliasValues?.includes(value) === true
}

export function coreModelSelectOptions<TModel extends CoreExecutionModelSource, TProvider extends CoreExecutionProviderSource>(
  params: {
    models: TModel[]
    providers?: TProvider[]
    groups?: CoreExecutionModelGroupSource[]
    view?: CoreModelCatalogView
    defaultModel?: TModel | null
    currentLabelPrefix?: string
    fallbackProviderLabel?: string
  },
): CoreSelectOption[] {
  // user:“能不能启停模型？”+(停用的模型只从可选列表下线，仍保留在目录里可再启用。)
  const aliases = catalogModelAliases(params.models)
  const aliasesById = new Map<string, string[]>()
  for (const [alias, id] of aliases) {
    const values = aliasesById.get(id) || []
    values.push(alias)
    aliasesById.set(id, values)
  }
  const usableModels = params.models.filter(model => !model.catalog_alias_of && model.enabled !== false)
  const modelsByProvider = new Map<string, TModel[]>()
  for (const model of usableModels) {
    const providerId = catalogProviderId(model)
    const list = modelsByProvider.get(providerId) || []
    list.push(model)
    modelsByProvider.set(providerId, list)
  }

  const options: CoreSelectOption[] = []
  const defaultLabel = coreModelDisplayLabel(params.defaultModel)
  if (defaultLabel) {
    options.push({
      value: '',
      label: `${params.currentLabelPrefix ?? 'Current: '}${defaultLabel}`,
      selectedLabel: defaultLabel,
      group: '',
      groupKey: 'default',
    })
  }

  if (params.view === 'group') {
    const modelById = new Map<string, TModel>()
    for (const model of usableModels) {
      const recordId = String(model.id || model.model_id || '')
      if (recordId) modelById.set(recordId, model)
    }
    const groupedIds = new Set<string>()
    for (const group of params.groups ?? []) {
      const members = new Set((group.model_ids ?? []).map(id => aliases.get(id) || id))
      for (const modelId of members) {
        const model = modelById.get(modelId)
        if (!model) continue
        groupedIds.add(String(model.id || model.model_id || ''))
        const label = coreModelDisplayLabel(model)
        if (!label) continue
        options.push({
          value: String(model.id || model.model_id || label),
          label,
          selectedLabel: label,
          ...(aliasesById.has(modelId) ? { aliasValues: aliasesById.get(modelId) } : {}),
          group: group.name || group.id,
          groupKey: `group:${group.id}`,
        })
      }
    }
    for (const model of usableModels) {
      const recordId = String(model.id || model.model_id || '')
      if (!recordId || groupedIds.has(recordId)) continue
      const label = coreModelDisplayLabel(model)
      if (!label) continue
      options.push({
        value: recordId,
        label,
        selectedLabel: label,
        ...(aliasesById.has(recordId) ? { aliasValues: aliasesById.get(recordId) } : {}),
        get group() { return t("未分组") },
        groupKey: 'group:__ungrouped__',
      })
    }
    return options
  }

  const pushProviderModels = (provider: TProvider | null, models: TModel[]) => {
    for (const model of models) {
      const label = coreModelDisplayLabel(model)
      if (!label) continue
      options.push({
        value: String(model.id || model.model_id || label),
        label,
        selectedLabel: label,
        ...(model.id && aliasesById.has(model.id) ? { aliasValues: aliasesById.get(model.id) } : {}),
        get group() { return catalogProviderId(model) === MANAGED_LOCAL_PROVIDER_ID
          ? t('本地部署') : provider?.name || model.provider_id || params.fallbackProviderLabel || 'Provider' },
        groupKey: 'provider:' + (catalogProviderId(model) || '__unknown__'),
      })
    }
  }

  for (const provider of params.providers ?? []) {
    const providerId = String(provider.id || '')
    pushProviderModels(provider, modelsByProvider.get(providerId) || [])
    modelsByProvider.delete(providerId)
  }
  for (const models of modelsByProvider.values()) {
    pushProviderModels(null, models)
  }
  return options
}

/**
 * The reasoning ladder the selected model declares, in the model's own order.
 *
 * Empty when the model declares nothing, so callers keep the product ladder
 * instead of a ladder invented on the model's behalf.
 */
export function coreDeclaredThinkingLadder(
  params: {
    model?: CoreExecutionModelSource | null
    labels?: CoreThinkingLabels
  } = {},
): CoreThinkingModeOption[] {
  const labels = params.labels ?? CORE_THINKING_LABELS
  const declared = params.model?.reasoning_levels
  if (!Array.isArray(declared)) return []
  const offSupported = params.model?.reasoning_off_supported !== false
  const options: CoreThinkingModeOption[] = []
  const seen = new Set<CoreThinkingMode>()
  for (const item of declared) {
    const raw = typeof item === 'string'
      ? item
      : item && typeof item === 'object'
        ? item.id ?? item.value ?? item.level
        : ''
    const value = coerceCoreThinkingMode(raw)
    if (!value || seen.has(value) || (value === 'off' && !offSupported)) continue
    seen.add(value)
    const declaredLabel = typeof item === 'object' && item !== null
      ? String(item.label ?? item.name ?? '').trim()
      : ''
    options.push({ value, label: declaredLabel || labels[value] })
  }
  return options
}

export function coreThinkingModeOptions(
  params: {
    model?: CoreExecutionModelSource | null
    provider?: CoreExecutionProviderSource | null
    labels?: CoreThinkingLabels
  } = {},
): CoreThinkingModeOption[] {
  const labels = params.labels ?? CORE_THINKING_LABELS
  if (params.model && !params.model.thinking_supported) {
    return [{ value: 'off', label: labels.off }]
  }
  const declared = coreDeclaredThinkingLadder({ model: params.model, labels })
  if (declared.length > 0) return declared
  const modes: CoreThinkingMode[] = params.model?.reasoning_off_supported === false
    ? ['max', 'xhigh', 'high', 'medium', 'light']
    : ['max', 'xhigh', 'high', 'medium', 'light', 'off']
  return modes.map((value) => ({ value, label: labels[value] }))
}

export function coreThinkingPayload(params: {
  mode: CoreThinkingMode | string
  model?: CoreExecutionModelSource | null
  provider?: CoreExecutionProviderSource | null
  shallow?: boolean
  budgets?: Record<Exclude<CoreThinkingMode, 'off'>, number>
}): CoreThinkingPayload {
  let mode = normalizeCoreThinkingMode(params.mode)
  if (!params.model?.thinking_supported) {
    return { reasoning_level: 'off' }
  }
  if (mode === 'off' && params.model?.reasoning_off_supported === false) {
    mode = 'light'
  }
  const declared = coreDeclaredThinkingLadder({ model: params.model })
  if (declared.length > 0 && !declared.some((option) => option.value === mode)) {
    // The model never declared this level: send the strongest one it does
    // accept instead of a value it does not recognize.
    mode = declared[0].value
  }
  if (mode === 'off') {
    return { reasoning_level: 'off' }
  }
  return { reasoning_level: mode }
}

export function readStoredCoreThinkingMode(
  storage: Pick<Storage, 'getItem'> | undefined | null,
  key: string,
  fallback: CoreThinkingMode = 'max',
): CoreThinkingMode {
  try {
    return normalizeCoreThinkingMode(storage?.getItem(key), fallback)
  } catch {
    return fallback
  }
}

export function writeStoredCoreThinkingMode(
  storage: Pick<Storage, 'setItem'> | undefined | null,
  key: string,
  mode: CoreThinkingMode | string,
): void {
  try {
    storage?.setItem(key, normalizeCoreThinkingMode(mode))
  } catch {
    // Storage can be unavailable in hardened desktop/browser contexts.
  }
}

export function readStoredCoreShallowThinking(
  storage: Pick<Storage, 'getItem'> | undefined | null,
  key: string,
): boolean {
  try {
    return storage?.getItem(key) === '1'
  } catch {
    return false
  }
}

export function writeStoredCoreShallowThinking(
  storage: Pick<Storage, 'setItem'> | undefined | null,
  key: string,
  enabled: boolean,
): void {
  try {
    storage?.setItem(key, enabled ? '1' : '0')
  } catch {
    // Storage can be unavailable in hardened desktop/browser contexts.
  }
}
