import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import LocalFilesView from '../src/components/LocalFilesView.vue'
import UiSelect from '../src/components/UiSelect.vue'

type Params = Record<string, any>
const rows = Array.from({ length: 67 }, (_, i) => {
  const label = String(i).padStart(2, '0')
  return { path: 'C:/synthetic/f' + label + '.txt', name: 'f' + label + '.txt',
    asset_id: 'asset-' + label, kind: 'document', extension: 'txt', tags: i === 0 ? ['other'] : ['sample'],
    mtime_ns: (i + 1) * 1000, updated: i + 1, favorite: true, rating: 5 }
})

function view(withCursor = false) {
  let holdAppend = false
  let finishAppend: (() => void) | undefined
  const calls: Array<{ method: string; params: Params }> = []
  const requestRpc = vi.fn(async (method: string, params: Params = {}) => {
    calls.push({ method, params })
    if (method === 'libraryfs.asset.list' || method === 'libraryfs.search') {
      const list = rows.filter(row => (!params.query || row.name.includes(params.query)) &&
        (!params.tags || (params.tags as string[]).every(tag => row.tags.includes(tag))) &&
        (!params.kinds?.length || params.kinds.includes(row.kind)))
      list.sort((a, b) => params.sort === 'name' ? a.name.localeCompare(b.name) : b.updated - a.updated)
      const offset = Number(params.offset ?? 0)
      const cursorMode = withCursor && method === 'libraryfs.asset.list'
      const page = list.slice(offset, offset + (cursorMode ? 2 : Number(params.limit ?? 200)))
      const envelope = { total: list.length, [method.endsWith('asset.list') ? 'assets' : 'items']: page,
        has_more: cursorMode ? offset === 0 : offset + page.length < list.length,
        ...(cursorMode && offset === 0 ? { cursor: 'synthetic-opaque-page' } : {}),
      }
      if (holdAppend && offset > 0) {
        await new Promise<void>(resolve => { finishAppend = resolve })
      }
      return envelope
    }
    return {}
  })
  const wrapper = mount(LocalFilesView, { props: { requestRpc } })
  const scroller = wrapper.get('.lf-results').element as HTMLElement
  Object.defineProperty(scroller, 'clientHeight', { configurable: true, value: 5000 })
  Object.defineProperty(scroller, 'scrollHeight', { configurable: true, value: 5000 })
  async function showFilter() {
    if (!wrapper.find('.lf-sort').exists()) await wrapper.get('[aria-label="筛选"]').trigger('click')
  }
  function sortUi() { return wrapper.getComponent<typeof UiSelect>('.lf-sort') }
  async function order(value: string) {
    await showFilter()
    const optionLabel = sortUi().props('options').find(option => option.value === value)?.label
    expect(optionLabel).toBeTruthy()
    await sortUi().get('.ui-select-trigger').trigger('click')
    await flushPromises()
    const button = [...document.querySelectorAll<HTMLButtonElement>('.ui-select-menu:not([inert]) .ui-select-option')].find(option => option.textContent?.trim() === optionLabel)
    expect(button).toBeTruthy()
    button!.dispatchEvent(new Event('pointerdown', { bubbles: true }))
    button!.click()
    await flushPromises()
    // Clicking a portalled option must not dismiss the filter panel before it is selected.
    expect(wrapper.find('.lf-sort').exists()).toBe(true)
    await wrapper.get('[aria-label="筛选"]').trigger('click')
  }
  async function shelf() {
    await wrapper.findAll('.lf-rail-item').find(button => button.text().includes('全部资产'))!.trigger('click')
    await flushPromises()
  }
  const callsOn = () => calls.filter(({ method }) => method === 'libraryfs.asset.list' || method === 'libraryfs.search')
  const paths = () => wrapper.findAll('.lf-results [data-path]').map(node => node.attributes('data-path'))
  async function scroll() {
    scroller.scrollTop = 0
    scroller.dispatchEvent(new Event('scroll'))
    await flushPromises()
  }
  return { wrapper, callsOn, sortUi, showFilter, order, shelf, paths, scroll, hold: () => { holdAppend = true }, late: () => finishAppend?.() }
}

