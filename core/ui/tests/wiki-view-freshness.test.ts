import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import WikiView from '../src/components/WikiView.vue'

const A = 'articles/guide'
const B = 'articles/reference'
const articles = [
  { slug: A, title: 'Guide', section: 'articles', summary: 'Synthetic guide', size: 1 },
  { slug: B, title: 'Reference', section: 'articles', summary: 'Synthetic reference', size: 1 },
]
const navigation = { index: 'README', groups: [{ id: 'sample', title: 'Examples', articles: [A, B] }] }
type Reply = { slug: string; resolve: (data: Record<string, unknown>) => void; reject: (cause: Error) => void }

function makeView(onHeading?: (payload: { title: string; subtitle: string }) => void) {
  const pending: Reply[] = []
  const rpc = vi.fn((method: string, params?: Record<string, unknown>) => {
    if (method === 'library.wiki.list') return Promise.resolve({ articles, navigation })
    if (method !== 'library.wiki.read') throw new Error('Unexpected synthetic RPC: ' + method)
    return new Promise<Record<string, unknown>>((resolve, reject) => {
      pending.push({ slug: String(params?.slug), resolve, reject })
    })
  })
  const wrapper = mount(WikiView, { props: { requestRpc: rpc, onHeading } })
  const scroller = wrapper.get('[data-wiki-scroll]').element as HTMLElement
  const article = () => wrapper.get('[data-wiki-article]')
  const nav = (slug: string) => wrapper.get('[data-wiki-article-item="' + slug + '"]')
  function take(slug: string) {
    const i = pending.findIndex(read => read.slug === slug)
    expect(i, slug).toBeGreaterThanOrEqual(0)
    return pending.splice(i, 1)[0]
  }
  async function ready() {
    await flushPromises()
    take('README').resolve({ title: 'Wiki test', content: '# Welcome\n\n[Guide details](articles/guide.md#details)' })
    await flushPromises()
  }
  return { wrapper, scroller, article, nav, take, ready, rpc }
}

describe('WikiView article freshness', () => {
  it('keeps the second visit to the same article at the new reading position when the old success arrives', async () => {
    const s = makeView()
    try {
      await s.ready()
      await s.nav(A).trigger('click')
      const early = s.take(A)
      await s.nav(B).trigger('click')
      const skipped = s.take(B)
      await s.wrapper.get('[data-wiki-back]').trigger('click')
      const current = s.take(A)

      skipped.resolve({ title: 'Reference', content: '# Not the active article' })
      current.resolve({ title: 'Guide current', content: '# Guide\n\n## Current section\n\nSecond visit.' })
      await flushPromises()
      expect(s.article().text()).toContain('Second visit.')
      expect(s.scroller.scrollTop).toBe(0)
      s.scroller.scrollTop = 387

      early.resolve({ title: 'Guide previous', content: '# Guide\n\n## Old section\n\nFirst visit.' })
      await flushPromises()
      expect(s.scroller.scrollTop).toBe(387)
      expect(s.article().text()).toContain('Second visit.')
      expect(s.wrapper.get('[data-wiki-active-title]').text()).toBe('Guide current')
      expect(s.wrapper.findAll('[data-wiki-toc-item]').map(item => item.text())).toEqual(['Current section'])
    } finally { s.wrapper.unmount() }
  })

  it('ignores a same-article old rejection during a revisit without hiding a real current error or retry', async () => {
    const s = makeView()
    try {
      await s.ready()
      await s.nav(A).trigger('click')
      const early = s.take(A)
      await s.nav(B).trigger('click')
      const skipped = s.take(B)
      await s.wrapper.get('[data-wiki-back]').trigger('click')
      const current = s.take(A)
      early.reject(new Error('Synthetic earlier request failed'))
      skipped.reject(new Error('Synthetic other page failed'))
      await flushPromises()

      expect(s.article().text()).toContain('读取中')
      expect(s.wrapper.find('[data-wiki-error]').exists()).toBe(false)
      current.reject(new Error('Synthetic current request failed'))
      await flushPromises()
      expect(s.wrapper.get('[data-wiki-error]').text()).toContain('读取失败')
      await s.wrapper.get('[data-wiki-retry]').trigger('click')
      s.take(A).resolve({ title: 'Guide on retry', content: '# Guide\n\nRetry succeeded.' })
      await flushPromises()
      expect(s.article().text()).toContain('Retry succeeded.')
      expect(s.wrapper.find('[data-wiki-error]').exists()).toBe(false)
      expect(s.rpc).toHaveBeenLastCalledWith('library.wiki.read', { slug: A })
    } finally { s.wrapper.unmount() }
  })

  it('does not run the retired render follow-up when the host navigates during the Vue render tick', async () => {
    const s = makeView(({ title }) => {
      if (title === 'Guide during render') {
        s.nav(B).element.dispatchEvent(new MouseEvent('click', { bubbles: true }))
      }
    })
    try {
      await s.ready()
      await s.nav(A).trigger('click')
      const from = s.take(A)
      s.scroller.scrollTop = 245
      from.resolve({ title: 'Guide during render', content: '# Guide\n\nSwitch during flush.' })
      await flushPromises()

      // The B navigation started in the heading watcher (before A's awaited nextTick resumed).
      expect(s.wrapper.get('[data-wiki-active-title]').text()).toBe('Reference')
      const current = s.take(B)
      expect(s.scroller.scrollTop).toBe(245)
      expect(s.article().text()).toContain('读取中')

      current.resolve({ title: 'Reference rendered', content: '# Reference\n\nCurrent destination.' })
      await flushPromises()
      expect(s.scroller.scrollTop).toBe(0)
      expect(s.article().text()).toContain('Current destination.')
    } finally { s.wrapper.unmount() }
  })

  it('still lands on anchors through the current read and follows later same-article anchors without a reload', async () => {
    const s = makeView()
    const old = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'scrollIntoView')
    const scroll = vi.fn(function (this: HTMLElement) {
      if (this.id === 'details') s.scroller.scrollTop = 180
    })
    Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', { value: scroll, configurable: true })
    try {
      await s.ready()
      await s.wrapper.get('a[href="articles/guide.md#details"]').trigger('click')
      s.take(A).resolve({ title: 'Guide', content: '# Guide\n\n[Jump to details](#details)\n\n## Details\n\nNormal content.' })
      await flushPromises()

      expect(scroll).toHaveBeenCalledTimes(1)
      expect(s.scroller.scrollTop).toBe(180)
      expect(s.wrapper.get('[data-wiki-toc-item="details"]').classes()).toContain('active')
      s.scroller.scrollTop = 25
      await s.wrapper.get('a[href="#details"]').trigger('click')
      expect(s.scroller.scrollTop).toBe(180)
      expect(scroll).toHaveBeenCalledTimes(2)
      expect(s.rpc.mock.calls.filter(([method, params]) => method === 'library.wiki.read' && params?.slug === A)).toHaveLength(1)
    } finally {
      if (old) Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', old)
      else Reflect.deleteProperty(HTMLElement.prototype, 'scrollIntoView')
      s.wrapper.unmount()
    }
  })
})
