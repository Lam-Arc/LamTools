// @vitest-environment jsdom
// user:“这个everything依赖，你重做一下，让它更稳定一些”+(引擎不可用不是服务断线。)
import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import LocalFilesView from '@/components/LocalFilesView.vue'

it('does not ask for a download, reports limited coverage and clears it on recovery', async () => {
  const requestRpc = vi.fn(async (method: string, params?: Record<string, unknown>) => {
    if (method === 'libraryfs.status') return { state: 'missing_cli', can_install: true, message: '缺少 ES' }
    if (method === 'libraryfs.search') return params?.query
      ? { source: 'everything', items: [{ name: 'demo.txt', path: 'E:/sample/demo.txt' }], total: 1 }
      : { source: 'local', items: [], total: null, total_exact: false, search_notice: '仅搜索了部分位置' }
    return {}
  })
  const view = mount(LocalFilesView, { props: { requestRpc } })
  try {
    await flushPromises()
    expect(view.text()).toContain('仅搜索了部分位置')
    expect(view.text()).not.toMatch(/没有找到匹配|下载查询工具|重试|缺少 ES|0 个结果/)
    expect(view.find('.lf-error').exists()).toBe(false)
    const field = view.get('input[type="search"]')
    await field.setValue('demo')
    await field.trigger('keydown.enter')
    await flushPromises()
    expect(view.text()).toContain('demo.txt')
    expect(view.text()).not.toContain('仅搜索了部分位置')
    expect(view.text()).toContain('Everything 索引可用')
  } finally { view.unmount() }
})

it('retires a stale result before debounce and sends an explicit cancellation', async () => {
  let release: ((value: Record<string, unknown>) => void) | undefined
  const requestRpc = vi.fn(async (method: string, params?: Record<string, unknown>) => {
    if (method === 'libraryfs.search') return new Promise<Record<string, unknown>>(resolve => { release = resolve })
    return {}
  })
  const view = mount(LocalFilesView, { props: { requestRpc } })
  try {
    await flushPromises()
    const id = requestRpc.mock.calls.find(([method]) => method === 'libraryfs.search')![1]?.search_id
    expect(id).toBeTruthy()
    await view.get('input[type="search"]').setValue('new')
    expect(requestRpc).toHaveBeenCalledWith('libraryfs.search.cancel', { search_id: id })
    release?.({ items: [{ name: 'stale.txt', path: 'E:/stale.txt' }], total: 1 })
    await flushPromises()
    expect(view.text()).not.toContain('stale.txt')
  } finally { view.unmount() }
})

it('a manual stop cannot leave results from the previous query visible', async () => {
  let release: ((value: Record<string, unknown>) => void) | undefined
  const requestRpc = vi.fn(async (method: string, params?: Record<string, unknown>) => {
    if (method !== 'libraryfs.search') return {}
    if (params?.query) return new Promise<Record<string, unknown>>(resolve => { release = resolve })
    return { items: [{ name: 'old.txt', path: 'E:/old.txt' }], total: 1 }
  })
  const view = mount(LocalFilesView, { props: { requestRpc } })
  try {
    await flushPromises()
    expect(view.text()).toContain('old.txt')
    const field = view.get('input[type="search"]')
    await field.setValue('new')
    await field.trigger('keydown.enter')
    await flushPromises()
    await view.findAll('button').find(b => b.text() === '停止搜索')!.trigger('click')
    release?.({ items: [{ name: 'new.txt', path: 'E:/new.txt' }], total: 1 })
    await flushPromises()
    expect(view.text()).toContain('已停止搜索')
    expect(view.text()).not.toMatch(/old.txt|new.txt|个结果|没有匹配/)
  } finally { view.unmount() }
})
