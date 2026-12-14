import { pluginPageKey } from '@/plugins/pages'
import type { SplitTab } from '@/workspace/types'

// 说明：(保留已打开的标签身份，正式入口、旧快捷入口和下载详情共用)。
export const EASYNET_PAGE = { plugin: 'easynet', id: 'network', title: 'EasyNet' } as const

export function isEasyNetPage(page: { plugin: string; id: string } | Pick<SplitTab, 'kind' | 'resource'>): boolean {
  return 'plugin' in page
    ? page.plugin === EASYNET_PAGE.plugin && page.id === EASYNET_PAGE.id
    : page.kind === 'plugin' && page.resource === pluginPageKey(EASYNET_PAGE.plugin, EASYNET_PAGE.id)
}
