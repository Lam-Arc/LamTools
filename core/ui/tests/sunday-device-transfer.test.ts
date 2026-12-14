// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import DeviceFileTransfer from '../src/file-library/DeviceFileTransfer.vue'

it('uses the library full screen, waits for bottom confirmation and retries only unfinished items', async () => {
  const sent: { path: string; id: string }[] = []
  const invoke = async (command: string, payload?: Record<string, unknown>) => {
    if (command === 'core_http') {
      const projects = [{ id: 'p', name: 'Project' }]
      const entries = ['a.txt', 'b.txt'].map(name => ({ name, type: 'file', size: 10 }))
      return { status: 200, body: JSON.stringify(payload?.path === '/projects' ? { projects } : { entries }) }
    }
    if (command === 'p2p_send_local_project_file') {
      expect(payload?.expectedPeer).toBe('pc')
      expect(payload?.projectId).toBe('p')
      const id = String(payload?.id)
      sent.push({ path: String(payload?.path), id })
      if (sent.length === 2) throw new Error('interrupted')
      return { id, completed: true }
    }
    throw new Error('unexpected command: ' + command)
  }
  const proto = HTMLDialogElement.prototype
  const saved = Object.getOwnPropertyDescriptors(proto)
  Object.defineProperties(proto, {
    showModal: { value: vi.fn(), configurable: true },
    close: { value: vi.fn(), configurable: true },
  })
  const wrapper = mount(DeviceFileTransfer, { props: { peer: 'pc', name: 'PC', invoke, connect: async () => {} } })
  try {
    expect(wrapper.findAll('[data-file-direction]').map(el => el.attributes('data-file-direction'))).toEqual(['send', 'download'])
    await wrapper.get('[data-file-direction="send"]').trigger('click')
    await flushPromises()
    expect(wrapper.classes()).toContain('device-file-sheet--full')
    await wrapper.get('.device-files__row').trigger('click')
    await flushPromises()
    const files = wrapper.findAll('.file-library-project__row')
    expect(files).toHaveLength(2)
    await files[0].trigger('click')
    await files[1].trigger('click')
    await flushPromises()
    expect(sent).toHaveLength(0)
    const transfer = () => wrapper.get('.file-library-project__actions--transfer button')
    expect(transfer().text()).toContain('上传 2 项')
    await transfer().trigger('click')
    await flushPromises()
    expect(sent.map(x => x.path)).toEqual(['a.txt', 'b.txt'])
    expect(transfer().text()).toContain('上传 1 项')
    await transfer().trigger('click')
    await flushPromises()
    expect(sent[2]).toEqual(sent[1])
    expect(sent).toHaveLength(3)
    expect(wrapper.find('.file-library-project__actions--transfer').exists()).toBe(false)
  } finally {
    wrapper.unmount()
    for (const name of ['showModal', 'close'] as const) {
      if (saved[name]) Object.defineProperty(proto, name, saved[name])
      else Reflect.deleteProperty(proto, name)
    }
  }
})
