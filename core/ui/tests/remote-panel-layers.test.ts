import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import RemoteConnectionPanel from '../src/components/RemoteConnectionPanel.vue'

enableAutoUnmount(afterEach)

// user:“只有业务真正可用才显示「已连接电脑」；Core 无响应时必须降级显示”+
// (设备页以前只看 connected 布尔：隧道还在、电脑上的 Core 已经死了，界面照样说
//  「手机已连上这台电脑」。这几条测试锁住新的显示规则)。
// user:“优化现有的，但是不加新功能”+(用已配对的手机卡片验证当前连接，从本机更多操作检查自动连接开关)。
async function mountPanel(status: Record<string, unknown>) {
  const invoke = vi.fn(async (command: string, args?: Record<string, unknown>) => {
    if (command === 'p2p_status') return status
    if (command === 'p2p_devices') return { devices: [{ id: 'phone-1', name: '手机' }], revoked: [] }
    if (command === 'p2p_qr') return { svg: '<svg></svg>' }
    if (command === 'p2p_config_set') return { autoConnect: args?.autoConnect === true }
    return {}
  })
  const wrapper = mount(RemoteConnectionPanel, { props: { platform: 'desktop', services: { invoke, copy: vi.fn() } } })
  await flushPromises()
  await wrapper.get('[data-device-local] button[aria-label="本机更多操作"]').trigger('click')
  await flushPromises()
  const phone = wrapper.get('[data-other-devices] [data-device-card]')
  expect(phone.get('h3').text()).toBe('手机')
  return { wrapper, phone, invoke }
}

it('claims connected only when every layer is up', async () => {
  const { wrapper, phone } = await mountPanel({
    running: true,
    serving: true,
    connected: true,
    peer: 'phone-1',
    view: 'connected',
    reason: '-',
    layers: { transport: true, device: 'authenticated', core: 'ready', session: 'resumed' },
  })
  expect(phone.get('p').text()).toBe('已配对 · 当前连接')
  expect(phone.classes()).toContain('is-current')
  expect(wrapper.find('[data-p2p-status-hint]').exists()).toBe(false)
})

it('shows the reason instead of connected when the peer Core is down', async () => {
  const { wrapper, phone } = await mountPanel({
    running: true,
    serving: true,
    // 隧道和手机都还在，只有电脑上的 Core 没响应。
    connected: true,
    peer: 'phone-1',
    view: 'degraded',
    reason: 'core_unavailable',
    layers: { transport: true, device: 'authenticated', core: 'down', session: 'not_resumed' },
  })
  expect(phone.get('p').text()).toBe('已配对')
  expect(phone.classes()).not.toContain('is-current')
  expect(wrapper.get('[data-p2p-status-hint]').text()).toContain('电脑上的 Sunday 没有响应')
})

it('does not show a false "connected" while the session is still resuming', async () => {
  const { wrapper, phone } = await mountPanel({
    running: true,
    serving: true,
    connected: true,
    peer: 'phone-1',
    view: 'connecting',
    reason: 'session_not_resumed',
    layers: { transport: true, device: 'authenticated', core: 'ready', session: 'not_resumed' },
  })
  expect(phone.get('p').text()).toBe('已配对')
  expect(phone.classes()).not.toContain('is-current')
  expect(wrapper.get('[data-p2p-status-hint]').text()).toContain('正在恢复会话')
})

// user:“记住用户是否开启远程访问（持久化，不依赖临时状态）”+
// (桌面开关必须真的写进宿主，而不是只改本地 ref)。
it('persists the auto-connect switch through the host', async () => {
  const { wrapper, invoke } = await mountPanel({
    running: true,
    serving: true,
    connected: false,
    view: 'waiting',
    reason: 'no_device',
    autoConnect: false,
  })
  const toggle = wrapper.get<HTMLInputElement>('[data-p2p-autoconnect]')
  expect(toggle.element.checked).toBe(false)
  await toggle.setValue(true)
  await flushPromises()
  expect(invoke).toHaveBeenCalledWith('p2p_config_set', expect.objectContaining({ autoConnect: true }))
  expect(toggle.element.checked).toBe(true)
})
