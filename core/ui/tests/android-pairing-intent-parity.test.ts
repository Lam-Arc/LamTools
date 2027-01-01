import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { readResumeTicket, readTicket } from '@/app/remoteSession'
import AndroidRemoteConnect from '@/components/AndroidRemoteConnect.vue'
import RemoteConnectionPanel from '@/components/RemoteConnectionPanel.vue'
import AndroidPanel from '../android/components/RemoteConnectionPanel.vue'

const native = vi.hoisted(() => vi.fn<(command: string, args?: Record<string, unknown>) => Promise<unknown>>())
vi.mock('@tauri-apps/api/core', () => ({ invoke: native }))
vi.mock('@tauri-apps/api/event', () => ({ listen: async () => () => {} }))
// In the Android app build this logical ID is resolved by androidSources().
vi.mock('@/app/remoteSession.ts', () => import('../android/app/remoteSession.ts'))
const invited = 'sunday3:fixture-only-not-a-real-ticket'
const resume = 'sunday1:fixture-only-not-a-real-address'
const paired = { peer: 'fixture-pc', name: 'fixture-computer', resume }
const waiting = '[pairing_pending] 等待电脑确认'
type Attempt = { isSelectedInvite: boolean; hasPairIntent: boolean; explicitlyPaired: boolean; timeoutMs: unknown }

// user:“优化现有的，但是不加新功能”+(用现有的准备和打开回调观察连接结果，保留显式配对和电脑审批的要求)。
function connectionCallbacks() {
  type Props = InstanceType<typeof AndroidRemoteConnect>['$props']
  return {
    prepare: vi.fn<Props['prepare']>().mockResolvedValue('not-ready'),
    complete: vi.fn<Props['complete']>().mockResolvedValue(true),
  }
}

// The shared panel, Android build override and quick page use the same synthetic host.
// Windows must approve the first valid invitation, and only a
// matching explicit selection can persist the Android ordinary-file trust.
// An accepted historical resume, by itself, does not create that trust.
function fixture() {
  let approved = false
  let approvedCount = 0
  let scans = 0
  let localTrust = false
  let pending = false
  let lastResponsePeer = ''
  const attempts: Attempt[] = []
  const invokeContract = async (command: string, args?: Record<string, unknown>): Promise<unknown> => {
    if (command === 'p2p_scan') { scans++; return { ticket: invited } }
    if (command === 'p2p_status') return { running: false, connected: false, serving: false, paired: [] }
    if (command === 'p2p_devices') return { devices: [], revoked: [] }
    if (command === 'p2p_video_candidate_enabled') return false
    if (command !== 'p2p_connect') return { ok: true }
    const intent = args?.pairingIntent === true
    const exact = args?.ticket === invited
    attempts.push({ isSelectedInvite: exact, hasPairIntent: !!args && Object.hasOwn(args, 'pairingIntent'),
      explicitlyPaired: intent, timeoutMs: args?.timeoutMs })
    if (!approved) {
      if (!exact) throw '[device_unpaired] 尚未配对'
      pending = true
      throw waiting
    }
    if (exact && intent) localTrust = true
    lastResponsePeer = paired.peer
    return paired
  }
  const approveExactlyOne = () => {
    expect(pending).toBe(true)
    expect(approvedCount).toBe(0)
    approved = true
    approvedCount++
  }
  return { invokeContract, approveExactlyOne, attempts,
    state: () => ({ approvedCount, scans, localTrust, lastResponsePeer }) }
}
beforeEach(() => {
  vi.resetAllMocks()
  vi.useFakeTimers()
  localStorage.clear()
  sessionStorage.clear()
})
afterEach(() => vi.useRealTimers())

async function openAndroidPanel(invoke: typeof native) {
  const panel = mount(AndroidPanel, { props: { platform: 'mobile', services: { invoke, copy: vi.fn() } } })
  const dialog = panel.get<HTMLDialogElement>('dialog.sunrise-host').element
  dialog.showModal = () => { dialog.open = true }
  dialog.close = () => { dialog.open = false; dialog.dispatchEvent(new Event('close')) }
  await flushPromises()
  await panel.get('[data-global-add]').trigger('click')
  await flushPromises()
  return panel
}

