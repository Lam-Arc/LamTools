// @vitest-environment jsdom
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { listen, type EventCallback } from '@tauri-apps/api/event'
import AndroidPanel from '../android/components/RemoteConnectionPanel.vue'
import { readPairedImage } from '../src/file-library/paired-image-preview'

vi.mock('@tauri-apps/api/event', () => ({ listen: vi.fn() }))
vi.mock('@/app/remoteSession.ts', () => import('../android/app/remoteSession'))

const pixel = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='
const photo = '海 #1+.PNG'
const folder = 'E:/原图'
const makeReply = (value: unknown) => ({
  status: 200, body_b64: btoa(String.fromCharCode(...new TextEncoder().encode(JSON.stringify(value)))),
})
let page: VueWrapper
const dialog = Object.getOwnPropertyDescriptors(HTMLDialogElement.prototype)
beforeEach(() => {
  vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible')
  vi.spyOn(document, 'hasFocus').mockReturnValue(true)
  for (const action of ['showModal', 'close'] as const)
    Object.defineProperty(HTMLDialogElement.prototype, action, { configurable: true, value(this: HTMLDialogElement) {
      this.open = action === 'showModal'
    } })
})
afterEach(() => {
  page?.unmount()
  Object.defineProperties(HTMLDialogElement.prototype, dialog)
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  localStorage.clear()
  sessionStorage.clear()
})
async function click(selector: string) {
  await page.get(selector).trigger('click')
  await flushPromises()
}
const row = '.device-files__row'
const download = '[data-host-download]'
const back = '.device-files__back'
const search = 'input[type="search"]'

async function openPicker() {
  let notify: EventCallback<unknown> | undefined
  const received: Array<{ method: string; path: string; id: string; project_id?: string }> = []
  const saved: string[] = []
  const streams: string[] = []
  const state = { peer: 'pc', cancel: 0 }
  vi.mocked(listen).mockImplementation(async (event, handler) => {
    if (event === 'p2p-state') notify = handler as EventCallback<unknown>
    return () => {}
  })
  const invoke = async (cmd: string, args?: Record<string, unknown>) => {
    switch (cmd) {
      case 'p2p_status': return { connected: true, view: 'connected', peer: state.peer, transfers: [] }
      case 'p2p_devices': return { devices: [{ id: 'pc', name: '测试电脑' }], revoked: [] }
      case 'p2p_save_received_file':
        expect(args?.expectedPeer).toBe('pc')
        saved.push(String(args?.id))
        return { id: args?.id, saved: state.cancel !== saved.length }
      case 'p2p_call': {
        expect(args?.expectedPeer).toBe('pc')
        const params = args?.params as { id: string; path: string; project_id?: string }
        switch (args?.method) {
          case 'libraryfs.roots': return { roots: [{ name: '原图', path: folder }] }
          case 'libraryfs.browse': return { entries: [photo, '笔记.txt', '星空.jpg'].map(name =>
            ({ name, path: folder + '/' + name, size: 68 })) }
          case 'core_http':
            if (params.path === '/projects') return makeReply({ projects: [{ id: 'p', name: '作品集' }] })
            if (params.path === '/projects/p/files?path=') return makeReply({ entries: [{ name: photo, type: 'file', size: 68 }] })
            streams.push(params.path)
            return { status: 206, body_b64: pixel, headers: { 'Content-Range': 'bytes 0-67/68' } }
          case 'file-library/send-host-file':
          case 'file-library/send-project-file':
            received.push({ method: args.method, ...params })
            notify?.({ event: 'p2p-state', id: 1, payload: { transfers: [
              { id: params.id, expectedPeer: 'pc', direction: 'receive', state: 'completed' },
            ] } })
            return { requested: true, id: params.id }
        }
      }
    }
    return {}
  }
  vi.stubGlobal('__TAURI_INTERNALS__', { invoke })
  page = mount(AndroidPanel, { props: { platform: 'mobile' }, attachTo: document.body })
  await flushPromises()
  await click('[data-device-files="pc"]')
  await click('[data-file-direction="download"]')
  expect(page.get('dialog.device-file-sheet--full').attributes('aria-label')).toBe('下载到本机')
  return { received, saved, streams, state }
}

