// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import LocalFilesView from '@/components/LocalFilesView.vue'

it('shows one connection failure and retries the original search and locations', async () => {
  let online = false
  const requestRpc = vi.fn(async (method: string, params?: Record<string, unknown>) => {
    if (!online) throw new Error('LamTools direct transport connection failed')
    if (method === 'libraryfs.status') return { state: 'ready', available: true }
    if (method === 'libraryfs.roots') return { roots: [{ path: 'E:\\', name: 'E:', kind: 'drive' }] }
    if (method === 'libraryfs.search' && params?.query === 'MMA') {
      return { items: [{ path: 'E:/MMA/MAA.exe', name: 'MAA.exe', kind: 'other' }], total: 1 }
    }
    return {}
  })
  const view = mount(LocalFilesView, { props: { requestRpc } })
  try {
    await flushPromises()
    const search = view.get('input[type="search"]')
    await search.setValue('MMA')
    await vi.waitFor(() => expect(requestRpc).toHaveBeenCalledWith('libraryfs.search', expect.objectContaining({ query: 'MMA' })))
    await flushPromises()
    expect(view.findAll('button').filter(button => button.text() === '重试')).toHaveLength(1)
    expect(view.text()).toContain('暂时无法连接 Sunday 本机服务')
    expect(view.text()).not.toContain('没有找到匹配的文件')
    expect(view.text()).not.toContain('0 个结果')
    online = true
    await view.get('.lf-banner button').trigger('click')
    await flushPromises()
    expect(view.get('[data-path="E:/MMA/MAA.exe"]').text()).toContain('MAA.exe')
    expect(view.text()).toContain('E:')
    expect(view.find('.lf-banner').exists()).toBe(false)
  } finally {
    view.unmount()
  }
})

// user:“把那些改动也全部处理了”+(文件头栏、多选及本地增强筛选在同一入口工作。)
it('shares the host toolbar with advanced filters and keeps multi-select out of preview', async () => {
  const tools = document.createElement('div')
  document.body.appendChild(tools)
  const requestRpc = vi.fn(async (method: string): Promise<Record<string, unknown>> => {
    if (method === 'libraryfs.status') return { state: 'ready', available: true }
    if (method === 'libraryfs.search') return {
      items: ['a', 'b'].map(name => ({ path: name + '.txt', name: name + '.txt', is_dir: false, size: 24, kind: 'document' })),
      total: 2,
    }
    return {}
  })
  const view = mount(LocalFilesView, { props: { requestRpc, toolsTarget: tools } })
  function click(selector: string) {
    const button = tools.querySelector<HTMLButtonElement>(selector)
    expect(button).not.toBeNull()
    button!.click()
  }
  try {
    await flushPromises()
    expect(tools.querySelector('[data-library-apply-filters]')).toBeNull()
    click('button[aria-label="筛选"]')
    await flushPromises()
    expect(tools.querySelector('[data-library-apply-filters]')).not.toBeNull()
    click('button[aria-label="筛选"]')
    await flushPromises()
    const box = tools.querySelector<HTMLInputElement>('input[type="search"]')!
    box.value = 'synthetic'
    box.dispatchEvent(new Event('input', { bubbles: true }))
    await vi.waitFor(() => expect(view.findAll('[data-path]')).toHaveLength(2))
    click('button[aria-label="多选"]')
    await flushPromises()
    for (const item of view.findAll('[data-path]')) await item.trigger('click')
    expect(tools.querySelector('.lf-selection')?.textContent).toContain('2')
    expect(view.findAll('[data-path][aria-pressed="true"]')).toHaveLength(2)
    expect(requestRpc.mock.calls.some(([method]) => method === 'libraryfs.preview')).toBe(false)
    expect(view.vm.handleBack()).toBe(true)
    await flushPromises()
    expect(tools.querySelector('input[type="search"]')).not.toBeNull()
  } finally { view.unmount(); tools.remove() }
})
