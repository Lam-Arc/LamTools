import { watch, type Ref } from 'vue'
import { setUiLanguage } from '@/i18n/index.ts'
import { canApplyCoreSendBehaviorRead, coreSendBehaviorReadRevision, normalizeCoreSendBehaviorMode, setCoreSendBehaviorMode } from './useCoreSendBehavior.ts'
import { normalizeAssistantDisplayPreferences, setAssistantDisplayPreferences } from './useAssistantDisplayPreferences.ts'

const domains = ['core.language', 'core.sendBehavior', 'core.assistantDisplay', 'core.keepAwake', 'core.memoryResume', 'core.realtime'] as const
type Namespace = typeof domains[number]

// The live channel carries only the namespace. Read the authoritative settings
// via the existing RPC and ignore older reads after a newer invalidation.
export function usePreferenceSync(
  request: (method: string, params: Record<string, unknown>) => Promise<Record<string, unknown>>,
  connection: Readonly<Ref<string>>,
  event: Readonly<Ref<unknown>>,
): void {
  const versions = new Map<Namespace, number>()
  async function refresh(namespace: Namespace) {
    const version = (versions.get(namespace) ?? 0) + 1
    versions.set(namespace, version)
    const sendBehaviorRevision = coreSendBehaviorReadRevision()
    try {
      const result = await request('settings.get', { namespace })
      if (versions.get(namespace) !== version || connection.value !== 'open') return
      const value = result.value
      if (!value || typeof value !== 'object' || Array.isArray(value)) return
      const record = value as Record<string, unknown>
      if (namespace === 'core.language') setUiLanguage(record.locale)
      if (namespace === 'core.sendBehavior') {
        if (!canApplyCoreSendBehaviorRead(sendBehaviorRevision)) return
        const mode = normalizeCoreSendBehaviorMode(record.mode)
        if (mode) setCoreSendBehaviorMode(mode)
      }
      if (namespace === 'core.assistantDisplay') {
        setAssistantDisplayPreferences(normalizeAssistantDisplayPreferences(record))
      }
      if (typeof window !== 'undefined') {
        window.dispatchEvent(new CustomEvent('lamtools:preference-changed', { detail: { namespace, value: record } }))
      }
    } catch {
      // Preference reads are best-effort; the next reconnect reads again.
    }
  }
  watch(connection, state => {
    if (state === 'open') for (const namespace of domains) void refresh(namespace)
    else for (const namespace of domains) versions.set(namespace, (versions.get(namespace) ?? 0) + 1)
  }, { immediate: true, flush: 'sync' })
  watch(event, latest => {
    const notification = latest as { method?: string; namespace?: Namespace } | null
    if (notification?.method === 'settings/changed' && notification.namespace && domains.includes(notification.namespace)) {
      void refresh(notification.namespace)
    }
  }, { flush: 'sync' })
}
