import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import LibraryNotesView from '@/components/LibraryNotesView.vue'
import { pickDirectory } from '@/split/native'

vi.mock('@/split/native', () => ({ pickDirectory: vi.fn() }))

const legacyKey = 'sunday.library.notes-directory'
const groupsKey = 'sunday.library.notes-directories'

afterEach(() => {
  localStorage.removeItem(legacyKey)
  localStorage.removeItem(groupsKey)
  vi.resetAllMocks()
})

it('adds a folder from the native picker and preserves existing groups across visits', async () => {
  localStorage.setItem(legacyKey, 'E:/原目录')
  vi.mocked(pickDirectory).mockResolvedValueOnce('E:\\新目录').mockResolvedValueOnce(null).mockResolvedValueOnce('e:/新目录/')
  // user:“优化现有的，但是不加新功能”+(与现有接口一致，允许请求不带参数。)
  const requestRpc = vi.fn(async (method: string, params: Record<string, unknown> = {}) => {
    if (method === 'libraryfs.notes.list') return {
      root: params.root, notes: [{ path: '清单.md', name: '清单' }], folders: [],
    }
    return { path: params.path, content: '# 清单', links: [], backlinks: [], graph: { edges: [] } }
  })
  const mountNotes = () => mount(LibraryNotesView, { props: { requestRpc } })
  const wrapper = mountNotes()
  const add = () => wrapper.get('button[aria-label="添加笔记文件夹"]').trigger('click')
  try {
    await flushPromises()
    expect(wrapper.get('[data-notes-library]').text()).toContain('原目录')
    await add()
    await flushPromises()
    expect(wrapper.findAll('[data-notes-library]')).toHaveLength(2)
    await add()
    await add()
    await flushPromises()
    expect(wrapper.findAll('[data-notes-library]')).toHaveLength(2)
    const original = wrapper.get('[data-notes-library="E:/原目录"]')
    const added = wrapper.findAll('[data-notes-library]').find(group => group.attributes('data-notes-library') === 'E:\\新目录')!
    await wrapper.get('input[type="search"]').setValue('清单')
    await vi.waitFor(() => {
      expect(requestRpc).toHaveBeenCalledWith('libraryfs.notes.list', { root: 'E:/原目录', query: '清单' })
      expect(requestRpc).toHaveBeenCalledWith('libraryfs.notes.list', { root: 'E:\\新目录', query: '清单' })
    })
    await wrapper.get('input[type="search"]').setValue('')
    await original.get('[data-library-note]').trigger('click')
    await flushPromises()
    await added.get('[data-library-note]').trigger('click')
    await flushPromises()
    expect(requestRpc).toHaveBeenLastCalledWith('libraryfs.notes.read', { root: 'E:\\新目录', path: '清单.md' })
    await wrapper.get('[data-note-back]').trigger('click')
    await flushPromises()
    expect(requestRpc).toHaveBeenLastCalledWith('libraryfs.notes.read', { root: 'E:/原目录', path: '清单.md' })
  } finally {
    wrapper.unmount()
  }
  const reopened = mountNotes()
  try {
    await flushPromises()
    expect(reopened.findAll('[data-notes-library]')).toHaveLength(2)
  } finally {
    reopened.unmount()
  }
})
