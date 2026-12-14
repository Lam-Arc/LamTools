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

it('opens drives first, follows a real folder, supports back and leaves no empty-index query', async () => {
  const { wrapper: w, calls, invoke } = await openLibrary()
  expect(calls('libraryfs.search')).toHaveLength(0)
  expect(calls('libraryfs.roots')[0][1]).toMatchObject({ include_home: true })
  expect(w.findAll('[data-home-drive]').map(b => b.attributes('title'))).toEqual(['C:\\', 'E:\\'])
  expect(w.findAll('[data-home-drive] progress')).toHaveLength(1)
  expect(w.get('[data-home-drive] progress').attributes('value')).toBe('76')
  expect(w.text()).not.toContain('1,241,954')
  expect(invoke).toHaveBeenCalledWith('p2p_inbox_get')
  for (const [key, path] of [['download', 'E:/EasyNet'], ['transfer', 'E:/Received'], ['project', 'C:/Sunday/Projects']]) {
    const link = w.get('[data-home-folder="' + key + '"]')
    expect(link.attributes('title')).toBe(path)
    await link.trigger('click')
    await flushPromises()
    expect(calls('libraryfs.browse').at(-1)?.[1]?.path).toBe(path)
    await w.get('button[aria-label="后退"]').trigger('click')
    await flushPromises()
    expect(w.find('[data-home-drive]').exists()).toBe(true)
  }
  await w.get('[data-home-drive]').trigger('click')
  await flushPromises()
  expect(calls('libraryfs.browse').at(-1)?.[1]?.path).toBe('C:\\')
  await w.get('button[aria-label="上一级"]').trigger('click')
  await flushPromises()
  await w.get('input[type="search"]').setValue('  ')
  await w.get('input[type="search"]').trigger('keydown.enter')
  await flushPromises()
  expect(calls('libraryfs.search')).toHaveLength(0)
  expect(w.find('.lf-item').exists()).toBe(false)
})

it('cancels an outstanding search on keyboard clear; a late page cannot cover home', async () => {
  let finish!: (data: unknown) => void
  const { wrapper: w, calls } = await openLibrary(method => method === 'libraryfs.search'
    ? new Promise(resolve => { finish = resolve }) : undefined)
  const search = w.get('input[type="search"]')
  await search.setValue('Sunday')
  await search.trigger('keydown.enter')
  await flushPromises()
  expect(calls('libraryfs.search')).toHaveLength(1)
  await search.setValue('')
  await flushPromises()
  expect(w.find('[data-home-drive]').exists()).toBe(true)
  expect(calls('libraryfs.search.cancel')).toHaveLength(1)
  finish({ items: [sample], total: 1 })
  await flushPromises()
  expect(w.find('.lf-item').exists()).toBe(false)
  expect(calls('libraryfs.search')).toHaveLength(1)
})

it('keeps explicit file type filters working and resets to drives', async () => {
  const { wrapper: w, calls } = await openLibrary()
  await w.get('[aria-label="筛选"]').trigger('click')
  await w.findAll('.lf-chips button').find(b => b.text() === '文档')!.trigger('click')
  await flushPromises()
  expect(calls('libraryfs.search')[0][1]).toMatchObject({ kinds: ['document'] })
  expect(w.find('[data-home-drive]').exists()).toBe(false)
  await w.get('[aria-label="显示全部类型"]').trigger('click')
  await flushPromises()
  expect(w.find('[data-home-drive]').exists()).toBe(true)
  expect(calls('libraryfs.search')).toHaveLength(1)
})

