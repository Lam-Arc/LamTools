import { mount, flushPromises } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import LibraryHomeView from '@/components/LibraryHomeView.vue'
import DeviceFiles from '@/file-library/DeviceFiles.vue'
import LocalFilesView from '@/components/LocalFilesView.vue'
const invoke = vi.hoisted(() => vi.fn())
vi.mock('@tauri-apps/api/core', () => ({ invoke }))
const wrappers: Array<{unmount(): void}> = []
function create(platform: string) {
  const w = mount(LibraryHomeView, {
    props: { client: { list: async () => [] } as never, requestRpc: async () => ({}), platform },
    global: { stubs: { MaterialsView: true, DeviceFiles: true, LocalFilesView: true } },
  })
  wrappers.push(w)
  return w
}
afterEach(() => { for (const w of wrappers.splice(0)) w.unmount(); invoke.mockReset() })
it('mobile routes file entry to native device files and uses only connected peer', async () => {
  invoke.mockResolvedValue({ connected: true, peer: 'qa-peer' })
  const w = create('mobile')
  await w.get('[data-library-section="local"]').trigger('click')
  await flushPromises()
  expect(w.findComponent(DeviceFiles).exists()).toBe(true)
  expect(w.findComponent(LocalFilesView).exists()).toBe(false)
  expect(w.getComponent(DeviceFiles).props('activePeer')).toBe('qa-peer')
  expect(w.find('[data-file-library-view]').exists()).toBe(true)
  w.getComponent(DeviceFiles).vm.$emit('back')
  await flushPromises()
  expect(w.findComponent(DeviceFiles).exists()).toBe(false)
  expect(w.get('[data-library-section="materials"]').attributes('aria-selected')).toBe('true')
})
it('mobile keeps local library available without a connected PC', async () => {
  invoke.mockRejectedValue(new Error('offline'))
  const w = create('mobile')
  await w.get('[data-library-section="local"]').trigger('click')
  await flushPromises()
  expect(w.findComponent(DeviceFiles).exists()).toBe(true)
  expect(w.getComponent(DeviceFiles).props('activePeer')).toBe('')
})
it('desktop preserves current library route and skips Android native pairing lookup', async () => {
  const w = create('desktop')
  expect(w.findAll('[data-library-section]').map(v=>v.attributes('data-library-section'))).toEqual(['materials','local','notes','memory','plans','wiki'])
  await w.get('[data-library-section="local"]').trigger('click')
  await flushPromises()
  expect(w.findComponent(LocalFilesView).exists()).toBe(true)
  expect(w.findComponent(DeviceFiles).exists()).toBe(false)
  expect(invoke).not.toHaveBeenCalledWith('p2p_status', undefined)
})
