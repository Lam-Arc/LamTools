import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import TransferView from '../../src/lamtools_core/plugins/bundled/network-exploration/ui/src/TransferView.vue'
import UiSelect from '@/components/UiSelect.vue'

function fixture(status: string, backend?: string) {
  const row = { gid: 'original', filename: 'fixture.bin', directory: 'E:/fixture', status, backend,
    completedLength: '30', totalLength: '100', canRetry: status === 'error' }
  const session = { busy: '', state: { proxy: { running: false } }, tasks: [row], run: vi.fn().mockResolvedValue({ result: 'original' }), loadTasks: vi.fn(), openFile: vi.fn() }
  const w = mount(TransferView, { props: { session, focus: { gid: row.gid, sequence: 1 } } })
  return { w, session }
}

it.each(['waiting', 'active', 'paused'])('does not offer unsupported aria2 tuning or queue position on a %s pinned HTTP row', async status => {
  const { w, session } = fixture(status, 'pinned_http')
  try {
    await flushPromises()
    expect(w.get('.download-row__expanded .download-detail-path').text()).toContain('E:/fixture')
    expect({ limit: w.find('[data-transfer-task-limit]').exists(), priority: w.findAll('.download-detail-controls > button').length }).toEqual({ limit: false, priority: 0 })
    const primary = status === 'paused' ? 'resume' : 'pause'
    await w.get(`[data-task-action="${primary}"]`).trigger('click')
    await w.get('[data-task-action="cancel"]').trigger('click')
    await flushPromises()
    expect(session.run.mock.calls).toEqual([
      ['transfer.action', { gid: 'original', action: primary }],
      ['transfer.action', { gid: 'original', action: 'cancel' }],
    ])
  } finally { w.unmount() }
})

it.each([undefined, 'aria2'])('preserves the existing aria2 queue controls (%s backend)', async backend => {
  const { w, session } = fixture('waiting', backend)
  try {
    await flushPromises()
    w.get('[data-transfer-task-limit]').getComponent(UiSelect).vm.$emit('update:modelValue', '5242880')
    await flushPromises()
    expect(session.run).toHaveBeenCalledWith('transfer.action', { gid: 'original', action: 'limit', bytes_per_second: 5242880 }, expect.any(String))
    const priority = w.findAll('.download-detail-controls > button')
    expect(priority).toHaveLength(1)
    await priority[0].trigger('click')
    await flushPromises()
    expect(session.run).toHaveBeenCalledWith('transfer.action', { gid: 'original', action: 'first' })
  } finally { w.unmount() }
})

it.each(['error', 'recoverable', 'complete', 'removed'])('preserves existing pinned HTTP %s controls', async status => {
  const { w, session } = fixture(status, 'pinned_http')
  try {
    await flushPromises()
    expect(w.find('[data-transfer-task-limit]').exists()).toBe(false)
    const actions = w.findAll('[data-task-action]').map(x => x.attributes('data-task-action'))
    expect(actions).toEqual(status === 'error' ? ['retry'] : status === 'recoverable' ? ['resume', 'cancel'] : [])
    if (status === 'complete') {
      await w.get('[data-task-open]').trigger('click')
      await w.get('.download-detail-controls button').trigger('click')
      await flushPromises()
      expect(session.openFile).toHaveBeenCalledOnce()
      expect(session.run).toHaveBeenCalledWith('transfer.verify', { gid: 'original' })
    } else if (status === 'error') {
      await w.get('[data-task-action="retry"]').trigger('click')
      await flushPromises()
      expect(session.run).toHaveBeenCalledWith('transfer.action', { gid: 'original', action: 'retry' })
    }
  } finally { w.unmount() }
})