it('opens a real paired image without saving and revokes the preview on Back', async () => {
  const create = vi.fn(() => 'blob:pad-preview')
  const revoke = vi.fn()
  vi.stubGlobal('URL', class extends URL { static createObjectURL = create; static revokeObjectURL = revoke })
  const { received, saved, streams } = await openPicker()
  await click(row)
  await click(row)
  expect(page.get('[data-preview-image] img').attributes('src')).toBe('blob:pad-preview')
  expect(create).toHaveBeenCalledWith(expect.objectContaining({ type: 'image/png', size: 68 }))
  expect(streams).toEqual(['/library/raw?path=' + encodeURIComponent(folder + '/' + photo)])
  expect(saved).toEqual([])
  expect(received).toEqual([])
  await click(back)
  expect(revoke).toHaveBeenCalledWith('blob:pad-preview')
  expect(page.find(search).exists()).toBe(true)
  await click(back)
  await click('.device-files__extra')
  await click(row)
  await click(row)
  expect(streams[1]).toBe('/projects/p/files/raw?path=' + encodeURIComponent(photo))
  await click(download)
  expect(received[0]).toMatchObject({ method: 'file-library/send-project-file', project_id: 'p', path: photo })
  expect(saved).toEqual([received[0].id])
  expect(page.find('[data-preview-image]').exists()).toBe(false)
})

it('uses the on-card file path, switches the dock and retries only the unsaved receipt', async () => {
  const { received, saved, streams, state } = await openPicker()
  await click(row)
  await page.get(search).setValue('笔记')
  expect(page.findAll(row).map(el => el.text())).toEqual(['笔记.txt'])
  await page.get(search).setValue('')
  await click('[aria-label="筛选"]')
  await click('[aria-label="文件类型"] button:nth-child(2)')
  expect(page.findAll(row).map(el => el.text())).toEqual([photo, '星空.jpg'])
  await click('[aria-label="多选"]')
  expect(page.find(search).exists()).toBe(false)
  await click(row)
  expect(page.get(row).attributes('aria-pressed')).toBe('true')
  await click('[aria-label="更多"]')
  await click('[aria-label="更多操作"] button:nth-child(2)')
  expect(page.get(download).text()).toContain('下载 2 项')
  state.cancel = 2
  await click(download)
  expect(received.map(r => r.path)).toEqual([folder + '/' + photo, folder + '/星空.jpg'])
  expect(page.get(download).text()).toContain('下载 1 项')
  expect(page.findAll(row).map(r => r.attributes('aria-pressed'))).toEqual(['false', 'true'])
  await click(download)
  expect(saved).toEqual([received[0].id, received[1].id, received[1].id])
  expect(received).toHaveLength(2)
  expect(streams).toEqual([])
  expect(page.find(download).exists()).toBe(false)
  expect(page.find(search).exists()).toBe(true)
})

it('allows long press to select images and rejects a switched peer before sending', async () => {
  const { received, streams, state } = await openPicker()
  await click(row)
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  page.get(row).element.dispatchEvent(new MouseEvent('pointerdown', { button: 0, clientX: 40, clientY: 50 }))
  await vi.advanceTimersByTimeAsync(525)
  await page.get(row).trigger('pointerup')
  await click(row)
  expect(page.get(download).text()).toContain('下载 1 项')
  state.peer = 'other'
  await click(download)
  expect(received).toEqual([])
  expect(streams).toEqual([])
  expect(page.get(download).text()).toContain('下载 1 项')
  await click(back)
  expect(page.find(search).exists()).toBe(true)
})

it('bounds paired reads, validates response offsets and ignores a late image after leaving', async () => {
  const gate = new AbortController()
  const file = { owner: { kind: 'paired' as const, peer: 'pc' }, path: 'E:/a.jpg', source: 'host' as const }
  const bad = vi.fn(async () => ({ status: 206, body_b64: pixel, headers: { 'content-range': 'bytes 1-68/69' } }))
  await expect(readPairedImage(bad, file, 34 * 1024 ** 2, gate.signal)).rejects.toThrow('32 MiB')
  expect(bad).not.toHaveBeenCalled()
  await expect(readPairedImage(bad, file, 68, gate.signal)).rejects.toThrow('数据不完整')
  const late = async () => { gate.abort(); return { status: 200, body_b64: pixel } }
  await expect(readPairedImage(late, file, 68, gate.signal)).rejects.toMatchObject({ name: 'AbortError' })
})
