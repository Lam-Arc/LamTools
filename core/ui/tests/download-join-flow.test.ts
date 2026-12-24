import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { reactive } from 'vue'
import { afterEach, expect, it, vi } from 'vitest'
import DesktopLocalModels from '@/components/DesktopLocalModels.vue'
import { splitNative } from '@/split/native'
import { downloadReceipt } from '@/transfer/downloadHandoff'
import TransferView from '../../src/lamtools_core/plugins/bundled/network-exploration/ui/src/TransferView.vue'

vi.mock('@/split/native', () => ({ splitNative: vi.fn() }))
enableAutoUnmount(afterEach)

const state = { busy: false, saved: [], enabled: true, active: null, plan: null, error: '' }
const sessionFor = (run = vi.fn()) => reactive({
  busy: '', state: { downloads: [], proxy: { running: false } },
  tasks: [] as { gid: string; filename: string; status: string; totalLength?: number; completedLength?: number; canRetry?: boolean }[],
  run, loadTasks: vi.fn(),
})

it('fires one add for a held user action; it only shows acceptance for an actual gid', async () => {
  let finish!: (value: unknown) => void
  const run = vi.fn(() => new Promise(resolve => { finish = resolve }))
  const session = sessionFor(run)
  const view = mount(TransferView, { props: { session } })
  const input = view.get('input[name=url]')
  await input.setValue('https://example.test/demo.bin')
  await input.trigger('keydown', { key: 'Enter' })
  await input.trigger('keydown', { key: 'Enter' })
  expect(run).toHaveBeenCalledTimes(1)
  expect(view.find('[data-download-join]').exists()).toBe(false)
  finish({ gid: 'real-gid', filename: 'demo.bin', status: 'waiting' })
  await flushPromises()
  expect(view.get('[data-download-join]').attributes('data-gid')).toBe('real-gid')
  expect(view.get('[data-download-join]').text()).toContain('demo.bin')
  session.tasks.push({ gid: 'real-gid', filename: 'demo.bin', status: 'active', totalLength: 100, completedLength: 6 })
  await flushPromises()
  expect(view.get('[data-download-join]').attributes('data-state')).toBe('active')
  expect(view.get('[data-task="real-gid"] progress').attributes('value')).toBe('6')
})

it('focuses a completed or failed task by the same backend gid, without creating work', async () => {
  const session = sessionFor()
  const view = mount(TransferView, { props: { session, focus: { gid: 'target', sequence: 1 } } })
  expect(view.find('.download-row--focused').exists()).toBe(false)
  session.tasks.push(
    { gid: 'not-target', filename: 'same-name.bin', status: 'error' },
    { gid: 'target', filename: 'same-name.bin', status: 'complete' },
  )
  await flushPromises()
  expect(view.get('.download-row--focused').attributes('data-task')).toBe('target')
  expect(view.get('[data-task="target"] [data-task-toggle]').attributes('aria-expanded')).toBe('true')
  expect(view.find('[data-task="not-target"] .download-row__expanded').exists()).toBe(false)
  expect(session.run).not.toHaveBeenCalled()
})

it('keeps the real failure / ordinary retry on the same existing row', async () => {
  const session = sessionFor()
  session.tasks.push({ gid: 'failed', filename: 'bad.bin', status: 'error', canRetry: true })
  const view = mount(TransferView, { props: { session, focus: { gid: 'failed', sequence: 2 } } })
  await flushPromises()
  expect(view.find('[data-task-error]').exists()).toBe(true)
  await view.get('[data-task-action="retry"]').trigger('click')
  expect(session.run).toHaveBeenCalledWith('transfer.action', { gid: 'failed', action: 'retry' })
})

it('keeps models on the current screen until the user opens the existing download', async () => {
  const bridge = vi.mocked(splitNative)
  bridge.mockResolvedValue({ ...state, busy: true, phase: 'weights', transfer: { gid: 'fixture-model', filename: 'weights.bin', status: 'waiting' } })
  const show = vi.fn()
  window.addEventListener('sunday:local-model-download', show)
  try {
    const wrapper = mount(DesktopLocalModels, { props: { embedded: true } })
    await flushPromises()
    expect(wrapper.get('[data-download-join]').attributes('data-gid')).toBe('fixture-model')
    expect(wrapper.find('progress').exists()).toBe(false)
    expect(show).not.toHaveBeenCalled()
    await wrapper.get('[data-download-join] button').trigger('click')
    expect(show).toHaveBeenCalledTimes(1)
    expect(show.mock.calls[0][0].detail.gid).toBe('fixture-model')
  } finally {
    window.removeEventListener('sunday:local-model-download', show)
  }
})

it('never turns a cancel, unknown response, or pending plan into an accepted transfer', async () => {
  expect(downloadReceipt({ gid: 'previous', cancelled: true })).toBeNull()
  expect(downloadReceipt({ task: { gid: 'nested' } })).toBeNull()
  const bridge = vi.mocked(splitNative)
  bridge.mockResolvedValue({ ...state, busy: true, phase: 'component', transfer: null })
  const wrapper = mount(DesktopLocalModels, { props: { embedded: true } })
  await flushPromises()
  expect(wrapper.find('[data-download-join]').exists()).toBe(false)
  expect(wrapper.find('progress').exists()).toBe(false)
})
