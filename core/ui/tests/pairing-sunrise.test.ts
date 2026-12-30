import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import RemoteConnectionPanel from '../src/components/RemoteConnectionPanel.vue'
import AndroidPanel from '../android/components/RemoteConnectionPanel.vue'

// user:“这个设计稿可以，做吧”+(入口验收只替换宿主边界，不伪造第二套配对或账号密码流程)。
const first = 'sunday3:fixture_first-long-invitation'
const replacement = 'sunday3:fixture_replacement'
const resume = 'sunday1:address-only'
let page: VueWrapper | undefined
beforeEach(() => {
  vi.spyOn(document, 'hasFocus').mockReturnValue(true)
  vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible')
  for (const action of ['showModal', 'close'] as const) {
    Object.defineProperty(HTMLDialogElement.prototype, action, { configurable: true, value(this: HTMLDialogElement) {
      this.open = action === 'showModal'
      if (!this.open) this.dispatchEvent(new Event('close'))
    } })
  }
})
afterEach(() => {
  page?.unmount()
  page = undefined
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  localStorage.clear()
  sessionStorage.clear()
})
function fixture(mobile = false, pairOnOpen = false, native?: { desktopBento: boolean }) {
  const state = { serving: true, auto: false, connected: false, stopFails: false, ticket: first, qrFails: false, pending: false, scan: first, wait: false, accepted: false, wallpaper: 'dGVzdA==' }
  const calls: Array<[string, Record<string, unknown> | undefined]> = []
  const copy = vi.fn(async (_value: string) => {})
  const svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 3 3"><path d="M0 0H1V1H0Z"/></svg>'
  const invoke = async (cmd: string, args?: Record<string, unknown>) => {
    calls.push([cmd, args])
    switch (cmd) {
      case 'get_api_base': return 'http://localhost.invalid'
      case 'p2p_status': return {
        running: state.serving, serving: state.serving, autoConnect: state.auto, localDeviceName: '工作室电脑',
        ticket: mobile ? resume : state.serving ? state.ticket : '', persistentPairing: !mobile,
        peer: mobile || state.connected ? 'studio' : null, connected: mobile || state.connected, view: mobile || state.connected ? 'connected' : 'idle',
        pending: state.pending ? [{ id: 'pad-1', name: '客厅平板', requestId: 'ask-1' }] : [],
      }
      case 'p2p_crossdesk_password_settings_state': return { supported: true, status: 'idle', hasPassword: true, viewSupported: true }
      case 'p2p_crossdesk_password_settings_view': return { supported: true, status: 'waiting' }
      case 'p2p_config_set': state.auto = args?.autoConnect === true; return { autoConnect: state.auto }
      case 'p2p_serve_stop':
        if (state.stopFails) throw new Error('offline')
        state.serving = false
        return { serving: false, autoConnect: state.auto }
      case 'p2p_devices': return { pairingInviteShareSupported: true, devices: [{ id: 'studio', name: '工作室电脑', pairing_invite_share: true }, { id: 'second', name: '工作室电脑' }], revoked: [] }
      case 'p2p_local_wallpaper_thumbnail': return state.wallpaper ? { contentType: 'image/jpeg', dataBase64: state.wallpaper } : null
      case 'p2p_qr': if (state.qrFails) throw new Error('unavailable'); return { svg }
      case 'p2p_ticket':
        state.serving = true
        if (args?.renew) state.ticket = replacement
        return { ticket: state.ticket, persistentPairing: true }
      case 'p2p_scan': return { ticket: state.scan }
      case 'p2p_pair_desktop':
      case 'p2p_connect':
        if (state.accepted) return { peer: 'office', name: '新设备', resume }
        if (state.wait) throw new Error('pairing_pending')
        throw new Error('连接未完成')
      case 'p2p_confirm_device': state.pending = false; return { ok: true }
      default: return {}
    }
  }
  if (native) vi.stubGlobal('__TAURI_INTERNALS__', { invoke })
  const panel = mount(mobile ? AndroidPanel : RemoteConnectionPanel, {
    props: { platform: mobile ? 'mobile' : 'desktop', pairOnOpen, ...(native || { services: { invoke, copy } }) },
    attachTo: document.body,
  })
  page = panel
  const called = (name: string) => calls.filter(([command]) => command === name).map(([, args]) => args)
  const click = async (id: string) => { await panel.get(id).trigger('click'); await flushPromises() }
  return { panel, state, copy, called, click }
}
it('opens desktop add without issuing credentials, keeps the whole invitation and does not call mobile scan', async () => {
  const { panel, called, click } = fixture(false, true)
  await flushPromises()
  expect(panel.find('dialog[open] [data-add-device]').exists()).toBe(true)
  expect(called('p2p_ticket')).toHaveLength(0)
  expect(panel.find('[data-pair-own]').exists()).toBe(false)
  expect(panel.find('[data-remote-scan]').exists()).toBe(false)
  for (const wrong of ['123456', resume]) {
    await panel.get('[data-remote-ticket-input]').setValue(wrong)
    await click('[data-pair-submit]')
  }
  expect(called('p2p_pair_desktop')).toHaveLength(0)
  await panel.get('[data-remote-ticket-input]').setValue('  ' + first + '  ')
  await click('[data-pair-submit]')
  expect(called('p2p_pair_desktop')).toEqual([{ ticket: first }])
  expect(panel.get('dialog[open]').text()).toContain('连接未完成')
  expect(called('p2p_scan')).toHaveLength(0)
})
it('opens the real local pass and retries QR, copies and renews without opening the card menu', async () => {
  const { panel, called, state, copy, click } = fixture()
  await flushPromises()
  state.qrFails = true
  await click('[data-open-local-invite]')
  expect(panel.find('dialog[open] [data-remote-ticket-input]').exists()).toBe(false)
  expect(panel.find('[data-p2p-qr-error]').exists()).toBe(true)
  state.qrFails = false
  await click('[data-p2p-qr-retry]')
  expect(panel.find('[data-pair-qr]').exists()).toBe(true)
  await click('[data-p2p-copy]')
  expect(copy).toHaveBeenLastCalledWith(first)
  await click('[data-p2p-reissue]')
  expect(called('p2p_ticket').at(-1)).toMatchObject({ renew: true })
  await click('[data-p2p-copy]')
  expect(copy).toHaveBeenLastCalledWith(replacement)
  await click('[data-pair-back]')
  expect(panel.find('[data-add-device]').exists()).toBe(false)
  expect(panel.find('[data-remote-ticket]').exists()).toBe(false)
  expect(called('p2p_pair_desktop')).toHaveLength(0)
  expect(called('p2p_connect')).toHaveLength(0)
  expect(panel.find('dialog[open]').exists()).toBe(false)
})
it('hides the pass when backgrounded, then reuses the single host approval without auto-granting control', async () => {
  const { panel, state, called, click } = fixture()
  await flushPromises()
  await click('[data-open-local-invite]')
  expect(panel.find('[data-p2p-copy]').exists()).toBe(true)
  window.dispatchEvent(new Event('blur'))
  await flushPromises()
  expect(panel.find('[data-p2p-copy]').exists()).toBe(false)
  state.pending = true
  window.dispatchEvent(new Event('focus'))
  await flushPromises()
  expect(panel.find('[data-remote-ticket]').exists()).toBe(false)
  await click('[data-p2p-pending] .is-primary')
  expect(called('p2p_confirm_device')).toEqual([{ id: 'pad-1', requestId: 'ask-1' }])
})
it('Android submits only the real scan or entered invitation and cannot issue a pass from a resume address', async () => {
  const { panel, called, click, state } = fixture(true)
  await flushPromises()
  await click('[data-global-add]')
  state.scan = ''
  await click('[data-remote-scan]')
  expect(called('p2p_connect')).toHaveLength(0)
  state.scan = first
  await click('[data-remote-scan]')
  expect(called('p2p_connect')[0]).toMatchObject({ ticket: first })
  await panel.get('[data-remote-ticket-input]').setValue(replacement)
  await click('[data-pair-submit]')
  expect(called('p2p_connect')[1]).toMatchObject({ ticket: replacement })
  expect(called('p2p_ticket')).toHaveLength(0)
  expect(panel.find('[data-pair-own]').exists()).toBe(false)
})
// user:“本机主要功能是被连接，其他设备是访问/管理”+(亮码和主动添加不互相代办，更多只操作自己的设备)。
it.each([false, true])('separates the local host and the peer controls on mobile=%s', async mobile => {
  const { panel, called, click } = fixture(mobile)
  await flushPromises()
  const local = panel.get('[data-device-local]')
  const others = panel.get('[data-other-devices]')
  expect(local.find('[data-open-local-invite]').exists()).toBe(!mobile)
  expect(others.find('[data-device-invite], [data-open-local-invite], [data-pair-own]').exists()).toBe(false)
  expect(others.findAll('[data-device-files]')).toHaveLength(2)
  expect(others.findAll('[data-device-desktop]')).toHaveLength(0)
  expect(others.text()).toContain('studio')
  expect(others.text()).toContain('second')
  if (!mobile) {
    await click('[data-device-local] .device-pill--more')
    expect(local.find('[data-p2p-autoconnect]').exists()).toBe(true)
    await click('[data-other-devices] [data-device-card] .device-pill--more')
    expect(local.find('[data-p2p-autoconnect]').exists()).toBe(false)
    expect(others.findAll('[data-device-revoke]')).toHaveLength(1)
  }
  await click('[data-global-add]')
  expect(panel.find('dialog[open] [data-remote-scan]').exists()).toBe(mobile)
  expect(panel.find('dialog[open] [data-pair-qr]').exists()).toBe(!mobile)
  expect(panel.find('[data-pair-own]').exists()).toBe(false)
  expect(panel.find('dialog[open] [data-remote-ticket-input]').exists()).toBe(true)
  expect(called('p2p_pairing_invite_preview')).toHaveLength(0)
  expect(called('p2p_connect')).toHaveLength(0)
})
it('retries just the selected invitation while awaiting approval and stops on approval', async () => {
  vi.useFakeTimers()
  const { panel, state, called, click } = fixture()
  await flushPromises()
  state.wait = true
  await click('[data-global-add]')
  await panel.get('[data-remote-ticket-input]').setValue(first)
  await click('[data-pair-submit]')
  expect(panel.get('[data-add-device] [role=status]').text()).toContain('等待电脑确认')
  expect(panel.get('[data-pair-submit]').attributes('disabled')).toBeDefined()
  state.accepted = true
  await vi.advanceTimersByTimeAsync(8000)
  await flushPromises()
  expect(called('p2p_pair_desktop')).toEqual([{ ticket: first }, { ticket: first }])
  expect(panel.get('[data-add-device] [role=status]').text()).toContain('已配对 新设备')
  expect(called('p2p_confirm_device')).toHaveLength(0)
})
it('allows retry after approval times out and never issues a replacement automatically', async () => {
  vi.useFakeTimers()
  const { panel, state, called, click } = fixture(true)
  await flushPromises()
  state.wait = true
  await click('[data-global-add]')
  await click('[data-remote-scan]')
  await vi.advanceTimersByTimeAsync(154000)
  await flushPromises()
  expect(panel.get('[data-add-device] [role=alert]').text()).toContain('等待确认超时')
  expect(panel.get('[data-remote-scan]').attributes('disabled')).toBeUndefined()
  expect(called('p2p_ticket')).toHaveLength(0)
})

