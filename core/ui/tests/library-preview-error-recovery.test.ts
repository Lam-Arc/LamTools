// @vitest-environment jsdom
// (从库的真实页签验收，不把空字符串送给全机索引)。
import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import LibraryHomeView from '@/components/LibraryHomeView.vue'
import FluentFileIcon from '@/icons/FluentFileIcon.vue'
import { createLibraryActivity } from '@/helpers/localFileActivity'

const sample = { path: 'E:/Film/Sunday.EXE', name: 'Sunday.EXE', directory: 'E:/Film', extension: 'exe', kind: 'other', is_dir: false, size: 1200, modified_at: '2024-07-21' }
const roots = [
  { path: 'C:\\', name: 'C:', kind: 'drive', total_bytes: 102400, free_bytes: 24576 },
  { path: 'E:\\', name: 'E:', kind: 'drive' },
  { path: 'E:/Documents', name: '文档', kind: 'place' },
]
type Rpc = (method: string, args: Record<string, unknown>) => unknown
const browserWindows: Array<{ unmount(): void }> = []
const icon = 'iVBORw0KGgo='
async function openLibrary(custom?: Rpc) {
  const invoke = vi.fn(async () => ({ path: 'E:/Received', previous: ['E:/Old'], custom: true, available: true }))
  vi.stubGlobal('__TAURI_INTERNALS__', { invoke })
  const requestRpc = vi.fn(async (method: string, args: Record<string, unknown> = {}) => {
    const result = custom?.(method, args)
    if (result !== undefined) return await result as Record<string, unknown>
    if (method === 'libraryfs.roots') return { roots, default_project: 'C:/Sunday/Projects' }
    if (method === 'easynet.status') return { download_default: 'E:/EasyNet' }
    if (method === 'libraryfs.status') return { state: 'ready', available: true, indexed_items: 1241954 }
    if (method === 'libraryfs.browse') return { path: args.path, parent: '', entries: [sample] }
    if (method === 'libraryfs.search') return { items: [sample], total: 1 }
    if (method === 'libraryfs.preview') return { ...sample, text: 'never keep this text' }
    if (method === 'libraryfs.thumbs') return { items: [{ path: 'e:\\Film\\Sunday.EXE', mime: 'image/png', data: icon }] }
    return {}
  })
  const wrapper = mount(LibraryHomeView, {
    props: { client: { list: async () => [{ id: 'active', name: 'Current', workRoot: 'E:/Film' }] } as never, projectId: 'active', platform: 'desktop', requestRpc },
    global: { stubs: { MaterialsView: true, LibraryNotesView: true } },
  })
  browserWindows.push(wrapper)
  await wrapper.get('[data-library-section="local"]').trigger('click')
  await flushPromises()
  return { wrapper, invoke, requestRpc, calls: (method: string) => requestRpc.mock.calls.filter(([m]) => m === method) }
}
afterEach(() => {
  for (const w of browserWindows.splice(0)) w.unmount()
  localStorage.clear()
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

it('keeps home available when a recent file disappears and the host returns only an error', async () => {
  createLibraryActivity(localStorage).add(sample, 'preview')
  const { wrapper: w, calls } = await openLibrary(method => method === 'libraryfs.preview' ? { error: '文件暂不可用' } : undefined)
  await w.get('.lf-item').trigger('click')
  await flushPromises()
  expect(w.get('.lf-preview-title h3').text()).toBe(sample.name)
  expect(w.get('.lf-preview-body').text()).toContain('文件暂不可用')
  expect(w.get('[aria-label="用系统程序打开"]').attributes('disabled')).toBeDefined()
  await w.get('[aria-label="关闭预览"]').trigger('click')
  await flushPromises()
  expect(w.find('.lf-preview-body').exists()).toBe(false)
  expect(w.find('[data-library-section="local"]').exists()).toBe(true)
  expect(calls('libraryfs.open')).toHaveLength(0)
})

it('handles the actual partial missing-file payload returned by the Core', async () => {
  createLibraryActivity(localStorage).add(sample, 'preview')
  const { wrapper: w } = await openLibrary(method => method === 'libraryfs.preview'
    ? { path: sample.path, kind: 'missing', error: 'file no longer exists' } : undefined)
  await w.get('.lf-item').trigger('click')
  await flushPromises()
  expect(w.get('.lf-preview-title h3').text()).toBe(sample.name)
  expect(w.get('.lf-preview-body').text()).toContain('file no longer exists')
  expect(w.get('[aria-label="用系统程序打开"]').attributes('disabled')).toBeDefined()
})

it('preserves the system open fallback for a file whose preview format fails', async () => {
  createLibraryActivity(localStorage).add(sample, 'preview')
  const { wrapper: w } = await openLibrary(method => method === 'libraryfs.preview'
    ? { ...sample, error: 'preview unavailable' } : undefined)
  await w.get('.lf-item').trigger('click')
  await flushPromises()
  expect(w.get('.lf-preview-title h3').text()).toBe(sample.name)
  expect(w.get('.lf-preview-body').text()).toContain('preview unavailable')
  expect(w.get('[aria-label="用系统程序打开"]').attributes('disabled')).toBeUndefined()
})