it.each(['settings', 'android', 'quick'] as const)('%s accepts a new scan after the same one ordinary confirmation and retains local consent', async (entry) => {
  const f = fixture()
  native.mockImplementation(f.invokeContract)
  const callbacks = connectionCallbacks()
  const page = entry === 'settings'
    ? mount(RemoteConnectionPanel, { props: { platform: 'mobile', services: { invoke: f.invokeContract, copy: vi.fn() } } })
    : entry === 'android' ? await openAndroidPanel(native) : mount(AndroidRemoteConnect, { props: callbacks })
  try {
    await flushPromises()
    await page.get('[data-remote-scan]').trigger('click')
    await flushPromises()
    expect(f.attempts).toHaveLength(1)
    expect(f.state()).toEqual({ approvedCount: 0, scans: 1, localTrust: false, lastResponsePeer: '' })
    if (entry === 'quick') {
      expect(callbacks.complete).not.toHaveBeenCalled()
    } else {
      expect(page.emitted('ready')).toBeUndefined()
      expect(readTicket()).toBe('')
      expect(readResumeTicket()).toBe('')
    }
    f.approveExactlyOne()
    await vi.advanceTimersByTimeAsync(2500)
    await flushPromises()
    expect(f.attempts.map(({ isSelectedInvite, hasPairIntent, explicitlyPaired }) =>
      ({ isSelectedInvite, hasPairIntent, explicitlyPaired }))).toEqual([
      { isSelectedInvite: true, hasPairIntent: true, explicitlyPaired: true },
      { isSelectedInvite: true, hasPairIntent: true, explicitlyPaired: true },
    ])
    expect(f.state()).toEqual({ approvedCount: 1, scans: 1, localTrust: true, lastResponsePeer: paired.peer })
    if (entry === 'quick') {
      expect(callbacks.complete).toHaveBeenCalledExactlyOnceWith({ ...paired, ticket: invited })
    } else {
      expect(readTicket()).toBe(resume)
      expect(readResumeTicket()).toBe(resume)
    }
    await vi.advanceTimersByTimeAsync(6000)
    expect(f.attempts).toHaveLength(2)
  } finally { page.unmount() }
})

it('marks a newly entered code and a deliberate resubmit as the original explicit pair only', async () => {
  const observed: boolean[] = []
  native.mockImplementation(async (command, args) => {
    if (command !== 'p2p_connect') return null
    observed.push(args?.pairingIntent === true && args?.ticket === invited)
    throw '[dial_timeout] 连接断开了'
  })
  const callbacks = connectionCallbacks()
  const page = mount(AndroidRemoteConnect, { props: callbacks })
  try {
    await page.get('[data-remote-ticket-input]').setValue(invited)
    await page.get('form').trigger('submit')
    await flushPromises()
    expect(observed).toEqual([true])
    // The manual-entry form remains open after a transient error.
    await page.get('form').trigger('submit')
    await flushPromises()
    expect(observed).toEqual([true, true])
    expect(callbacks.complete).not.toHaveBeenCalled()
  } finally { page.unmount() }
})

it('reuses explicit scan intent on the existing retry-this-code button without scanning again', async () => {
  const intent: boolean[] = []
  let scans = 0
  native.mockImplementation(async (command, args) => {
    if (command === 'p2p_scan') { scans++; return { ticket: invited } }
    if (command !== 'p2p_connect') return null
    intent.push(args?.pairingIntent === true && args?.ticket === invited)
    throw '[dial_timeout] 连接断开了'
  })
  const page = mount(AndroidRemoteConnect, { props: connectionCallbacks() })
  try {
    await page.get('[data-remote-scan]').trigger('click')
    await flushPromises()
    const reuse = page.findAll('button').find(item => item.text() === '用刚才的配对码重试')
    expect(reuse).toBeDefined()
    await reuse!.trigger('click')
    await flushPromises()
    expect(intent).toEqual([true, true])
    expect(scans).toBe(1)
  } finally { page.unmount() }
})

