export type TraySection = 'sessions' | 'proxy' | 'downloads'
export type TrayTheme = 'light' | 'dark'
export type TrayRealtime = 'unavailable' | 'idle' | 'starting' | 'active' | 'stopping' | 'error'
export type TrayAction =
  | { type: 'realtime' | 'settings' | 'all-sessions' | 'manage-proxy' | 'manage-downloads' }
  | { type: 'session'; id: string }
  | { type: 'proxy'; enabled: boolean }
  | { type: 'node'; group: string; name: string }
  | { type: 'download'; gid: string; action: 'pause' | 'resume' }

export interface TraySession { id: string; title: string }
export interface TrayNode { name: string; selected: boolean; delay: number | null }
export interface TrayDownload { gid: string; name: string; percent: number | null; status: string }
export interface TrayData {
  theme: TrayTheme
  realtime: TrayRealtime
  sessions: TraySession[]
  proxy: { running: boolean; node: string; group: string; nodes: TrayNode[] } | null
  downloads: TrayDownload[] | null
}
export interface TrayReply { data: TrayData; reveal?: boolean }
export interface TrayLayout { primaryX: number; primaryY: number; primaryWidth: number; secondaryX: number; secondaryY: number; secondaryWidth: number; maxHeight: number; side: 'left' | 'right' | 'inside' }

export const emptyTrayData: TrayData = {
  theme: 'light', realtime: 'unavailable', sessions: [], proxy: null, downloads: null,
}
export const traySections: { id: TraySection; title: string }[] = [
  { id: 'sessions', title: '会话' }, { id: 'proxy', title: '代理' }, { id: 'downloads', title: '下载' },
]