describe('all assets apply one ordering/filter across pages', () => {
  it('keeps filtering and the selected sort across the 60-row boundary, without re-querying after has_more is false', async () => {
    const s = view()
    try {
      await flushPromises()
      await s.shelf()
      await s.order('name')
      await s.wrapper.get('[aria-label="筛选"]').trigger('click')
      await s.wrapper.get('[data-library-filter-tags]').setValue('sample')
      await s.wrapper.get('[data-library-apply-filters]').trigger('submit')
      await flushPromises()
      // Editing the next filter draft is not a new search until it is applied.
      await s.showFilter()
      await s.wrapper.get('[data-library-filter-tags]').setValue('not yet applied')
      await s.scroll()

      const lastTwo = s.callsOn().slice(-2)
      expect(lastTwo.map(x => x.method)).toEqual(['libraryfs.asset.list', 'libraryfs.asset.list'])
      expect(lastTwo.map(x => x.params)).toMatchObject([
        { sort: 'name', tags: ['sample'], offset: 0, limit: 60 },
        { sort: 'name', tags: ['sample'], offset: 60, limit: 60 },
      ])
      expect(s.paths()).toEqual(rows.slice(1).map(row => row.path))
      const count = s.callsOn().length
      await s.scroll()
      expect(s.callsOn()).toHaveLength(count)
    } finally { s.wrapper.unmount() }
  })

  it('shows a supported asset preference without overwriting ordinary-file creation sorting or pinned defaults', async () => {
    const s = view()
    try {
      await flushPromises()
      await s.order('date_created')
      expect(s.callsOn().at(-1)).toMatchObject({ method: 'libraryfs.search', params: { sort: 'date_created' } })
      await s.shelf()
      await s.showFilter()

      expect(s.sortUi().props('options').map(x => x.value)).not.toContain('date_created')
      expect(s.sortUi().props('modelValue')).toBe('recent')
      expect(s.callsOn().at(-1)).toMatchObject({ method: 'libraryfs.asset.list', params: { sort: 'recent' } })
      await s.wrapper.findAll('.lf-rail-item').find(button => button.text().includes('收藏'))!.trigger('click')
      await flushPromises()
      expect(s.callsOn().at(-1)).toMatchObject({ method: 'libraryfs.asset.list', params: { sort: 'recent', favorite_only: true } })
      await s.showFilter()
      expect(s.sortUi().props('options').map(x => x.value)).toContain('date_created')
      expect(s.sortUi().props('modelValue')).toBe('date_created')
    } finally { s.wrapper.unmount() }
  })

  it('forwards a real continuation token unchanged and trusts its explicit has_more=false', async () => {
    const s = view(true)
    try {
      await flushPromises()
      await s.shelf()
      await s.scroll()
      const following = s.callsOn().at(-1)
      expect(following).toMatchObject({
        method: 'libraryfs.asset.list', params: { sort: 'recent', cursor: 'synthetic-opaque-page', offset: 2 },
      })
      expect(s.paths()).toEqual(rows.slice().reverse().slice(0, 4).map(row => row.path))
      const count = s.callsOn().length
      await s.scroll()
      expect(s.callsOn()).toHaveLength(count)
    } finally { s.wrapper.unmount() }
  })

  it('drops a late page when the sort is changed while it is in flight', async () => {
    const s = view()
    try {
      await flushPromises()
      await s.shelf()
      await s.order('name')
      s.hold()
      await s.scroll()
      expect(s.callsOn().at(-1)?.params.offset).toBe(60)
      await s.order('date_modified')
      const fresh = s.callsOn().at(-1)
      expect(fresh).toMatchObject({ method: 'libraryfs.asset.list', params: { sort: 'date_modified', descending: true, offset: 0 } })
      s.late()
      await flushPromises()
      expect(s.paths()).toEqual(rows.slice().reverse().slice(0, 60).map(row => row.path))
    } finally { s.late(); s.wrapper.unmount() }
  })

  it('retires the old page during the query debounce and keeps the query in the all-assets view', async () => {
    const s = view()
    try {
      await flushPromises()
      await s.shelf()
      await s.order('name')
      s.hold()
      await s.scroll()
      expect(s.callsOn().at(-1)?.params.offset).toBe(60)
      await s.wrapper.get('input[type="search"]').setValue('f66')
      s.late()
      await flushPromises()
      expect(s.paths()).toEqual(rows.slice(0, 60).map(row => row.path))
      await vi.waitFor(() => {
        expect(s.callsOn().at(-1)).toMatchObject({
          method: 'libraryfs.asset.list', params: { sort: 'name', query: 'f66', offset: 0 },
        })
        expect(s.paths()).toEqual([rows[66].path])
      }, { timeout: 800 })
    } finally { s.late(); s.wrapper.unmount() }
  })
})