it.each(['resume-address', 'historical-invite-shaped-entry'] as const)('keeps an already-trusted %s automatic without a new pairing intent', async (kind) => {
  const oldTicket = kind === 'resume-address' ? resume : invited
  const calls: boolean[] = []
  native.mockImplementation(async (command, args) => {
    if (command !== 'p2p_connect') return null
    calls.push(args?.ticket === oldTicket && !!args && !Object.hasOwn(args, 'pairingIntent'))
    return paired // fixture Windows already trusts this exact client identity
  })
  const callbacks = connectionCallbacks()
  const page = mount(AndroidRemoteConnect, { props: { ...callbacks, device: { id: paired.peer, name: paired.name, ticket: oldTicket } } })
  try {
    await flushPromises()
    expect(callbacks.prepare).toHaveBeenCalledExactlyOnceWith(paired.peer)
    expect(calls).toEqual([true])
    expect(callbacks.complete).toHaveBeenCalledExactlyOnceWith({ ...paired, ticket: oldTicket })
    expect(page.find('textarea').exists()).toBe(false)
    await vi.advanceTimersByTimeAsync(6000)
    expect(calls).toEqual([true])
  } finally { page.unmount() }
})

it('does not turn an in-flight saved invitation-shaped address into consent when the component props change', async () => {
  let rejectDial: (error: unknown) => void = () => { throw new Error('no pending fixture') }
  const intentFlags: boolean[] = []
  native.mockImplementation(async (command, args) => {
    if (command !== 'p2p_connect') return null
    intentFlags.push(args?.pairingIntent === true)
    return new Promise((_, reject) => { rejectDial = reject })
  })
  const callbacks = connectionCallbacks()
  const page = mount(AndroidRemoteConnect, { props: { ...callbacks, device: { id: paired.peer, name: paired.name, ticket: invited } } })
  try {
    await flushPromises()
    expect(intentFlags).toEqual([false])
    await page.setProps({ device: undefined })
    rejectDial(waiting)
    await flushPromises()
    await vi.advanceTimersByTimeAsync(6000)
    expect(intentFlags).toEqual([false])
    expect(callbacks.complete).not.toHaveBeenCalled()
    expect(page.get('[role=alert]').text()).toContain('需要重新配对')
    expect(page.text()).not.toContain('用刚才的配对码重试')
  } finally { page.unmount() }
})

it.each(['prepare', 'dial'] as const)('ignores a paired %s result when the selected device disappears', async stage => {
  const callbacks = connectionCallbacks()
  let release!: () => void
  const later = new Promise<void>(resolve => { release = resolve })
  if (stage === 'prepare') callbacks.prepare.mockImplementation(async () => {
    await later
    return 'not-ready'
  })
  const attempts: string[] = []
  native.mockImplementation(async (command, args) => {
    if (command !== 'p2p_connect') return null
    attempts.push(String(args?.ticket))
    await later
    return paired
  })
  const page = mount(AndroidRemoteConnect, { props: {
    ...callbacks, device: { id: paired.peer, name: paired.name, ticket: resume },
  } })
  try {
    await flushPromises()
    await page.setProps({ device: undefined })
    release()
    await flushPromises()
    expect(attempts).toEqual(stage === 'prepare' ? [] : [resume])
    expect(callbacks.complete).not.toHaveBeenCalled()
    expect(page.text()).not.toContain('用刚才的配对码重试')
    expect(page.get('[data-remote-scan]').attributes('disabled')).toBeUndefined()
  } finally { page.unmount() }
})

it.each(['quick', 'android'])('rejects an address and retains only the submitted code on %s', async entry => {
  const f = fixture()
  native.mockImplementation(f.invokeContract)
  const page = entry === 'quick' ? mount(AndroidRemoteConnect, { props: connectionCallbacks() }) : await openAndroidPanel(native)
  try {
    const box = page.get('[data-remote-ticket-input]')
    await box.setValue(resume)
    await page.get('form').trigger('submit')
    await flushPromises()
    expect(f.attempts).toHaveLength(0)
    await box.setValue(invited)
    await page.get('form').trigger('submit')
    await flushPromises()
    expect(f.attempts).toHaveLength(1)
    expect(f.attempts[0]).toMatchObject({ isSelectedInvite: true, explicitlyPaired: true })
    expect(readTicket()).toBe('')
    await page.get('[data-pair-back]').trigger('click')
    await vi.advanceTimersByTimeAsync(10_000)
    expect(f.attempts).toHaveLength(1)
    expect(readResumeTicket()).toBe('')
  } finally { page.unmount() }
})

