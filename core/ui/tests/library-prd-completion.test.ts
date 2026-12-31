// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import LocalFilesView from '@/components/LocalFilesView.vue'
import MaterialsView from '@/components/MaterialsView.vue'
import LibraryNotesView from '@/components/LibraryNotesView.vue'
import LibraryHomeView from '@/components/LibraryHomeView.vue'
import { setPluginAssetBase } from '@/plugins/assets'
import type UiSelect from '@/components/UiSelect.vue'

it('continues scrolling a smart collection through its own endpoint', async () => {
  const requestRpc = vi.fn(async (method: string, params?: Record<string, unknown>) => {
    if (method === 'libraryfs.collection.list') return { collections: [{ collection_id: 'smart', name: '海报', kind: 'smart', count: 0 }] }
    if (method === 'libraryfs.collection.items') {
      const offset = Number(params?.offset)
      return { items: [{ path: `E:/poster${offset}.txt`, name: `poster${offset}.txt` }], total: 2 }
    }
    return {}
  })
  const wrapper = mount(LocalFilesView, { props: { requestRpc } })
  try {
    await flushPromises()
    await wrapper.findAll('button').find(button => button.text().includes('海报'))!.trigger('click')
    await flushPromises()
    await wrapper.get('.lf-results').trigger('scroll')
    await flushPromises()
    expect(wrapper.findAll('[data-path]')).toHaveLength(2)
    expect(requestRpc).toHaveBeenCalledWith('libraryfs.collection.items', expect.objectContaining({ collection_id: 'smart', offset: 1 }))
  } finally {
    wrapper.unmount()
  }
})

it('streams a large video through the existing range endpoint instead of fetching a full buffer', async () => {
  setPluginAssetBase('http://127.0.0.1:53421')
  const path = 'E:/large video.mp4'
  const requestRpc = vi.fn(async (method: string) => {
    if (method === 'libraryfs.search') return { items: [{ path, name: 'large video.mp4', kind: 'video' }], total: 1 }
    if (method === 'libraryfs.preview') return { path, name: 'large video.mp4', kind: 'video', extension: 'mp4',
      mime: 'video/mp4', size: 1024 ** 3, is_dir: false }
    return {}
  })
  const transport = { request: vi.fn() }
  const wrapper = mount(LocalFilesView, { props: { requestRpc, transport: transport as never } })
  try {
    await flushPromises()
    await wrapper.get('[data-path]').trigger('click')
    await flushPromises()
    const video = wrapper.get('video')
    expect(video.attributes('preload')).toBe('metadata')
    expect(video.attributes('src')).toBe('http://127.0.0.1:53421/api/core/library/raw?path=E%3A%2Flarge%20video.mp4')
    expect(transport.request).not.toHaveBeenCalled()
  } finally {
    wrapper.unmount()
    setPluginAssetBase(null)
  }
})

it('keeps Paste accessible after entering another folder and cancels remaining items', async () => {
  let completeFirst: ((value: Record<string, unknown>) => void) | undefined
  const requestRpc = vi.fn(async (method: string, params?: Record<string, unknown>) => {
    if (method === 'libraryfs.roots') return { roots: [
      { path: 'E:/source', name: '源目录', kind: 'place' },
      { path: 'E:/target', name: '目标目录', kind: 'place' },
    ] }
    if (method === 'libraryfs.browse') return { path: params?.path, entries: params?.path === 'E:/source'
      ? [{ path: 'E:/source/a.txt', name: 'a.txt' }, { path: 'E:/source/b.txt', name: 'b.txt' }]
      : [] }
    if (method === 'libraryfs.file.operate') {
      return new Promise<Record<string, unknown>>(resolve => { completeFirst = resolve })
    }
    return {}
  })
  const wrapper = mount(LocalFilesView, { props: { requestRpc } })
  const button = (label: string) => wrapper.findAll('button').find(candidate => candidate.text().endsWith(label))!
  try {
    await flushPromises()
    await button('源目录').trigger('click')
    await flushPromises()
    for (const row of wrapper.findAll('[data-path]')) await row.trigger('click', { ctrlKey: true })
    await wrapper.get('button[aria-label="剪切"]').trigger('click')
    await button('目标目录').trigger('click')
    await flushPromises()
    await wrapper.get('[data-library-paste]').trigger('click')
    await flushPromises()
    await wrapper.get('[data-library-cancel-paste]').trigger('click')
    completeFirst?.({ items: [{ path: 'E:/source/a.txt', status: 'ok' }], ok: 1, failed: 0 })
    await flushPromises()
    expect(requestRpc.mock.calls.filter(([method]) => method === 'libraryfs.file.operate')).toHaveLength(1)
    expect(wrapper.get('[data-library-paste]').attributes('title')).toContain('1')
  } finally {
    wrapper.unmount()
  }
})

