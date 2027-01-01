import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import ManagedDownloads from '@/components/ManagedDownloads.vue'
import { downloadDocumentHeight } from '@/plugins/downloadDocumentLayout'

const { native } = vi.hoisted(() => ({ native: vi.fn() }))
vi.mock('@/split/native', () => ({ hasSplitNative: () => true, splitNative: native }))
afterEach(() => { vi.clearAllMocks() })

it('accepts bounded content height only for the download document', () => {
  expect(downloadDocumentHeight({ plugin: 'easynet', id: 'transfer' }, 892)).toBe(892)
  for (const value of [NaN, Infinity, -1, 0, 100001, '892', 892.5]) {
    expect(downloadDocumentHeight({ plugin: 'easynet', id: 'transfer' }, value)).toBeNull()
  }
  expect(downloadDocumentHeight({ plugin: 'other', id: 'transfer' }, 892)).toBeNull()
  expect(downloadDocumentHeight({ plugin: 'easynet', id: 'proxy' }, 892)).toBeNull()
})

it('keeps processing stages distinct from network percentages and unsupported controls', async () => {
  native.mockImplementation(async (method, { request }) => {
    if (request.kind === 'workshop_download_status') return { busy: true, setup: { state: 'ready' } }
    if (method === 'native_dictation') return { busy: true, phase: 'verify', ready: [] }
    return { supported: false }
  })
  const panel = mount(ManagedDownloads, { props: { visible: true, requestRpc: vi.fn().mockResolvedValue({ ok: true, state: 'downloading', received: 17 }) } })
  try {
    await flushPromises()
    expect(panel.get('[data-download-id="recognition"]').text()).toContain('正在校验')
    expect(panel.get('[data-download-id="workshop"]').text()).toContain('工坊正在训练')
    expect(panel.find('[data-download-id="workshop"]').find('button').exists()).toBe(false)
    expect(panel.find('[data-download-id="reading"]').find('button').exists()).toBe(false)
    expect(panel.get('[data-download-id="update"]').text()).not.toContain('0%')
    expect(panel.findAll('progress')).toHaveLength(0)
    expect(panel.find('[data-download-section="components"]').exists()).toBe(true)
  } finally { panel.unmount() }
})