it('drops a late Android approval when the original dialog is closed and reopened', async () => {
  const reply = Promise.withResolvers<typeof paired>()
  const f = fixture()
  native.mockImplementation((command, args) => command === 'p2p_connect' ? reply.promise : f.invokeContract(command, args))
  const page = await openAndroidPanel(native)
  try {
    await page.get('[data-remote-scan]').trigger('click')
    await flushPromises()
    const dial = native.mock.calls.find(([command]) => command === 'p2p_connect')?.[1]
    expect(dial?.pairingAttempt).toEqual(expect.any(String))
    expect(dial?.connectAttempt).toBeUndefined()
    await page.get('[data-pair-back]').trigger('click')
    expect(native).toHaveBeenCalledWith('p2p_cancel_connect_attempt', { connectAttempt: dial?.pairingAttempt })
    await page.get('[data-global-add]').trigger('click')
    await flushPromises()
    expect(page.get('[data-remote-scan]').attributes('disabled')).toBeUndefined()
    reply.resolve(paired)
    await flushPromises()
    expect(readTicket()).toBe('')
    expect(readResumeTicket()).toBe('')
    expect(page.get<HTMLTextAreaElement>('[data-remote-ticket-input]').element.value).toBe('')
  } finally { page.unmount() }
})

it.each(['[device_revoked]', '[pairing_rejected]', '[pairing_expired]'])('retires an invitation after %s', async refusal => {
  const callbacks = connectionCallbacks()
  const f = fixture()
  native.mockImplementation(async (command, args) => {
    if (command === 'p2p_connect') throw refusal
    return f.invokeContract(command, args)
  })
  const page = mount(AndroidRemoteConnect, { props: callbacks })
  try {
    await page.get('[data-remote-scan]').trigger('click')
    await flushPromises()
    await vi.advanceTimersByTimeAsync(5000)
    expect(native.mock.calls.filter(([command]) => command === 'p2p_connect')).toHaveLength(1)
    expect(page.text()).not.toContain('用刚才的配对码重试')
    expect(callbacks.complete).not.toHaveBeenCalled()
  } finally { page.unmount() }
})

it('stops the legacy wait on expiry even after visibility changes', async () => {
  const f = fixture()
  native.mockImplementation(f.invokeContract)
  const callbacks = connectionCallbacks()
  const page = mount(AndroidRemoteConnect, { props: callbacks })
  try {
    await page.get('[data-remote-scan]').trigger('click')
    await flushPromises()
    await vi.advanceTimersByTimeAsync(121_000)
    const count = f.attempts.length
    document.dispatchEvent(new Event('visibilitychange'))
    await vi.advanceTimersByTimeAsync(5000)
    expect(f.attempts.length).toBe(count)
    expect(page.text()).not.toContain('用刚才的配对码重试')
    expect(callbacks.complete).not.toHaveBeenCalled()
  } finally { page.unmount() }
})

it('does not open a different computer when a historical address returns the wrong peer', async () => {
  const callbacks = connectionCallbacks()
  native.mockImplementation(async command => command === 'p2p_connect' ? { ...paired, peer:'another' } : null)
  const page = mount(AndroidRemoteConnect, { props: {
    ...callbacks, device: { id: paired.peer, name: paired.name, ticket: invited },
  } })
  try {
    await flushPromises()
    const requests = native.mock.calls.filter(([command]) => command === 'p2p_connect')
    expect(requests).toHaveLength(1)
    expect(requests[0][1]).not.toHaveProperty('pairingIntent')
    expect(callbacks.complete).not.toHaveBeenCalled()
    expect(readTicket()).toBe('')
  } finally { page.unmount() }
})