// user:“这个用对应设备桌面壁纸”+(核验本机缓存复用、丢失回退、错误退图；不同主机由浏览器实测)。
it('reuses the local device thumbnail for the local pass outside the quick page and falls back on decode failure', async () => {
  const { panel, called, click } = fixture()
  await flushPromises()
  await click('[data-open-local-invite]')
  const banner = panel.get('[data-pair-banner]')
  const local = panel.get('[data-device-visual] img')
  expect(banner.get('img').attributes('src')).toBe(local.attributes('src'))
  expect(called('p2p_local_wallpaper_thumbnail')).toHaveLength(1)
  await banner.get('img').trigger('error')
  expect(banner.find('img').exists()).toBe(false)
  expect(panel.find('[data-pair-qr]').exists()).toBe(true)
})

it('shows a clean fallback on an unavailable local wallpaper without calling another device', async () => {
  const { panel, called, click, state } = fixture()
  state.wallpaper = ''
  await flushPromises()
  await click('[data-open-local-invite]')
  expect(panel.get('[data-pair-banner]').find('img').exists()).toBe(false)
  expect(called('p2p_wallpaper_thumbnail')).toHaveLength(0)
  expect(called('p2p_connect')).toHaveLength(0)
})

it.each([true, false])('keeps native password viewing in settings only (browser=%s)', async browser => {
  const { panel, called, click } = fixture(false, false, { desktopBento: browser })
  await flushPromises()
  const selector = '[data-crossdesk-password-view]'
  expect(panel.find(selector).exists()).toBe(!browser)
  if (!browser) await click(selector)
  await click('[data-device-local] .device-pill--more')
  expect(panel.find(selector).exists()).toBe(!browser)
  expect(called('p2p_crossdesk_password_settings_view')).toHaveLength(browser ? 0 : 1)
})

