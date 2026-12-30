import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'

import RemoteConnectionPanel from '../src/components/RemoteConnectionPanel.vue'

// user:“电脑显示待确认设备，用户确认配对”+(扫码只登记申请；确认前不能显示成已授权)。
it('lists a scanned device as pending and confirms it on the computer', async () => {
  let confirmed = false
  const expiresAt = Math.floor(Date.now() / 1000) + 300
  const device = { requestId: 'fixture-pairing', id: 'device-abcdef0123456789', name: 'vivo Pad' }
  const invoke = vi.fn(async (command: string) => {
    if (command === 'p2p_status') {
      return {
        running: true,
        serving: true,
        connected: false,
        ticket: 'sunday3:already-scanned',
        expiresAt,
        pending: confirmed ? [] : [{ ...device, expiresAt }],
      }
    }
    if (command === 'p2p_devices') return { devices: confirmed ? [device] : [], revoked: [] }
    if (command === 'p2p_qr') return { svg: '<svg></svg>' }
    if (command === 'p2p_confirm_device') {
      confirmed = true
      return { ok: true, pending: [] }
    }
    return {}
  })
  ;(window as any).__TAURI_INTERNALS__ = { invoke }
  const wrapper = mount(RemoteConnectionPanel, { props: { platform: 'desktop' } })
  await flushPromises()

  const pending = wrapper.get('[data-p2p-pending]')
  expect(pending.text()).toContain('vivo Pad')
  expect(pending.text()).toContain('device…6789')
  expect(wrapper.find('[data-p2p-generate]').exists()).toBe(false)
  expect(wrapper.find('[data-remote-ticket]').exists()).toBe(false)
  expect(invoke.mock.calls.some(([command]) => command === 'p2p_confirm_device')).toBe(false)
  const confirm = pending.findAll('button').find((button) => button.text() === '确认')!
  expect(confirm).toBeTruthy()
  await confirm.trigger('click')
  await flushPromises()
  expect(invoke.mock.calls.filter(([command]) => command === 'p2p_confirm_device')).toEqual([
    ['p2p_confirm_device', { id: device.id, requestId: device.requestId }],
  ])
  expect(wrapper.find('[data-p2p-pending]').exists()).toBe(false)
  expect(wrapper.find('[data-remote-ticket]').exists()).toBe(false)
  expect(wrapper.get('[data-p2p-decision]').text()).toContain('已确认 vivo Pad')
  expect(wrapper.get('.device-page__trusted').text()).toContain('vivo Pad')

  wrapper.unmount()
  delete (window as any).__TAURI_INTERNALS__
})
