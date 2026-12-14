import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import MemoryView from '../src/components/MemoryView.vue'
import type { CoreDurableRequest } from '../src/durable/api'
import type { CoreProjectClient } from '../src/projects/client'

const A = 'C:/synthetic/a'
const B = 'C:/synthetic/b'
const projects = [
  { id: 'synthetic-a', name: '同名项目', workRoot: A, iconKey: 'folder', colorKey: 'blue' },
  { id: 'synthetic-b', name: '同名项目', workRoot: B, iconKey: 'folder', colorKey: 'green' },
]
type Params = Record<string, unknown>
type Reply = { method: string; params: Params; resolve: (value: unknown) => void; reject: (cause: Error) => void }

const note = (name: string) => ({ path: name + '.md', is_dir: false, size: 1, modified: '', summary: '' })
const core = (tag: string) => ({
  content: 'Synthetic ' + tag,
  versions: [{ id: 'version-' + tag, size: 1, modified: tag.toUpperCase() }],
  dream: { enabled: true, last_error: 'Synthetic status ' + tag },
})

function view() {
  const pending: Reply[] = []
  const requests: Array<{ method: string; params: Params }> = []
  const requestRpc = ((method: string, params: Params) => {
    requests.push({ method, params })
    if (method === 'memory.projects') return Promise.resolve({ projects })
    return new Promise<unknown>((resolve, reject) => pending.push({ method, params, resolve, reject }))
  }) as unknown as CoreDurableRequest
  const client = { list: async () => projects } as unknown as CoreProjectClient
  const wrapper = mount(MemoryView, { props: { platform: 'desktop', requestRpc, client } })
  function take(method: string, root: string) {
    const i = pending.findIndex(call => call.method === method && (call.params.work_root ?? '') === root)
    expect(i, method + ' ' + root).toBeGreaterThanOrEqual(0)
    const [call] = pending.splice(i, 1)
    expect(call.params.scope).toBe(root ? 'project' : 'global')
    return call
  }
  function round(root: string) {
    return { tree: take('memory.tree', root), core: take('memory.core.get', root) }
  }
  async function finish(r: ReturnType<typeof round>, tag: string) {
    r.tree.resolve({ entries: [note(tag)] })
    r.core.resolve(core(tag))
    await flushPromises()
  }
  async function enter(id: 'a' | 'b') {
    await wrapper.get('[data-memory-project="synthetic-' + id + '"]').trigger('click')
  }
  async function back() {
    expect((wrapper.vm as unknown as { handleBack: () => boolean }).handleBack()).toBe(true)
    await flushPromises()
  }
  function entries() {
    return wrapper.findAll('[data-memory-entry]').map(node => node.attributes('data-memory-entry'))
  }
  function busy() { return wrapper.attributes('aria-busy') }
  return { wrapper, take, round, finish, enter, back, entries, requests, busy }
}

