import { invoke } from '@tauri-apps/api/core'
import { listen } from '@tauri-apps/api/event'
import type { TrayAction, TrayLayout, TrayReply, TraySection } from './model'

export interface TrayRequest { id: number; section: TraySection | null; action?: TrayAction }
export type TrayResponse = { id: number; result?: TrayReply; failed?: true }
export const TRAY_REQUEST = 'sunday:tray-request'
export const TRAY_REPLY = 'sunday:tray-reply'
export const TRAY_VISIBLE = 'sunday:tray-visible'

export interface TrayServices {
  request(section: TraySection | null, action?: TrayAction): Promise<TrayReply>
  layout(row: number | null, height: number): Promise<TrayLayout>
  onVisibility(callback: (visible: boolean) => void, theme: (value: "light" | "dark") => void): Promise<() => void>
  painted(): Promise<"light" | "dark" | null>
  close(): Promise<void>
  reveal(): Promise<void>
  quit(): Promise<void>
}
let nextId = 0
const pending = new Map<number, { resolve: (value: TrayReply) => void; reject: (reason: Error) => void }>()
let replies: Promise<() => void> | undefined
function ensureReplies() {
  return replies ??= listen<TrayResponse>(TRAY_REPLY, ({ payload }) => {
    const job = pending.get(payload.id)
    if (payload.result) job?.resolve(payload.result)
    else job?.reject(new Error('托盘操作未完成'))
  }).catch(error => { replies = undefined; throw error })
}
export const services: TrayServices = {
  async request(section, action) {
    await ensureReplies()
    const id = ++nextId
    return new Promise<TrayReply>((resolve, reject) => {
      const finish = () => { clearTimeout(timeout); pending.delete(id) }
      const timeout = setTimeout(() => { finish(); reject(new Error('主窗口还没响应')) }, action ? 30000 : 3000)
      pending.set(id, { resolve: value => { finish(); resolve(value) }, reject: reason => { finish(); reject(reason) } })
      void invoke('tray_panel_request', { payload: { id, section, action } }).catch(() => {
        pending.get(id)?.reject(new Error('主窗口还没就绪'))
      })
    })
  },
  layout: (row, height) => invoke('tray_panel_layout', { row, height, dpr: window.devicePixelRatio }),
  async onVisibility(callback, theme) {
    const unlistenTheme = await listen<"light" | "dark">('sunday:tray-theme', ({ payload }) => theme(payload))
    try {
      const unlisten = await listen<boolean>(TRAY_VISIBLE, ({ payload }) => callback(payload))
      return () => { unlisten(); unlistenTheme() }
    } catch (error) { unlistenTheme(); throw error }
  },
  painted: () => invoke('tray_panel_ready', { dpr: window.devicePixelRatio }),
  close: () => invoke('tray_panel_close'),
  reveal: () => invoke('tray_panel_reveal_main'),
  quit: () => invoke('tray_panel_quit'),
}
