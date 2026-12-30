import { flushPromises, mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import { expect, it, vi } from 'vitest'

import RemoteConnectionPanel from '../src/components/RemoteConnectionPanel.vue'

const { listen } = vi.hoisted(() => ({ listen: vi.fn() }))
vi.mock('@tauri-apps/api/event', () => ({ listen }))

// user:“针对远程连接/设备配对 去查修目前用户体验最差的一点，并列出接下来的候选”+(扫码后，电脑上无需刷新或展开就能处理配对申请)。
it.each([
  ['确认', 'p2p_confirm_device'],
  ['拒绝', 'p2p_reject_device'],
])('gives a new request priority over its QR and can choose %s', async (action, command) => {
  const request = { id: 'phone-1', name: '测试设备', requestId: 'fixture-current' }
  let pending: typeof request[] = []
  const invoke = vi.fn(async (name: string) => {
    if (name === 'get_api_base') return 'http://127.0.0.1:8787'
    if (name === 'p2p_status' || name === 'p2p_ticket') {
      return { running: true, ticket: 'sunday2:sample', pending, expiresAt: Math.floor(Date.now() / 1000) + 120 }
    }
    if (name === 'p2p_qr') return { svg: '<svg></svg>' }
    if (name === command) {
      pending = []
      return { ok: true }
    }
    return {}
  })
  vi.stubGlobal('__TAURI_INTERNALS__', { invoke })
  const wrapper = mount(RemoteConnectionPanel, { props: { platform: 'desktop' } })

  try {
    await flushPromises()
    expect(wrapper.find('[data-p2p-pending]').exists()).toBe(false)
    expect(wrapper.find('.pair-card__qr').exists()).toBe(false)
    await wrapper.get('[data-p2p-generate]').trigger('click')
    await flushPromises()
    expect(wrapper.find('.pair-card__qr').exists()).toBe(true)
    const subscribers = listen.mock.calls.filter(([event]) => event === 'p2p-state')
    expect(subscribers.length).toBeGreaterThan(0)

    pending = [request]
    for (const [, push] of subscribers) push({ payload: { pending } })
    await nextTick()

    const approval = wrapper.get('[data-p2p-pending]')
    expect(approval.get('[role="status"]').text()).toContain('有设备等待确认配对')
    expect(approval.text()).toContain('测试设备')
    expect(approval.element.closest('details:not([open])')).toBeNull()
    expect(wrapper.find('.pair-card__qr').exists()).toBe(false)
    expect(wrapper.find('[data-p2p-reissue]').exists()).toBe(false)
    expect(wrapper.find('[data-p2p-stop]').exists()).toBe(true)

    const button = approval.findAll('button').find((item) => item.text() === action)
    expect(button).toBeDefined()
    await button!.trigger('click')
    await flushPromises()
    expect(invoke).toHaveBeenCalledWith(command, { id: request.id, requestId: request.requestId })
    expect(wrapper.find('[data-p2p-pending]').exists()).toBe(false)
    expect(wrapper.find('.pair-card__qr').exists()).toBe(false)
    expect(wrapper.get('[data-p2p-decision]').text()).toContain(action === '确认' ? '已确认' : '已拒绝')
  } finally {
    wrapper.unmount()
    vi.unstubAllGlobals()
    listen.mockClear()
  }
})
