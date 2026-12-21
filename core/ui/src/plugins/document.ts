import { pluginAssetUrl } from './assets'
import type { PluginPageEntry, PluginPageScope } from './pages'
import type { PluginRpc } from './types'

// user:“也方便插件页面的自由开发和使用（浏览器直接渲染）”+(只加载已登记的插件 HTML，由浏览器处理相对路径和模块)。
export function pluginDocumentUrl(page: PluginPageEntry, challenge: string): string | null {
  const prefix = `/api/core/plugin-system/${encodeURIComponent(page.plugin)}/assets/`
  if (!page.entry_url.startsWith(prefix)) return null
  const url = new URL(pluginAssetUrl(page.entry_url), window.location.href)
  if (!url.pathname.startsWith(prefix) || !/\.html$/i.test(url.pathname)) return null
  url.searchParams.set('sunday-document', '1')
  if (page.version) url.searchParams.set('plugin-version', page.version)
  url.hash = new URLSearchParams({ sunday: challenge }).toString()
  return url.href
}

export interface PluginDocumentRequest {
  method?: unknown
  params?: unknown
}

// user:“做全”+(网页消息只能调用本插件登记的操作，项目和会话身份由宿主写入)。
export async function dispatchPluginDocumentRequest(
  page: PluginPageEntry, scope: PluginPageScope, rpc: PluginRpc, request: PluginDocumentRequest,
) {
  const { method, params } = request
  if (typeof method !== 'string' || !page.operations?.includes(method)) throw new Error('该页面没有此操作的权限')
  if (params != null && (typeof params !== 'object' || Array.isArray(params))) throw new Error('操作参数必须是对象')
  return rpc(method, {
    ...params,
    work_root: scope.workRoot, workRoot: scope.workRoot,
    project_id: scope.projectId ?? null, projectId: scope.projectId ?? null,
    session_id: scope.sessionId ?? null, sessionId: scope.sessionId ?? null,
  })
}