describe('MemoryView location freshness', () => {
  it('keeps the current project tree, core summary, quick notes and version choices when previous reads finish later', async () => {
    const s = view()
    try {
      await flushPromises()
      await s.enter('a')
      const old = s.round(A)
      await s.back()
      await s.enter('b')
      await s.finish(s.round(B), 'current-b')
      await s.finish(old, 'old-a')

      expect(s.entries()).toEqual(['current-b.md'])
      expect(s.wrapper.get('[data-memory-core-card]').text()).toContain('Synthetic current-b')
      expect(s.wrapper.text()).not.toContain('Synthetic old-a')
      expect(s.busy()).toBe('false')

      await s.wrapper.get('[data-memory-core-open]').trigger('click')
      s.take('memory.core.get', B).resolve(core('current-b'))
      await flushPromises()
      expect(s.wrapper.get('[data-memory-core-panel]').text()).toContain('Synthetic status current-b')
      expect(s.wrapper.find('[data-memory-core-version="version-old-a"]').exists()).toBe(false)
      await s.wrapper.get('[data-memory-core-version="version-current-b"]').trigger('click')
      await s.wrapper.get('[data-memory-core-restore-confirm]').trigger('click')
      const restore = s.take('memory.core.restore', B)
      expect(restore.params).toEqual({ scope: 'project', work_root: B, version: 'version-current-b' })
      restore.resolve({})
      await flushPromises()
      await s.finish(s.round(B), 'restored-b')
      s.take('memory.core.get', B).resolve(core('restored-b'))
      await flushPromises()
      expect(s.wrapper.get('[data-memory-reader]').text()).toContain('Synthetic restored-b')
    } finally { s.wrapper.unmount() }
  })

  it('distinguishes repeated visits to the same project and lets only its current request change error or loading', async () => {
    const s = view()
    try {
      await flushPromises()
      await s.enter('a')
      const firstA = s.round(A)
      await s.back()
      await s.enter('b')
      const prevB = s.round(B)
      await s.back()
      await s.enter('a')
      const currentA = s.round(A)

      prevB.tree.reject(new Error('Old tree failure'))
      prevB.core.reject(new Error('Old core failure'))
      await flushPromises()
      expect(s.busy()).toBe('true')
      expect(s.wrapper.text()).not.toContain('Old tree failure')
      await s.finish(firstA, 'first-a')
      expect(s.busy()).toBe('true')
      expect(s.entries()).toEqual([])
      expect(s.wrapper.text()).not.toContain('Synthetic first-a')
      await s.finish(currentA, 'current-a')
      expect(s.busy()).toBe('false')
      expect(s.entries()).toEqual(['current-a.md'])
      expect(s.wrapper.get('[data-memory-core-card]').text()).toContain('Synthetic current-a')
    } finally { s.wrapper.unmount() }
  })

  it('shows a current global error and retries it without accepting a retired result or core busy flag', async () => {
    const s = view()
    try {
      await flushPromises()
      await s.enter('a')
      const old = s.round(A)
      await s.back()
      await s.wrapper.get('[data-memory-global]').trigger('click')
      const firstGlobal = s.round('')
      firstGlobal.tree.reject(new Error('Current tree failure'))
      await flushPromises()
      expect(s.wrapper.get('[role="alert"]').text()).toContain('Current tree failure')

      await s.wrapper.get('[role="alert"] button').trigger('click')
      const retry = s.round('')
      await s.finish(retry, 'global-current')
      firstGlobal.core.reject(new Error('Retired refresh failure'))
      await s.finish(old, 'old-a')
      expect(s.entries()).toEqual(['global-current.md'])
      expect(s.wrapper.get('[data-memory-core-card]').text()).toContain('Synthetic global-current')
      expect(s.wrapper.get('[data-memory-core-dream]').attributes('disabled')).toBeUndefined()
      expect(s.wrapper.find('[role="alert"]').exists()).toBe(false)
    } finally { s.wrapper.unmount() }
  })

  it('does not reroute a completed restore or reload a project that the user enters while it finishes', async () => {
    const s = view()
    try {
      await flushPromises()
      await s.enter('a')
      await s.finish(s.round(A), 'a')
      await s.wrapper.get('[data-memory-core-open]').trigger('click')
      s.take('memory.core.get', A).resolve(core('a'))
      await flushPromises()
      await s.wrapper.get('[data-memory-core-version="version-a"]').trigger('click')
      await s.wrapper.get('[data-memory-core-restore-confirm]').trigger('click')
      const restore = s.take('memory.core.restore', A)
      expect(restore.params).toEqual({ scope: 'project', work_root: A, version: 'version-a' })
      await s.back()
      await s.back()
      await s.enter('b')
      await s.finish(s.round(B), 'b')
      const settled = s.requests.length
      restore.resolve({})
      await flushPromises()

      expect(s.requests).toHaveLength(settled)
      expect(s.entries()).toEqual(['b.md'])
      expect(s.wrapper.get('[data-memory-core-card]').text()).toContain('Synthetic b')
    } finally { s.wrapper.unmount() }
  })

  it('retires an editor read when the user changes location before it finishes', async () => {
    const s = view()
    try {
      await flushPromises()
      await s.enter('a')
      await s.finish(s.round(A), 'a')
      await s.wrapper.get('[data-memory-entry="a.md"]').trigger('click')
      s.take('memory.read', A).resolve({ content: 'A reader' })
      await flushPromises()
      await s.wrapper.get('[data-memory-edit]').trigger('click')
      const oldEditor = s.take('memory.read', A)
      await s.back()
      const oldReader = s.take('memory.read', A)
      await s.back()
      await s.back()
      await s.enter('b')
      await s.finish(s.round(B), 'b')
      await s.wrapper.get('[data-memory-entry="b.md"]').trigger('click')
      s.take('memory.read', B).resolve({ content: 'B reader' })
      await flushPromises()
      await s.wrapper.get('[data-memory-edit]').trigger('click')
      const currentEditor = s.take('memory.read', B)
      oldEditor.resolve({ content: 'A retired editor' })
      oldReader.resolve({ content: 'A retired reader' })
      await flushPromises()

      expect(s.wrapper.get('[data-memory-editor] [role="status"]').text()).toContain('正在打开')
      expect(s.wrapper.find('[data-memory-editor-input]').exists()).toBe(false)
      currentEditor.resolve({ content: 'B current editor' })
      await flushPromises()
      const box = s.wrapper.get('[data-memory-editor-input]')
      expect((box.element as HTMLTextAreaElement).value).toBe('B current editor')
      await box.setValue('B normal edit')
      await s.wrapper.get('[data-memory-editor-save]').trigger('click')
      const write = s.take('memory.write', B)
      expect(write.params).toEqual({ scope: 'project', work_root: B, path: 'b.md', content: 'B normal edit' })
      write.resolve({})
      await flushPromises()
      await s.finish(s.round(B), 'b')
      s.take('memory.read', B).resolve({ content: 'B normal edit' })
      await flushPromises()
      expect(s.wrapper.get('[data-memory-reader]').text()).toContain('B normal edit')
    } finally { s.wrapper.unmount() }
  })
})