// user:“这些给我整糊涂了都”+(只用合成状态区分本机入站、启动偏好与当前出站会话)。
it('separates inbound access from the launch preference and asks before stopping the host', async () => {
  const { panel, called, click, state } = fixture(false, false, { desktopBento: true })
  await flushPromises()
  await click('[data-device-local] .device-pill--more')
  const pref = panel.get<HTMLInputElement>('[data-p2p-autoconnect]')
  const access = () => panel.get<HTMLInputElement>('[data-host-access] input')
  expect(access().element.checked).toBe(true)
  expect(panel.text()).not.toContain('停止远控')
  expect(panel.text()).toContain('允许其他设备连接本机')
  expect(called('p2p_serve_stop')).toHaveLength(0)
  await pref.setValue(true)
  await flushPromises()
  expect(state.auto).toBe(true)
  expect(called('p2p_serve_stop')).toHaveLength(0)
  const dialog = () => document.querySelector<HTMLDialogElement>('dialog[data-sunday-app-dialog][open]')!
  const nativeConfirm = vi.spyOn(window, 'confirm').mockImplementation(() => { throw new Error('native confirm forbidden') })
  await access().setValue(false)
  await flushPromises()
  expect(dialog()?.textContent).toContain('正在接收的文件会中断')
  expect(access().element.checked).toBe(true)
  expect(called('p2p_serve_stop')).toHaveLength(0)
  expect(document.activeElement).toBe(dialog().querySelector('[data-sunday-dialog-cancel]'))
  dialog().querySelector<HTMLButtonElement>('[data-sunday-dialog-cancel]')!.click()
  await flushPromises()
  expect(dialog()).toBeNull()
  expect(called('p2p_serve_stop')).toHaveLength(0)
  expect(access().element.checked).toBe(true)
  state.stopFails = true
  await access().setValue(false)
  await flushPromises()
  dialog().querySelector<HTMLButtonElement>('[data-sunday-dialog-confirm]')!.click()
  await flushPromises()
  expect(access().element.checked).toBe(true)
  state.stopFails = false
  await access().setValue(false)
  await flushPromises()
  dialog().querySelector<HTMLButtonElement>('[data-sunday-dialog-confirm]')!.click()
  await flushPromises()
  expect(access().element.checked).toBe(false)
  expect(nativeConfirm).not.toHaveBeenCalled()
  expect(pref.element.checked).toBe(true)
  expect(panel.find('[data-open-local-invite]').exists()).toBe(false)
  expect(called('p2p_ticket')).toHaveLength(0)
  await access().setValue(true)
  await flushPromises()
  expect(access().element.checked).toBe(true)
  expect(called('p2p_ticket')).toHaveLength(1)
  expect(called('p2p_config_set')).toEqual([{ autoConnect: true }])
  expect(called('p2p_disconnect')).toHaveLength(0)
})
it('does not expose invite delegation or an outbound disconnect on an inbound peer', async () => {
  const { panel, state, click, called } = fixture(false, false, { desktopBento: true })
  await flushPromises()
  state.connected = true
  await click('[data-device-local] .device-pill--more')
  await click('[data-host-refresh]')
  await click('[data-other-devices] .device-pill--more')
  const peers = panel.get('[data-other-devices]')
  expect(peers.text()).toContain('当前连接')
  expect(peers.find('[data-device-revoke]').exists()).toBe(true)
  expect(peers.find('[data-device-invite-share]').exists()).toBe(false)
  expect(peers.text()).not.toContain('配对码')
  expect(peers.text()).not.toContain('断开')
  for (const command of ['p2p_invite_share_permission', 'p2p_disconnect', 'p2p_serve_stop', 'p2p_ticket', 'p2p_config_set']) {
    expect(called(command)).toHaveLength(0)
  }
})

