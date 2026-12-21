import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import LocalFilesView from '@/components/LocalFilesView.vue'

const folderA = 'X:/synthetic-folder-a'
const folderB = 'X:/synthetic-folder-b'
const item = (directory: string, name: string, isDir = false) => ({
  path: directory + '/' + name, name, directory, extension: isDir ? '' : 'txt',
  is_dir: isDir, size: 24, modified_at: '', kind: isDir ? 'folder' : 'other',
})
const linked = item(folderA, 'link.txt')
const sibling = item(folderA, 'manual.txt')
const elsewhere = item(folderB, 'manual.txt')
const folder = item('X:', 'synthetic-folder-a', true)
type FileItem = typeof linked
type RpcReply = Record<string, unknown>
type MockReply = RpcReply | Promise<RpcReply>

function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (error: Error) => void
  const promise = new Promise<T>((res, rej) => { resolve = res; reject = rej })
  return { promise, resolve, reject }
}

const listing = (path: string, entries: FileItem[]) => ({ path, parent: 'X:/', entries, total: entries.length })
const content = (file: FileItem) => 'Synthetic preview: ' + file.path

async function scenario(options: {
  requested?: FileItem
  stat?: (file: FileItem) => MockReply
  firstBrowse?: () => MockReply
  linkPreview?: () => MockReply
}, check: (api: {
  browse: (path: string) => Promise<void>
  choose: (file: FileItem) => Promise<void>
  close: () => Promise<void>
  body: () => string | undefined
  shows: (file: FileItem) => boolean
  text: () => string
  paths: (method: string) => unknown[]
}) => Promise<void>) {
  const requested = options.requested ?? linked
  const entries = [linked, sibling, elsewhere]
  let first = true
  const rpc = vi.fn(async (method: string, params: Record<string, unknown> = {}) => {
    if (method === 'libraryfs.status') return { state: 'ready', available: true }
    if (method === 'libraryfs.roots') return { roots: [] }
    if (method === 'libraryfs.collection.list') return { collections: [] }
    if (method === 'libraryfs.stat' && params.path === requested.path) {
      return options.stat ? options.stat(requested) : { item: requested }
    }
    if (method === 'libraryfs.browse') {
      if (params.path === folderA && first) {
        first = false
        if (options.firstBrowse) return options.firstBrowse()
      }
      const path = String(params.path)
      return listing(path, entries.filter(file => file.directory === path))
    }
    if (method === 'libraryfs.preview') {
      const file = entries.find(file => file.path === params.path)
      if (!file) throw new Error('Unexpected fixture preview')
      if (file === linked && options.linkPreview) return options.linkPreview()
      return { ...file, text: content(file), text_editable: true }
    }
    return {}
  })
  const view = mount(LocalFilesView, { props: { requestRpc: rpc, requestedFile: requested.path } })
  try {
    await flushPromises()
    await check({
      async browse(path) {
        await view.get('button[aria-label="直接输入路径"]').trigger('click')
        const field = view.get('input[aria-label="直接输入路径"]')
        await field.setValue(path)
        await field.trigger('keydown.enter')
        await flushPromises()
      },
      async choose(file) {
        await view.get('[data-path="' + file.path + '"]').trigger('click')
        await flushPromises()
      },
      async close() {
        await view.get('button[aria-label="关闭预览"]').trigger('click')
        await flushPromises()
      },
      body() {
        const preview = view.find('[data-library-preview-text]')
        return preview.exists() ? preview.text() : undefined
      },
      shows: file => view.find('[data-path="' + file.path + '"]').exists(),
      text: () => view.text(),
      paths: method => rpc.mock.calls.filter(([name]) => name === method).map(([, params]) => params?.path),
    })
  } finally { view.unmount() }
}

