// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import SundayRemoteDesktop from '@/components/SundayRemoteDesktop.vue'
import type { TransportHttpRequest, TransportHttpResponse } from '@/transport/types'

it('keeps frame pulls single-flight and shows timing metadata when the host supplies it', async () => {
  vi.useFakeTimers()
  vi.stubGlobal('URL', class extends URL {
    static createObjectURL() { return 'blob:synthetic-frame' }
    static revokeObjectURL() {}
  })
  const waiting: ((value: TransportHttpResponse) => void)[] = []
  const send = vi.fn(async (request: TransportHttpRequest): Promise<TransportHttpResponse> => {
    if (request.path.endsWith('/frame')) return new Promise(resolve => waiting.push(resolve))
    return { status: 200, headers: {}, body: new TextEncoder().encode('{"state":"active","engine":"sunday-native","controlsVersion":3}') }
  })
  const page = mount(SundayRemoteDesktop, { props: { paired: true, send } })
  try {
    await flushPromises()
    await vi.advanceTimersByTimeAsync(901)
    expect(waiting).toHaveLength(1)
    waiting.shift()!({ status: 200, headers: { 'Server-Timing': 'capture;dur=12.2, encode;dur=48.1' }, body: new Uint8Array([1, 2]) })
    await flushPromises()
    expect(page.get('[data-remote-desktop-frame]').attributes('src')).toBe('blob:synthetic-frame')
    await page.get('.remote-controls button:last-child').trigger('click')
    await page.findAll('.remote-sheet button').find(item => item.text().startsWith('更多'))!.trigger('click')
    await page.findAll('.remote-sheet button').find(item => item.text().startsWith('网络状态'))!.trigger('click')
    expect(page.get('.remote-sheet').text()).toContain('电脑抓屏 / 编码12 / 48 ms')
    await vi.advanceTimersByTimeAsync(334)
    expect(waiting).toHaveLength(1)
    waiting.shift()!({ status: 200, headers: {}, body: new Uint8Array([1, 2]) })
    await flushPromises()
    expect(page.get('.remote-sheet').text()).not.toContain('电脑抓屏 / 编码')
    expect(page.find('[data-remote-desktop-frame]').exists()).toBe(true)
  } finally {
    page.unmount()
    vi.unstubAllGlobals()
    vi.useRealTimers()
  }
})
