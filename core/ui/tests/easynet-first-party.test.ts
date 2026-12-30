// @vitest-environment jsdom
import { ref } from 'vue'
import { expect, it, vi } from 'vitest'
import { useWorkspace } from '@/workspace/useWorkspace'
import { EASYNET_PAGE, isEasyNetPage } from '@/split/easyNetPage'
import { useBrowserDownloadHandoff } from '@/app/useBrowserDownloadHandoff'
import { browserDownloadTakeover } from '@/split/native'

vi.mock('@/split/native', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/split/native')>(),
  hasSplitNative: () => true,
  browserDownloadTakeover: vi.fn(async (ready: boolean) => ready),
}))

// user:“同时将easy net从插件变成正式功能”+(正式入口继续复用旧标签，下载详情不会打开第二个 EasyNet)。
it('recognizes the saved EasyNet tab and reuses its original instance', () => {
  const workspace = useWorkspace(ref('easynet-first-party'), undefined, undefined, { persist: false })
  const old = workspace.openBrowserTab('plugin', '["easynet","network"]', 'EasyNet')!
  expect(isEasyNetPage(old)).toBe(true)
  expect(isEasyNetPage({ plugin: 'other', id: 'network' })).toBe(false)
  expect(workspace.openPluginPage({ ...EASYNET_PAGE, entry_url: '/api/core/plugin-system/easynet/assets/ui/index.html' }, undefined, { browser: true })).toBe(old)
})

it('keeps download handoff available even with no EasyNet entry in the plugin manager', async () => {
  const requestRpc = vi.fn(async (method: string) => method === 'easynet.status' ? { downloads: [] } : { plugins: [] })
  const handoff = useBrowserDownloadHandoff({ requestRpc, toast: vi.fn() })
  await expect(handoff.syncTakeover()).resolves.toBe(true)
  expect(requestRpc).toHaveBeenCalledExactlyOnceWith('easynet.status', {})
  requestRpc.mockRejectedValueOnce(new Error('Network controller unavailable'))
  await expect(handoff.syncTakeover()).resolves.toBe(false)
  expect(browserDownloadTakeover).toHaveBeenLastCalledWith(false)
})
