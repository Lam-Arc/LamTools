import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { invoke } from '@tauri-apps/api/core'
import AndroidRemoteConnect from '@/components/AndroidRemoteConnect.vue'

vi.mock('@tauri-apps/api/core', () => ({ invoke: vi.fn() }))
vi.mock('@tauri-apps/api/event', () => ({ listen: vi.fn(async () => () => {}) }))
const native = vi.mocked(invoke)
const invite = 'sunday3:fixture-invite'
const resume = 'sunday1:fixture-resume'
const saved = { id: 'pc-a', name: 'PC A', ticket: invite }
const result = { peer: 'pc-a', name: 'PC A', resume }
const calls = () => native.mock.calls.filter(([cmd]) => cmd === 'p2p_connect').map(([, args]) => args)
const props = () => ({ prepare: vi.fn(async () => 'not-ready' as const), complete: vi.fn(async () => true) })

beforeEach(() => {
  vi.resetAllMocks()
  vi.useFakeTimers()
  vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible')
})
afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks() })

it('passes explicit first-pair intent for the actual scanner and retains it through pending approval', async () => {
  native.mockImplementation(async cmd => {
    if (cmd === 'p2p_scan') return { ticket: invite }
    if (cmd === 'p2p_connect' && calls().length === 1) throw '[pairing_pending]'
    if (cmd === 'p2p_connect') return result
  })
  const p = props()
  const page = mount(AndroidRemoteConnect, { props: p })
  try {
    await page.get('[data-remote-scan]').trigger('click')
    await flushPromises()
    expect(page.get('[role=status]').exists()).toBe(true)
    expect(p.complete).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(2500)
    await flushPromises()
    expect(calls()).toEqual([
      expect.objectContaining({ ticket: invite, pairingIntent: true, pairingAttempt: expect.any(String) }),
      expect.objectContaining({ ticket: invite, pairingIntent: true, connectAttempt: expect.any(String) }),
    ])
    expect(p.complete).toHaveBeenCalledExactlyOnceWith({ ...result, ticket: invite })
  } finally { page.unmount() }
})

it('keeps explicit manual input and manual resubmission eligible for native trust', async () => {
  native.mockImplementation(async cmd => {
    if (cmd === 'p2p_connect' && calls().length === 1) throw '[dial_timeout]'
    if (cmd === 'p2p_connect') return result
  })
  const p = props()
  const page = mount(AndroidRemoteConnect, { props: p })
  try {
    await page.get('[data-remote-ticket-input]').setValue(invite)
    await page.get('form').trigger('submit')
    await flushPromises()
    expect(page.get('[role=alert]').exists()).toBe(true)
    await page.get('form').trigger('submit')
    await flushPromises()
    expect(calls()).toEqual(Array.from({ length: 2 }, () =>
      expect.objectContaining({ ticket: invite, pairingIntent: true, pairingAttempt: expect.any(String) })))
    expect(p.complete).toHaveBeenCalledTimes(1)
  } finally { page.unmount() }
})

it('does not create new pairing consent for a remembered invite-shaped address', async () => {
  native.mockResolvedValue(result)
  const p = props()
  const page = mount(AndroidRemoteConnect, { props: { ...p, device: saved } })
  try {
    await flushPromises()
    expect(calls()).toEqual([expect.objectContaining({ ticket: invite, connectAttempt: expect.any(String) })])
    expect(calls()[0]).not.toHaveProperty('pairingIntent')
    expect(calls()[0]).not.toHaveProperty('pairingAttempt')
    expect(p.complete).toHaveBeenCalledTimes(1)
  } finally { page.unmount() }
})

it('a remembered address cannot become a new explicit pair after props change during a pending native dial', async () => {
  let reject!: (reason: unknown) => void
  native.mockImplementation(async cmd => {
    if (cmd === 'p2p_connect') return new Promise((_resolve, fail) => { reject = fail })
  })
  const p = props()
  const page = mount(AndroidRemoteConnect, { props: { ...p, device: saved } })
  try {
    await flushPromises()
    expect(calls()).toHaveLength(1)
    await page.setProps({ device: undefined })
    reject('[pairing_pending]')
    await flushPromises()
    await vi.advanceTimersByTimeAsync(6000)
    expect(calls()).toHaveLength(1)
    expect(page.get('[role=alert]').exists()).toBe(true)
    expect(page.find('.feedback > button').exists()).toBe(false)
    expect(p.complete).not.toHaveBeenCalled()
  } finally { page.unmount() }
})

it('after a saved-device dial, a late result from a different peer never opens the viewer', async () => {
  let resolve!: (value: unknown) => void
  native.mockImplementation(async cmd => {
    if (cmd === 'p2p_connect') return new Promise(done => { resolve = done })
  })
  const p = props()
  const page = mount(AndroidRemoteConnect, { props: { ...p, device: saved } })
  try {
    await flushPromises()
    await page.setProps({ device: undefined })
    resolve({ ...result, peer: 'pc-b' })
    await flushPromises()
    expect(p.complete).not.toHaveBeenCalled()
    expect(native).toHaveBeenCalledWith('p2p_cancel_connect_attempt', { connectAttempt: expect.any(String) })
    expect(page.get('[role=alert]').exists()).toBe(true)
  } finally { page.unmount() }
})
it('retries the same explicitly scanned invitation after a transient failure without scanning twice', async () => {
  native.mockImplementation(async cmd => {
    if (cmd === 'p2p_scan') return { ticket: invite }
    if (cmd === 'p2p_connect' && calls().length === 1) throw '[dial_timeout]'
    if (cmd === 'p2p_connect') return result
  })
  const p = props()
  const page = mount(AndroidRemoteConnect, { props: p })
  try {
    await page.get('[data-remote-scan]').trigger('click')
    await flushPromises()
    await page.get('.feedback > button').trigger('click')
    await flushPromises()
    expect(native.mock.calls.filter(([cmd]) => cmd === 'p2p_scan')).toHaveLength(1)
    expect(calls()).toHaveLength(2)
    expect(calls().every(args => args?.ticket === invite && args?.pairingIntent === true)).toBe(true)
    expect(p.complete).toHaveBeenCalledTimes(1)
  } finally { page.unmount() }
})

it('cancels the exact pending pairing attempt; a late native result never opens the viewer', async () => {
  let finish!: (value: unknown) => void
  native.mockImplementation(async cmd => {
    if (cmd === 'p2p_connect') return new Promise(resolve => { finish = resolve })
  })
  const p = props()
  const page = mount(AndroidRemoteConnect, { props: p })
  try {
    await page.get('[data-remote-ticket-input]').setValue(invite)
    await page.get('form').trigger('submit')
    await flushPromises()
    const id = calls()[0]?.pairingAttempt
    expect(id).toEqual(expect.any(String))
    await page.get('[data-pair-back]').trigger('click')
    finish(result)
    await flushPromises()
    await vi.advanceTimersByTimeAsync(10_000)
    expect(native).toHaveBeenCalledWith('p2p_cancel_connect_attempt', { connectAttempt: id })
    expect(calls()).toHaveLength(1)
    expect(page.emitted('close')).toHaveLength(1)
    expect(p.complete).not.toHaveBeenCalled()
  } finally { page.unmount() }
})
