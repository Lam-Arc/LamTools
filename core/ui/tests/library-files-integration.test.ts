// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import LibraryHomeView from '@/components/LibraryHomeView.vue'
import { homeQuickActionIds } from '@/split/browserHome'

it('opens the current project from the local file sidebar without relying on an active session', async () => {
  const openProjectFile = vi.fn()
  const projectRoot = 'E:/Sample'
  const file = { path: 'e:\\sample\\notes\\readme.txt', name: 'readme.txt', size: 12 }
  const requestRpc = vi.fn(async (method: string) => {
    if (method === 'libraryfs.roots') return { roots: [{ path: 'e:\\sample\\', name: '已有位置', kind: 'place' }] }
    if (method === 'libraryfs.browse') return { path: 'e:\\sample', entries: [file] }
    if (method === 'libraryfs.preview') return { ...file, text: 'Sample', text_editable: true }
    return {}
  })
  const wrapper = mount(LibraryHomeView, {
    props: { client: { list: async () => [{ id: 'sample', name: '示例项目', workRoot: projectRoot }] } as never, projectId: 'sample', platform: 'desktop', requestRpc, openProjectFile },
    global: { stubs: { MaterialsView: true } },
  })
  try {
    expect(wrapper.find('[data-library-materials]').exists()).toBe(true)
    expect(wrapper.find('[data-library-section="files"]').exists()).toBe(false)
    await wrapper.get('[data-library-section="local"]').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.lf-rail-item').some(item => item.text() === '已有位置')).toBe(false)
    await wrapper.get(`[title="${projectRoot}"]`).trigger('click')
    await flushPromises()
    expect(requestRpc).toHaveBeenCalledWith('libraryfs.browse', expect.objectContaining({ path: projectRoot }))
    expect(wrapper.get(`[title="${projectRoot}"]`).attributes('aria-current')).toBe('location')
    await wrapper.get('[data-path]').trigger('click')
    await flushPromises()
    await wrapper.get('[aria-label="编辑文件"]').trigger('click')
    expect(openProjectFile).toHaveBeenCalledWith(file.path, { workRoot: projectRoot, projectId: 'sample' })
  } finally { wrapper.unmount() }
})

it('offers one resource entry on the browser home', () => {
  expect(homeQuickActionIds({ hasController: true, hasPane: true })).toEqual(['web', 'media'])
})
