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
    expect(run).toHaveBeenLastCalledWith('transfer.add', expect.objectContaining({ url: 'https://example.test/file.zip' }), '已开始下载')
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
