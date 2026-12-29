// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import LocalFilesView from '@/components/LocalFilesView.vue'
import { createLibraryPreviewData } from '@/design-system/libraryPreviewData'

it('keeps offline assets available for relinking without acting on the file at the old path', async () => {
  const path = 'E:/photos/poster.png'
  const requestRpc = vi.fn(async (method: string) => {
    if (method === 'libraryfs.asset.list') {
      return { assets: [{ path, name: 'poster.png', missing: true, asset_id: 'original', rating: 5 }] }
    }
    return {}
  })
  const wrapper = mount(LocalFilesView, { props: { requestRpc } })
  try {
    const assets = wrapper.findAll('button').find(button => button.text().includes('全部资产'))!
    await assets.trigger('click')
    await flushPromises()
    const item = wrapper.get('[data-path]')
    await item.trigger('click')
    await item.trigger('dblclick')
    await item.trigger('keydown', { key: ' ' })
    expect(wrapper.find('[aria-label="批量操作"]').exists()).toBe(false)
    expect(wrapper.get('button[title="用系统程序打开"]').attributes('disabled')).toBeDefined()
    expect(wrapper.text()).toContain('重新关联')
    expect(requestRpc.mock.calls.map(([method]) => method)).not.toContain('libraryfs.preview')
    expect(requestRpc.mock.calls.map(([method]) => method)).not.toContain('libraryfs.open')
    expect(requestRpc.mock.calls.map(([method]) => method)).not.toContain('libraryfs.thumbs')
    const forget = wrapper.findAll('button').find(button => button.text().includes('从资产管理中移除'))!
    await forget.trigger('click')
    expect(requestRpc).toHaveBeenCalledWith('libraryfs.asset.forget', { asset_ids: ['original'] })
  } finally {
    wrapper.unmount()
  }
})

it('drops a preview when the returned file belongs to a different asset', async () => {
  const path = 'E:/photos/poster.txt'
  const requestRpc = vi.fn(async (method: string) => {
    switch (method) {
      case 'libraryfs.asset.list':
        return { assets: [{ path, name: 'poster.txt', asset_id: 'original' }] }
      case 'libraryfs.preview':
        return { path, kind: 'document', text: 'replacement file', asset: { asset_id: 'replacement' } }
      default:
        return {}
    }
  })
  const wrapper = mount(LocalFilesView, { props: { requestRpc } })
  try {
    const assets = wrapper.findAll('button').find(button => button.text().includes('全部资产'))!
    await assets.trigger('click')
    await flushPromises()
    await wrapper.get('[data-path]').trigger('dblclick')
    await flushPromises()
    expect(wrapper.text()).toContain('资产对应的文件暂不可用')
    expect(wrapper.text()).not.toContain('replacement file')
    expect(requestRpc.mock.calls.map(([method]) => method)).not.toContain('libraryfs.open')
  } finally {
    wrapper.unmount()
  }
})

it('demonstrates the offline asset in the gallery without touching disk', async () => {
  const { localFilesRpc } = createLibraryPreviewData()
  const list = await localFilesRpc('libraryfs.asset.list')
  expect(list.assets).toEqual([expect.objectContaining({ missing: true, rating: 5 })])
  await localFilesRpc('libraryfs.asset.forget')
  expect((await localFilesRpc('libraryfs.asset.list')).assets).toEqual(list.assets)
  await localFilesRpc('libraryfs.asset.forget',{asset_ids:['gallery-offline']})
  expect((await localFilesRpc('libraryfs.asset.list')).assets).toEqual([])
})