// user:“这里为什么不显示本机的码？”+(添加设备读同一张本机通行证；查看、复制、切换窗口不重发，也不替对方连接)。
it('reuses the current QR and invitation across add, blur, return and the standalone pass', async () => {
  const { panel, click, called, copy, state } = fixture(false, true)
  await flushPromises()
  const screen = () => panel.get('dialog[open] [data-add-device]')
  const shown = () => screen().get<HTMLInputElement>('[data-remote-ticket]').element.value
  expect(screen().text()).toContain('本机配对码')
  expect(screen().text()).toContain('输入对方配对码')
  expect(screen().find('[data-add-local] [data-pair-qr]').exists()).toBe(true)
  expect(shown()).toBe(first)
  await click('[data-p2p-copy]')
  expect(copy).toHaveBeenLastCalledWith(first)
  expect(screen().get<HTMLTextAreaElement>('[data-remote-ticket-input]').element.value).toBe('')
  window.dispatchEvent(new Event('blur'))
  await flushPromises()
  expect(screen().find('[data-remote-ticket]').exists()).toBe(false)
  expect(screen().find('[data-pair-qr]').exists()).toBe(false)
  window.dispatchEvent(new Event('focus'))
  await flushPromises()
  expect(shown()).toBe(first)
  await click('[data-pair-back]')
  await click('[data-open-local-invite]')
  expect(panel.find('[data-remote-ticket-input]').exists()).toBe(false)
  expect(panel.get<HTMLInputElement>('[data-remote-ticket]').element.value).toBe(first)
  await click('[data-pair-back]')
  await click('[data-global-add]')
  expect(shown()).toBe(first)
  expect(called('p2p_ticket')).toHaveLength(0)
  expect(called('p2p_pair_desktop')).toHaveLength(0)
  expect(called('p2p_connect')).toHaveLength(0)
  expect(called('p2p_pairing_invite_preview')).toHaveLength(0)
  state.pending = true
  window.dispatchEvent(new Event('focus'))
  await flushPromises()
  expect(panel.find('dialog[open]').exists()).toBe(false)
  expect(panel.find('[data-remote-ticket]').exists()).toBe(false)
  expect(panel.find('[data-p2p-pending]').exists()).toBe(true)
})
it('uses the existing QR retry and never restarts a stopped host by opening add', async () => {
  const { panel, click, called, copy, state } = fixture()
  await flushPromises()
  state.qrFails = true
  await click('[data-global-add]')
  expect(panel.find('[data-add-local] [data-p2p-qr-error]').exists()).toBe(true)
  await click('[data-p2p-copy]')
  expect(copy).toHaveBeenLastCalledWith(first)
  state.qrFails = false
  await click('[data-p2p-qr-retry]')
  expect(panel.find('[data-add-local] [data-pair-qr]').exists()).toBe(true)
  await click('[data-pair-back]')
  state.serving = false
  window.dispatchEvent(new Event('focus'))
  await flushPromises()
  await click('[data-global-add]')
  expect(panel.find('[data-remote-ticket-input]').exists()).toBe(true)
  expect(panel.find('[data-remote-ticket]').exists()).toBe(false)
  expect(panel.find('[data-pair-qr]').exists()).toBe(false)
  expect(panel.find('[data-add-local] [data-p2p-generate]').exists()).toBe(true)
  expect(called('p2p_ticket')).toHaveLength(0)
  await click('[data-add-local] [data-p2p-generate]')
  expect(called('p2p_ticket')).toHaveLength(1)
  expect(panel.find('[data-add-local] [data-pair-qr]').exists()).toBe(true)
})

it('asks before revoking the selected peer, supports Escape and calls the host once after explicit confirmation', async () => {
  const { panel, called, click } = fixture(false, false, { desktopBento: true })
  await flushPromises()
  await click('[data-other-devices] [data-device-card] .device-pill--more')
  const opener = panel.get<HTMLButtonElement>('[data-device-revoke]')
  opener.element.focus()
  await opener.trigger('click')
  await flushPromises()
  const current = () => document.querySelector<HTMLDialogElement>('dialog[data-sunday-app-dialog][open]')!
  expect(current()?.textContent).toContain('工作室电脑')
  expect(current()?.textContent).toContain('重新配对')
  expect(called('p2p_revoke')).toEqual([])
  current().dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
  await flushPromises()
  expect(current()).toBeNull()
  expect(document.activeElement).toBe(opener.element)
  expect(called('p2p_revoke')).toEqual([])
  await opener.trigger('click')
  await flushPromises()
  const confirm = current().querySelector<HTMLButtonElement>('[data-sunday-dialog-confirm]')!
  confirm.click()
  confirm.click()
  await flushPromises()
  expect(called('p2p_revoke')).toEqual([{ id: 'studio' }])
})
