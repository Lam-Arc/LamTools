import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import PlanLibraryView from '../src/components/PlanLibraryView.vue'
import { CoreProjectHttpError, createCoreProjectClient, type CorePlanLibraryEntry } from '../src/projects/client'
import { createFakeTransport } from './fake-transport'

enableAutoUnmount(afterEach)

const entry: CorePlanLibraryEntry = {
  name: '说明.md', title: '说明', path: '方案/说明.md', folder: '', revision: 'new-rev',
  status: 'draft', design_status: 'draft', impl_status: 'none', type: '', type_label: '', topic: '',
  related: [], summary: '', favorite: false, size: 0, updated_at: 0,
}
const projectList = [{ id: 'A', name: '项目一' }, { id: 'B', name: '项目二' }]
const listing = {
  dir: '方案', entries: [entry],
  folders: [{ dir: '子目录', path: '方案/子目录', name: '子目录', parent: '', count: 0 }],
}
const file = { name: entry.name, text: '导入的正文' }
const imported = { entry }

function mockClient() {
  const client = createCoreProjectClient(createFakeTransport())
  return {
    ...client,
    listPlanLibrary: vi.fn<typeof client.listPlanLibrary>().mockResolvedValue(listing),
    createPlanLibraryFile: vi.fn<typeof client.createPlanLibraryFile>().mockResolvedValue(imported),
    importPlanLibraryFile: vi.fn<typeof client.importPlanLibraryFile>().mockResolvedValue(imported),
    writeFile: vi.fn<typeof client.writeFile>().mockResolvedValue({ content: file.text, path: entry.path }),
    readFile: vi.fn<typeof client.readFile>().mockResolvedValue({ content: file.text, path: entry.path }),
  }
}

type Picked = { path?: string; name?: string; text?: string } | null
async function open(picker: () => Promise<Picked> = async () => file) {
  const client = mockClient()
  const view = mount(PlanLibraryView, { props: { client, importPlanFile: picker, projects: projectList } })
  const click = async (selector: string) => {
    await view.get(selector).trigger('click')
    await flushPromises()
  }
  await click('[data-plan-project="A"]')
  return {
    view, client, click, start: () => click('[data-library-import]'),
    switchTo: async (id: string) => {
      await click('.library-back')
      await click(`[data-plan-project="${id}"]`)
    },
  }
}

// user:“不要改别人要实现的功能”+(迟到的导入回执不能改变后来打开的项目或文件夹。)
it.each(['B', 'A'])('ignores a picker after leaving A for %s', async id => {
  const picker = Promise.withResolvers<Picked>()
  const { client, start, switchTo } = await open(() => picker.promise)
  await start()
  await switchTo(id)
  picker.resolve({ path: '示例.md' })
  await flushPromises()
  expect(client.importPlanLibraryFile).not.toHaveBeenCalled()
  expect(client.readFile).not.toHaveBeenCalled()
})

it('does not write an old creation into another project or client', async () => {
  const { view, client, start, switchTo } = await open()
  const created = Promise.withResolvers<typeof imported>()
  client.createPlanLibraryFile.mockReturnValueOnce(created.promise)
  await start()
  expect(client.createPlanLibraryFile).toHaveBeenCalledWith('A', '说明', '', '', '')
  await switchTo('B')
  const next = mockClient()
  await view.setProps({ client: next })
  created.resolve(imported)
  await flushPromises()
  expect(client.writeFile).not.toHaveBeenCalled()
  expect(next.writeFile).not.toHaveBeenCalled()
  expect(next.readFile).not.toHaveBeenCalled()
})

it('does not try the next name inside a newly entered folder', async () => {
  const { client, click, start } = await open()
  const created = Promise.withResolvers<typeof imported>()
  client.createPlanLibraryFile.mockReturnValueOnce(created.promise)
  await start()
  await click('[data-library-tab="folders"]')
  await click('[data-library-folder="子目录"]')
  created.reject(new Error('同名方案已存在'))
  await flushPromises()
  expect(client.createPlanLibraryFile).toHaveBeenCalledTimes(1)
  expect(client.writeFile).not.toHaveBeenCalled()
})

it('does not refresh or open in B after a path import finishes in A', async () => {
  const { client, start, switchTo } = await open(async () => ({ path: '示例.md' }))
  const saved = Promise.withResolvers<typeof imported>()
  client.importPlanLibraryFile.mockReturnValueOnce(saved.promise)
  await start()
  await switchTo('B')
  saved.resolve(imported)
  await flushPromises()
  expect(client.importPlanLibraryFile).toHaveBeenCalledWith('A', '示例.md', '')
  expect(client.listPlanLibrary.mock.calls).toEqual([['A'], ['B']])
  expect(client.readFile).not.toHaveBeenCalled()
})

it('does not open a stale reader after an import refresh', async () => {
  const { view, client, start, switchTo } = await open()
  const pending = Promise.withResolvers<typeof listing>()
  client.listPlanLibrary.mockReturnValueOnce(pending.promise)
  await start()
  expect(client.writeFile).toHaveBeenCalledWith('A', entry.path, file.text, 'new-rev')
  await switchTo('B')
  pending.resolve(listing)
  await flushPromises()
  expect(view.find('[data-library-reader]').exists()).toBe(false)
  expect(client.readFile).not.toHaveBeenCalled()
})

