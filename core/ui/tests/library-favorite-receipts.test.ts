// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import LocalFilesView from '@/components/LocalFilesView.vue'

async function fixture(count: number, failAt?: number, nullReceipt = false) {
  const root = 'E:/fixture'
  const rows = Array.from({ length: count }, (_, i) => ({ path: `${root}/f${i + 1}.txt`, name: `f${i + 1}.txt`, size: 1, is_dir: false, kind: 'document' }))
  const saved = new Set<string>()
  const requests: string[] = []
  let failed = false
  // user:“不要改别人要实现的功能”+(模拟真实请求允许预览和收藏返回不同结构。)
  const requestRpc = vi.fn(async (method: string, params: Record<string, unknown> = {}): Promise<Record<string, unknown>> => {
    if (method === 'libraryfs.browse') {
      const offset = Number(params.offset ?? 0), limit = Number(params.limit ?? 200)
      return { path: root, entries: rows.slice(offset, offset + limit), total: count, truncated: offset + limit < count }
    }
    if (method === 'libraryfs.preview') return { path: params.path, name: String(params.path).split('/').at(-1), text: 'fixture', kind: 'document' }
    if (method === 'libraryfs.asset.update') {
      const path = String(params.path)
      requests.push(path)
      if (!failed && failAt === requests.length) {
        failed = true
        if (nullReceipt) return { asset: null }
        throw new Error('fixture transport failure')
      }
      saved.add(path)
      return { asset: { asset_id: path, favorite: true, tags: [] } }
    }
    if (method === 'libraryfs.status') return { available: true }
    return {}
  })
  const w = mount(LocalFilesView, { props: { requestRpc, projectRoot: root } })
  await flushPromises()
  const scroller = w.get('.lf-results').element as HTMLElement
  Object.defineProperty(scroller, 'clientHeight', { configurable: true, value: 12000 })
  Object.defineProperty(scroller, 'scrollHeight', { configurable: true, value: 12000 })
  await w.get(`[title="${root}"]`).trigger('click')
  await flushPromises()
  scroller.dispatchEvent(new Event('scroll'))
  await flushPromises()
  const selectAll = async () => {
    await w.get(`[data-path="${rows[0].path}"]`).trigger('click')
    if (count > 1) await w.get(`[data-path="${rows.at(-1)!.path}"]`).trigger('click', { shiftKey: true })
    await flushPromises()
  }
  const favorite = async () => { await w.get('button[aria-label="收藏"]').trigger('click'); await flushPromises() }
  return { w, rows, requestRpc, saved, requests, selectAll, favorite }
}

it('does not announce all 201 favorites when the existing bounded batch processed only 200', async () => {
  const f = await fixture(201)
  try {
    await f.selectAll()
    expect(f.w.get('.lf-selection').text()).toContain('201')
    await f.favorite()
    expect(f.saved.size).toBe(200)
    expect(f.w.get('.lf-message').text()).toContain('已收藏 200 项')
    expect(f.w.get('.lf-message').text()).toContain('1 项未处理')
    expect(f.w.get('.lf-message').text()).toContain('可继续收藏剩余选中项')
    expect(f.w.get('.lf-selection').text()).toContain('1')
    await f.favorite()
    expect(f.requests).toEqual(f.rows.map(row => row.path))
    expect(f.saved.size).toBe(201)
    expect(f.w.get('.lf-message').text()).toContain('已收藏 1 项')
  } finally { f.w.unmount() }
})

it.each([true, false])('keeps failed and untouched files selected, not already confirmed ones (null receipt=%s)', async nullReceipt => {
  const f = await fixture(3, 2, nullReceipt)
  try {
    await f.selectAll()
    await f.favorite()
    expect(f.saved.size).toBe(1)
    expect(f.w.get('.lf-message').text()).toContain('已收藏 1 项')
    expect(f.w.get('.lf-message').text()).toContain('1 项未确认')
    expect(f.w.get('.lf-message').text()).toContain('1 项未处理')
    expect(f.w.get('.lf-message').text()).toContain('可继续收藏剩余选中项')
    expect(f.w.get('.lf-selection').text()).toContain('2')
    await f.favorite()
    expect(f.requests).toEqual([f.rows[0].path, f.rows[1].path, f.rows[1].path, f.rows[2].path])
    expect(f.saved.size).toBe(3)
    expect(f.w.get('.lf-message').text()).toContain('已收藏 2 项')
  } finally { f.w.unmount() }
})

it('does not report a single preview favorite saved when the asset receipt is null', async () => {
  const f = await fixture(1, 1, true)
  try {
    await f.selectAll()
    await f.w.get('.lf-star').trigger('click')
    await flushPromises()
    expect(f.w.get('.lf-message').text()).toContain('保存失败')
    expect(f.w.get('.lf-star').attributes('aria-pressed')).toBe('false')
    await f.w.get('.lf-star').trigger('click')
    await flushPromises()
    expect(f.w.get('.lf-message').text()).toContain('资产信息已保存')
    expect(f.w.get('.lf-star').attributes('aria-pressed')).toBe('true')
  } finally { f.w.unmount() }
})

it('does not restart a favorite batch while the first write is pending', async () => {
  const f = await fixture(1)
  type Receipt = { asset: { asset_id: string; favorite: boolean } }
  let release!: (value: Receipt) => void
  try {
    // Open selection before intercepting the first mutation (preview also uses RPC).
    f.requestRpc.mockReset()
    f.requestRpc.mockImplementation(async (method: string) => {
      if (method === 'libraryfs.preview') return { path: f.rows[0].path, name: f.rows[0].name, text: 'fixture' }
      if (method === 'libraryfs.asset.update') return new Promise<Receipt>(resolve => { release = resolve })
      return {}
    })
    await f.selectAll()
    const button = f.w.get('button[aria-label="收藏"]')
    await button.trigger('click')
    expect(button.attributes('disabled')).toBeDefined()
    await button.trigger('click')
    expect(f.requestRpc.mock.calls.filter(([method]) => method === 'libraryfs.asset.update')).toHaveLength(1)
    release({ asset: { asset_id: 'confirmed', favorite: true } })
    await flushPromises()
    expect(f.w.get('.lf-message').text()).toContain('已收藏 1 项')
  } finally { f.w.unmount() }
})
