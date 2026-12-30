// @vitest-environment jsdom
// (在本机卡片更改、撤销和打开以前位置)。
import { mount, flushPromises } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import DesktopInboxFolder from '@/components/DesktopInboxFolder.vue'
import ReceiveToLibrary from '@/file-library/ReceiveToLibrary.vue'

const folder = 'D:\\收件 A'
const original = 'C:\\Sunday\\received'
const initial = { path: original, previous: [], custom: false, available: true }
const selected = { path: folder, previous: [original], custom: true, available: true }

describe('desktop inbox', () => {
  it('uses only the native picker, keeps cancel unchanged and opens the original directory', async () => {
    const invoke = vi.fn()
      .mockResolvedValueOnce(initial).mockResolvedValueOnce(null).mockResolvedValueOnce(selected)
      .mockResolvedValueOnce(null).mockResolvedValueOnce({ ...initial, previous: [folder] })
    const card = mount(DesktopInboxFolder, { props: { invoke } })
    await flushPromises()
    expect(card.text()).toContain(original)
    await card.get('[data-inbox-choose]').trigger('click')
    await flushPromises()
    expect(card.text()).toContain(original)
    await card.get('[data-inbox-choose]').trigger('click')
    await flushPromises()
    expect(card.get('[data-inbox-path]').text()).toBe(folder)
    await card.get('[data-inbox-history]').trigger('click')
    await card.get('[data-inbox-previous]').trigger('click')
    await flushPromises()
    await card.get('[data-inbox-reset]').trigger('click')
    await flushPromises()
    expect(card.get('[data-inbox-path]').text()).toBe(original)
    expect(invoke.mock.calls).toEqual([
      ['p2p_inbox_get'], ['p2p_inbox_choose'], ['p2p_inbox_choose'],
      ['p2p_inbox_open', { path: original }], ['p2p_inbox_reset'],
    ])
  })

  it('shows unavailable disks without falling back and recovers settings without a second picker', async () => {
    const invoke = vi.fn().mockResolvedValueOnce({ ...selected, available: false })
      .mockRejectedValueOnce('无法写入所选文件夹').mockResolvedValueOnce(initial)
    const card = mount(DesktopInboxFolder, { props: { invoke } })
    await flushPromises()
    expect(card.get('[role="alert"]').text()).toContain('不可用')
    await card.get('[data-inbox-choose]').trigger('click')
    await flushPromises()
    expect(card.get('[role="alert"]').text()).toContain('无法写入')
    expect(card.get('[data-inbox-path]').text()).toBe(folder)
    await card.get('[data-inbox-reset]').trigger('click')
    await flushPromises()
    expect(card.find('[role="alert"]').exists()).toBe(false)
  })

  it('registers only the host receipt, not the desktop path or an inferred date folder', async () => {
    const key = 'a'.repeat(64)
    const invoke = vi.fn(async (command: string) => {
      if (command === 'p2p_inbox_receipt') return { desktop_key: key }
      if (command === 'get_api_base') return 'http://127.0.0.1:54321'
      throw new Error(command)
    })
    const requests = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ projects: [{ id: 'p1', name: '示例' }] })))
      .mockResolvedValueOnce(new Response(JSON.stringify({ project_id: 'p1', artifact_id: 'a1', state: 'imported' })))
    vi.stubGlobal('fetch', requests)
    try {
      const card = mount(ReceiveToLibrary, { props: {
        invoke, host: 'desktop',
        receipt: { id: 'x', peer: 'phone', name: 'a.txt', size: 7, desktopPath: 'E:\\私人\\2025-08-01\\a.txt' },
      } })
      await card.get('button').trigger('click')
      await flushPromises()
      await card.get('.ui-select-trigger').trigger('click')
      await flushPromises()
      const option = [...document.querySelectorAll<HTMLButtonElement>('.ui-select-menu .ui-select-option')].find(node => node.textContent?.trim() === '示例')!
      expect(option).toBeTruthy()
      option.click()
      await flushPromises()
      await card.get('form').trigger('submit')
      await flushPromises()
      expect(invoke).toHaveBeenCalledWith('p2p_inbox_receipt', { id: 'x', expectedPeer: 'phone' })
      expect(JSON.parse(requests.mock.calls[1][1].body)).toEqual({
        receipt_id: 'x', from_peer: 'phone', name: 'a.txt', size: 7, desktop_key: key,
      })
      expect(card.get('[role="status"]').text()).toContain('示例')
    } finally {
      vi.unstubAllGlobals()
    }
  })
})