it.each(['success', 'failure'])('ignores a late write %s in another project', async result => {
  const { view, client, start, switchTo } = await open()
  const pending = Promise.withResolvers<{ path: string; content: string }>()
  client.writeFile.mockReturnValueOnce(pending.promise)
  await start()
  await switchTo('B')
  if (result === 'success') pending.resolve({ path: entry.path, content: file.text })
  else pending.reject(new Error('A 的写入失败'))
  await flushPromises()
  expect(client.listPlanLibrary.mock.calls).toEqual([['A'], ['B']])
  expect(client.readFile).not.toHaveBeenCalled()
  expect(view.find('[role="alert"]').exists()).toBe(false)
})

it('allows one picker at a time, releases it on cancellation and ignores it after closing', async () => {
  const first = Promise.withResolvers<Picked>()
  const second = Promise.withResolvers<Picked>()
  const picker = vi.fn<() => Promise<Picked>>().mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise)
  const { client, view, start } = await open(picker)
  await start()
  await start()
  expect(picker).toHaveBeenCalledTimes(1)
  first.resolve(null)
  await flushPromises()
  await start()
  expect(picker).toHaveBeenCalledTimes(2)
  view.unmount()
  second.resolve(file)
  await flushPromises()
  expect(client.createPlanLibraryFile).not.toHaveBeenCalled()
})

it('allows the new client to import into the selected folder while the old picker is pending', async () => {
  const first = Promise.withResolvers<Picked>()
  const second = Promise.withResolvers<Picked>()
  const picker = vi.fn<() => Promise<Picked>>().mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise)
  const { client, view, click, start } = await open(picker)
  await click('[data-library-tab="folders"]')
  await click('[data-library-folder="子目录"]')
  await start()
  const next = mockClient()
  await view.setProps({ client: next })
  await flushPromises()
  await click('[data-library-folder="子目录"]')
  await start()
  first.resolve(file)
  await flushPromises()
  await start()
  expect(picker).toHaveBeenCalledTimes(2)
  second.resolve({ path: '示例.md' })
  await flushPromises()
  expect(client.createPlanLibraryFile).not.toHaveBeenCalled()
  expect(next.createPlanLibraryFile).not.toHaveBeenCalled()
  expect(next.importPlanLibraryFile).toHaveBeenCalledExactlyOnceWith('A', '示例.md', '子目录')
  expect(next.readFile).toHaveBeenCalledExactlyOnceWith('A', entry.path)
})

it('keeps the current reader when a delayed path import returns', async () => {
  const { client, start, click } = await open(async () => ({ path: '示例.md' }))
  const pending = Promise.withResolvers<typeof imported>()
  client.importPlanLibraryFile.mockReturnValueOnce(pending.promise)
  await start()
  await click('[data-library-entry]')
  pending.resolve({ entry: { ...entry, path: '方案/示例.md' } })
  await flushPromises()
  expect(client.readFile).toHaveBeenCalledExactlyOnceWith('A', entry.path)
})

it.each([new Error('同名方案已存在'), new CoreProjectHttpError(400, '{"detail":"同名方案已存在"}')])(
  'retries an explicit name collision and writes at the returned revision', async conflict => {
    const { client, start } = await open()
    const second = { ...entry, name: '说明 (2).md', path: '方案/说明 (2).md', revision: 'second' }
    client.createPlanLibraryFile.mockRejectedValueOnce(conflict).mockResolvedValueOnce({ entry: second })
    await start()
    expect(client.createPlanLibraryFile.mock.calls).toEqual([['A', '说明', '', '', ''], ['A', '说明 (2)', '', '', '']])
    expect(client.writeFile).toHaveBeenCalledExactlyOnceWith('A', second.path, file.text, 'second')
    expect(client.readFile).toHaveBeenCalledExactlyOnceWith('A', second.path)
  },
)

it('stops at 50 confirmed name collisions', async () => {
  const { client, start, view } = await open()
  client.createPlanLibraryFile.mockRejectedValue(new Error('同名方案已存在'))
  await start()
  expect(client.createPlanLibraryFile).toHaveBeenCalledTimes(50)
  expect(client.writeFile).not.toHaveBeenCalled()
  expect(view.get('[role="alert"]').text()).toContain('同名方案已存在')
})

it('does not overwrite a file without its creation revision', async () => {
  const { client, start, view } = await open()
  client.createPlanLibraryFile.mockResolvedValueOnce({ entry: { ...entry, revision: '' } })
  await start()
  expect(client.writeFile).not.toHaveBeenCalled()
  expect(view.get('[role="alert"]').text()).toContain('无法确认刚建立的方案版本')
})

it.each([new Error('超时'), new CoreProjectHttpError(400, '{"detail":"非法名称"}'), new CoreProjectHttpError(500, '{"detail":"同名方案已存在"}')])(
  'does not create additional files after an unrelated failure', async failure => {
    const { client, start, view } = await open()
    client.createPlanLibraryFile.mockRejectedValue(failure)
    await start()
    expect(client.createPlanLibraryFile).toHaveBeenCalledTimes(1)
    expect(client.writeFile).not.toHaveBeenCalled()
    expect(view.get('[role="alert"]').text()).toContain(failure.message)
  },
)
