// @vitest-environment jsdom
import { ref } from 'vue'
import { expect, it, vi } from 'vitest'
import { useWorkspace } from '@/workspace/useWorkspace'
import { pluginPageKey, type PluginPageEntry } from '@/plugins/pages'
import { dispatchPluginDocumentRequest, pluginDocumentUrl } from '@/plugins/document'

const page: PluginPageEntry = {
  plugin: 'easynet', id: 'network', title: 'EasyNet',
  entry_url: '/api/core/plugin-system/easynet/assets/ui/index.html',
  operations: ['easynet.status'],
}

// user:“做全，然后都做完之后公式化审一遍UI，包括内置的easy net插件页面”+(内置页、插件文档和网页并排；离开后能回到原实例)。
it('keeps the five destinations in the Browser main tab strip and reuses their instances', () => {
  const workspace = useWorkspace(ref('browser-page-tests'), undefined, undefined, { persist: false })
  const web = workspace.openBrowserTab('browser', 'https://example.test/', 'Example')!
  const pages = ['arrange', 'settings', 'plugins', 'library'].map(id => workspace.openBrowserTab('page', id, id)!)
  const plugin = workspace.openPluginPage(page, undefined, { browser: true })!
  expect(workspace.state.layout).toBe('browser')
  expect(workspace.state.mainTab?.id).toBe(plugin.id)
  expect(workspace.state.panes.main?.tabs.filter(tab => tab.kind !== 'agent').map(tab => tab.id)).toEqual([web.id, ...pages.map(tab => tab.id), plugin.id])
  expect(workspace.openBrowserTab('page', 'settings', 'Settings')).toBe(pages[1])
  workspace.setLayout('agent')
  workspace.setLayout('browser')
  expect(workspace.state.mainTab?.id).toBe(pages[1].id)
  expect(workspace.openPluginPage(page, undefined, { browser: true })).toBe(plugin)
  expect(plugin.resource).toBe(pluginPageKey('easynet', 'network'))
  workspace.setBounds({ x: 0, y: 0, width: 1300, height: 800 })
  const split = workspace.split('main', 'right')!
  const pluginIndex = workspace.state.panes.main.tabs.findIndex(tab => tab.id === plugin.id)
  workspace.moveTab({ pane: 'main', index: pluginIndex }, { pane: split, index: 0 })
  expect(workspace.openPluginPage(page, undefined, { browser: true })).toBe(plugin)
  expect(workspace.placementOf(plugin.id)).toMatchObject({ kind: 'area', areaId: 'main' })
})

it('binds plugin file pages to their project and file without collapsing distinct scopes', () => {
  const workspace = useWorkspace(ref('browser-plugin-scope'), undefined, undefined, { persist: false })
  const first = workspace.openPluginPage(page, 'main', { workRoot: 'C:/first', projectId: 'first', filePath: 'x.net' })!
  const next = workspace.openPluginPage(page, 'main', { workRoot: 'C:/second', projectId: 'second', filePath: 'x.net' })!
  expect(next.id).not.toBe(first.id)
  expect(first).toMatchObject({ resource: pluginPageKey('easynet', 'network', 'x.net'), root: 'C:/first', projectId: 'first' })
})

it('uses the tab close guard and returns to Browser home after closing the last page', () => {
  const workspace = useWorkspace(ref('browser-close'), undefined, undefined, { persist: false })
  const settings = workspace.openBrowserTab('page', 'settings', 'Settings')!
  let accept: (() => void) | undefined
  workspace.registerGuard(settings.id, proceed => { accept = proceed })
  workspace.closeTab('main', settings)
  expect(workspace.state.mainTab?.id).toBe(settings.id)
  accept?.()
  expect(workspace.state.layout).toBe('browser')
  expect(workspace.state.mainTab).toMatchObject({ kind: 'browser', resource: '' })
})

it('uses the registered HTML entry and constrains calls to the plugin and bound scope', async () => {
  expect(pluginDocumentUrl(page, 'challenge')).toContain('/assets/ui/index.html?sunday-document=1#sunday=challenge')
  expect(pluginDocumentUrl({ ...page, entry_url: 'https://example.test/index.html' }, 'challenge')).toBeNull()
  expect(pluginDocumentUrl({ ...page, entry_url: '/api/core/plugin-system/easynet/assets/../other.html' }, 'challenge')).toBeNull()
  const rpc = vi.fn(async () => ({ ok: true }))
  const scope = { instanceId: 'tab', workRoot: 'C:/bound', projectId: 'project' }
  await expect(dispatchPluginDocumentRequest(page, scope, rpc, {
    method: 'easynet.status', params: { work_root: 'C:/wrong', projectId: 'wrong', session_id: 'other' },
  })).resolves.toEqual({ ok: true })
  expect(rpc).toHaveBeenCalledExactlyOnceWith('easynet.status', {
    work_root: 'C:/bound', workRoot: 'C:/bound', project_id: 'project', projectId: 'project',
    session_id: null, sessionId: null,
  })
  await expect(dispatchPluginDocumentRequest(page, scope, rpc, { method: 'plugin.system.operation.respond' })).rejects.toThrow()
  await expect(dispatchPluginDocumentRequest(page, scope, rpc, { method: 'other.status' })).rejects.toThrow()
})
