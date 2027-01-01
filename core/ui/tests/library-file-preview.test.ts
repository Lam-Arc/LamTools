// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import { strToU8, zipSync } from 'fflate'
import LocalFilesView from '@/components/LocalFilesView.vue'
import { createPreviewRangeReader } from '@/preview/transport'
import type PreviewPdfViewer from '@/preview/PreviewPdfViewer.vue'

it.each([
  ['budget.xlsm', 'metadata', '[data-library-office-preview]'],
  ['manual.pdf', 'metadata', '[data-preview-pdf]'],
  ['sheet.csv', 'table', 'table'],
  ['bundle.zip', 'archive', '[data-library-archive]'],
  ['Dockerfile', 'text', '[data-library-preview-text]'],
])('routes %s to its viewer', async (name, view, selector) => {
  const path = `E:/files/${name}`
  const requestRpc = vi.fn(async (method: string) => {
    if (method === 'libraryfs.search') return { items: [{ path, name }], total: 1 }
    if (method === 'libraryfs.preview') return {
      path, name, size: 100, text: 'FROM scratch', text_editable: view === 'text' || view === 'table',
      ...(view === 'table' ? { rows: [['name', 'value'], ['hello', 'world']] } : {}),
      ...(view === 'archive' ? { entries: [{ name: 'entry.md', size: 12, is_dir: false }] } : {}),
    }
    return {}
  })
  const wrapper = mount(LocalFilesView, {
    props: { requestRpc, transport: { request: vi.fn() } as never, canEditFile: true },
    global: { stubs: { CoreSplitPreview: true, PreviewPdfViewer: { template: '<div data-preview-pdf />' } } },
  })
  try {
    await flushPromises()
    await wrapper.get('[data-path]').trigger('click')
    await flushPromises()
    expect(requestRpc).toHaveBeenCalledWith('libraryfs.preview', { path, view })
    if (name.endsWith('.xlsm')) {
      await vi.waitFor(() => expect(wrapper.find('[data-library-open-office]').exists()).toBe(true))
      await wrapper.get('[data-library-open-office]').trigger('click')
      await flushPromises()
    }
    expect(name.endsWith('.xlsm') ? document.querySelector(selector) !== null : wrapper.find(selector).exists()).toBe(true)
    if (name === 'Dockerfile') {
      await wrapper.get('[aria-label="编辑文件"]').trigger('click')
      expect(wrapper.emitted('edit-file')).toEqual([[path]])
    }
  } finally {
    wrapper.unmount()
  }
})

it('reads only the requested PDF bytes and rejects a server response that ignored the range', async () => {
  const request = vi.fn().mockResolvedValueOnce({
    status: 206, headers: { 'content-range': 'bytes 4-7/64', ETag: '"rev-a"' }, body: new Uint8Array([1, 2, 3, 4]),
  }).mockResolvedValueOnce({ status: 200, headers: {}, body: new Uint8Array(64) })
  const transport = { request } as never
  const read = createPreviewRangeReader(transport, '/library/raw', 64)
  const signal = new AbortController().signal
  const result = await read(4, 8, signal)
  expect([...result]).toEqual([1, 2, 3, 4])
  expect(request).toHaveBeenCalledWith(expect.objectContaining({ headers: { Range: 'bytes=4-7' } }))
  await expect(read(4, 8, signal)).rejects.toThrow()
})

it('keeps one version per PDF and lets an explicit retry reopen the new version', async () => {
  let etag = '"rev-a"'
  const request = vi.fn(async () => ({
    status: 206, headers: { 'Content-Range': 'bytes 0-3/64', eTAG: etag }, body: new Uint8Array([1, 2, 3, 4]),
  }))
  const transport = { request } as never
  const signal = new AbortController().signal
  const read = createPreviewRangeReader(transport, '/library/raw', 64)
  expect(await read(0, 4, signal)).toHaveLength(4)
  expect(await read(0, 4, signal)).toHaveLength(4)
  expect(request).toHaveBeenCalledWith(expect.objectContaining({ cache: 'no-store' }))
  etag = '"rev-b"'
  await expect(read(0, 4, signal)).rejects.toThrow('PDF 已变化')
  await expect(read(0, 4, signal)).rejects.toThrow('PDF 已变化')
  expect(request).toHaveBeenCalledTimes(3)
  const retry = createPreviewRangeReader(transport, '/library/raw', 64)
  expect(await retry(0, 4, signal)).toHaveLength(4)
})

it.each(['', 'W/"rev-a"'])('does not combine PDF ranges without a strong validator: %s', async (etag) => {
  const request = vi.fn(async () => ({
    status: 206, headers: { 'content-range': 'bytes 0-3/64', etag }, body: new Uint8Array(4),
  }))
  const read = createPreviewRangeReader({ request } as never, '/library/raw', 64)
  await expect(read(0, 4, new AbortController().signal)).rejects.toThrow('无法确认文件版本')
})

