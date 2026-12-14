import { invoke } from '@tauri-apps/api/core'
import { readDevices, ticketDeviceId } from '@/app/remoteSession'
import { baseName } from '@/preview/route'
import { sendAndroidSelectedFile, sendFileToDevice, ticketForDevice, trackSendSource } from '@/transfer/dispatch'
import { base64ToBytes } from '@/transport/remoteCodec'

export interface RemoteLibraryEntry {
  path: string
  name: string
  folder: boolean
  size: number
}

export interface RemoteFileTransferService {
  send(): Promise<void>
  list(path: string): Promise<{ path: string; parent: string; entries: RemoteLibraryEntry[] }>
  download(file: RemoteLibraryEntry): Promise<void>
}

const maxDownload = 8 * 1024 * 1024

function asEntry(raw: unknown, root: boolean): RemoteLibraryEntry[] {
  if (!raw || typeof raw !== 'object') return []
  const item = raw as { path?: unknown; name?: unknown; size?: unknown; is_dir?: unknown; error?: unknown }
  if (item.error || typeof item.path !== 'string' || !item.path || typeof item.name !== 'string' || !item.name) return []
  return [{ path: item.path, name: item.name, folder: root || item.is_dir === true, size: Number(item.size) || 0 }]
}

/** Uses the ordinary paired-device channel and Library's existing file identity. */
export function remoteFileTransferService(peer: string, options?: { windowsOrdinary?: boolean }): RemoteFileTransferService {
  const mobile = /Android/i.test(navigator.userAgent)

  function callRemote<T>(method: string, params: Record<string, unknown> = {}) {
    if (!peer) throw new Error('请先连接已配对的电脑。')
    return invoke<T>('p2p_call', { method, params, expectedPeer: peer })
  }

  return {
    async send() {
      if (mobile) {
        await sendAndroidSelectedFile(invoke, peer)
        return
      }
      const ticket = ticketForDevice(readDevices(), peer)
      let expectedPeer: string | undefined = peer
      if (options?.windowsOrdinary) {
        // The Win host interprets expectedPeer as an active receiver for ordinary
        // files. Otherwise use the existing authenticated ticket route; verify
        // that address ticket exactly matches the card before opening a picker.
        const status = await invoke<{ devices?: Array<{ id?: string; receivesOrdinaryFiles?: boolean }> }>('p2p_status')
        const canReceive = Array.isArray(status?.devices) && status.devices.some(device => device.id === peer && device.receivesOrdinaryFiles === true)
        if (!canReceive && (!ticket || ticketDeviceId(ticket) !== peer)) {
          throw new Error('这台设备当前无法接收文件。请连接后重试。')
        }
        if (!canReceive) expectedPeer = undefined
      } else if (!ticket) {
        throw new Error('请先连接已配对的电脑。')
      }
      for (const path of await invoke<string[] | null>('pick_files') ?? []) {
        const { transferId } = await sendFileToDevice(invoke, { path, ticket, expectedPeer })
        trackSendSource(transferId, path)
      }
    },
    async list(path) {
      if (!path) {
        const { roots } = await callRemote<{ roots?: unknown[] }>('libraryfs.roots')
        return { path: '', parent: '', entries: (roots ?? []).flatMap(entry => asEntry(entry, true)) }
      }
      const result = await callRemote<{ path?: string; parent?: string; entries?: unknown[]; error?: string }>('libraryfs.browse', { path, sort: 'name' })
      if (result.error) throw new Error(result.error)
      return { path: result.path ?? path, parent: result.parent ?? '', entries: (result.entries ?? []).flatMap(entry => asEntry(entry, false)) }
    },
    async download(file) {
      if (file.folder || file.size < 0 || file.size > maxDownload) throw new Error('请选择 8 MiB 以内的文件。')
      const result = await callRemote<{ status: number; body_b64?: string; headers?: Record<string, string> }>('core_http', {
        method: 'GET', path: '/library/raw?path=' + encodeURIComponent(file.path), headers: { Range: `bytes=0-${maxDownload - 1}` },
      })
      if (result.status !== 200 && result.status !== 206 && !(result.status === 416 && file.size === 0)) {
        throw new Error(`无法下载此文件（${result.status}）。`)
      }
      const bytes = result.status === 416 ? new Uint8Array() : base64ToBytes(result.body_b64)
      if (result.status === 206) {
        const range = Object.entries(result.headers ?? {}).find(([key]) => key.toLowerCase() === 'content-range')?.[1]
        if (!range || Number(range.split('/').at(-1)) !== bytes.byteLength) throw new Error('文件大小已变化，请刷新目录后重试。')
      }
      if (bytes.byteLength !== file.size || bytes.byteLength > maxDownload) throw new Error('文件大小已变化，请刷新目录后重试。')
      const url = URL.createObjectURL(new Blob([new Uint8Array(bytes).buffer]))
      const link = document.createElement('a')
      link.href = url
      link.download = baseName(file.name)
      document.body.append(link)
      link.click()
      link.remove()
      setTimeout(() => URL.revokeObjectURL(url), 60_000)
    },
  }
}
