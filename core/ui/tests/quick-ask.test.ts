import { afterEach, describe, expect, it, vi } from 'vitest'
import { createQuickAsk } from '../src/pet/ping/quickAsk'

afterEach(() => vi.unstubAllGlobals())

describe('transient quick ask', () => {
  it('renders each arriving delta and keeps no state after closing', async () => {
    let stream!: ReadableStreamDefaultController<Uint8Array>
    const response = new Response(new ReadableStream({ start(c) { stream = c } }))
    const fetcher = vi.fn(async () => response)
    vi.stubGlobal('fetch', fetcher)
    const quick = createQuickAsk()
    const run = quick.ask('http://127.0.0.1:1', 'Explain')
    const encode = (data: string) => new TextEncoder().encode(data)
    stream.enqueue(encode('{"delta":"first"}\n'))
    await vi.waitFor(() => expect(quick.state.text).toBe('first'))
    expect(quick.state.busy).toBe(true)
    stream.enqueue(encode('{"delta":" second"}\n{"done":true}\n'))
    stream.close()
    await run
    expect(quick.state.text).toBe('first second')
    expect(quick.state.busy).toBe(false)
    expect(fetcher).toHaveBeenCalledTimes(1)
    quick.close()
    expect(quick.state).toMatchObject({ visible:false, busy:false, text:'', error:'' })
  })
  it('aborts active fetch and never shows an abandoned request', async () => {
    let signal: AbortSignal | undefined
    vi.stubGlobal('fetch', vi.fn((_url, init) => new Promise((_resolve,reject) => {
      signal = init.signal
      signal?.addEventListener('abort', () => reject(new DOMException('aborted','AbortError')))
    })))
    const quick = createQuickAsk()
    const run = quick.ask('', 'Explain')
    quick.close()
    await run
    expect(signal?.aborted).toBe(true)
    expect(quick.state).toMatchObject({visible:false,busy:false,text:'',error:''})
  })
})