it('renders a real PowerPoint slide in the Library dialog', async () => {
  const ns = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
  const bytes = zipSync({
    'ppt/presentation.xml': strToU8(`<p:presentation ${ns}><p:sldSz cx="9144000" cy="6858000"/></p:presentation>`),
    'ppt/slides/slide1.xml': strToU8(`<p:sld ${ns}><p:cSld><p:spTree><p:sp>
       <p:spPr><a:xfrm><a:off x="914400" y="685800"/><a:ext cx="4572000" cy="915600"/></a:xfrm></p:spPr>
       <p:txBody><a:bodyPr/><a:p><a:r><a:t>真实的幻灯片</a:t></a:r></a:p></p:txBody>
       </p:sp></p:spTree></p:cSld></p:sld>`),
  })
  const file = { path: 'E:/samples/slide.pptx', name: 'slide.pptx', extension: 'pptx', size: bytes.length }
  const requestRpc = async (method: string) => {
    if (method === 'libraryfs.search') return { items: [file], total: 1 }
    if (method === 'libraryfs.preview') return file
    return {}
  }
  const request = vi.fn(async () => ({ status: 200, headers: {}, body: bytes }))
  const wrapper = mount(LocalFilesView, { props: { requestRpc, transport: { request } as never } })
  try {
    await flushPromises()
    await wrapper.get('[data-path]').trigger('click')
    await flushPromises()
    await vi.waitFor(() => expect(wrapper.find('[data-library-open-office]').exists()).toBe(true))
    await wrapper.get('[data-library-open-office]').trigger('click')
    await vi.waitFor(() => {
      const dialog = document.querySelector('[data-library-office-preview]')
      expect(dialog?.querySelector('.pptx-slide')?.textContent).toContain('真实的幻灯片')
    })
    expect(request).toHaveBeenCalledWith(expect.objectContaining({ path: expect.stringContaining('/files/read-reference?') }))
  } finally {
    wrapper.unmount()
  }
})


it('requests a generated PDF on selecting Office and reads only its ranges', async () => {
  const file = { path: 'E:/samples/budget.xlsm', name: 'budget.xlsm', extension: 'xlsm', size: 1024 }
  const requestRpc = vi.fn(async (method: string) => {
    if (method === 'libraryfs.search') return { items: [file], total: 1 }
    if (method === 'libraryfs.preview') return file
    if (method === 'libraryfs.office.preview') return { id: 'generated-v1', size: 64 }
    return {}
  })
  const request = vi.fn(async () => ({
    status: 206, headers: { 'content-range': 'bytes 4-7/64', etag: '"revision"' }, body: new Uint8Array([1, 2, 3, 4]),
  }))
  const wrapper = mount(LocalFilesView, {
    props: { requestRpc, transport: { request } as never },
    global: { stubs: { PreviewPdfViewer: { props: ['openRanges'], template: '<div data-preview-pdf />' } } },
  })
  try {
    await flushPromises()
    await wrapper.get('[data-path]').trigger('click')
    await vi.waitFor(() => expect(wrapper.find('[data-library-office-pdf]').exists()).toBe(true))
    expect(requestRpc).toHaveBeenCalledWith('libraryfs.office.preview', { path: file.path })
    // user:“优化现有的，但是不加新功能”+(确认生成的 PDF 确实提供按区间读取能力。)
    const openRanges = wrapper.getComponent<typeof PreviewPdfViewer>('[data-library-office-pdf]').props('openRanges')
    if (!openRanges) throw new Error('Expected a PDF range reader')
    const read = openRanges()
    expect([...await read(4, 8, new AbortController().signal)]).toEqual([1, 2, 3, 4])
    expect(request).toHaveBeenCalledWith(expect.objectContaining({
      path: '/library/office/generated-v1.pdf', headers: { Range: 'bytes=4-7' },
    }))
  } finally {
    wrapper.unmount()
  }
})

it.each([1, 2])('does not keep displaying an unverified old Office revision after %i focus events and refresh failure', async (focusCount) => {
  const file = { path: 'E:/samples/budget.xlsm', name: 'budget.xlsm', extension: 'xlsm', size: 1024 }
  let completeRefresh: ((value: { error: string }) => void) | undefined
  let conversions = 0
  const requestRpc = vi.fn(async (method: string) => {
    if (method === 'libraryfs.search') return { items: [file], total: 1 }
    if (method === 'libraryfs.preview') return file
    if (method === 'libraryfs.office.preview') {
      if (++conversions === 1) return { id: 'generated-v1', size: 64 }
      return new Promise<{ error: string }>(resolve => { completeRefresh = resolve })
    }
    return {}
  })
  const wrapper = mount(LocalFilesView, {
    props: { requestRpc, transport: { request: vi.fn() } as never },
    global: { stubs: { PreviewPdfViewer: { template: '<div data-preview-pdf />' }, CoreSplitPreview: true } },
  })
  try {
    await flushPromises()
    await wrapper.get('[data-path]').trigger('click')
    await vi.waitFor(() => expect(wrapper.find('[data-library-office-pdf]').exists()).toBe(true))
    for (let i = 0; i < focusCount; i++) window.dispatchEvent(new Event('focus'))
    await flushPromises()
    expect(conversions).toBe(2)
    completeRefresh?.({ error: 'conversion failed' })
    await vi.waitFor(() => expect(wrapper.find('[data-library-office-pdf]').exists()).toBe(false))
    expect(wrapper.find('[data-library-open-office]').exists()).toBe(true)
  } finally {
    wrapper.unmount()
  }
})