it('lists only successful library visits, normalizes icon paths, reopens locally and clears only the record', async () => {
  const { wrapper: w, calls } = await openLibrary()
  await w.get('[data-home-drive]').trigger('click')
  await flushPromises()
  const row = w.get('.lf-item')
  await vi.waitFor(() => expect(row.get('img.lf-native-icon').attributes('src')).toBe('data:image/png;base64,' + icon))
  await row.trigger('click')
  await flushPromises()
  expect(w.get('.lf-preview-head img').attributes('src')).toBe('data:image/png;base64,' + icon)
  await w.get('[aria-label="全部磁盘"]').trigger('click')
  await flushPromises()
  expect(w.findAll('.lf-item')).toHaveLength(1)
  expect(w.get('.lf-item').text()).toContain('Sunday.EXE')
  expect(JSON.stringify(localStorage)).not.toContain('never keep this text')
  expect(calls('libraryfs.open')).toHaveLength(0)
  await w.get('[data-library-section="materials"]').trigger('click')
  await w.get('[data-library-section="local"]').trigger('click')
  await flushPromises()
  await w.get('.lf-item').trigger('click')
  await flushPromises()
  expect(calls('libraryfs.preview')).toHaveLength(2)
  await w.get('[aria-label="全部磁盘"]').trigger('click')
  await flushPromises()
  expect(w.findAll('.lf-item')).toHaveLength(1)
  await w.get('[data-home-clear]').trigger('click')
  await w.get('[data-home-clear-confirm]').trigger('click')
  expect(w.find('.lf-item').exists()).toBe(false)
  expect(calls('libraryfs.file.operate')).toHaveLength(0)
})

it('does not guess paths when settings are missing or expose network icons', async () => {
  const { wrapper: w, invoke, calls } = await openLibrary(method => {
    if (method === 'libraryfs.roots') return { roots }
    if (method === 'easynet.status') return Promise.reject(new Error('offline'))
    if (method === 'libraryfs.browse') return { path: 'C:\\', entries: [
      { ...sample, path: '\\\\remote\\offline\\hidden.exe' }, { ...sample, is_dir: true, path: 'C:/folder.exe' },
    ] }
  })
  invoke.mockRejectedValueOnce(new Error('unavailable'))
  await w.get('[aria-label="刷新"]').trigger('click')
  await flushPromises()
  expect(w.findAll('[data-home-folder]')).toHaveLength(0)
  await w.get('[data-home-drive]').trigger('click')
  await flushPromises()
  await new Promise(resolve => setTimeout(resolve, 90))
  expect(calls('libraryfs.thumbs')).toHaveLength(0)
  expect(w.findAll('svg[data-file-icon="application"]')).toHaveLength(1)
  expect(w.findAll('.lf-item svg[data-file-icon="folder"]')).toHaveLength(1)
})

it('distinguishes files by silhouette as well as color, including upper-case, uncommon and unknown types', () => {
  const glyphs = new Set<string>()
  for (const name of ['a.EXE', 'b.dll', 'x.msi', 'd.PDF', 's.docx', 'q.xlsx', 'l.pptx', 'a.zip', 'x.md', 'x.js',
    'x.JSON', 'm.ps1', 'n.py', 'r.txt', 'd.sqlite', 'f.ttf', 'j.wav', 'c.mkv', 'a.jpg', 'p.svg', 's.psd', 'v.blend',
    'f.iso', 't.lnk', 'e.srt', 'p.epub', 'r.toml', 'z.unknown']) {
    const icon = mount(FluentFileIcon, { props: { path: name } })
    const shapes = icon.findAll('path').map(p => p.attributes('d')).join(' ')
    expect(shapes.length, name).toBeGreaterThan(10)
    expect(glyphs.has(shapes), name).toBe(false)
    glyphs.add(shapes)
    icon.unmount()
  }
})

it('tracks only successful filesystem actions, including directory moves, without leaking paths to Windows history', () => {
  const visits = createLibraryActivity(localStorage)
  const dir = { ...sample, path: 'E:/Film', is_dir: true }
  visits.add(dir, 'preview')
  visits.add({ ...sample, missing: true }, 'preview')
  visits.add({ ...sample, path: '\\\\example.invalid\\vault\\other.exe' }, 'preview')
  expect(visits.list()).toHaveLength(0)
  visits.add(sample, 'preview')
  visits.add({ ...sample, path: 'e:\\Film\\sunday.exe' }, 'open')
  expect(visits.list().map(item => item.activity)).toEqual(['打开'])
  visits.apply('rename', [{ path: 'E:/Film', target: 'E:/Studio', status: 'ok' }], [dir])
  expect(visits.list()[0].directory).toBe('E:\\Studio')
  const path = visits.list()[0].path
  visits.apply('copy', [{ path, target: 'E:/Two.exe', status: 'failed' }], visits.list())
  expect(visits.list()).toHaveLength(1)
  visits.apply('copy', [{ path, target: 'E:/Two.exe', status: 'ok' }], visits.list())
  expect(visits.list()[0].name).toBe('Two.exe')
  visits.apply('trash', [{ path: 'E:/Studio', status: 'ok' }], [])
  expect(visits.list().map(item => item.name)).toEqual(['Two.exe'])
  for (let i = 0; i < 25; i++) visits.apply('touch', [{ path: 'C:/' + i + '.md', status: 'ok' }], [])
  expect(visits.list()).toHaveLength(20)
  expect(visits.list()[0].name).toBe('24.md')
  visits.clear()
  expect(visits.list()).toHaveLength(0)
})

