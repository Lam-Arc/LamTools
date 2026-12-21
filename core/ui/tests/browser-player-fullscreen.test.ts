import { readFileSync } from 'node:fs'
import { URL as FileURL } from 'node:url'
import { mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import CoreSplitBrowser from '../src/components/CoreSplitBrowser.vue'
import type { BrowserNativeEvent } from '../src/split/native'

vi.mock('../src/split/native', async importOriginal => ({
  ...await importOriginal<typeof import('../src/split/native')>(),
  hasSplitNative: () => true,
}))

// user:“而且无法进入全屏，不知道为什么？点一下就跳转然后刷新”+(原标签全屏、退出还原，全程保留同一个页面)。
it('uses the existing Windows browser for the fullscreen event', () => {
  const source = readFileSync(new FileURL('../../desktop/src-tauri/src/browser/mod.rs', import.meta.url), 'utf8')
  const windowsHandler = source.match(/#\[cfg\(windows\)\]\s*pub fn apply_fullscreen\b[\s\S]+?(?=\n#\[cfg)/)?.[0]
  expect(windowsHandler).toContain('get_webview_window("main")')
  expect(windowsHandler).toContain('emit_fullscreen')
  expect(windowsHandler).not.toContain('view_for(')
})

it('expands the existing player in fullscreen, routes input, and restores both panes', async () => {
  const call = vi.fn(async (_id: string, _action: string, _options?: Record<string, unknown>) => undefined)
  const callbacks = new Set<(event: BrowserNativeEvent) => void>()
  const receive = (event: BrowserNativeEvent) => callbacks.forEach(callback => callback(event))
  const services = {
    available: () => true,
    call,
    subscribe: async (callback: typeof receive) => { callbacks.add(callback); return () => { callbacks.delete(callback) } },
    openExternal: async () => undefined,
  }
  const bounds = (id = 'video') => call.mock.calls.filter(([tab, action]) => tab === id && action === 'bounds').at(-1)?.[2]
  const rect = vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect')
    .mockReturnValue(new DOMRect(80, 100, 640, 400))
  const wrapper = mount(CoreSplitBrowser, {
    attachTo: document.body,
    props: { tab: { id: 'video', kind: 'browser', resource: 'https://www.bilibili.com/video/example', title: 'Video' }, visible: true, services },
  })
  const sibling = mount(CoreSplitBrowser, {
    attachTo: document.body,
    props: { tab: { id: 'other', kind: 'browser', resource: 'https://example.com', title: 'Other' }, visible: true, services },
  })
  try {
    await vi.waitFor(() => expect(bounds()).toMatchObject({ x: 80, y: 100, width: 640, height: 400, visible: true }))
    const original = bounds()
    receive({ id: 'video', fullscreen: true })
    await vi.waitFor(() => expect(bounds()).toMatchObject({ x: 0, y: 0, width: window.innerWidth, height: window.innerHeight, visible: true }))
    await vi.waitFor(() => expect(bounds('other')).toMatchObject({ visible: false }))
    const host = document.body.querySelector('.split-browser-host.is-player-fullscreen')!
    expect(host.parentElement).toBe(document.body)
    host.dispatchEvent(new MouseEvent('pointerdown', { bubbles: true, clientX: 42, clientY: 58, buttons: 1 }))
    expect(call).toHaveBeenCalledWith('video', 'input', expect.objectContaining({ x: 42, y: 58 }))
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', cancelable: true }))
    expect(call).toHaveBeenCalledWith('video', 'fullscreen', { on: false })
    receive({ id: 'video', fullscreen: false })
    await vi.waitFor(() => expect(bounds()).toMatchObject({ x: original?.x, y: original?.y, width: 640, height: 400, visible: true }))
    await vi.waitFor(() => expect(bounds('other')).toMatchObject({ visible: true }))
    expect(wrapper.find('.split-browser-host').exists()).toBe(true)
    expect(call.mock.calls.filter(([, action]) => action === 'create')).toHaveLength(2)
    expect(call.mock.calls.filter(([, action]) => ['reload', 'navigate', 'close'].includes(action))).toEqual([])
  } finally {
    sibling.unmount()
    wrapper.unmount()
    rect.mockRestore()
  }
})
