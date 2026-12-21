import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import DirectCallView from '../src/components/DirectCallView.vue'

function deferred() {
  let resolve!: (value: Record<string, unknown>) => void
  let reject!: (reason: Error) => void
  const promise = new Promise<Record<string, unknown>>((yes, no) => { resolve = yes; reject = no })
  return { promise, resolve, reject }
}

function call(id: string, finished = false) {
  return {
    id, model_record_id: 'model', model_id: 'model', display_name: 'Call ' + id, output_type: 'text',
    provider_name: 'Fake', status: finished ? 'completed' : 'running', finished, created_at: '2026-12-04T00:00:00',
    prompts: ['hello'], params: {}, results: [],
  }
}

const model = {
  model_record_id: 'model', model_id: 'model', display_name: 'Test', provider_id: 'fake',
  provider_name: 'Fake', has_api_key: true, output_type: 'text',
}

async function setup() {
  const pendingGets: (ReturnType<typeof deferred> & { id: unknown })[] = []
  const pendingDeletes: (ReturnType<typeof deferred> & { id: unknown })[] = []
  let records = [call('A'), call('B', true)]
  const rpc = vi.fn((method: string, p?: Record<string, unknown>) => {
    if (method === 'direct.catalog') return Promise.resolve({ models: [model] })
    if (method === 'direct.list') return Promise.resolve({ calls: records })
    if (method === 'direct.run') return Promise.resolve({ call: call('A') })
    if (method === 'direct.get' || method === 'direct.delete') {
      const d = { ...deferred(), id: p?.call_id }
      if (method === 'direct.get') pendingGets.push(d)
      else pendingDeletes.push(d)
      return d.promise
    }
    throw new Error(method)
  })
  const view = mount(DirectCallView, { props: { requestRpc: rpc, persistParameters: false } })
  await flushPromises()
  await view.get('[data-direct-input]').setValue('test')
  await view.get('[data-direct-run]').trigger('click')
  await flushPromises()
  await vi.advanceTimersByTimeAsync(400)
  expect(pendingGets.map(get => get.id)).toEqual(['A'])
  return {
    view, pendingGets, pendingDeletes,
    remove: (id: string) => view.findAll('.dc-history-row')
      .find(row => row.find('[data-direct-history="' + id + '"]').exists())!
      .get('.dc-history-remove').trigger('click'),
    finishDelete: (id: string) => {
      records = records.filter(entry => entry.id !== id)
      pendingDeletes.find(entry => entry.id === id)!.resolve({ deleted: true, call_id: id })
    },
  }
}

beforeEach(() => vi.useFakeTimers())
afterEach(() => vi.useRealTimers())

describe('direct-call history deletion and polling', () => {
  it.each(['late result', 'late 404', '404 before acknowledgement'])('removes active A, discards %s, and stops checking A', async arrival => {
    const { view, remove, finishDelete, pendingGets } = await setup()
    try {
      await remove('A')
      if (arrival === '404 before acknowledgement') {
        pendingGets[0].reject(new Error('call missing 404'))
        await flushPromises()
        expect(view.find('[role="alert"]').exists()).toBe(false)
      }
      finishDelete('A')
      await flushPromises()
      if (arrival === 'late result') pendingGets[0].resolve({ call: { ...call('A'), display_name: 'late A' } })
      if (arrival === 'late 404') pendingGets[0].reject(new Error('call missing 404'))
      await flushPromises()
      await vi.advanceTimersByTimeAsync(2400)
      expect(view.find('[role="alert"]').exists()).toBe(false)
      expect(view.find('[data-direct-results]').exists()).toBe(false)
      expect(view.find('[data-direct-history="A"]').exists()).toBe(false)
      expect(view.find('[data-direct-cancel]').exists()).toBe(false)
      expect(pendingGets).toHaveLength(1)
    } finally { view.unmount() }
  })

  it('deleting B while A is selected does not stop the active A poll', async () => {
    const { view, remove, finishDelete, pendingGets } = await setup()
    try {
      await remove('B')
      finishDelete('B')
      await flushPromises()
      pendingGets[0].resolve({ call: { ...call('A'), display_name: 'A still polling' } })
      await flushPromises()
      await vi.advanceTimersByTimeAsync(600)
      expect(pendingGets.map(get => get.id)).toEqual(['A', 'A'])
      expect(view.get('[data-direct-results]').text()).toContain('A still polling')
      expect(view.find('[data-direct-history="B"]').exists()).toBe(false)
    } finally { view.unmount() }
  })

  it('resumes the same A poll only if the server fails to delete A', async () => {
    const { view, remove, pendingGets, pendingDeletes } = await setup()
    try {
      await remove('A')
      pendingGets[0].reject(new Error('obsolete result'))
      await flushPromises()
      expect(view.find('[role="alert"]').exists()).toBe(false)
      pendingDeletes[0].reject(new Error('record file is busy'))
      await flushPromises()
      expect(view.get('[role="alert"]').text()).toContain('record file is busy')
      expect(view.find('[data-direct-history="A"]').exists()).toBe(true)
      await vi.advanceTimersByTimeAsync(400)
      expect(pendingGets.map(get => get.id)).toEqual(['A', 'A'])
      pendingGets[1].resolve({ call: call('A', true) })
      await flushPromises()
      expect(view.get('[data-direct-results]').text()).toContain('Call A')
      expect(view.find('[data-direct-cancel]').exists()).toBe(false)
    } finally { view.unmount() }
  })

  it('keeps B selected if the user selects B while the server deletes A', async () => {
    const { view, remove, finishDelete, pendingGets } = await setup()
    try {
      await remove('A')
      await view.get('[data-direct-history="B"]').trigger('click')
      finishDelete('A')
      pendingGets[0].resolve({ call: call('A') })
      await flushPromises()
      expect(view.get('[data-direct-results]').text()).toContain('Call B')
      expect(view.get('[data-direct-history="B"]').classes()).toContain('is-active')
      expect(view.find('[data-direct-history="A"]').exists()).toBe(false)
    } finally { view.unmount() }
  })
})
