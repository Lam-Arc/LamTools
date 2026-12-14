/** Read a system SAF result from this phone, never through the selected PC. */
import { invoke } from '@tauri-apps/api/core'
import type { FileHostInvoke } from './client'
import { base64ToBytes, bytesToBase64 } from '@/transport/remoteCodec'

const SOURCE_PREFIX = '/root/.sunday/inbox/'
export const isLocalPickedPath = (path: string) => path.startsWith(SOURCE_PREFIX)
const mime: Record<string, string> = {
  md: 'text/markdown', txt: 'text/plain', csv: 'text/csv', json: 'application/json',
  png: 'image/png', jpeg: 'image/jpeg', jpg: 'image/jpeg', svg: 'image/svg+xml', webp: 'image/webp',
  gif: 'image/gif', pdf: 'application/pdf', zip: 'application/zip', mp4: 'video/mp4',
  docx: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  xlsx: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  pptx: 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
}

export async function localPickedFile(path: string, filename?: string, limit = 50 * 1024 ** 2, call: FileHostInvoke = invoke): Promise<File> {
  if (!isLocalPickedPath(path)) throw new Error('这不是手机系统选择器暂存的文件')
  const response = (await call('core_http', {
    method: 'GET', path: '/file-library/picked-file?path=' + encodeURIComponent(path) + '&limit=' + limit,
  })) as { status: number; body?: string; body_base64?: string }
  if (response.status !== 200 || typeof response.body_base64 !== 'string')
    throw new Error(response.status === 413 ? '选中的文件超过此操作的大小限制' : '读不到手机暂存文件，请重新选择')
  const name = filename || path.split('/').at(-1) || 'file'
  const buffer = Uint8Array.from(base64ToBytes(response.body_base64)).buffer
  return new File([buffer], name, { type: mime[name.split('.').at(-1)?.toLowerCase() || ''] || 'application/octet-stream' })
}

export async function postFileMultipart(
  peer: string,
  path: string,
  data: { body: Uint8Array; contentType: string },
): Promise<{ status: number; body: Uint8Array }> {
  if (data.body.byteLength > 47 * 1024 ** 2) throw new Error('远程上传单个文件不能超过 47 MiB')
  const reply = await invoke<{ status: number; body_b64?: string }>('p2p_call', {
    method: 'core_http', expectedPeer: peer, timeoutMs: 120_000,
    params: { method: 'POST', path, body_b64: bytesToBase64(data.body), headers: { 'Content-Type': data.contentType } },
  })
  return { status: reply.status, body: base64ToBytes(reply.body_b64) }
}

async function postLocal(path: string, input: { body?: string; bodyBase64?: string; contentType?: string }) {
  const reply = await invoke<{ status: number; body?: string; body_base64?: string }>('core_http', {
    method: 'POST', path, ...input,
  })
  return {
    status: reply.status,
    body: reply.body_base64 ? base64ToBytes(reply.body_base64) : new TextEncoder().encode(reply.body || ''),
  }
}

export function postLocalFile(path: string, data: { body: Uint8Array; contentType: string }) {
  if (data.body.byteLength > 51 * 1024 ** 2) throw new Error('本机文件上传超过 50 MiB 限制')
  return postLocal(path, { bodyBase64: bytesToBase64(data.body), contentType: data.contentType })
}

export function postLocalFileRef(path: string, file: string) {
  return postLocal(path, { body: JSON.stringify({ path: file }) })
}
