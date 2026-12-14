import { base64ToBytes } from '@/transport/remoteCodec'
import type { FileHostInvoke, TransferFileRef } from './client'

// Preview reads the original over the paired Core bridge, never a browser-local path.
// Receipts and Android's document picker are reserved for the explicit Download action.
const maxBytes = 32 * 1024 * 1024
const chunkBytes = 1024 * 1024
const images: Record<string, string> = {
  png: 'png', apng: 'apng', jpg: 'jpeg', jpeg: 'jpeg', jfif: 'jpeg', webp: 'webp',
  gif: 'gif', avif: 'avif', bmp: 'bmp', ico: 'x-icon', heic: 'heic', heif: 'heif',
}
export function previewMime(name: string) {
  const ext = name.match(/\.([a-z0-9]+)$/i)?.[1].toLowerCase()
  return ext && Object.hasOwn(images, ext) ? 'image/' + images[ext] : ''
}

type Response = { status: number; body_b64?: string; headers?: Record<string, string> }
export async function readPairedImage(invoke: FileHostInvoke, file: TransferFileRef, size: number, signal: AbortSignal) {
  const type = previewMime(file.path)
  if (file.owner.kind !== 'paired' || !file.owner.peer || !type) throw new Error('无法预览此文件。')
  const invalid = '图片数据不完整，请刷新目录或下载原图。'
  const tooLarge = '图片超过 32 MiB，请下载原图查看。'
  if (size > maxBytes) throw new Error(tooLarge)
  const path = ('source' in file ? '/library/raw' : '/projects/' + encodeURIComponent(file.projectId) + '/files/raw')
    + '?path=' + encodeURIComponent(file.path)
  const parts: ArrayBuffer[] = []
  let offset = 0
  let total = 0
  let etag: string | undefined
  do {
    signal.throwIfAborted()
    const end = Math.min(offset + chunkBytes, total || maxBytes) - 1
    const response = await invoke('p2p_call', {
      expectedPeer: file.owner.peer, method: 'core_http', timeoutMs: 15_000,
      params: { method: 'GET', path, headers: { Range: 'bytes=' + offset + '-' + end } },
    }) as Response
    signal.throwIfAborted()
    if (!response || (response.status !== 200 && response.status !== 206))
      throw new Error('无法读取图片，请检查电脑端文件和连接。')
    const headers = Object.fromEntries(Object.entries(response.headers ?? {}).map(([k, v]) => [k.toLowerCase(), v]))
    if (offset && etag !== headers.etag) throw new Error('图片已变化，请重新打开。')
    etag = headers.etag
    if (!response.body_b64) throw new Error(invalid)
    if (response.body_b64.length > 4 * Math.ceil(maxBytes / 3)) throw new Error(tooLarge)
    const bytes = base64ToBytes(response.body_b64)
    if (!bytes.length) throw new Error(invalid)
    if (response.status === 200) {
      if (offset) throw new Error(invalid)
      total = bytes.length
    } else {
      const match = /^bytes (\d+)-(\d+)\/(\d+)$/i.exec(headers['content-range'] || '')
      if (!match || +match[1] !== offset || +match[2] !== offset + bytes.length - 1 || +match[2] > end
        || +match[2] >= +match[3] || (total && total !== +match[3])) throw new Error(invalid)
      total = +match[3]
      if (offset + bytes.length < total && bytes.length !== chunkBytes) throw new Error(invalid)
    }
    if (total > maxBytes) throw new Error(tooLarge)
    parts.push(bytes.slice().buffer)
    offset += bytes.length
  } while (offset < total)
  return new Blob(parts, { type })
}