it('drops a scan result when Android settings is closed and reopened while the camera is active', async () => {
  const camera = Promise.withResolvers<{ ticket: string }>()
  const f = fixture()
  native.mockImplementation((command, args) => command === 'p2p_scan' ? camera.promise : f.invokeContract(command, args))
  const page = await openAndroidPanel(native)
  try {
    await page.get('[data-remote-scan]').trigger('click')
    await page.get('[data-pair-back]').trigger('click')
    await page.get('[data-global-add]').trigger('click')
    await flushPromises()
    expect(page.get('[data-remote-scan]').attributes('disabled')).toBeUndefined()
    camera.resolve({ ticket: invited })
    await flushPromises()
    expect(f.attempts).toHaveLength(0)
  } finally { page.unmount() }
})

it.each(['[device_revoked]', '[pairing_rejected]', '[pairing_expired]'])('stops Android settings polls on %s', async refusal => {
  const f = fixture()
  let attempts = 0
  native.mockImplementation(async (command, args) => {
    if (command !== 'p2p_connect') return f.invokeContract(command, args)
    if (++attempts === 1) throw waiting
    throw refusal
  })
  const page = await openAndroidPanel(native)
  try {
    await page.get('[data-remote-scan]').trigger('click')
    await flushPromises()
    await vi.advanceTimersByTimeAsync(10_000)
    expect(attempts).toBe(2)
    expect(readTicket()).toBe('')
    expect(readResumeTicket()).toBe('')
    expect(page.get('[data-remote-scan]').attributes('disabled')).toBeUndefined()
  } finally { page.unmount() }
})

it('starts fresh after a network failure and rejects invalid scans and pasted non-invitations', async () => {
  const f = fixture()
  const attempts: unknown[] = []
  const replacement = 'sunday2:another-fixture'
  let scan: string | null = invited
  native.mockImplementation(async (command, args) => {
    if (command === 'p2p_scan') return { ticket: scan }
    if (command === 'p2p_connect') {
      attempts.push(args)
      throw '[transport_down] offline'
    }
    return f.invokeContract(command, args)
  })
  const page = await openAndroidPanel(native)
  try {
    await page.get('[data-remote-scan]').trigger('click')
    await flushPromises()
    expect(page.get('dialog [role=alert]').text()).toContain('offline')
    await page.get('[data-pair-back]').trigger('click')
    await page.get('[data-global-add]').trigger('click')
    await flushPromises()
    expect(page.find('dialog [role=alert]').exists()).toBe(false)
    const box = page.get<HTMLTextAreaElement>('[data-remote-ticket-input]')
    expect(box.element.value).toBe('')
    for (const wrong of [resume, 'sunday3:', 'sunday3:bad code', '123456', '']) {
      scan = wrong
      await page.get('[data-remote-scan]').trigger('click')
      await flushPromises()
      await box.setValue(wrong)
      await page.get('form').trigger('submit')
      await flushPromises()
    }
    expect(attempts).toHaveLength(1)
    await box.setValue(replacement)
    await page.get('form').trigger('submit')
    await flushPromises()
    expect(attempts).toEqual([invited, replacement].map(ticket => expect.objectContaining({ ticket, pairingIntent: true })))
    expect(readTicket()).toBe('')
    expect(readResumeTicket()).toBe('')
  } finally { page.unmount() }
})

it('does not use a delayed result to confirm a new invitation after cancellation', async () => {
  const callbacks = connectionCallbacks()
  const f = fixture()
  const late = Promise.withResolvers<typeof paired>()
  native.mockImplementation((command, args) => command === 'p2p_connect' ? late.promise : f.invokeContract(command, args))
  const page = mount(AndroidRemoteConnect, { props: callbacks })
  try {
    await page.get('[data-remote-scan]').trigger('click')
    await flushPromises()
    const attempt = native.mock.calls.find(([command]) => command === 'p2p_connect')?.[1]?.pairingAttempt
    expect(attempt).toEqual(expect.any(String))
    await page.get('[data-pair-back]').trigger('click')
    expect(native).toHaveBeenCalledWith('p2p_cancel_connect_attempt', { connectAttempt: attempt })
    late.resolve(paired)
    await flushPromises()
    expect(callbacks.complete).not.toHaveBeenCalled()
    expect(readTicket()).toBe('')
  } finally { page.unmount() }
})
