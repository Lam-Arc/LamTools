import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import TransferView from '../../src/lamtools_core/plugins/bundled/network-exploration/ui/src/TransferView.vue'

// user:“重做这个界面 UI，完全重做”+(沙箱下载入口不依赖被禁止的原生form导航；鼠标和Enter使用同一RPC)。
it('starts through an explicit control and Enter without native form submission', async () => {
  const run = vi.fn().mockResolvedValue({ gid: 'one' })
  const session = { busy: '', state: { downloads: [], proxy: { running: false } }, tasks: [], run, loadTasks: vi.fn() }
  const wrapper = mount(TransferView, { props: { session } })
  try {
    const input = wrapper.get('input[name=url]')
    await input.trigger('keydown', { key: 'Enter' })
    expect(run).not.toHaveBeenCalled()
    await input.setValue('https://example.test/file.zip')
    await input.trigger('keydown', { key: 'Enter' })
    await flushPromises()
    expect(run).toHaveBeenCalledTimes(1)
    expect(run).toHaveBeenLastCalledWith('transfer.add', expect.objectContaining({ url: 'https://example.test/file.zip' }))
    await input.setValue('https://example.test/next.zip')
    const button = wrapper.get('.download-composer__line button')
    expect(button.attributes('type')).toBe('button')
    await button.trigger('click')
    await flushPromises()
    expect(run).toHaveBeenCalledTimes(2)
    expect((input.element as HTMLInputElement).value).toBe('')
    run.mockResolvedValueOnce({ cancelled: true })
    await input.setValue('https://example.test/keep.zip')
    await button.trigger('click')
    await flushPromises()
    expect((input.element as HTMLInputElement).value).toBe('https://example.test/keep.zip')
    expect(session.loadTasks).toHaveBeenCalledTimes(2)
  } finally { wrapper.unmount() }
})

// The persisted queue has two owners: aria2 needs to restore its native GID
// before resuming; pinned HTTP resumes directly through pinned_tasks::act.
it.each(['recoverable', 'paused'])('continues a %s pinned transfer without recovering unrelated aria2 tasks', async (status) => {
  const run = vi.fn(async (method: string) => method === 'transfer.recover' ? null : { result: { status: 'waiting' } })
  const session = { busy: '', state: { proxy: { running: false } }, tasks: [
    { gid: 'old-pinned', backend: 'pinned_http', filename: 'fixture.gguf', source: 'model', status, completedLength: '30', totalLength: '100' },
    { gid: 'broken-aria', filename: 'fixture.zip', status: 'recoverable' },
  ], run, loadTasks: vi.fn() }
  const w = mount(TransferView, { props: { session } })
  try {
    await w.get('[data-task="old-pinned"] [data-task-action="resume"]').trigger('click')
    await flushPromises()
    expect(run.mock.calls).toEqual([['transfer.action', { gid: 'old-pinned', action: 'resume' }]])
    expect(session.loadTasks).toHaveBeenCalledOnce()
  } finally { w.unmount() }
})

it.each([true, false])('restores an ordinary aria2 task before resuming, only on successful recovery (%s)', async (recovered) => {
  const run = vi.fn(async (method: string) => method === 'transfer.recover' ? (recovered ? { recovered: 1, paused: true } : null) : { result: 'aria' })
  const session = { busy: '', state: { proxy: { running: false } }, tasks: [
    { gid: 'aria', filename: 'fixture.zip', status: 'recoverable' },
  ], run, loadTasks: vi.fn() }
  const w = mount(TransferView, { props: { session } })
  try {
    await w.get('[data-task="aria"] [data-task-action="resume"]').trigger('click')
    await flushPromises()
    expect(run.mock.calls).toEqual(recovered
      ? [['transfer.recover', {}], ['transfer.action', { gid: 'aria', action: 'resume' }]]
      : [['transfer.recover', {}]])
    expect(session.loadTasks).toHaveBeenCalledTimes(recovered ? 1 : 0)
  } finally { w.unmount() }
})

it('retries a failed pinned resume on the same GID without re-adding the transfer', async () => {
  const run = vi.fn().mockResolvedValueOnce(null).mockResolvedValueOnce({ result: { status: 'waiting' } })
  const session = { busy: '', state: { proxy: { running: false } }, tasks: [
    { gid: 'pinned', backend: 'pinned_http', filename: 'fixture.bin', status: 'recoverable' },
  ], run, loadTasks: vi.fn() }
  const w = mount(TransferView, { props: { session } })
  try {
    const resume = w.get('[data-task="pinned"] [data-task-action="resume"]')
    await resume.trigger('click')
    await flushPromises()
    expect(resume.attributes('disabled')).toBeUndefined()
    await resume.trigger('click')
    await flushPromises()
    expect(run.mock.calls).toEqual(Array(2).fill(['transfer.action', { gid: 'pinned', action: 'resume' }]))
    expect(session.loadTasks).toHaveBeenCalledTimes(2)
  } finally { w.unmount() }
})
