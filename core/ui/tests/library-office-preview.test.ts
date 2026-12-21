import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import LocalFilesView from '@/components/LocalFilesView.vue'
import type { LamToolsTransport } from '@/transport'

it('previews a legacy Office document inline and only opens the original on request', async () => {
  const path = 'C:/资料/工作簿.xls'
  const item = { path, name: '工作簿.xls', kind: 'document', size: 72, is_dir: false }
  const rpc = vi.fn(async (method: string, _params?: Record<string, unknown>) => {
    if (method === 'libraryfs.stat') return { item }
    if (method === 'libraryfs.preview') return item
    if (method === 'libraryfs.office.preview') return { id: 'sample', size: 90 }
    return {}
  })
  const wrapper = mount(LocalFilesView, {
    props: { requestRpc: rpc, requestedFile: path, transport: {} as LamToolsTransport },
    global: { stubs: { PreviewPdfViewer: true } },
  })
  try {
    await flushPromises()
    await vi.waitFor(() => expect(wrapper.find('[data-library-office-pdf]').exists()).toBe(true))
    expect(rpc).toHaveBeenCalledWith('libraryfs.office.preview', { path })
    expect(wrapper.find('[data-library-office-pdf]').exists()).toBe(true)
    expect(rpc.mock.calls.some(([method]) => method === 'libraryfs.open')).toBe(false)
    await wrapper.get('[aria-label="编辑原文件"]').trigger('click')
    expect(rpc).toHaveBeenCalledWith('libraryfs.open', { path, editor: 'office' })
  } finally {
    wrapper.unmount()
  }
})
