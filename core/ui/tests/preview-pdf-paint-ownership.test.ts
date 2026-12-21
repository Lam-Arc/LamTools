import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import PreviewSurface from '@/preview/PreviewSurface.vue'
import CoreSplitPreview from '@/components/CoreSplitPreview.vue'
import PreviewPdfViewer from '@/preview/PreviewPdfViewer.vue'
import type { PreviewDocument } from '@/preview/resolve'

const pdf = vi.hoisted(() => ({ getDocument: vi.fn() }))
vi.mock('pdfjs-dist', () => ({
  GlobalWorkerOptions: {},
  getDocument: pdf.getDocument,
  PDFDataRangeTransport: class {
    abort = vi.fn()
    onDataRange = vi.fn()
  },
}))
vi.mock('pdfjs-dist/build/pdf.worker.min.mjs?url', () => ({ default: '/fake-pdf-worker' }))

function deferred<T>() {
  let resolve!: (result: T) => void
  let reject!: (reason: Error) => void
  const result = new Promise<T>((yes, no) => { resolve = yes; reject = no })
  return { result, resolve, reject }
}

function page(label: string, width: number, rendered: Promise<unknown> = Promise.resolve()) {
  return {
    getViewport: ({ scale }: { scale: number }) => ({ width: width * scale, height: 500 * scale }),
    render: vi.fn(({ canvas }: { canvas: HTMLCanvasElement }) => {
      canvas.dataset.syntheticPaint = label
      return { promise: rendered, cancel: vi.fn() }
    }),
  }
}

function document(getPage: ReturnType<typeof vi.fn>, numPages: number) {
  const destroy = vi.fn(async () => {})
  return { promise: Promise.resolve({ getPage, numPages }), destroy }
}

const description: PreviewDocument = {
  title: 'Synthetic PDF', mode: 'native', mime: 'application/pdf', url: '/synthetic-no-network.pdf',
}

afterEach(() => { pdf.getDocument.mockReset() })

it('a page of a superseded PDF must not replace the newer document on the same canvas', async () => {
  const stale = deferred<ReturnType<typeof page>>()
  const priorDoc = document(vi.fn(() => stale.result), 2)
  const currentPage = page('new document', 400)
  const currentDoc = document(vi.fn(async () => currentPage), 4)
  pdf.getDocument.mockReturnValueOnce(priorDoc).mockReturnValueOnce(currentDoc)
  const view = mount(PreviewSurface, { props: { document: description, loadBytes: async () => Uint8Array.of(1) } })
  try {
    await vi.waitFor(() => expect(pdf.getDocument).toHaveBeenCalledTimes(1))
    await vi.waitFor(() => expect(view.get('.preview-pdf__pages').text()).toBe('1 / 2'))
    const sameCanvas = view.get<HTMLCanvasElement>('canvas').element
    expect(sameCanvas.dataset.syntheticPaint).toBeUndefined()
    await view.setProps({
      document: { ...description, title: 'Synthetic PDF B' },
      loadBytes: async () => Uint8Array.of(2),
    })
    await vi.waitFor(() => expect(sameCanvas.dataset.syntheticPaint).toBe('new document'))
    expect(view.get('canvas').element).toBe(sameCanvas)
    expect(view.get('.preview-pdf__pages').text()).toBe('1 / 4')
    expect(priorDoc.destroy).toHaveBeenCalledOnce()
    const oldPage = page('old document', 650)
    stale.resolve(oldPage)
    await flushPromises()
    expect(view.get('.preview-pdf__pages').text()).toBe('1 / 4')
    expect(sameCanvas.dataset.syntheticPaint).toBe('new document')
    expect(oldPage.render).not.toHaveBeenCalled()
  } finally { view.unmount() }
})

