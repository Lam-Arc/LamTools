// (兼容档默认推荐 Qwen4，不修改既有模型或默认偏好。)
import { afterEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import DesktopLocalModels from '@/components/DesktopLocalModels.vue'
import { splitNative } from '@/split/native'

vi.mock('@/split/native', () => ({ hasSplitNative: () => true, splitNative: vi.fn() }))
vi.mock('@tauri-apps/api/event', () => ({ listen: vi.fn().mockResolvedValue(() => {}) }))
enableAutoUnmount(afterEach)
const send = vi.mocked(splitNative)
const blank = { busy: false, enabled: true, active: null, saved: [], plan: null, error: '', hub: [] }
const tide = { ...blank, tideCompact: { available: true, context: 262144, minFreeMiB: 8600, message: '' } }
const page = () => mount(DesktopLocalModels, { props: { embedded: true, models: [], providers: [], persistCatalog: vi.fn() } })

it('makes supported Compact first and deploys with one click without sending a binary or a path', async () => {
  send.mockReset().mockResolvedValue(tide)
  const app = page(); await flushPromises()
  expect(app.find('[data-local-tide-deploy]').exists()).toBe(true)
  expect(app.text()).toContain('256K')
  await app.get('[data-local-tide-deploy]').trigger('click')
  await flushPromises()
  expect(send.mock.calls.map(call => call[1])).toEqual([{ action: 'status' }, { action: 'tide_deploy', requestData: { visionEnabled: true } }])
})

it('opens only the native drop surface, leaving the ordinary model deployment available', async () => {
  send.mockReset().mockResolvedValueOnce(tide).mockResolvedValueOnce({ cancelled: true })
  const app = page(); await flushPromises()
  await app.get('[data-local-tide-drop]').trigger('click')
  await flushPromises()
  expect(send.mock.calls.at(-1)?.[1]).toEqual({ action: 'tide_drop_zone' })
  expect(app.find('[data-local-plan]').exists()).toBe(true)
})

it('does not show Tide where the binary or hardware is unavailable', async () => {
  send.mockReset().mockResolvedValue(blank)
  const app = page(); await flushPromises()
  expect(app.find('[data-local-tide-deploy]').exists()).toBe(false)
  expect(app.find('[data-local-tide-drop]').exists()).toBe(false)
})


it('recommends SSD on a detected HDD without moving any files or blocking the old engine', async () => {
  send.mockReset().mockResolvedValue({ ...tide, disk: { path: 'E:\\Models', free: 100, media: 'hdd' } })
  const app = page(); await flushPromises()
  expect(app.get('[data-local-tide-storage-note]').text()).toContain('SSD')
  expect(app.find('[data-local-plan]').exists()).toBe(true)
  expect(send.mock.calls.map(call => call[1])).toEqual([{ action: 'status' }])
})
