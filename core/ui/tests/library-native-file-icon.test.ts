// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import LocalFilesView from '@/components/LocalFilesView.vue'
import { createLibraryPreviewData } from '@/design-system/libraryPreviewData'

it('explains filtered searches and shows an executable’s icon in results and preview', async () => {
  const app = { path: 'E:/MMA/MAA.exe', name: 'MAA.exe', extension: 'exe', kind: 'other', is_dir: false, size: 360448 }
  const folder = { path: 'C:/Reports/AppCrash_MAA.exe', name: 'AppCrash_MAA.exe', kind: 'folder', is_dir: true }
  const requestRpc = vi.fn(async (method: string, params: Record<string, unknown> = {}) => {
    if (method === 'libraryfs.search') {
      return params.kinds instanceof Array && params.kinds.length ? { items: [folder], total: 1 } : { items: [folder, app], total: 2 }
    }
    if (method === 'libraryfs.preview') return params.path === folder.path ? folder : app
    if (method === 'libraryfs.thumbs') return { items: [{ path: app.path, mime: 'image/png', data: 'aWNvbg==' }] }
    return {}
  })
  const wrapper = mount(LocalFilesView, { props: { requestRpc } })
  try {
    await flushPromises()
    await wrapper.get(`[data-path="${app.path}"]`).trigger('click')
    await flushPromises()
    expect(wrapper.find('.lf-preview').exists()).toBe(true)
    await wrapper.get('button[aria-label="取消选择"]').trigger('click')
    await wrapper.get('input[type="search"]').setValue('MAA.exe')
    await wrapper.get('button[aria-label="筛选"]').trigger('click')
    await wrapper.findAll('button').find(button => button.text() === '文件夹')!.trigger('click')
    await flushPromises()
    expect(wrapper.find('.lf-preview').exists()).toBe(false)
    const summary = wrapper.get('.lf-result-summary')
    expect(summary.text()).toContain('文件夹')
    await summary.get('button').trigger('click')
    await flushPromises()
    expect(wrapper.find('.lf-preview').exists()).toBe(false)
    const row = wrapper.get(`[data-path="${app.path}"]`)
    await vi.waitFor(() => expect(row.get('img').attributes('src')).toBe('data:image/png;base64,aWNvbg=='))
    await row.trigger('click')
    await flushPromises()
    expect(wrapper.get('.lf-preview-head img').attributes('src')).toBe('data:image/png;base64,aWNvbg==')
  } finally {
    wrapper.unmount()
  }
})

it('offers a native icon example in the design gallery', async () => {
  const { localFilesRpc } = createLibraryPreviewData({ nativeIconSample: true })
  const path = 'C:/示例/Sunday.exe'
  const results = await localFilesRpc('libraryfs.search', { query: 'Sunday.exe' })
  expect(results.items).toEqual([expect.objectContaining({ path })])
  const icons = await localFilesRpc('libraryfs.thumbs', { paths: [path] })
  expect(icons.items).toEqual([expect.objectContaining({ path, mime: 'image/png', data: expect.stringMatching(/^iVBORw0KGgo/) })])
})
