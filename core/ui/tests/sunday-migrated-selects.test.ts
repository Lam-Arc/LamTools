import { mount, flushPromises, enableAutoUnmount, type DOMWrapper } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import RemoteSessionControls from '@/components/RemoteSessionControls.vue'
import ReceiveToLibrary from '@/file-library/ReceiveToLibrary.vue'

enableAutoUnmount(afterEach)
async function choose(trigger: Pick<DOMWrapper<Element>, 'trigger'>, label: string) {
  await trigger.trigger('click')
  await flushPromises()
  const item = Array.from(document.querySelectorAll<HTMLButtonElement>('.ui-select-menu:not([inert]) button.ui-select-option'))
    .find(option => option.textContent?.trim() === label)!
  expect(item).toBeTruthy()
  item.click()
  await flushPromises()
}

it('retains grouped remote bitrate options and converts monitor/bitrate values to the original numeric protocol', async () => {
  const wrapper = mount(RemoteSessionControls, { props: {
    panel: 'display', viewOnly: false, pointerMode: 'pointer', showMouse: true, smartMouse: true,
    showStats: false, full: false, pace: 3, enhanced: true, zoomed: false, nativeMedia: true,
    videoRates: [30, 60], videoRate: 30, videoBitrateOverride: 3500000, videoBitrateTarget: 3500000,
    feedback: '', preset: 'balanced', monitor: null, dimensions: '1920×1080',
    displays: [{ id: 17, width: 1920, height: 1080, primary: true }],
    stats: { fps: 30, kbps: 100, ms: 2, seconds: 4 },
  }, attachTo: document.body })
  const quality = wrapper.get('button[aria-label="码率（画质）"]')
  const monitor = wrapper.get('button[aria-label="显示器"]')
  expect(quality.text()).toBe('3.5 Mbps')
  await choose(quality, '4 Mbps')
  expect(wrapper.emitted('display')?.at(-1)).toEqual([null, 'balanced', undefined, 4000000])
  await choose(quality, '清晰 1080p · 自动')
  expect(wrapper.emitted('display')?.at(-1)).toEqual([null, 'balanced', undefined, null])
  await choose(monitor, '屏幕 1 · 1920×1080')
  expect(wrapper.emitted('display')?.at(-1)).toEqual([17, 'balanced'])
  await wrapper.setProps({ originalNative: true })
  expect(quality.attributes('disabled')).toBeDefined()
  expect(monitor.attributes('disabled')).toBeDefined()
  expect(quality.text()).toBe('本次不可调整')
  expect(monitor.text()).toBe('未确认显示器')
  await quality.trigger('click')
  expect(document.querySelector('.ui-select-menu:not([inert])')).toBeNull()
})

it('selects a real mobile receipt destination without triggering submission or losing the receipt', async () => {
  const invoke = vi.fn(async (cmd:string,args?:Record<string,unknown>) => {
    if (cmd === 'p2p_stage_received_for_library') return { receipt_id: 'r', from_peer: 'pc', size: 7, staging_key: 'staged' }
    if (cmd === 'p2p_discard_file_library_stage') return null
    if (cmd === 'core_http' && args?.path === '/projects') return { status: 200, body: JSON.stringify({ projects: [{ id: 'p', name: '我的项目' }] }) }
    if (cmd === 'core_http' && args?.path === '/file-library/projects/p/received') return { status: 200, body: JSON.stringify({ project_id: 'p', artifact_id: 'a', state: 'imported' }) }
    throw new Error(cmd)
  })
  {
    const wrapper = mount(ReceiveToLibrary, { props: {
      invoke, host: 'mobile', receipt: { id: 'r', peer: 'pc', name: 'a.txt', size: 7 },
    }, attachTo: document.body })
    await wrapper.get('button').trigger('click')
    await flushPromises()
    await choose(wrapper.get('button[aria-label="目标项目"]'), '我的项目')
    expect(invoke.mock.calls.some(([cmd]) => cmd === 'p2p_stage_received_for_library')).toBe(false)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(invoke).toHaveBeenCalledWith('p2p_stage_received_for_library', { id: 'r', expectedPeer: 'pc' })
    expect(wrapper.get('[role="status"]').text()).toContain('我的项目')
  }
})
