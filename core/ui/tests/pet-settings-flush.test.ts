// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import CorePetEditor from '../src/components/CorePetEditor.vue'
import PetHotkeyField from '../src/pet/ui/PetHotkeyField.vue'
import { defaultConfig } from '../src/pet/config'
import { patchPetConfig, readPetConfig, updatePetConfig } from '../src/pet/configFile'

vi.mock('@tauri-apps/api/event', () => ({ listen: vi.fn(async () => () => {}) }))
vi.mock('@tauri-apps/api/core', () => ({ invoke: vi.fn(async () => undefined) }))
vi.mock('../src/pet/configFile', () => ({
  hasPetConfigAccess: () => true,
  patchPetConfig: vi.fn(),
  readPetConfig: vi.fn(),
  updatePetConfig: vi.fn(),
}))

beforeEach(() => {
  vi.mocked(patchPetConfig).mockReset().mockImplementation(async () => defaultConfig())
  vi.mocked(readPetConfig).mockReset().mockImplementation(async () => defaultConfig())
  vi.mocked(updatePetConfig).mockReset().mockImplementation(async () => defaultConfig())
})
afterEach(() => vi.restoreAllMocks())

describe('离开桌宠设置时保存最后一次修改', () => {
  it('flushes the last pending edit once when leaving before the debounce ends', async () => {
    const wrapper = mount(CorePetEditor)
    await flushPromises()
    const hotkey = wrapper.getComponent(PetHotkeyField)
    hotkey.vm.$emit('commit', 'Ctrl+Alt+A')
    hotkey.vm.$emit('commit', 'Ctrl+Alt+B')
    wrapper.unmount()
    await flushPromises()
    expect(patchPetConfig).toHaveBeenCalledExactlyOnceWith({ ping: { hotkey: 'Ctrl+Alt+B' } })
  })

  it('serializes the last intent across settings remounts and does not read a stale snapshot', async () => {
    let finish: ((config: ReturnType<typeof defaultConfig>) => void) | undefined
    vi.mocked(patchPetConfig).mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    const oldView = mount(CorePetEditor)
    await flushPromises()
    oldView.getComponent(PetHotkeyField).vm.$emit('commit', 'Ctrl+Alt+A')
    oldView.unmount()
    await flushPromises()
    const reopened = mount(CorePetEditor)
    await flushPromises()
    const readsBeforeFirstWriteFinishes = vi.mocked(readPetConfig).mock.calls.length
    reopened.getComponent(PetHotkeyField).vm.$emit('commit', 'Ctrl+Alt+B')
    reopened.unmount()
    await flushPromises()
    const writesBeforeFirstWriteFinishes = vi.mocked(patchPetConfig).mock.calls.length
    finish?.(defaultConfig())
    await flushPromises()
    expect(readsBeforeFirstWriteFinishes).toBe(1)
    expect(writesBeforeFirstWriteFinishes).toBe(1)
    expect(patchPetConfig).toHaveBeenNthCalledWith(1, { ping: { hotkey: 'Ctrl+Alt+A' } })
    expect(patchPetConfig).toHaveBeenNthCalledWith(2, { ping: { hotkey: 'Ctrl+Alt+B' } })
    expect(patchPetConfig).toHaveBeenCalledTimes(2)
  })

  it('leaves pet updates bound to the chosen record across an immediate exit', async () => {
    const snapshot = defaultConfig()
    const record = (id: string, name: string) => (
      { id, name, visible: true, scale: 1 } as (typeof snapshot.pets)[number]
    )
    snapshot.pets = [record('a', '甲'), record('b', '乙')]
    vi.mocked(readPetConfig).mockResolvedValueOnce(snapshot)
    let write: Record<string, unknown> | undefined
    vi.mocked(updatePetConfig).mockImplementationOnce(async edit => {
      write = edit(snapshot)
      return snapshot
    })
    const wrapper = mount(CorePetEditor)
    await flushPromises()
    const chosen = wrapper.findAll('.pet-settings-row--pet').find(element => element.text().includes('乙'))!
    await chosen.get('input[type="number"]').setValue('1.5')
    await chosen.get('input[type="checkbox"]').setValue(false)
    wrapper.unmount()
    await flushPromises()
    expect(write).toMatchObject({ pets: [
      { id: 'a', visible: true, scale: 1 },
      { id: 'b', visible: false, scale: 1.5 },
    ] })
    expect(patchPetConfig).not.toHaveBeenCalled()
  })

  it('a failed flush is reported and does not block newer settings', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
    vi.mocked(patchPetConfig).mockRejectedValueOnce(new Error('fixture write failed'))
    const first = mount(CorePetEditor)
    await flushPromises()
    first.getComponent(PetHotkeyField).vm.$emit('commit', 'Ctrl+Alt+A')
    first.unmount()
    await flushPromises()
    const second = mount(CorePetEditor)
    await flushPromises()
    second.getComponent(PetHotkeyField).vm.$emit('commit', 'Ctrl+Alt+B')
    second.unmount()
    await flushPromises()
    expect(warn).toHaveBeenCalledWith(expect.stringContaining('Pet settings'), 'fixture write failed')
    expect(patchPetConfig).toHaveBeenNthCalledWith(2, { ping: { hotkey: 'Ctrl+Alt+B' } })
  })
})
