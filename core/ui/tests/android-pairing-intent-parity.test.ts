import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { readResumeTicket, readTicket } from '@/app/remoteSession'
import AndroidRemoteConnect from '@/components/AndroidRemoteConnect.vue'
import RemoteConnectionPanel from '@/components/RemoteConnectionPanel.vue'

const native = vi.hoisted(() => vi.fn<(command: string, args?: Record<string, unknown>) => Promise<unknown>>())
vi.mock('@tauri-apps/api/core', () => ({ invoke: native }))
vi.mock('@tauri-apps/api/event', () => ({ listen: async () => () => {} }))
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

// Settings here exercises the shared panel in mobile mode, not the Android build override.
// Both components see the same synthetic native contract:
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

it.each(['settings', 'quick'] as const)('%s accepts a new scan after the same one ordinary confirmation and retains local consent', async (entry) => {
  const f = fixture()
  native.mockImplementation(f.invokeContract)
  const callbacks = connectionCallbacks()
  const page = entry === 'settings'
    ? mount(RemoteConnectionPanel, { props: { platform: 'mobile', services: { invoke: f.invokeContract, copy: vi.fn() } } })
    : mount(AndroidRemoteConnect, { props: callbacks })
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