it('a retired page failure must not show over the successful user reload', async () => {
  const stale = deferred<ReturnType<typeof page>>()
  const priorDoc = document(vi.fn(() => stale.result), 2)
  const reloadedDoc = document(vi.fn(async () => page('successful reload', 480)), 3)
  pdf.getDocument.mockReturnValueOnce(priorDoc).mockReturnValueOnce(reloadedDoc)
  const view = mount(PreviewSurface, { props: { document: description, loadBytes: async () => Uint8Array.of(3) } })
  try {
    await vi.waitFor(() => expect(view.get('.preview-pdf__pages').text()).toBe('1 / 2'))
    const controller = view.vm as unknown as { reload: () => void }
    controller.reload()
    const canvas = view.get<HTMLCanvasElement>('canvas').element
    await vi.waitFor(() => expect(canvas.dataset.syntheticPaint).toBe('successful reload'))
    expect(view.get('.preview-pdf__pages').text()).toBe('1 / 3')
    expect(priorDoc.destroy).toHaveBeenCalledOnce()
    stale.reject(new Error('Retired PDF page could no longer be read'))
    await flushPromises()
    expect(view.find('[role="alert"]').exists()).toBe(false)
    expect(canvas.dataset.syntheticPaint).toBe('successful reload')
  } finally { view.unmount() }
})

it('normal next-page and zoom still paint the real current selection', async () => {
  const getPage = vi.fn(async (n: number) => page('page ' + n, 410))
  pdf.getDocument.mockReturnValueOnce(document(getPage, 3))
  const view = mount(PreviewPdfViewer, { props: { loadBytes: async () => Uint8Array.of(4) } })
  try {
    const canvas = view.get<HTMLCanvasElement>('canvas').element
    await vi.waitFor(() => expect(canvas.dataset.syntheticPaint).toBe('page 1'))
    await view.get('[aria-label="下一页"]').trigger('click')
    await vi.waitFor(() => expect(canvas.dataset.syntheticPaint).toBe('page 2'))
    const width = canvas.width
    await view.get('[aria-label="放大"]').trigger('click')
    await vi.waitFor(() => expect(canvas.width).toBeGreaterThan(width))
    expect(view.get('.preview-pdf__pages').text()).toBe('2 / 3')
    expect(view.get('.preview-pdf__zoom').text()).toBe('125%')
    expect(getPage.mock.calls.map(([number]) => number)).toEqual([1, 2, 2])
  } finally { view.unmount() }
})


function splitTransport() {
  return {
    request: vi.fn(async () => ({ status: 200, body: Uint8Array.of(7), headers: {} })),
  }
}

it('keeps the new split PDF after pressing reload during the previous parse', async () => {
  const staleParse = deferred<{ getPage: ReturnType<typeof vi.fn>; numPages: number }>()
  const destroy = vi.fn(async () => {})
  const oldPage = page('superseded split parse', 610)
  const fresh = page('current split PDF', 420)
  pdf.getDocument
    .mockReturnValueOnce({ promise: staleParse.result, destroy })
    .mockReturnValueOnce(document(vi.fn(async () => fresh), 4))
  const transport = splitTransport()
  const wrapper = mount(CoreSplitPreview, {
    props: {
      tab: { id: 'synthetic-preview', kind: 'preview', resource: 'X:/synthetic/test.pdf', title: 'test.pdf' },
      root: 'X:/synthetic', transport: transport as never,
    },
  })
  try {
    await vi.waitFor(() => expect(pdf.getDocument).toHaveBeenCalledTimes(1))
    await wrapper.get('button[aria-label="重新读取"]').trigger('click')
    await vi.waitFor(() => expect(wrapper.get<HTMLCanvasElement>('canvas').element.dataset.syntheticPaint).toBe('current split PDF'))
    expect(transport.request).toHaveBeenCalledTimes(2)
    expect(wrapper.get('.split-preview-pager span').text()).toBe('1 / 4')
    expect(destroy).toHaveBeenCalledOnce()
    staleParse.resolve({ getPage: vi.fn(async () => oldPage), numPages: 2 })
    await flushPromises()
    expect(wrapper.get('.split-preview-pager span').text()).toBe('1 / 4')
    expect(wrapper.get<HTMLCanvasElement>('canvas').element.dataset.syntheticPaint).toBe('current split PDF')
    expect(oldPage.render).not.toHaveBeenCalled()
    expect(wrapper.findAll('.split-preview-outline-item')).toHaveLength(4)
    expect(destroy).toHaveBeenCalledOnce()
  } finally { wrapper.unmount() }
})

