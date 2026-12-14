import { hasSplitNative, splitNative } from '@/split/native'
import type { PairedDevice } from '@/app/remoteSession'
import type { TransportHttpRequest, TransportHttpResponse } from '@/transport/types'
import type { MediaHandle, MediaScope, NativeMediaPort } from './native-video'

const prefix = '/native-remote-desktop'
const sessionId = /^[A-Za-z0-9_-]{22}$/
const deviceId = /^[0-9a-f]{64}$/
type Raw = ArrayBuffer | Uint8Array | number[]
type NativeControl = { status: number; body: number[] }
const closingByPeer = new Map<string, Promise<unknown>>()

function displayOnly(body?: Uint8Array): boolean {
  if (!body || body.byteLength > 4096) return false
  try {
    const op: unknown = JSON.parse(new TextDecoder().decode(body))?.op
    return op === 'display' || op === 'displays'
  } catch { return false }
}

export async function windowsNativeMediaEnabled(): Promise<boolean> {
  if (!hasSplitNative()) return false
  try { return await splitNative<boolean>('windows_native_media_enabled', {}) === true }
  catch { return false } // Older hosts have no candidate; do not change their default.
}

function stopped<T>(operation: Promise<T>, signal: AbortSignal): Promise<T> {
  return new Promise((resolve, reject) => {
    function cancel() { reject(signal.reason) }
    signal.addEventListener('abort', cancel, { once: true })
    if (signal.aborted) cancel()
    operation.then(resolve, reject).finally(() => signal.removeEventListener('abort', cancel))
  })
}

/** The existing Sunday viewer receives both media and controls pinned to this paired row. */
export function connectWindowsNativeMedia(device: PairedDevice, lifecycle: AbortSignal) {
  const { id: peer, ticket } = device
  const owned = new Map<number, MediaHandle>()
  let current: MediaHandle | undefined
  let inputReady: string | undefined
  let lease: string | undefined

  function owns(handle: MediaHandle, scope: MediaScope): boolean {
    return handle.peer === peer && handle.peer === scope.peer && handle.session === scope.session
      && sessionId.test(handle.generation) && Number.isSafeInteger(handle.handle) && handle.handle > 0
  }
  function handleIsCurrent(handle: MediaHandle): boolean {
    return current !== undefined && current.handle === handle.handle && current.generation === handle.generation
      && current.session === handle.session && current.peer === handle.peer
  }
  async function close(handle: MediaHandle): Promise<void> {
    const original = owned.get(handle.handle)
    if (!original || original.peer !== handle.peer || original.session !== handle.session || original.generation !== handle.generation) return
    owned.delete(handle.handle)
    if (handleIsCurrent(handle)) {
      current = undefined
      inputReady = undefined
    }
    await splitNative<void>('windows_native_media_close', { lease: original })
  }
  lifecycle.addEventListener('abort', () => {
    for (const handle of owned.values()) void close(handle).catch(() => {})
  }, { once: true })
  const port: NativeMediaPort = {
    async open(scope, signal) {
      const combined = AbortSignal.any([signal, lifecycle])
      combined.throwIfAborted()
      if (scope.peer !== peer || scope.session !== lease || !sessionId.test(scope.session)) throw new Error('Video session changed')
      return stopped(splitNative<MediaHandle>('windows_native_media_open', { ticket, scope }).then(async handle => {
        if (!owns(handle, scope)) throw new Error('Video belongs to a different session')
        if (combined.aborted) {
          await splitNative<void>('windows_native_media_close', { lease: handle })
          combined.throwIfAborted()
        }
        owned.set(handle.handle, handle)
        current = handle
        inputReady = undefined
        return handle
      }), combined)
    },
    async next(handle, signal) {
      const combined = AbortSignal.any([signal, lifecycle])
      combined.throwIfAborted()
      if (!handleIsCurrent(handle)) return null
      const value = await stopped(splitNative<Raw>('windows_native_media_next', { lease: handle }), combined)
      if (!handleIsCurrent(handle) || (value instanceof ArrayBuffer ? !value.byteLength : !value.length)) {
        inputReady = undefined
        return null
      }
      return value
    },
    async drawn(handle, receipt, signal) {
      const combined = AbortSignal.any([signal, lifecycle])
      combined.throwIfAborted()
      if (!handleIsCurrent(handle)) return false
      const accepted = await stopped(splitNative<boolean>('windows_native_media_drawn', { lease: handle, receipt }), combined)
      if (!handleIsCurrent(handle)) return false
      if (!accepted) { inputReady = undefined; return false }
      inputReady = handle.generation
      return true
    },
    close,
  }

  async function send(request: TransportHttpRequest): Promise<TransportHttpResponse> {
    if (!deviceId.test(peer) || !ticket.startsWith('sunday1:')) throw new Error('此设备没有有效的 Sunday 配对记录。')
    const operation = request.path.slice(prefix.length)
    const isStop = operation === '/stop'
    const signal = request.signal ? AbortSignal.any([request.signal, lifecycle]) : lifecycle
    if (!isStop) signal.throwIfAborted()
    const session = request.headers?.['X-Sunday-Remote-Session'] ?? ''
    const generation = request.headers?.['X-Sunday-Video-Generation'] ?? ''
    if (!request.path.startsWith(prefix) ||
        (operation === '/state' ? request.method !== 'GET' : request.method !== 'POST') ||
        !['/request', '/state', '/click', '/stop'].includes(operation)) throw new Error('Unsupported Windows native remote request')
    if (operation !== '/request' && (!sessionId.test(session) || session !== lease)) throw new Error('Remote desktop session changed')
    const display = operation === '/click' && displayOnly(request.body)
    if (operation === '/click' && !display && (!inputReady || generation !== inputReady)) throw new Error('Remote desktop video is not ready')
    if (operation === '/request') {
      await stopped(closingByPeer.get(peer) ?? Promise.resolve(), signal)
      signal.throwIfAborted()
    }
    const sendControl = (body: number[]) => splitNative<NativeControl>('windows_native_media_control', {
      ticket, peer, operation, session, generation: display ? '' : generation, body,
    })
    const bodyBytes = request.body ? Array.from(request.body) : []
    const reportStop = isStop && bodyBytes.length > 0
    // Test frontends can run alongside an older Windows media helper. A helper
    // that rejects the report still receives the original empty stop request.
    const call = reportStop ? sendControl(bodyBytes).catch(() => sendControl([])) : sendControl(bodyBytes)
    if (isStop) {
      inputReady = undefined
      lease = undefined
      const done = call.catch(() => {})
      closingByPeer.set(peer, done)
      void done.finally(() => { if (closingByPeer.get(peer) === done) closingByPeer.delete(peer) })
    }
    const reply = await (isStop ? call : stopped(call, signal))
    const body = new Uint8Array(reply.body)
    if (operation === '/request' && reply.status === 200) {
      const response = JSON.parse(new TextDecoder().decode(body)) as { id?: string }
      if (typeof response.id !== 'string' || !sessionId.test(response.id)) throw new Error('Invalid Sunday remote desktop session')
      lease = response.id
    }
    return { status: reply.status, headers: {}, body }
  }

  return { peer, port, send }
}
