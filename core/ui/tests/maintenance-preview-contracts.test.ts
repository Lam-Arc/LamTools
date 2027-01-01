import { describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import Gallery from '../src/design-system/Gallery.vue'
import { createLibraryPreviewData } from '../src/design-system/libraryPreviewData'
import SearchShell from '../src/components/SearchShell.vue'
import WorkflowQueuePanel from '../../src/lamtools_core/plugins/bundled/workflow/ui/WorkflowQueuePanel.vue'
import type { PingRuntime } from '../src/pet/ping/usePingRuntime'

const captured = vi.hoisted(() => ({ ping: null as PingRuntime | null }))
vi.mock('../src/pet/ping/usePingRuntime', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../src/pet/ping/usePingRuntime')>()
  return {
    ...actual,
    createPingRuntime: (...args: Parameters<typeof actual.createPingRuntime>) => {
      const ping = actual.createPingRuntime(...args)
      captured.ping = ping
      return ping
    },
  }
})

describe('existing preview contracts', () => {
  it('can edit example plans without accepting stale saves or touching another preview', async () => {
    const { client } = createLibraryPreviewData()
    const { entries } = await client.listPlanLibrary('demo')
    const { path } = entries[0]
    const original = await client.readFile('demo', path)
    expect(original.revision).toBeTruthy()
    const saved = await client.writeFile('demo', path, '第一次修改', original.revision)
    expect(saved.revision).not.toBe(original.revision)
    await expect(client.writeFile('demo', path, '旧内容', original.revision)).rejects.toThrow(/版本/)
    expect(await client.readFile('demo', path)).toEqual(saved)
    expect((await createLibraryPreviewData().client.readFile('demo', path)).content).toBe(original.content)
  })

  it('reports the initial revision and refuses to write to a new plan at a reused path', async () => {
    const { client } = createLibraryPreviewData()
    const { entry } = await client.createPlanLibraryFile('demo', '测试')
    expect(entry.revision).toBeTruthy()
    expect((await client.readFile('demo', entry.path)).revision).toBe(entry.revision)
    await client.deletePlanLibraryFile('demo', entry.path)
    const next = await client.createPlanLibraryFile('demo', '测试')
    expect(next.entry.revision).not.toBe(entry.revision)
    await expect(client.writeFile('demo', entry.path, '旧草稿', entry.revision)).rejects.toThrow(/版本/)
    expect((await client.readFile('demo', entry.path)).content).toBe('')
  })

  it('provides complete session records and keeps queue actions local', async () => {
    const gallery = mount(Gallery)
    const search = gallery.get('input[aria-label="搜索组件"]')
    await search.setValue('SearchShell')
    await vi.waitFor(() => expect(gallery.findComponent(SearchShell).exists()).toBe(true))
    const sessions = gallery.getComponent(SearchShell).props('sessions')
    expect(sessions.every(session => typeof session.createdAt === 'string' && session.createdAt.length > 0)).toBe(true)
    await search.setValue('WorkflowQueuePanel')
    const queue = gallery.getComponent(WorkflowQueuePanel)
    await gallery.get('.wf-queue-item-main').trigger('click')
    expect(queue.props('selectedItem')?.queue_id).toBe(queue.props('items')?.[0].queue_id)
    queue.props('onEnqueue')?.()
    await gallery.vm.$nextTick()
    expect(queue.props('items')).toHaveLength(2)
    const selected = queue.props('items')?.[1]
    if (!selected) throw new Error('Queued item is missing')
    queue.props('onCancel')?.(selected)
    await gallery.vm.$nextTick()
    expect(queue.props('items')).toHaveLength(1)
    gallery.unmount()
  })

  it('renders the ping specimen with an operational runtime', async () => {
    document.body.innerHTML = '<div id="app"></div>'
    history.replaceState({}, '', '/?only=ping')
    await import('../src/demo/composite-lab')
    expect(document.querySelector('.ping-ring__svg')).toBeTruthy()
    const ping = captured.ping
    expect(ping).toBeTruthy()
    if (!ping) throw new Error('Ping runtime was not created')
    expect(ping.ring.sectors.map(sector => sector.kind)).toEqual(['question', 'note', 'select', 'chat', 'switch'])
    ping.cancelRing()
    expect(ping.ring.visible).toBe(false)
    ping.openRing(310, 230)
    expect(ping.ring.visible).toBe(true)
    expect(ping.ring.pointerX).toBe(310)
    document.body.innerHTML = ''
    history.replaceState({}, '', '/')
  })
})