it('ignores the retired split page error after a successful toolbar reload', async () => {
  const stalePage = deferred<ReturnType<typeof page>>()
  pdf.getDocument
    .mockReturnValueOnce(document(vi.fn(() => stalePage.result), 2))
    .mockReturnValueOnce(document(vi.fn(async () => page('new split page', 440)), 3))
  const wrapper = mount(CoreSplitPreview, {
    props: {
      tab: { id: 'synthetic-preview', kind: 'preview', resource: 'X:/synthetic/test.pdf', title: 'test.pdf' },
      root: 'X:/synthetic', transport: splitTransport() as never,
    },
  })
  try {
    await vi.waitFor(() => expect(wrapper.get('.split-preview-pager span').text()).toBe('1 / 2'))
    await wrapper.get('button[aria-label="重新读取"]').trigger('click')
    await vi.waitFor(() => expect(wrapper.get<HTMLCanvasElement>('canvas').element.dataset.syntheticPaint).toBe('new split page'))
    expect(wrapper.get('.split-preview-pager span').text()).toBe('1 / 3')
    stalePage.reject(new Error('Obsolete split page interrupted'))
    await flushPromises()
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
  } finally { wrapper.unmount() }
})

it.each(['shared', 'split'] as const)('keeps a newer zoom busy after a retired page resolves (%s)', async host => {
  const stale = deferred<ReturnType<typeof page>>()
  const latest = deferred<ReturnType<typeof page>>()
  const getPage = vi.fn(async (n: number) => page('page ' + n, 420))
    .mockResolvedValueOnce(page('initial', 420))
    .mockImplementationOnce(() => stale.result)
    .mockImplementationOnce(() => latest.result)
  pdf.getDocument.mockReturnValueOnce(document(getPage, 3))
  const view = host === 'shared'
    ? mount(PreviewPdfViewer, { props: { loadBytes: async () => Uint8Array.of(8) } })
    : mount(CoreSplitPreview, { props: {
      tab: { id: 'synthetic', kind: 'preview', resource: 'X:/synthetic/zoom.pdf', title: 'zoom.pdf' },
      root: 'X:/synthetic', transport: splitTransport() as never,
    } })
  const nextButton = () => view.get<HTMLButtonElement>('button[aria-label="下一页"]')
  const zoomButton = () => view.get(host === 'shared' ? 'button[aria-label="放大"]' : 'button[aria-label="放大预览"]')
  try {
    await vi.waitFor(() => expect(view.get<HTMLCanvasElement>('canvas').element.dataset.syntheticPaint).toBe('initial'))
    const currentCanvas = view.get<HTMLCanvasElement>('canvas').element
    await zoomButton().trigger('click')
    await zoomButton().trigger('click')
    expect(getPage).toHaveBeenCalledTimes(3)
    expect(nextButton().element.disabled).toBe(true)
    const oldPage = page('retired zoom', 440)
    stale.resolve(oldPage)
    await flushPromises()
    expect(oldPage.render).not.toHaveBeenCalled()
    expect(nextButton().element.disabled).toBe(true)
    expect(currentCanvas.dataset.syntheticPaint).toBe('initial')
    latest.resolve(page('latest zoom', 420))
    await vi.waitFor(() => expect(currentCanvas.dataset.syntheticPaint).toBe('latest zoom'))
    expect(nextButton().element.disabled).toBe(false)
    await nextButton().trigger('click')
    await vi.waitFor(() => expect(currentCanvas.dataset.syntheticPaint).toBe('page 2'))
    if (host === 'split') {
      const outline = view.findAll('.split-preview-outline-item')
      expect(outline).toHaveLength(3)
      await outline[2]!.trigger('click')
      await vi.waitFor(() => expect(currentCanvas.dataset.syntheticPaint).toBe('page 3'))
    }
  } finally { view.unmount() }
})

