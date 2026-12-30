/** Keep a local Core request behind the one real startup outcome.
 * A rejection is authoritative: forwarding anyway starts another guest and
 * delays the same failure. Device/remote IPC commands are not gated here.
 */
export function gateAndroidCoreTransport<T extends object>(base: T, ready: Promise<unknown>): T {
  return new Proxy(base, {
    get(target, prop, receiver) {
      if (prop === 'request') {
        return async (...args: unknown[]) => {
          await ready
          const call = Reflect.get(target, prop) as (...a: unknown[]) => Promise<unknown>
          return call.apply(target, args)
        }
      }
      if (prop === 'fork' && typeof Reflect.get(target, prop) === 'function') {
        const fork = Reflect.get(target, prop) as () => object
        return () => gateAndroidCoreTransport(fork.call(target), ready)
      }
      const value = Reflect.get(target, prop, receiver)
      return typeof value === 'function' ? value.bind(target) : value
    },
  })
}
