// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import CorePetEditor from '../src/components/CorePetEditor.vue'
import PetHotkeyField from '../src/pet/ui/PetHotkeyField.vue'
import { patchPetConfig, readPetConfig } from '../src/pet/configFile'

vi.mock('@tauri-apps/api/event', () => ({ listen: vi.fn(async () => () => {}) }))
vi.mock('@tauri-apps/api/core', () => ({ invoke: vi.fn(async () => undefined) }))
vi.mock('../src/pet/configFile', async () => {
  const { defaultConfig } = await import('../src/pet/config')
  return {
    hasPetConfigAccess: () => true,
    patchPetConfig: vi.fn(async () => defaultConfig()),
    readPetConfig: vi.fn(async () => defaultConfig()),
  }
})

afterEach(() => { vi.clearAllMocks(); vi.useRealTimers() })

describe('唯一桌宠设置中的 Ping', () => {
  it('把截图与扇区开关合并为一个配置补丁，不误改桌宠开关', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    const wrapper = mount(CorePetEditor)
    await flushPromises()
    try {
      const section = wrapper.findAll('.setting-card').find(card => card.text().includes('Ping 环'))!
      const boxes = section.findAll('input[type="checkbox"]')
      expect(boxes.length).toBeGreaterThan(1)
      expect(boxes.every(box => box.classes().includes('sunday-checkbox'))).toBe(true)
      await boxes[0].setValue(false)
      await boxes[1].setValue(false)
      await vi.advanceTimersByTimeAsync(301)
    } finally { wrapper.unmount() }
    await flushPromises()
    expect(patchPetConfig).toHaveBeenCalledExactlyOnceWith({ ping: {
      autoAttachScreenshot: false, sectors: expect.arrayContaining([expect.objectContaining({ enabled: false })]),
    } })
  })

  it('快捷键录制走同一个持久化入口', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    const wrapper = mount(CorePetEditor)
    await flushPromises()
    wrapper.getComponent(PetHotkeyField).vm.$emit('commit', 'Ctrl+Alt+P')
    await wrapper.vm.$nextTick()
    await vi.advanceTimersByTimeAsync(301)
    wrapper.unmount()
    await flushPromises()
    expect(patchPetConfig).toHaveBeenCalledExactlyOnceWith({ ping: { hotkey: 'Ctrl+Alt+P' } })
  })

  it('设计系统预览可操作，但不读写真实桌宠设置', async () => {
    const wrapper = mount(CorePetEditor, { props: { preview: true } })
    await flushPromises()
    try {
      const section = wrapper.findAll('.setting-card').find(card => card.text().includes('Ping 环'))!
      await section.get('input[type="checkbox"]').setValue(false)
      expect((section.get('input[type="checkbox"]').element as HTMLInputElement).checked).toBe(false)
    } finally { wrapper.unmount() }
    await flushPromises()
    expect(readPetConfig).not.toHaveBeenCalled()
    expect(patchPetConfig).not.toHaveBeenCalled()
  })
})
