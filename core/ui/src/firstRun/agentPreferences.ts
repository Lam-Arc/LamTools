import { normalizeCorePermissionPreset, type CorePermissionPreset } from '@/composer/execution.ts'

type PreferenceRpc = (method: string, params: Record<string, unknown>) => Promise<Record<string, unknown>>

export interface FirstRunAgentPreferences {
  permissionPreset: CorePermissionPreset
  instructions: string
  memoryEnabled: boolean
}

const runtimeNamespace = 'core.runtimeControls'
const memoryNamespace = 'core.memory'

function record(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {}
}

// user:“语言配置应该在真·首屏”+(语言独立保存，第二步只读写代理的其余全局设置。)
export async function loadAgentPreferences(rpc: PreferenceRpc): Promise<FirstRunAgentPreferences> {
  const [runtime, memory, agents] = await Promise.all([
    rpc('settings.get', { namespace: runtimeNamespace }),
    rpc('settings.get', { namespace: memoryNamespace }),
    rpc('config.agents_md.get', {}),
  ])
  const runtimeSettings = record(runtime.value)
  const instructions = record(agents.agents_md).content
  return {
    permissionPreset: normalizeCorePermissionPreset(runtimeSettings.permission_preset, runtimeSettings.approval_policy === 'auto_approve' ? 'auto' : 'ask'),
    instructions: typeof instructions === 'string' ? instructions : '',
    memoryEnabled: record(memory.value).enabled !== false,
  }
}

export async function saveAgentPreferences(
  rpc: PreferenceRpc,
  next: FirstRunAgentPreferences,
  saved: FirstRunAgentPreferences,
): Promise<void> {
  // user:“偏好”+(逐项记录已保存值，后续某项失败时可从实际保存状态重试。)
  if (next.permissionPreset !== saved.permissionPreset) {
    await rpc('settings.update', { namespace: runtimeNamespace, value: { permission_preset: next.permissionPreset } })
    saved.permissionPreset = next.permissionPreset
  }
  if (next.memoryEnabled !== saved.memoryEnabled) {
    await rpc('settings.update', { namespace: memoryNamespace, value: { enabled: next.memoryEnabled } })
    saved.memoryEnabled = next.memoryEnabled
  }
  if (next.instructions !== saved.instructions) {
    await rpc('config.agents_md.set', { content: next.instructions })
    saved.instructions = next.instructions
  }
}