it('renders only a window of long file listings', async () => {
  const items = Array.from({ length: 10000 }, (_, index) => ({
    path: `E:/file-${index}.txt`, name: `file-${index}.txt`,
  }))
  const requestRpc = async (method: string) => method === 'libraryfs.search' ? { items, total: items.length } : {}
  const wrapper = mount(LocalFilesView, { props: { requestRpc } })
  try {
    await flushPromises()
    expect(wrapper.findAll('[data-path]').length).toBeLessThan(100)
    const results = wrapper.get('.lf-results')
    results.element.scrollTop = 42 * 1000
    await results.trigger('scroll')
    expect(wrapper.find('[data-path="E:/file-1000.txt"]').exists()).toBe(true)
    expect(wrapper.find('[data-path="E:/file-0.txt"]').exists()).toBe(false)
  } finally {
    wrapper.unmount()
  }
})

it('opens a Markdown search hit in the same Library and previews its attachment', async () => {
  const note = 'E:/vault/Plan.md'
  const file = 'E:/vault/brief.txt'
  const noteRow = { path: note, name: 'Plan.md', extension: 'md', kind: 'document' }
  const fileRow = { path: file, name: 'brief.txt', directory: 'E:/vault', extension: 'txt', kind: 'document' }
  const requestRpc = vi.fn(async (method: string, params?: Record<string, unknown>): Promise<Record<string, unknown>> => {
    if (method === 'libraryfs.search') return { items: [noteRow], total: 1 }
    if (method === 'libraryfs.preview') return {
      ...(params?.path === note ? noteRow : fileRow), text: params?.path === note ? '# Plan' : 'Original brief', text_editable: true,
    }
    if (method === 'libraryfs.notes.list') return { root: 'E:/vault', notes: [{ path: 'Plan.md', name: 'Plan' }] }
    if (method === 'libraryfs.notes.read') return {
      path: 'Plan.md', content: '# Plan\n[[brief.txt]]', revision: 'r',
      links: [{ target: 'brief.txt', label: 'brief.txt', kind: 'file', path: file }],
      backlinks: [], graph: { revision: 1, edges: [], nodes: [] },
    }
    if (method === 'libraryfs.stat') return { item: fileRow }
    if (method === 'libraryfs.browse') return { path: 'E:/vault', entries: [noteRow, fileRow], total: 2 }
    return {}
  })
  const wrapper = mount(LibraryHomeView, {
    props: { client: { list: async () => [] } as never, requestRpc, platform: 'desktop' },
    global: { stubs: { MaterialsView: true } },
  })
  try {
    await wrapper.get('[data-library-section="local"]').trigger('click')
    await flushPromises()
    await wrapper.get('[data-path]').trigger('click')
    await flushPromises()
    await wrapper.get('[aria-label="在笔记中打开"]').trigger('click')
    await flushPromises()
    await wrapper.get('a[href="#library-note=brief.txt"]').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Original brief')
    expect(requestRpc).toHaveBeenCalledWith('libraryfs.stat', { path: file })
    // user:“不要改别人要实现的功能”+(按现有笔记分区返回，仍须定位到原文。)
    await wrapper.get('[data-library-section="notes"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('[data-library-note="Plan.md"]').attributes('aria-current')).toBe('page')
  } finally {
    wrapper.unmount()
  }
})

it('combines the query with a folder, tag and rating in the same search', async () => {
  const requestRpc = vi.fn(async () => ({ items: [], total: 0 }))
  const wrapper = mount(LocalFilesView, { props: { requestRpc } })
  try {
    await flushPromises()
    await wrapper.get('input[type="search"]').setValue('poster')
    await wrapper.get('button[aria-label="筛选"]').trigger('click')
    await wrapper.get('[data-library-filter-scope]').setValue('E:/media')
    await wrapper.get('[data-library-filter-tags]').setValue('poster,design')
    await wrapper.getComponent<typeof UiSelect>('[data-library-filter-rating]').vm.$emit('update:modelValue', '4')
    await wrapper.get('[data-library-apply-filters]').trigger('submit')
    await flushPromises()
    expect(requestRpc).toHaveBeenLastCalledWith('libraryfs.search', expect.objectContaining({
      query: 'poster', scope: 'E:/media', tags: ['poster', 'design'], rating_min: 4,
    }))
  } finally {
    wrapper.unmount()
  }
})

it('navigates wiki links, backlinks and attachments, and saves an original note', async () => {
  const requestRpc = vi.fn(async (method: string, params?: Record<string, unknown>) => {
    if (method === 'libraryfs.notes.list') return {
      root: 'E:/vault', notes: [{ path: 'First.md', name: 'First' }, { path: 'Second.md', name: 'Second' }],
    }
    if (method === 'libraryfs.notes.read' && params?.path === 'First.md') return {
      path: 'First.md', content: 'See [[Second|Next note]] and [[image.png]].', revision: 'one',
      links: [
        { target: 'Second', label: 'Next note', kind: 'note', path: 'Second.md' },
        { target: 'image.png', label: 'image.png', kind: 'file', path: 'E:/vault/image.png' },
      ],
      backlinks: [], graph: { revision: 1, edges: [], nodes: [] },
    }
    if (method === 'libraryfs.notes.read') return {
      path: 'Second.md', content: '# Second note', revision: 'two',
      links: [], backlinks: [{ path: 'First.md', name: 'First' }], graph: { revision: 1, edges: [], nodes: [] },
    }
    return { path: 'Second.md', revision: 'three' }
  })
  const wrapper = mount(LibraryNotesView, { props: { requestRpc, initialRoot: 'E:/vault' } })
  try {
    await flushPromises()
    await wrapper.get('[data-library-note="First.md"]').trigger('click')
    await flushPromises()
    await wrapper.get('a[href="#library-note=Second"]').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Second note')
    await wrapper.get('[data-note-edit]').trigger('click')
    await wrapper.get('textarea').setValue('# Edited')
    await wrapper.get('[data-note-save]').trigger('click')
    await flushPromises()
    expect(requestRpc).toHaveBeenCalledWith('libraryfs.notes.save', {
      root: 'E:/vault', path: 'Second.md', content: '# Edited', revision: 'two',
    })
    await wrapper.get('button[aria-label="笔记关联"]').trigger('click')
    await wrapper.get('[data-note-backlink="First.md"]').trigger('click')
    await flushPromises()
    await wrapper.get('a[href="#library-note=image.png"]').trigger('click')
    expect(wrapper.emitted('open-file')).toEqual([['E:/vault/image.png']])
  } finally {
    wrapper.unmount()
  }
})

it('opens the complete usage example and places where the material was used', async () => {
  const requestRpc = vi.fn(async (method: string) => method === 'artifact.list'
    ? { artifacts: [{ artifact_id: 'glass', name: '玻璃', path: 'glass.md', project_id: 'p1', role: 'deliverable', kind: 'file',
        usage: { entry: '.glass', requires: 'variables.css', example: '<div class="glass"></div>' },
        usage_count: 1, used_in: [{ at: '2026-11-29T12:00:00', where: 'FloatingPanel.vue' }] }] }
    : {})
  const wrapper = mount(MaterialsView, { props: {
    requestRpc, projectId: 'p1', workRoot: 'E:/project', transport: {} as never,
    uploadFiles: async () => {},
  }, attachTo: document.body })
  try {
    await flushPromises()
    await wrapper.get('[data-material-usage-open]').trigger('click')
    const details = document.querySelector('[data-material-usage-details]')
    expect(details?.textContent).toContain('.glass')
    expect(details?.textContent).toContain('variables.css')
    expect(details?.textContent).toContain('<div class="glass"></div>')
    expect(details?.textContent).toContain('FloatingPanel.vue')
  } finally {
    wrapper.unmount()
  }
})

it('renders a CSS material from its actual file and example even with a human-readable name', async () => {
  const requestRpc = vi.fn(async (method: string) => {
    if (method === 'artifact.list') return { artifacts: [{
      artifact_id: 'texture', name: '低透玻璃', path: 'workspace://styles/glass.css', project_id: 'p1',
      role: 'deliverable', kind: 'file', mime_type: 'text/css',
      usage: { entry: '.glass', example: '<button class="glass">确定</button>' },
    }] }
    if (method === 'artifact.text') return { text: '.glass { opacity: .7; }' }
    return {}
  })
  const wrapper = mount(MaterialsView, { props: {
    requestRpc, projectId: 'p1', workRoot: 'E:/project', transport: {} as never,
    uploadFiles: async () => {},
  }, attachTo: document.body })
  try {
    await flushPromises()
    const html = wrapper.get('iframe').attributes('srcdoc')
    expect(html).toContain('.glass { opacity: .7; }')
    expect(html).toContain('<button class="glass">确定</button>')
  } finally {
    wrapper.unmount()
  }
})
