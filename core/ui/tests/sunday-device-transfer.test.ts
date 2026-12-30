// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import { listen, type EventCallback } from '@tauri-apps/api/event'
import DeviceFileTransfer from '../src/file-library/DeviceFileTransfer.vue'
import DeviceFiles from '../src/file-library/DeviceFiles.vue'
import { fileLibraryClient } from '../src/file-library/client'

vi.mock('@tauri-apps/api/event', () => ({ listen: vi.fn() }))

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

it('downloads from host folders without looking up projects, while leaving projects as a shortcut', async () => {
  const connect = vi.fn(async () => {})
  const receive = vi.fn(async () => ['E:/资料/demo.bin'])
  const invoke = vi.fn(async (_command: string, payload?: Record<string, unknown>) => {
    expect(payload?.expectedPeer).toBe('pc')
    if (payload?.method === 'libraryfs.roots') return { roots: [{ path: 'E:/资料', name: '资料盘' }] }
    if (payload?.method === 'libraryfs.browse') {
      expect(payload?.params).toMatchObject({ path: 'E:/资料' })
      return { entries: [{ path: 'E:/资料/demo.bin', name: 'demo.bin', size: 12 * 1024 ** 2 }] }
    }
    expect(payload?.method).toBe('core_http')
    expect(payload?.params).toMatchObject({ method: 'GET', path: '/projects' })
    const projects = [{ id: 'p1', name: '设计稿' }, { id: 'p2', name: '项目资料' }]
    const bytes = new TextEncoder().encode(JSON.stringify({ projects }))
    return { status: 200, body_b64: btoa(String.fromCharCode(...bytes)) }
  })
  const wrapper = mount(DeviceFiles, { props: {
    client: fileLibraryClient(invoke, 'mobile'), invoke, transferSelection: receive,
    transfer: { direction: 'download', peer: 'pc', name: '测试电脑', connect },
  } })
  try {
    await flushPromises()
    expect(wrapper.get('.device-files__bar').text()).toBe('测试电脑 · 文件')
    await wrapper.get('.device-files__row').trigger('click')
    await flushPromises()
    await wrapper.get('.device-files__row').trigger('click')
    await flushPromises()
    expect(wrapper.get('.device-files__row').attributes('aria-pressed')).toBe('true')
    await wrapper.get('[data-host-download]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-host-download]').exists()).toBe(false)
    expect(receive).toHaveBeenCalledExactlyOnceWith([{
      file: { owner: { kind: 'paired', peer: 'pc' }, source: 'host', path: 'E:/资料/demo.bin' },
      entry: { name: 'demo.bin', type: 'file', size: 12 * 1024 ** 2 },
    }])
    expect(invoke.mock.calls.map(([, args]) => args?.method)).toEqual(['libraryfs.roots', 'libraryfs.browse'])

    await wrapper.get('.device-files__back').trigger('click')
    await wrapper.get('.device-files__extra').trigger('click')
    await flushPromises()
    expect(wrapper.get('.device-files__bar').text()).toBe('测试电脑 · 项目')
    expect(wrapper.findAll('.device-files__row').map(row => row.text())).toEqual(['设计稿', '项目资料'])
  } finally {
    wrapper.unmount()
  }
})

it('starts native host download only for the pinned peer and waits for its matching receipt', async () => {
  let emit: EventCallback<unknown> | undefined
  const cleanup = vi.fn()
  vi.mocked(listen).mockImplementationOnce(async (_event, handler) => {
    emit = handler as EventCallback<unknown>
    return cleanup
  })
  const id = '1'.repeat(32)
  const path = 'E:/outside-project.bin'
  const invoke = vi.fn(async (command: string, params?: Record<string, unknown>) => {
    if (command === 'p2p_status') return { transfers: [] }
    expect(command).toBe('p2p_call')
    expect(params).toMatchObject({
      method: 'file-library/send-host-file', expectedPeer: 'pc', params: { id, path },
    })
    return { requested: true, id }
  })
  const client = fileLibraryClient(invoke, 'mobile')
  const source = { owner: { kind: 'paired' as const, peer: 'pc' }, source: 'host' as const, path }
  await expect(client.share(source, 'other', id)).rejects.toThrow('原件设备已切换')
  expect(invoke).not.toHaveBeenCalled()
  let finished = false
  const done = client.share(source, 'pc', id).then(() => { finished = true })
  await flushPromises()
  const receipt = { id, direction: 'receive', state: 'completed' }
  emit?.({ event: 'p2p-state', id: 1, payload: { transfers: [{ ...receipt, expectedPeer: 'other' }] } })
  await flushPromises()
  expect(finished).toBe(false)
  emit?.({ event: 'p2p-state', id: 1, payload: { transfers: [{ ...receipt, expectedPeer: 'pc' }] } })
  await done
  expect(cleanup).toHaveBeenCalledOnce()
})
