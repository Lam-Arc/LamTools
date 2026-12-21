import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { invoke } from '@tauri-apps/api/core'
import AndroidRemoteConnect from '@/components/AndroidRemoteConnect.vue'
import RemoteConnectionPanel from '@/components/RemoteConnectionPanel.vue'

vi.mock('@tauri-apps/api/core', () => ({ invoke: vi.fn() }))
const native = vi.mocked(invoke)
const invited = 'sunday3:fixture-only-not-a-real-ticket'
const resume = 'sunday1:fixture-only-not-a-real-address'
const paired = { peer: 'fixture-pc', name: 'fixture-computer', resume }
const waiting = '[pairing_pending] 等待电脑确认'
type Attempt = { isSelectedInvite: boolean; hasPairIntent: boolean; explicitlyPaired: boolean; timeoutMs: unknown }

// Both actual production Vue entry points see the same synthetic native
// contract: Windows must approve the first valid invitation, and only a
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
  native.mockImplementation(f.invokeContract as typeof invoke)
  const page = entry === 'settings'
    ? mount(RemoteConnectionPanel, { props: { platform: 'mobile', services: { invoke: f.invokeContract, copy: vi.fn() } } })
    : mount(AndroidRemoteConnect)
  try {
    await flushPromises()
    await page.get(entry === 'settings' ? '[data-remote-scan]' : 'button.connect-primary').trigger('click')
    await flushPromises()
    expect(f.attempts).toHaveLength(1)
    expect(f.state()).toEqual({ approvedCount: 0, scans: 1, localTrust: false, lastResponsePeer: '' })
    expect(page.emitted('ready')).toBeUndefined()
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
      expect(page.emitted('ready')).toHaveLength(1)
      expect(page.emitted('ready')?.[0]?.[0]).toEqual(expect.objectContaining({ peer: paired.peer }))
    }
    await vi.advanceTimersByTimeAsync(6000)
    expect(f.attempts).toHaveLength(2)
  } finally { page.unmount() }
})

it('marks a newly entered code and a deliberate resubmit as the original explicit pair only', async () => {
  const observed: boolean[] = []
  native.mockImplementation((async (command, args?: Record<string, unknown>) => {
    if (command !== 'p2p_connect') return null
    observed.push(args?.pairingIntent === true && args?.ticket === invited)
    throw '[dial_timeout] 连接断开了'
  }) as typeof invoke)
  const page = mount(AndroidRemoteConnect)
  try {
    await page.get('.connect-alternate').trigger('click')
    await page.get('textarea').setValue(invited)
    await page.get('form').trigger('submit')
    await flushPromises()
    expect(observed).toEqual([true])
    // The manual-entry form remains open after a transient error.
    await page.get('form').trigger('submit')
    await flushPromises()
    expect(observed).toEqual([true, true])
    expect(page.emitted('ready')).toBeUndefined()
  } finally { page.unmount() }
})

it('reuses explicit scan intent on the existing retry-this-code button without scanning again', async () => {
  const intent: boolean[] = []
  let scans = 0
  native.mockImplementation((async (command, args?: Record<string, unknown>) => {
    if (command === 'p2p_scan') { scans++; return { ticket: invited } }
    if (command !== 'p2p_connect') return null
    intent.push(args?.pairingIntent === true && args?.ticket === invited)
    throw '[dial_timeout] 连接断开了'
  }) as typeof invoke)
  const page = mount(AndroidRemoteConnect)
  try {
    await page.get('button.connect-primary').trigger('click')
    await flushPromises()
    const reuse = page.findAll('button').find(item => item.text() === '用当前配对码重试')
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
  native.mockImplementation((async (command, args?: Record<string, unknown>) => {
    if (command !== 'p2p_connect') return null
    calls.push(args?.ticket === oldTicket && !!args && !Object.hasOwn(args, 'pairingIntent'))
    return paired // fixture Windows already trusts this exact client identity
  }) as typeof invoke)
  const page = mount(AndroidRemoteConnect, { props: { device: { id: paired.peer, name: paired.name, ticket: oldTicket } } })
  try {
    await flushPromises()
    expect(calls).toEqual([true])
    expect(page.emitted('ready')).toHaveLength(1)
    expect(page.find('textarea').exists()).toBe(false)
    await vi.advanceTimersByTimeAsync(6000)
    expect(calls).toEqual([true])
  } finally { page.unmount() }
})

it('does not turn an in-flight saved invitation-shaped address into consent when the component props change', async () => {
  let rejectDial: (error: unknown) => void = () => { throw new Error('no pending fixture') }
  const intentFlags: boolean[] = []
  native.mockImplementation((async (command, args?: Record<string, unknown>) => {
    if (command !== 'p2p_connect') return null
    intentFlags.push(args?.pairingIntent === true)
    return new Promise((_, reject) => { rejectDial = reject })
  }) as typeof invoke)
  const page = mount(AndroidRemoteConnect, { props: { device: { id: paired.peer, name: paired.name, ticket: invited } } })
  try {
    await page.setProps({ device: undefined })
    rejectDial(waiting)
    await flushPromises()
    await vi.advanceTimersByTimeAsync(6000)
    expect(intentFlags).toEqual([false])
    expect(page.emitted('ready')).toBeUndefined()
    expect(page.get('[role=alert]').text()).toContain('需要重新配对')
  } finally { page.unmount() }
})
