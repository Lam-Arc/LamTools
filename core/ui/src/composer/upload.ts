// user:“尽可能的复用能力或维修原有能力”+(主聊天与辅助会话共用附件编码)。
// The P2P 64 MiB frame cap includes base64 (4/3 of the raw body), plus
// multipart and JSON metadata. The local Core still enforces its own 50 MiB cap.
const REMOTE_FILE_LIMIT_MIB = 47
const REMOTE_FILE_LIMIT_BYTES = REMOTE_FILE_LIMIT_MIB * 1024 * 1024

export class RemoteUploadFileTooLargeError extends Error {
  constructor() {
    super(`远程上传单个文件不能超过 ${REMOTE_FILE_LIMIT_MIB} MB，请选择更小的文件`)
  }
}

export async function encodeMultipartFile(file: File, { remote = false } = {}): Promise<{ body: Uint8Array; contentType: string }> {
  if (remote && file.size > REMOTE_FILE_LIMIT_BYTES) throw new RemoteUploadFileTooLargeError()
  const boundary = `----LamToolsBoundary${globalThis.crypto?.randomUUID?.() || Date.now()}`
  const encoder = new TextEncoder()
  const filename = file.name.replace(/["\r\n]/g, '_')
  const head = encoder.encode(
    `--${boundary}\r\nContent-Disposition: form-data; name="file"; filename="${filename}"\r\nContent-Type: ${file.type || 'application/octet-stream'}\r\n\r\n`,
  )
  const content = new Uint8Array(await file.arrayBuffer())
  const tail = encoder.encode(`\r\n--${boundary}--\r\n`)
  const body = new Uint8Array(head.length + content.length + tail.length)
  body.set(head)
  body.set(content, head.length)
  body.set(tail, head.length + content.length)
  return { body, contentType: `multipart/form-data; boundary=${boundary}` }
}
