// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import LocalFilesView from '@/components/LocalFilesView.vue'
import { fileLocationCrumbs, parentFileLocation } from '@/helpers/fileLocation'

it('browses all drives from the root and allows forward navigation', async () => {
  const drives = [{ path: 'C:\\', name: 'C:', kind: 'drive' }, { path: 'E:\\', name: 'E:', kind: 'drive' }]
  const requestRpc = vi.fn(async (method: string, params?: Record<string, unknown>) => {
    if (method === 'libraryfs.roots') return { roots: drives }
    if (method === 'libraryfs.browse') {
      if (!params?.path) return { path: '', parent: '', entries: [], roots: drives }
      return { path: params.path, parent: '', entries: [{ path: 'C:\\Windows', name: 'Windows', is_dir: true }] }
    }
    return {}
  })
  const wrapper = mount(LocalFilesView, { props: { requestRpc } })
  try {
    await flushPromises()
    await wrapper.findAll('button').find(button => button.attributes('title') === 'C:\\')!.trigger('click')
    await flushPromises()
    await wrapper.get('[aria-label="后退"]').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.lf-results [data-path]').map(row => row.attributes('data-path'))).toEqual(['C:\\', 'E:\\'])
    expect(wrapper.findAll('.lf-results .lucide-hard-drive')).toHaveLength(2)
    expect(wrapper.get('[aria-label="全部磁盘"]').attributes('aria-current')).toBe('location')
    expect(wrapper.findAll('.lf-rail-item.active')).toHaveLength(0)
    await wrapper.get('[aria-label="前进"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('.lf-results [data-path]').attributes('data-path')).toBe('C:\\Windows')
    await wrapper.get('[aria-label="上一级"]').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.lf-results [data-path]')).toHaveLength(2)
    await wrapper.get('.lf-results [data-path]').trigger('dblclick')
    await flushPromises()
    await wrapper.get('[aria-label="全部磁盘"]').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.lf-results [data-path]')).toHaveLength(2)
  } finally {
    wrapper.unmount()
  }
})

it('preserves a UNC share root when clicking breadcrumbs', async () => {
  const share = '\\\\server\\share\\'
  const nested = share + 'team\\docs'
  const requestRpc = vi.fn(async (method: string, params?: Record<string, unknown>) => {
    if (method === 'libraryfs.roots') return { roots: [{ path: nested, name: '测试共享', kind: 'place' }] }
    if (method === 'libraryfs.browse') return { path: params?.path, parent: share, entries: [] }
    return {}
  })
  const wrapper = mount(LocalFilesView, { props: { requestRpc } })
  try {
    await flushPromises()
    await wrapper.findAll('button').find(button => button.text().includes('测试共享'))!.trigger('click')
    await flushPromises()
    const trail = wrapper.get('.lf-crumbs')
    expect(trail.findAll('.lf-crumb').map(crumb => crumb.text())).toEqual(['\\\\server\\share', 'team', 'docs'])
    expect(trail.get('[aria-current="location"]').element.tagName).toBe('SPAN')
    await trail.get('button').trigger('click')
    expect(requestRpc).toHaveBeenCalledWith('libraryfs.browse', expect.objectContaining({ path: share }))
  } finally {
    wrapper.unmount()
  }
})

it('uses a whole share or disk as the first path segment in the folder picker', () => {
  expect(parentFileLocation('C:/file.txt')).toBe('C:\\')
  expect(parentFileLocation('\\\\server\\share\\docs')).toBe('\\\\server\\share\\')
  expect(parentFileLocation('\\\\server\\share\\')).toBe('')
  expect(fileLocationCrumbs('\\\\?\\UNC\\server\\share\\docs')[0].path).toBe('\\\\?\\UNC\\server\\share\\')
})
