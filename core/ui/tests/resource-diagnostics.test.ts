import { mount } from '@vue/test-utils'
import CoreResourceStats from '@/components/CoreResourceStats.vue'
import { describe, expect, it, vi } from 'vitest'
import { reportMissingContext } from '@/runtime/resourceDiagnostics.ts'

describe('resource diagnostics', () => {
  it('records one error per distinct missing-context report', () => {
    const spy = vi.spyOn(console, 'error').mockImplementation(() => {})
    const base = {
      surface: 'resources:panel',
      messageCount: 2,
      contextWindow: 1000,
      hasContextMetrics: false,
      hasUsageMetrics: true,
      usageKeys: ['input_tokens'],
    }

    reportMissingContext(base)
    reportMissingContext({ ...base })
    expect(spy).toHaveBeenCalledTimes(1)

    reportMissingContext({ ...base, messageCount: 3 })
    expect(spy).toHaveBeenCalledTimes(2)

    reportMissingContext({ ...base, surface: 'resources:composer' })
    expect(spy).toHaveBeenCalledTimes(3)

    spy.mockRestore()
  })

  it('keeps the diagnostic payload inspectable', () => {
    const spy = vi.spyOn(console, 'error').mockImplementation(() => {})
    reportMissingContext({
      surface: 'resources:panel',
      messageCount: 9,
      contextWindow: null,
      hasContextMetrics: false,
      hasUsageMetrics: false,
      usageKeys: [],
    })

    expect(spy).toHaveBeenCalledTimes(1)
    const [, details] = spy.mock.calls[0] as [string, Record<string, unknown>]
    expect(details).toMatchObject({
      surface: 'resources:panel',
      messageCount: 9,
      hasContextMetrics: false,
      hasUsageMetrics: false,
    })
    spy.mockRestore()
  })
})


it('reports an existing assistant turn without usage separately for each session', async () => {
  const spy = vi.spyOn(console, 'error').mockImplementation(() => {})
  const messages = [{
    id: 'turn-1',
    role: 'assistant' as const,
    content: 'Reply',
    timestamp: '',
  }]
  const wrapper = mount(CoreResourceStats, { props: { sessionId: 'session-a', messages } })
  try {
    await wrapper.setProps({ sessionId: 'session-b' })
    expect(spy.mock.calls.map(([, details]) => details.sessionId)).toEqual(['session-a', 'session-b'])
    expect(spy.mock.calls[1]?.[1]).toMatchObject({ messageId: 'turn-1', hasUsageMetrics: false })
  } finally {
    wrapper.unmount()
    spy.mockRestore()
  }
})
