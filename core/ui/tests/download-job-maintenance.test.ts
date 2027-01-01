import { flushPromises, mount } from '@vue/test-utils'
import { h } from 'vue'
import { afterEach, expect, it, onTestFinished, vi } from 'vitest'
import TransferView from '../../src/lamtools_core/plugins/bundled/network-exploration/ui/src/TransferView.vue'
import { useNetwork } from '../../src/lamtools_core/plugins/bundled/network-exploration/ui/src/session.mjs'
import { createNetworkStore } from '../../src/lamtools_core/plugins/bundled/network-exploration/ui/store.mjs'

function snapshot(status: string, length = '30') {
  return { downloads: [{ gid: 'fixture', filename: 'example.bin', status, completedLength: length,
    totalLength: '100', canRetry: status === 'error' }] }
}

afterEach(() => vi.useRealTimers())

// user:“优化现有的，但是不加新功能”+(旧轮询不能冲掉操作回执，也不能让同一任务重复执行。)
it.each([
  ['active', 'pause', 'paused'],
  ['paused', 'resume', 'active'],
  ['active', 'cancel', 'removed'],
  ['error', 'retry', 'waiting'],
])('refreshes %s after %s even when a poll is pending', async (before, action, after) => {
  vi.useFakeTimers()
  const old = Promise.withResolvers<ReturnType<typeof snapshot>>()
  const status = vi.fn().mockResolvedValueOnce(snapshot(before)).mockReturnValueOnce(old.promise)
    .mockResolvedValue(snapshot(after, '35'))
  const mutate = vi.fn().mockResolvedValue({ result: 'fixture' })
  const rpc = async (method: string, options: unknown) => {
    if (method === 'easynet.status') return status()
    if (method === 'easynet.transfer.action') return mutate(options)
    return {}
  }
  const page = mount({
    setup() {
      const session = useNetwork({ rpc, pageId: 'transfer' })
      return () => h(TransferView, { session, focus: { gid: 'fixture' } })
    },
  })
  onTestFinished(() => page.unmount())
  await flushPromises()
  await vi.advanceTimersByTimeAsync(5000)
  expect(status).toHaveBeenCalledTimes(2)
  await page.get('[data-task-action="' + action + '"]').trigger('click')
  await flushPromises()
  expect(mutate).toHaveBeenCalledExactlyOnceWith({ gid: 'fixture', action })
  old.resolve(snapshot(before))
  await flushPromises()
  const task = page.get('[data-task="fixture"]')
  expect(task.attributes('data-stage')).toBe(after)
  expect(task.text()).toContain('35 B')
  expect(mutate).toHaveBeenCalledTimes(1)
})

it('coalesces overlapping refreshes and settles each caller only after fresh data is visible', async () => {
  vi.useFakeTimers()
  const store = createNetworkStore()
  const old = Promise.withResolvers<unknown>()
  const latest = Promise.withResolvers<unknown>()
  const rpc = vi.fn().mockReturnValueOnce(old.promise).mockReturnValueOnce(latest.promise)
  const update = vi.fn()
  const stop = store.subscribe({ rpc, update, visible: () => true })
  const stopOther = store.subscribe({ rpc, update: vi.fn(), visible: () => true })
  const done = vi.fn()
  const requests = [store.refresh().then(done), store.refresh().then(done)]
  expect(rpc).toHaveBeenCalledTimes(1)
  old.reject(new Error('outdated'))
  await flushPromises()
  expect(update).toHaveBeenCalledTimes(1)
  expect(done).not.toHaveBeenCalled()
  expect(rpc).toHaveBeenCalledTimes(2)
  latest.resolve(snapshot('paused'))
  await Promise.all(requests)
  expect(done).toHaveBeenCalledTimes(2)
  expect(update).toHaveBeenLastCalledWith(snapshot('paused'), '')
  stop()
  stopOther()
  await vi.advanceTimersByTimeAsync(10000)
  expect(rpc).toHaveBeenCalledTimes(2)
})

it.each([false, true])('detaches an abandoned request when the next panel is already open: %s', async alreadyOpen => {
  vi.useFakeTimers()
  const store = createNetworkStore()
  const old = Promise.withResolvers<unknown>()
  const stop = store.subscribe({ rpc: () => old.promise, update: vi.fn(), visible: () => true })
  const rpc = vi.fn().mockResolvedValue(snapshot('paused'))
  if (!alreadyOpen) stop()
  const next = store.subscribe({ rpc, update: vi.fn(), visible: () => true })
  const done = vi.fn()
  if (alreadyOpen) void store.refresh().then(done)
  if (alreadyOpen) stop()
  await flushPromises()
  expect(store.state).toEqual(snapshot('paused'))
  if (alreadyOpen) expect(done).toHaveBeenCalledTimes(1)
  old.resolve(snapshot('active'))
  await flushPromises()
  expect(store.state).toEqual(snapshot('paused'))
  expect(rpc).toHaveBeenCalledTimes(1)
  next()
})

it('retains the last confirmed bytes on failure and clears the error after a successful retry', async () => {
  vi.useFakeTimers()
  const store = createNetworkStore()
  const rpc = vi.fn().mockResolvedValueOnce(snapshot('active', '42'))
    .mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce(snapshot('paused', '43'))
  const update = vi.fn()
  const stop = store.subscribe({ rpc, update, visible: () => true })
  await flushPromises()
  await store.refresh()
  expect(update).toHaveBeenLastCalledWith(snapshot('active', '42'), 'offline')
  await store.refresh()
  expect(update).toHaveBeenLastCalledWith(snapshot('paused', '43'), '')
  stop()
})

it('does not poll while hidden or leak late errors after abort', async () => {
  vi.useFakeTimers()
  const store = createNetworkStore()
  const controller = new AbortController()
  let visible = false
  const pending = Promise.withResolvers<unknown>()
  const rpc = vi.fn().mockReturnValueOnce(pending.promise)
  const update = vi.fn()
  store.subscribe({ rpc, update, visible: () => visible, signal: controller.signal })
  await vi.advanceTimersByTimeAsync(15000)
  expect(rpc).not.toHaveBeenCalled()
  visible = true
  store.visibilityChanged()
  expect(rpc).toHaveBeenCalledTimes(1)
  controller.abort()
  pending.reject(new Error('closed'))
  await vi.advanceTimersByTimeAsync(15000)
  expect(rpc).toHaveBeenCalledTimes(1)
  expect(update).toHaveBeenCalledTimes(1)
})
