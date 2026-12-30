// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import TransferPanel from '../src/components/TransferPanel.vue'

const host = vi.hoisted(() => ({ listen: vi.fn() }))
vi.mock('@tauri-apps/api/event', () => ({ listen: host.listen }))

function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason: unknown) => void
  const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no })
  return { promise, resolve, reject }
}
const running = { transfers: [{ id: 't', name: 'archive.zip', direction: 'receive', total: 100, transferred: 20, state: 'transferring', percent: 20 }], received: [] }
const completed = { transfers: [{ ...running.transfers[0], transferred: 100, state: 'completed', percent: 100, path: 'C:/received/archive.zip' }], received: [{ transferId: 't', path: 'C:/received/archive.zip', name: 'archive.zip', size: 100 }] }

describe('transfer panel snapshot ordering', () => {
  let push: (event: { payload: unknown }) => void
  beforeEach(() => {
    host.listen.mockReset()
    host.listen.mockImplementation(async (_name, callback) => { push = callback; return () => {} })
  })

  it('does not roll a completed transfer back when an old refresh arrives', async () => {
    const old = deferred<unknown>()
    const invoke = vi.fn(() => old.promise)
    const wrapper = mount(TransferPanel, { props: { invoke } })
    try {
      await flushPromises()
      expect(invoke).toHaveBeenCalledWith('p2p_status', undefined)
      push({ payload: completed })
      await flushPromises()
      expect(wrapper.find('[data-transfer-reveal="t"]').exists()).toBe(true)
      old.resolve(running)
      await flushPromises()
      expect(wrapper.find('[data-transfer-reveal="t"]').exists()).toBe(true)
      expect(wrapper.find('[data-transfer-cancel="t"]').exists()).toBe(false)
      expect(wrapper.find('[data-received-path="C:/received/archive.zip"]').exists()).toBe(true)
    } finally { wrapper.unmount() }
  })

  it('subscribes before the first fetch so completion cannot fall in the gap', async () => {
    const subscription = deferred<() => void>()
    host.listen.mockImplementation(() => subscription.promise)
    let state: unknown = running
    const invoke = vi.fn(async () => state)
    const wrapper = mount(TransferPanel, { props: { invoke } })
    try {
      await flushPromises()
      expect(host.listen).toHaveBeenCalledWith('p2p-state', expect.any(Function))
      expect(invoke).not.toHaveBeenCalled()
      state = completed
      subscription.resolve(() => {})
      await flushPromises()
      expect(wrapper.find('[data-transfer-reveal="t"]').exists()).toBe(true)
      expect(wrapper.find('[data-transfer-cancel="t"]').exists()).toBe(false)
    } finally { wrapper.unmount() }
  })

  it('loads initial state even if the host event bridge is unavailable', async () => {
    host.listen.mockRejectedValue(new Error('no event bridge'))
    const invoke = vi.fn(async () => completed)
    const wrapper = mount(TransferPanel, { props: { invoke } })
    try {
      await flushPromises()
      expect(wrapper.find('[data-transfer-reveal="t"]').exists()).toBe(true)
    } finally { wrapper.unmount() }
  })

  it('does not start a fetch after unmount while a subscription is pending', async () => {
    const subscription = deferred<() => void>()
    const off = vi.fn()
    host.listen.mockReturnValue(subscription.promise)
    const invoke = vi.fn(async () => completed)
    const wrapper = mount(TransferPanel, { props: { invoke } })
    await flushPromises()
    wrapper.unmount()
    subscription.resolve(off)
    await flushPromises()
    expect(off).toHaveBeenCalledTimes(1)
    expect(invoke).not.toHaveBeenCalled()
  })

  it('ignores an older failing fetch after a newer visibility refresh succeeds', async () => {
    const old = deferred<unknown>()
    const invoke = vi.fn().mockReturnValueOnce(old.promise).mockResolvedValueOnce(completed)
    const wrapper = mount(TransferPanel, { props: { invoke } })
    try {
      await flushPromises()
      document.dispatchEvent(new Event('visibilitychange'))
      await flushPromises()
      expect(invoke).toHaveBeenCalledTimes(2)
      old.reject(new Error('stale timeout'))
      await flushPromises()
      expect(wrapper.find('[data-transfer-reveal="t"]').exists()).toBe(true)
      expect(wrapper.text()).not.toContain('stale timeout')
    } finally { wrapper.unmount() }
  })
})