it('a cancelled old rasterization cannot clear the current PDF failure when it finishes late', async () => {
  const oldRender = deferred<void>()
  const oldPage = page('retired rendering', 400, oldRender.result)
  const previous = document(vi.fn(async () => oldPage), 2)
  const current = document(vi.fn(async () => { throw new Error('Current synthetic page failed') }), 3)
  pdf.getDocument.mockReturnValueOnce(previous).mockReturnValueOnce(current)
  const view = mount(PreviewPdfViewer, { props: { loadBytes: async () => Uint8Array.of(9) } })
  try {
    await vi.waitFor(() => expect(oldPage.render).toHaveBeenCalledOnce())
    const cancelled = oldPage.render.mock.results[0]!.value.cancel
    await view.setProps({ loadBytes: async () => Uint8Array.of(10) })
    await vi.waitFor(() => expect(view.get('[role="alert"]').text()).toContain('Current synthetic page failed'))
    expect(cancelled).toHaveBeenCalledOnce()
    expect(previous.destroy).toHaveBeenCalledOnce()
    oldRender.resolve()
    await flushPromises()
    expect(view.get('[role="alert"]').text()).toContain('Current synthetic page failed')
  } finally { view.unmount() }
})

it('does not start painting a resolved page after its viewer unmounts', async () => {
  const pending = deferred<ReturnType<typeof page>>()
  const getPage = vi.fn(() => pending.result)
  const active = document(getPage, 2)
  pdf.getDocument.mockReturnValueOnce(active)
  const view = mount(PreviewPdfViewer, { props: { loadBytes: async () => Uint8Array.of(11) } })
  await vi.waitFor(() => expect(getPage).toHaveBeenCalledOnce())
  view.unmount()
  expect(active.destroy).toHaveBeenCalledOnce()
  const retired = page('after unmount', 400)
  pending.resolve(retired)
  await flushPromises()
  expect(retired.render).not.toHaveBeenCalled()
})

it('keeps the active ranged-read failure when a scheduled page completes after it', async () => {
  const pendingRange = deferred<Uint8Array>()
  const pendingPage = deferred<ReturnType<typeof page>>()
  const read = vi.fn((_begin: number, _end: number, _signal: AbortSignal) => pendingRange.result)
  const loaded = document(vi.fn(() => pendingPage.result), 2)
  pdf.getDocument.mockReturnValueOnce(loaded)
  const view = mount(PreviewPdfViewer, { props: { byteLength: 16, openRanges: () => read } })
  try {
    await vi.waitFor(() => expect(view.get('.preview-pdf__pages').text()).toBe('1 / 2'))
    const range = pdf.getDocument.mock.calls[0]![0].range as { requestDataRange: (begin: number, end: number) => void }
    range.requestDataRange(0, 8)
    expect(read).toHaveBeenCalledOnce()
    const signal = read.mock.calls[0]![2]
    pendingRange.reject(new Error('Current synthetic ranged read failed'))
    await vi.waitFor(() => expect(view.get('[role="alert"]').text()).toContain('Current synthetic ranged read failed'))
    expect(signal.aborted).toBe(true)
    expect(loaded.destroy).toHaveBeenCalledOnce()
    const nowRetired = page('retired ranged page', 410)
    pendingPage.resolve(nowRetired)
    await flushPromises()
    expect(nowRetired.render).not.toHaveBeenCalled()
    expect(view.get('[role="alert"]').text()).toContain('Current synthetic ranged read failed')
  } finally { view.unmount() }
})

it('does not revive the loading task if an active ranged read fails before parsing finishes', async () => {
  const parsed = deferred<{ getPage: ReturnType<typeof vi.fn>; numPages: number }>()
  const destroy = vi.fn(async () => {})
  pdf.getDocument.mockReturnValueOnce({ promise: parsed.result, destroy })
  const view = mount(PreviewPdfViewer, { props: {
    byteLength: 16, openRanges: () => async () => { throw new Error('Synthetic read failed before parse') },
  } })
  try {
    await vi.waitFor(() => expect(pdf.getDocument).toHaveBeenCalledOnce())
    const range = pdf.getDocument.mock.calls[0]![0].range as { requestDataRange: (begin: number, end: number) => void }
    range.requestDataRange(0, 8)
    await vi.waitFor(() => expect(view.get('[role="alert"]').text()).toContain('Synthetic read failed before parse'))
    const getPage = vi.fn(async () => page('aborted load must not render', 420))
    parsed.resolve({ getPage, numPages: 3 })
    await flushPromises()
    expect(getPage).not.toHaveBeenCalled()
    expect(view.get('[role="alert"]').text()).toContain('Synthetic read failed before parse')
    expect(view.find('.preview-pdf__bar').exists()).toBe(false)
    expect(destroy).toHaveBeenCalledOnce()
  } finally { view.unmount() }
})
