export class RemoteConnectionTimeout extends Error {
  constructor() {
    super('Remote desktop connection timed out')
  }
}

/** A local deadline for UI state only. The existing owner decides how to retire native work. */
export function awaitRemoteConnection<T>(action: () => T | PromiseLike<T>, ms: number, signal?: AbortSignal): Promise<T> {
  return new Promise((resolve, reject) => {
    const cleanup = () => {
      clearTimeout(timer)
      signal?.removeEventListener('abort', abort)
    }
    const abort = () => {
      cleanup()
      reject(signal?.reason)
    }
    const timer = setTimeout(() => {
      cleanup()
      reject(new RemoteConnectionTimeout())
    }, ms)
    if (signal?.aborted) return abort()
    signal?.addEventListener('abort', abort, { once: true })
    void Promise.resolve().then(() => {
      signal?.throwIfAborted()
      return action()
    }).then(resolve, reject).finally(cleanup)
  })
}