describe('LocalFilesView initial file link ownership', () => {
  it('keeps the later directory and preview when the original directory response is late', async () => {
    const first = deferred<RpcReply>()
    await scenario({ firstBrowse: () => first.promise }, async ui => {
      expect(ui.paths('libraryfs.browse')).toEqual([folderA])
      await ui.browse(folderB)
      await ui.choose(elsewhere)
      expect(ui.body()).toBe(content(elsewhere))
      first.resolve(listing(folderA, [linked, sibling]))
      await flushPromises()
      expect(ui.shows(elsewhere)).toBe(true)
      expect(ui.body()).toBe(content(elsewhere))
      expect(ui.paths('libraryfs.preview')).toEqual([elsewhere.path])
    })
  })

  it('keeps a manual file chosen in the same directory on a newer request', async () => {
    const first = deferred<RpcReply>()
    await scenario({ firstBrowse: () => first.promise }, async ui => {
      expect(ui.paths('libraryfs.browse')).toEqual([folderA])
      await ui.browse(folderA)
      expect(ui.paths('libraryfs.browse')).toEqual([folderA, folderA])
      await ui.choose(sibling)
      expect(ui.body()).toBe(content(sibling))
      first.resolve(listing(folderA, [linked, sibling]))
      await flushPromises()
      expect(ui.body()).toBe(content(sibling))
      expect(ui.paths('libraryfs.preview')).toEqual([sibling.path])
    })
  })

  it('does not reopen an explicitly closed preview while the original link is pending', async () => {
    const first = deferred<RpcReply>()
    await scenario({ firstBrowse: () => first.promise }, async ui => {
      await ui.browse(folderA)
      await ui.choose(sibling)
      expect(ui.body()).toBe(content(sibling))
      await ui.close()
      expect(ui.body()).toBeUndefined()
      first.resolve(listing(folderA, [linked, sibling]))
      await flushPromises()
      expect(ui.body()).toBeUndefined()
      expect(ui.paths('libraryfs.preview')).toEqual([sibling.path])
    })
  })

  it('does not start a directory read after a late initial stat', async () => {
    const stat = deferred<RpcReply>()
    await scenario({ stat: () => stat.promise }, async ui => {
      expect(ui.paths('libraryfs.stat')).toEqual([linked.path])
      expect(ui.paths('libraryfs.browse')).toEqual([])
      await ui.browse(folderB)
      stat.resolve({ item: linked })
      await flushPromises()
      expect(ui.paths('libraryfs.browse')).toEqual([folderB])
      expect(ui.shows(elsewhere)).toBe(true)
      expect(ui.body()).toBeUndefined()
    })
  })

  it('does not report an earlier stat failure over a newer preview', async () => {
    const stat = deferred<RpcReply>()
    await scenario({ stat: () => stat.promise }, async ui => {
      await ui.browse(folderB)
      await ui.choose(elsewhere)
      expect(ui.body()).toBe(content(elsewhere))
      stat.reject(new Error('Retired synthetic stat error'))
      await flushPromises()
      expect(ui.text()).not.toContain('Retired synthetic stat error')
      expect(ui.body()).toBe(content(elsewhere))
    })
  })

  it('opens an intentional initial file link and allows closing it', async () => {
    await scenario({}, async ui => {
      expect(ui.paths('libraryfs.browse')).toEqual([folderA])
      expect(ui.paths('libraryfs.preview')).toEqual([linked.path])
      expect(ui.shows(linked)).toBe(true)
      expect(ui.body()).toBe(content(linked))
      await ui.close()
      expect(ui.body()).toBeUndefined()
    })
  })

  it('initially opens a directory without requesting a file preview', async () => {
    await scenario({ requested: folder }, async ui => {
      expect(ui.paths('libraryfs.browse')).toEqual([folderA])
      expect(ui.paths('libraryfs.preview')).toEqual([])
      expect(ui.shows(linked)).toBe(true)
      expect(ui.body()).toBeUndefined()
    })
  })

  it('shows a current initial stat error without touching the directory or preview', async () => {
    await scenario({ stat: () => ({ error: 'Current synthetic stat error' }) }, async ui => {
      expect(ui.text()).toContain('Current synthetic stat error')
      expect(ui.paths('libraryfs.browse')).toEqual([])
      expect(ui.paths('libraryfs.preview')).toEqual([])
    })
  })

  it('retains the normal current directory warning and valid direct-file preview', async () => {
    await scenario({ firstBrowse: () => ({ error: 'Current synthetic directory warning' }) }, async ui => {
      expect(ui.text()).toContain('Current synthetic directory warning')
      expect(ui.body()).toBe(content(linked))
    })
  })

  it('honors a close after an accepted initial preview has begun loading', async () => {
    const preview = deferred<RpcReply>()
    await scenario({ linkPreview: () => preview.promise }, async ui => {
      expect(ui.paths('libraryfs.preview')).toEqual([linked.path])
      await ui.close()
      preview.resolve({ ...linked, text: content(linked), text_editable: true })
      await flushPromises()
      expect(ui.body()).toBeUndefined()
      expect(ui.paths('libraryfs.preview')).toEqual([linked.path])
    })
  })
})
