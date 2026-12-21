import { Activity, ArrowLeftRight, Download, Gauge, Globe, Network, Settings2, ShieldCheck, SlidersHorizontal, Zap } from 'lucide-vue-next'
import { t } from '@/i18n'
import { parsePluginPageKey } from '@/plugins/pages'
import type { SplitTab } from '@/workspace/types'

// user:“同时将easy net从插件变成正式功能”+(保留已打开的标签身份，正式入口、旧快捷入口和下载详情共用)。
export const EASYNET_PAGE = { plugin: 'easynet', id: 'network', title: 'EasyNet' } as const
// The old overview contains shortcuts to these functions; it is not a second new entry.
export const EASYNET_DIRECT_PAGES = [
  { id: 'proxy', label: '代理', icon: Globe },
  { id: 'transfer', label: '下载', icon: Download },
  { id: 'acceleration', label: '加速', icon: Zap },
  { id: 'devices', label: '互联', icon: Network },
  { id: 'diagnose', label: '网络检查', icon: Activity },
  { id: 'network-dns', label: '网络与 DNS', icon: Settings2 },
  { id: 'connections', label: '连接', icon: ArrowLeftRight },
  { id: 'security', label: '防护', icon: ShieldCheck },
  { id: 'advanced', label: '高级与记录', icon: SlidersHorizontal },
] as const

type PageIdentity = { plugin: string; id: string } | Pick<SplitTab, 'kind' | 'resource'>
type DirectPage = typeof EASYNET_DIRECT_PAGES[number]

function easyNetId(page: PageIdentity) {
  if ('plugin' in page) return page.plugin === EASYNET_PAGE.plugin ? page.id : undefined
  const key = page.kind === 'plugin' ? parsePluginPageKey(page.resource) : null
  return key?.[0] === EASYNET_PAGE.plugin ? key[1] : undefined
}

export function easyNetDirectPage(page: PageIdentity): DirectPage | undefined {
  const id = easyNetId(page)
  return EASYNET_DIRECT_PAGES.find(entry => entry.id === id)
}

export function isEasyNetPage(page: PageIdentity): boolean {
  return easyNetId(page) === EASYNET_PAGE.id || Boolean(easyNetDirectPage(page))
}

export function easyNetPageIcon(page: PageIdentity) {
  return easyNetDirectPage(page)?.icon ?? (isEasyNetPage(page) ? Gauge : undefined)
}

export function easyNetPageTitle(page: PageIdentity, title: string): string {
  const entry = easyNetDirectPage(page)
  // Preserve custom titles on existing renamed tabs.
  return entry && title === entry.label ? t(entry.label) : title
}

export function legacyEasyNetTarget(page: string | null | undefined) {
  const id = page === 'network' ? 'network-dns' : page === 'traffic' ? 'connections'
    : page === 'settings' ? 'acceleration' : page
  return EASYNET_DIRECT_PAGES.find(entry => entry.id === id)
}
