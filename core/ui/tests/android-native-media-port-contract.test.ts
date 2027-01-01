import { afterEach, describe, expect, expectTypeOf, it, vi } from 'vitest'
import { listen } from '@tauri-apps/api/event'
import { androidNativeMediaPort } from '../src/remote-desktop/native-video-android'
import type { MediaHandle, NativeMediaPort } from '../src/remote-desktop/native-video'

vi.mock('@tauri-apps/api/event', () => ({ listen: vi.fn() }))

type Port = ReturnType<typeof androidNativeMediaPort>

describe('Android native media port contract', () => {
  afterEach(() => { vi.unstubAllGlobals(); vi.unstubAllEnvs(); vi.clearAllMocks() })

  it('retains a typed Android surface operation alongside the shared media port', () => {
    expectTypeOf<Port>().toMatchTypeOf<NativeMediaPort>()
    expectTypeOf<Parameters<Port['surface']>>().toEqualTypeOf<[
      MediaHandle & Readonly<{ backend?: 'minirtc' }>, HTMLElement, AbortSignal, (width: number, height: number) => void,
      ((inputGeneration: string) => void)?,
    ]>()
    expectTypeOf<ReturnType<Port['surface']>>().toEqualTypeOf<Promise<void>>()
  })

  it('detaches the Android surface listener when the attempt is aborted', async () => {
    vi.stubEnv('VITE_SUNDAY_REMOTE_BACKEND', '')
    const detach = vi.fn()
    vi.mocked(listen).mockResolvedValue(detach)
    vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
    vi.stubGlobal('requestAnimationFrame', vi.fn(() => 1))
    const cancel = vi.fn()
    vi.stubGlobal('cancelAnimationFrame', cancel)
    const invoke = vi.fn()
    const port = androidNativeMediaPort('peer', invoke)
    const controller = new AbortController()
    const handle = { peer: 'peer', session: 'session', generation: 'generation', handle: 1, backend: 'minirtc' as const }
    const run = port.surface(handle, document.createElement('div'), controller.signal, vi.fn())
    await vi.waitFor(() => expect(listen).toHaveBeenCalledOnce())
    await Promise.resolve()
    controller.abort()
    await run
    expect(detach).toHaveBeenCalledOnce()
    expect(invoke).not.toHaveBeenCalled()
  })
})
