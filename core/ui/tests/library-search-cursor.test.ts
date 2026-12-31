// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import LocalFilesView from '@/components/LocalFilesView.vue'

// user:“优化现有的，但是不加新功能”+(请求参数可省略，分页断言仍核对每次传入的游标与偏移。)
const item = (name: string) => ({ path: 'E:/fixture/' + name, name, kind: 'document' })

it('keeps scanning the same result window, including empty chunks, without duplicating rows', async () => {
  const rpc = vi.fn(async (method: string, args: Record<string, unknown> = {}) => {
    if (method !== 'libraryfs.search') return {}
    if (!args.cursor) return { items: [item('first.txt')], has_more: true, scan_pending: true, cursor: 's1' }
    if (args.cursor === 's1') return { items: [], has_more: true, scan_pending: true, cursor: 's2' }
    return { items: [item('last.txt')], has_more: false, total: 2 }
  })
  const wrapper = mount(LocalFilesView, { props: { requestRpc: rpc } })
  try {
    await flushPromises()
    expect(wrapper.findAll('[data-path]').map(row => row.attributes('data-path')))
      .toEqual(['E:/fixture/first.txt', 'E:/fixture/last.txt'])
    const requests = rpc.mock.calls.filter(([method]) => method === 'libraryfs.search').map(([, args = {}]) => args)
    expect(requests.map(({ offset, limit, cursor }) => [offset, limit, cursor]))
      .toEqual([[0, 60, undefined], [1, 59, 's1'], [1, 59, 's2']])
    expect(requests.every(args => args.resumable === true)).toBe(true)
  } finally { wrapper.unmount() }
})

it('does not send another stale scan after switching from search into a smart collection', async () => {
  let release: ((value: Record<string, unknown>) => void) | undefined
  const rpc = vi.fn(async (method: string, args: Record<string, unknown> = {}) => {
    if (method === 'libraryfs.search') {
      return new Promise<Record<string, unknown>>(resolve => { release = resolve })
    }
    if (method === 'libraryfs.collection.list')
      return { collections: [{ name: '特定海报', collection_id: 'c1', kind: 'smart' }] }
    if (method === 'libraryfs.collection.items') {
      if (!args.cursor) return { items: [], has_more: true, scan_pending: true, cursor: 'coll1' }
      return { items: [item('collection.txt')], has_more: false, total: 1 }
    }
    return {}
  })
  const wrapper = mount(LocalFilesView, { props: { requestRpc: rpc } })
  try {
    await flushPromises()
    await wrapper.findAll('button').find(button => button.text().includes('特定海报'))!.trigger('click')
    await flushPromises()
    release?.({ items: [item('stale.txt')], scan_pending: true, cursor: 'stale', has_more: true })
    await flushPromises()
    expect(wrapper.findAll('[data-path]').map(row => row.attributes('data-path')))
      .toEqual(['E:/fixture/collection.txt'])
    expect(rpc.mock.calls.filter(([method]) => method === 'libraryfs.search')).toHaveLength(1)
    expect(rpc).toHaveBeenCalledWith('libraryfs.collection.items', expect.objectContaining({
      collection_id: 'c1', cursor: 'coll1', offset: 0, resumable: true,
    }))
  } finally { wrapper.unmount() }
})

it('restarts at offset zero rather than append stale rows when a cursor expires', async () => {
  let initial = true
  const rpc = vi.fn(async (method: string, args: Record<string, unknown> = {}) => {
    if (method !== 'libraryfs.search') return {}
    if (args.cursor) return { error: { code: 'invalid_search_cursor', message: 'expired' } }
    if (initial) {
      initial = false
      return { items: [item('old.txt')], cursor: 'old', scan_pending: true, has_more: true }
    }
    return { items: [item('fresh.txt')], total: 1 }
  })
  const wrapper = mount(LocalFilesView, { props: { requestRpc: rpc } })
  try {
    await flushPromises()
    expect(wrapper.findAll('[data-path]').map(row => row.attributes('data-path')))
      .toEqual(['E:/fixture/fresh.txt'])
    expect(rpc.mock.calls.filter(([method]) => method === 'libraryfs.search')
      .map(([, args]) => args?.offset)).toEqual([0, 1, 0])
  } finally { wrapper.unmount() }
})



it('stops after one restart if even the new scan loses its cursor', async () => {
  let starts = 0
  const rpc = vi.fn(async (method: string, args: Record<string, unknown> = {}) => {
    if (method !== 'libraryfs.search') return {}
    if (args.cursor) return { error: { code: 'invalid_search_cursor', message: 'expired' } }
    if (++starts > 2) return { items: [item('unexpected-third-search.txt')], total: 1 }
    return { items: [], cursor: 'cursor-' + starts, scan_pending: true, has_more: true }
  })
  const wrapper = mount(LocalFilesView, { props: { requestRpc: rpc } })
  try {
    await flushPromises()
    expect(rpc.mock.calls.filter(([method]) => method === 'libraryfs.search')).toHaveLength(4)
    expect(wrapper.findAll('[data-path]')).toHaveLength(0)
    expect(wrapper.text()).toContain('继续搜索失败')
  } finally { wrapper.unmount() }
})
