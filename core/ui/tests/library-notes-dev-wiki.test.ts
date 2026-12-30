import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import LibraryNotesView from '../src/components/LibraryNotesView.vue'

const directoryKey = 'sunday.library.notes-directory'
const demoRoot = 'E:/LamTools/.lam/Wiki 示例笔记'

afterEach(() => {
  vi.unstubAllEnvs()
  localStorage.removeItem(directoryKey)
})

function mountNotes() {
  vi.stubEnv('VITE_LIBRARY_WIKI_NOTES', demoRoot)
  const requestRpc = vi.fn(async (method: string, params?: Record<string, unknown>) => {
    if (method === 'libraryfs.notes.list') {
      return { root: params?.root, notes: [{ path: 'README.md', name: 'README' }, { path: 'articles/welcome.md', name: 'welcome' }] }
    }
    const content = params?.path === 'README.md' ? '# Sunday Wiki 目录\n\n[Sunday 是什么](articles/welcome.md)' : '# Sunday 是什么'
    return { path: params?.path, content, links: [], backlinks: [], graph: { edges: [] } }
  })
  const wrapper = mount(LibraryNotesView, { props: { requestRpc } })
  return { wrapper, requestRpc }
}

it('opens the Wiki test note on a fresh development profile', async () => {
  const { wrapper, requestRpc } = mountNotes()
  await flushPromises()
  expect(requestRpc).toHaveBeenCalledWith('libraryfs.notes.read', { root: demoRoot, path: 'README.md' })
  expect(wrapper.get('.notes-reader').text()).toContain('Sunday Wiki 目录')
  expect(localStorage.getItem(directoryKey)).toBeNull()
  await wrapper.get('.notes-reader a').trigger('click')
  await flushPromises()
  expect(requestRpc).toHaveBeenCalledWith('libraryfs.notes.read', { root: demoRoot, path: 'articles/welcome.md' })
  wrapper.unmount()
})

it('keeps a separately chosen notes directory', async () => {
  const customRoot = 'E:/自己的笔记'
  localStorage.setItem(directoryKey, customRoot)
  const { wrapper, requestRpc } = mountNotes()
  await flushPromises()
  expect(requestRpc.mock.calls).toEqual([['libraryfs.notes.list', { root: customRoot, query: '' }]])
  wrapper.unmount()
})
