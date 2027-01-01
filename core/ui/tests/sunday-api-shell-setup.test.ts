import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import SundayApiSettings from '@/components/settings/SundayApiSettings.vue'

const { native } = vi.hoisted(() => ({ native: vi.fn() }))
vi.mock('@/split/native', () => ({ splitNative: native }))

it('copies the real installation manifest setup for both local and LAN authentication without copying secrets', async () => {
  native.mockResolvedValue({ base_url: 'http://127.0.0.1:12345', key_file: "C:/Fixture's/sunday-api.key" })
  const original = Object.getOwnPropertyDescriptor(navigator, 'clipboard')
  const copy = vi.fn().mockResolvedValue(undefined)
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: copy } })
  const view = mount(SundayApiSettings)
  try {
    await flushPromises()
    const button = view.findAll('button').find(b => b.text() === '复制 Shell 接入方式')!
    await button.trigger('click')
    await flushPromises()
    expect(copy).toHaveBeenCalledTimes(1)
    const script = copy.mock.calls[0][0] as string
    expect(script).toContain("C:/Fixture''s/sunday-api.json")
    expect(script).toContain('$manifest.requires_core_bearer')
    expect(script).toContain('$env:LAMTOOLS_CORE_API_TOKEN')
    expect(script).toContain('"X-Sunday-API-Key" = $key')
    expect(script).toContain('Authorization = "Bearer " + $key')
    expect(native).toHaveBeenCalledTimes(1)
    expect(native).toHaveBeenCalledWith('native_sunday_api', { action: 'status' })
  } finally {
    view.unmount()
    if (original) Object.defineProperty(navigator, 'clipboard', original)
    else Reflect.deleteProperty(navigator, 'clipboard')
  }
})
