import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import CoreSplitPluginPage from '@/components/CoreSplitPluginPage.vue'
import { pluginPageKey } from '@/plugins/pages'
import type { SplitTab } from '@/workspace/types'

const { page } = vi.hoisted(() => ({ page: {
  plugin: 'easynet', id: 'transfer', title: '下载',
  entry_url: '/api/core/plugin-system/easynet/assets/ui/index.html',
} }))
vi.mock('@/plugins/contributions', () => ({
  contributionState: () => ({ pages: [page] }),
  ensureContributions: () => Promise.resolve(),
}))
vi.mock('@/split/native', () => ({ hasSplitNative: () => false, pickDirectory: () => Promise.resolve(null) }))

it('keeps official controls visible beside the production EasyNet sandbox document', async () => {
  const requestRpc = vi.fn().mockResolvedValue({ ok: true, state: 'downloading', received: 7, total: 12 })
  const tab = { id: 'fixture-download', kind: 'plugin', resource: pluginPageKey(page.plugin, page.id), title: page.title } as SplitTab
  const wrapper = mount(CoreSplitPluginPage, { props: { tab, visible: true, workRoot: '', requestRpc } })
  try {
    await flushPromises()
    const frame = wrapper.get('iframe[data-plugin-document]')
    expect(frame.attributes('sandbox')).toBe('allow-scripts allow-downloads')
    expect(frame.attributes('src')).toContain('/ui/index.html')
    const official = wrapper.get('[data-managed-downloads]')
    expect(official.isVisible()).toBe(true)
    expect(official.get('progress').attributes('value')).toBe('7')
    expect(official.element.parentElement?.nextElementSibling).toBe(frame.element)
    expect(requestRpc.mock.calls.map(([method]) => method)).toEqual(['update.status'])
  } finally { wrapper.unmount() }
})
