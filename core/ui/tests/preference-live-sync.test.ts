import { effectScope, ref } from 'vue'
import { flushPromises } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import { usePreferenceSync } from '../src/composables/usePreferenceSync'
import { assistantDisplaySnapshot, setAssistantDisplayPreferences } from '../src/composables/useAssistantDisplayPreferences'
import { coreSendBehaviorModeRef, setCoreSendBehaviorMode } from '../src/composables/useCoreSendBehavior'
import { uiLanguage, setUiLanguage } from '../src/i18n'

describe('authoritative preference live sync', () => {
  it('updates the active UI and reconnects without polling or exposing preference data in notifications', async () => {
    const previous = assistantDisplaySnapshot()
    const oldMode = coreSendBehaviorModeRef.value
    const oldLanguage = uiLanguage.value
    const scope = effectScope()
    const connection = ref('closed')
    const event = ref<unknown>(null)
    const values: Record<string, Record<string, unknown>> = {
      'core.language': { locale: 'ja' },
      'core.sendBehavior': { mode: 'queue' },
      'core.assistantDisplay': { name: 'Aemeath' },
      'core.keepAwake': { enabled: true },
      'core.memoryResume': { threshold_gb: 8 },
      'core.realtime': { subtitle_backdrop: true },
    }
    const request = vi.fn(async (_method: string, params: Record<string, unknown>) => ({
      value: values[String(params.namespace)],
    }))
    const changed = vi.fn()
    window.addEventListener('lamtools:preference-changed', changed)
    try {
      scope.run(() => usePreferenceSync(request, connection, event))
      expect(request).not.toHaveBeenCalled()
      connection.value = 'open'
      await flushPromises()
      expect(request).toHaveBeenCalledTimes(6)
      expect(assistantDisplaySnapshot().name).toBe('Aemeath')
      expect(coreSendBehaviorModeRef.value).toBe('queue')
      expect(uiLanguage.value).toBe('ja')
      values['core.assistantDisplay'] = { name: 'Sunday' }
      event.value = { method: 'settings/changed', namespace: 'core.assistantDisplay' }
      await flushPromises()
      expect(assistantDisplaySnapshot().name).toBe('Sunday')
      expect(request).toHaveBeenCalledTimes(7)
      event.value = { method: 'settings/changed', namespace: 'core.runtimeControls' }
      await flushPromises()
      expect(request).toHaveBeenCalledTimes(7)
      connection.value = 'closed'
      values['core.sendBehavior'] = { mode: 'guide' }
      connection.value = 'open'
      await flushPromises()
      expect(coreSendBehaviorModeRef.value).toBe('guide')
      expect(request).toHaveBeenCalledTimes(13)
      expect(changed).toHaveBeenCalledTimes(13)
    } finally {
      scope.stop()
      window.removeEventListener('lamtools:preference-changed', changed)
      setAssistantDisplayPreferences(previous)
      setCoreSendBehaviorMode(oldMode)
      setUiLanguage(oldLanguage)
    }
  })
})