it('uses the latest available inbox and does not record failed previews or unrequested file contents', async () => {
  const { wrapper: w, invoke, calls } = await openLibrary(method => {
    if (method === 'libraryfs.preview') return { ...sample, error: 'missing' }
  })
  invoke.mockResolvedValueOnce({ path: 'E:/New', available: true, custom: true, previous: ['E:/Received'] })
  await w.get('[aria-label="刷新"]').trigger('click')
  await flushPromises()
  expect(w.get('[data-home-folder="transfer"]').attributes('title')).toBe('E:/New')
  await w.get('[data-home-drive]').trigger('click')
  await flushPromises()
  await w.get('.lf-item').trigger('click')
  await flushPromises()
  await w.get('[aria-label="全部磁盘"]').trigger('click')
  await flushPromises()
  expect(calls('libraryfs.preview')).toHaveLength(1)
  expect(w.findAll('.lf-item')).toHaveLength(0)
  expect(calls('libraryfs.open')).toHaveLength(0)
})

it('keeps home available when a recent file disappears and the host returns only an error', async () => {
  createLibraryActivity(localStorage).add(sample, 'preview')
  const { wrapper: w, calls } = await openLibrary(method => method === 'libraryfs.preview' ? { error: '文件暂不可用' } : undefined)
  await w.get('.lf-item').trigger('click')
  await flushPromises()
  expect(w.get('.lf-preview-title h3').text()).toBe(sample.name)
  expect(w.get('.lf-preview-body').text()).toContain('文件暂不可用')
  expect(w.get('[aria-label="用系统程序打开"]').attributes('disabled')).toBeDefined()
  expect(w.find('.lf-batchbar').exists()).toBe(false)
  await w.get('[aria-label="关闭预览"]').trigger('click')
  expect(w.findAll('[data-home-drive]')).toHaveLength(2)
  expect(calls('libraryfs.open')).toHaveLength(0)
})

it('opens a note attachment once, then returns to the disk home on a manual tab switch', async () => {
  const { wrapper: w, calls } = await openLibrary(method => {
    if (method === 'libraryfs.stat') return { item: sample }
  })
  await w.get('[data-library-section="notes"]').trigger('click')
  await flushPromises()
  w.getComponent({ name: 'LibraryNotesView' }).vm.$emit('open-file', sample.path)
  await flushPromises()
  expect(calls('libraryfs.preview')).toHaveLength(1)
  await w.get('[data-library-section="materials"]').trigger('click')
  await w.get('[data-library-section="local"]').trigger('click')
  await flushPromises()
  expect(w.findAll('[data-home-drive]')).toHaveLength(2)
  expect(calls('libraryfs.stat')).toHaveLength(1)
  expect(calls('libraryfs.preview')).toHaveLength(1)
  expect(calls('libraryfs.search')).toHaveLength(0)
})

it('recognizes optical drives without making up capacity and preserves the destination of long paths', async () => {
  const { wrapper: w } = await openLibrary(method => {
    if (method === 'libraryfs.roots') return {
      roots: [{ ...roots[1], drive_type: 'optical' }],
      default_project: 'E:\\Projects\\A very long directory\\Sunday\\MyProject',
    }
  })
  expect(w.get('[data-home-drive]').text()).toContain('光驱')
  expect(w.get('[data-home-drive]').find('progress').exists()).toBe(false)
  expect(w.get('[data-home-folder="project"]').text()).toContain('Sunday\\MyProject')
})
