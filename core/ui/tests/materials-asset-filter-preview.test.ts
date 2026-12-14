import { mount, flushPromises } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import MaterialsView from '../src/components/MaterialsView.vue'

class Observer {
  static all: Observer[] = []
  observed = new Set<Element>()
  constructor(readonly callback: IntersectionObserverCallback) { Observer.all.push(this) }
  observe(el: Element) { this.observed.add(el) }
  unobserve(el: Element) { this.observed.delete(el) }
  disconnect() { this.observed.clear() }
  show(el: Element) { this.callback([{ target: el, isIntersecting: true } as IntersectionObserverEntry], this as never) }
}
const rows = [
  { artifact_id: 'a', name: 'button-blue.html', rating: 5, tags: ['buttons'] },
  { artifact_id: 'b', name: 'button-red.html', rating: 2, tags: ['buttons'] },
  { artifact_id: 'c', name: 'panel.html', rating: 4, tags: ['buttons'] },
  { artifact_id: 'd', name: 'button-pink.html', rating: 5, tags: ['links'] },
  { artifact_id: 'e', name: 'unrated.html', tags: [] },
].map(row => ({ ...row, kind: 'document', role: 'deliverable', path: 'workspace://' + row.name,
  mime_type: 'text/html', source: 'agent_generated', availability: 'available' }))
const setup = async (readHtml = async (id: string): Promise<string> => '<h1>' + id + '</h1>') => {
  vi.stubGlobal('IntersectionObserver', Observer)
  const requestRpc = vi.fn(async (method: string, p: Record<string, unknown>) =>
    method === 'artifact.list' ? { artifacts: rows } : method === 'artifact.stats' ? { count: rows.length, bytes: 0 }
    : method === 'artifact.text' ? { text: await readHtml(String(p.artifact_id)) } : {})
  const view = mount(MaterialsView, { props: { projectId: 'p', requestRpc } as never, attachTo: document.body })
  await flushPromises()
  const ids = () => view.findAll('[data-material]').map(w => w.attributes('data-material')).sort()
  const texts = () => requestRpc.mock.calls.filter(([m]) => m === 'artifact.text').map(([, p]) => p.artifact_id)
  return { view, ids, texts }
}
function show(view: Awaited<ReturnType<typeof setup>>['view'], id: string, visible = true): void {
  const card = view.get('[data-material="' + id + '"]').element
  const observer = Observer.all.find(o => o.observed.has(card))!
  observer.callback([{ target: card, isIntersecting: visible } as IntersectionObserverEntry], observer as never)
}

afterEach(() => { vi.unstubAllGlobals(); Observer.all = []; document.body.replaceChildren() })
describe('project material cards: combined rating filters and on-demand HTML', () => {
  it('combines minimum stars with tag and text; clear restores unrated files too', async () => {
    const { view, ids } = await setup()
    try {
      await view.get('[data-materials-rating-filter] button').trigger('click')
      await flushPromises()
      const options = [...document.body.querySelectorAll<HTMLButtonElement>('.ui-select-option')]
      const four = options.find(o => o.textContent?.includes('4'))
      expect(four).toBeDefined(); four!.click(); await flushPromises()
      expect(ids()).toEqual(['a','c','d'])
      await view.get('[data-materials-tag="buttons"]').trigger('click')
      expect(ids()).toEqual(['a','c'])
      await view.get('[data-materials-search]').setValue('button-blue')
      expect(ids()).toEqual(['a'])
      await view.get('[data-materials-sort]').trigger('click')
      expect(ids()).toEqual(['a'])
      await view.get('[data-materials-search]').setValue('missing')
      await view.get('[data-materials-clear-filters]').trigger('click')
      expect(ids()).toEqual(['a','b','c','d','e'])
    } finally { view.unmount() }
  })
  it('reads no offscreen HTML; entering twice reads once and renders the real content sandboxed', async () => {
    const { view, texts } = await setup()
    try {
      expect(texts()).toEqual([])
      const el = view.get('[data-material="c"]').element
      const observer = Observer.all.find(o => o.observed.has(el))!
      observer.show(el); observer.show(el); await flushPromises()
      expect(texts()).toEqual(['c'])
      const frame = view.get('[data-material="c"] iframe')
      expect(frame.attributes('srcdoc')).toBe('<h1>c</h1>')
      expect(frame.attributes('sandbox')).toBe('')
    } finally { view.unmount() }
  })
  it('bounds pending HTML requests to three and pauses the gallery queue when hidden', async () => {
    const pending: (() => void)[] = []
    const { view, texts } = await setup(id => new Promise(resolve => pending.push(() => resolve(id))))
    try {
      const cards = view.findAll('[data-material]')
      const cardObserver = Observer.all.find(o => o.observed.has(cards[0].element))!
      for (const card of cards) cardObserver.show(card.element)
      await flushPromises()
      expect(texts().length).toBeGreaterThan(0)
      expect(texts().length).toBeLessThanOrEqual(3)
      const root = view.get('[data-materials-view]').element
      const paneObserver = Observer.all.find(o => o.observed.has(root))!
      const before = texts().length
      paneObserver.callback([{ target: root, isIntersecting: false } as IntersectionObserverEntry], paneObserver as never)
      pending.splice(0).forEach(resolve => resolve())
      await flushPromises()
      expect(texts()).toHaveLength(before)
    } finally { view.unmount() }
  })
  it('ignores a response from the old project and can read the new project', async () => {
    let finish: (value: string) => void = () => {}
    let reads = 0
    const { view, texts } = await setup(() => ++reads === 1
      ? new Promise(resolve => { finish = resolve }) : Promise.resolve('<b>new</b>'))
    try {
      const showCard = () => {
        const el = view.get('[data-material="a"]').element
        Observer.all.find(o => o.observed.has(el))!.show(el)
      }
      showCard(); await flushPromises()
      await view.setProps({ projectId: 'p2' }); await flushPromises()
      showCard(); await flushPromises(); expect(texts()).toEqual(['a','a']); finish('<b>old</b>'); await flushPromises()
      expect(texts()).toEqual(['a','a'])
      const html = view.get('[data-material="a"] iframe').attributes('srcdoc')
      expect(html).toBe('<b>new</b>')
    } finally { view.unmount() }
  })
  it('shares three real in-flight slots across project switches, HTML, CSS and images', async () => {
    vi.stubGlobal('IntersectionObserver', Observer)
    const files = [
      rows[0],
      { ...rows[1], name: 'swatch.css', path: 'workspace://swatch.css', mime_type: 'text/css',
        usage: { example: '<div class="pick">Real swatch</div>' } },
      { ...rows[2], name: 'photo.png', path: 'workspace://photo.png', mime_type: 'image/png', kind: 'image' },
    ]
    const kind = { a: 'html', b: 'css', c: 'image' }
    const pending = new Map<string, () => void>()
    const starts: string[] = []
    let peak = 0
    let scope = ''
    function hold<T>(what: string, result: T): Promise<T> {
      const key = scope + ':' + what
      starts.push(key)
      return new Promise(resolve => {
        pending.set(key, () => { pending.delete(key); resolve(result) })
        peak = Math.max(peak, pending.size)
      })
    }
    const requestRpc = async (method: string, params: Record<string, unknown>) => {
      if (method === 'artifact.list') {
        scope = String(params.project_id)
        return { artifacts: files }
      }
      if (method === 'artifact.text') {
        const id = params.artifact_id as 'a' | 'b'
        return hold(kind[id], { text: id === 'a' ? '<h1>' + scope + '</h1>' : '.pick { color: red }' })
      }
      return {}
    }
    const create = vi.fn(() => 'blob:clip')
    const revoke = vi.fn()
    vi.stubGlobal('URL', class extends URL {
      static createObjectURL = create
      static revokeObjectURL = revoke
    })
    const request = vi.fn(async () => hold('image', { status: 200, headers: {}, body: new Uint8Array([1]) }))
    const view = mount(MaterialsView, { props: { projectId: 'old', requestRpc, transport: { request } } as never })
    try {
      await flushPromises()
      for (const id of ['a','b','c']) show(view,id)
      await flushPromises()
      expect([...pending.keys()].sort()).toEqual(['old:css', 'old:html', 'old:image'])
      await view.setProps({ projectId: 'new' }); await flushPromises()
      for (const id of ['a','b','c']) show(view,id)
      await flushPromises()
      expect(peak).toBe(3)
      expect(starts).toHaveLength(3)
      pending.get('old:css')!(); await flushPromises()
      expect(starts[3]).toBe('new:html')
      expect(view.find('[data-material="b"] iframe').exists()).toBe(false)
      pending.get('old:html')!(); await flushPromises()
      expect(starts[4]).toBe('new:css')
      expect(view.find('[data-material="a"] iframe').exists()).toBe(false)
      pending.get('old:image')!(); await flushPromises()
      expect(starts[5]).toBe('new:image')
      expect(create).not.toHaveBeenCalled()
      for (const finish of pending.values()) finish()
      await flushPromises()
      expect(view.get('[data-material="a"] iframe').attributes('srcdoc')).toBe('<h1>new</h1>')
      expect(view.get('[data-material="b"] iframe').attributes('srcdoc')).toContain('Real swatch')
      expect(view.get('[data-material="c"] img').attributes('src')).toBe('blob:clip')
      expect(peak).toBe(3)
    } finally { view.unmount(); for (const finish of pending.values()) finish() }
  })
  it('promotes already queued comparison previews and drops cards that scroll out before their turn', async () => {
    const pending = new Map<string, (text: string) => void>()
    const { view, texts } = await setup(id => new Promise(resolve => pending.set(id, resolve)))
    try {
      for (const id of ['a','b','c','e','d']) show(view,id)
      await flushPromises()
      expect(texts()).toEqual(['a','b','c'])
      await view.get('[data-material-check="b"]').trigger('click')
      await view.get('[data-material-check="d"]').trigger('click')
      await view.get('[data-materials-compare-open]').trigger('click')
      await flushPromises()
      expect(texts()).toHaveLength(3)
      pending.get('a')!('<p>done</p>'); await flushPromises()
      expect(texts()[3]).toBe('d')
      show(view,'e',false)
      pending.get('b')!('<p>b</p>'); await flushPromises()
      expect(texts()).toHaveLength(4)
      await document.body.querySelector<HTMLButtonElement>('[data-materials-compare-close]')?.click()
      show(view,'e'); await flushPromises()
      expect(texts()).toEqual(['a','b','c','d','e'])
    } finally { view.unmount(); for (const resolve of pending.values()) resolve('') }
  })
  it('explicit comparison reads the selected cards even without a gallery intersection', async () => {
    const { view, texts } = await setup()
    try {
      await view.get('[data-material-check="b"]').trigger('click')
      await view.get('[data-material-check="d"]').trigger('click')
      await view.get('[data-materials-compare-open]').trigger('click')
      await flushPromises()
      expect(texts().sort()).toEqual(['b','d'])
      expect(document.body.querySelector('[data-compare-item="b"] iframe')?.getAttribute('srcdoc')).toBe('<h1>b</h1>')
    } finally { view.unmount() }
  })
})
