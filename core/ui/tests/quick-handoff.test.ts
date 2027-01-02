import { describe, expect, it, vi, afterEach } from 'vitest'
const native = vi.hoisted(() => ({ listen: vi.fn(), emitTo: vi.fn() }))
vi.mock('@tauri-apps/api/event', () => native)
import { handoffQuickCapture, QUICK_CAPTURE_EVENT, QUICK_CAPTURE_ACK } from '../src/pet/ping/quickHandoff'
import { createQuickAsk } from '../src/pet/ping/quickAsk'
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); vi.resetAllMocks() })
describe('capture window -> transparent answer card', () => {
  it('acknowledges only the exact crop before any model result; no broadcast', async () => {
    let listener: (event: {payload: {id:string}}) => void
    const off = vi.fn()
    native.listen.mockImplementation(async (_name, fn) => { listener = fn; return off })
    let finish!: (value:Response)=>void
    vi.stubGlobal('fetch', vi.fn(() => new Promise<Response>(resolve => { finish=resolve })))
    const quick = createQuickAsk()
    native.emitTo.mockImplementation(async (target, name, data) => {
      expect(target).toBe('ping-overlay')
      expect(name).toBe(QUICK_CAPTURE_EVENT)
      expect(data.image).toBe('data:image/png;base64,YQ==')
      listener({payload:{id:'unrelated'}})
      listener({payload:{id:data.id}})
      void quick.ask('http://localhost:1', data.text, data.image)
    })
    await handoffQuickCapture('截图内容？', new Blob(['a'], {type:'image/png'}))
    expect(native.listen).toHaveBeenCalledWith(QUICK_CAPTURE_ACK, expect.any(Function))
    expect(off).toHaveBeenCalledTimes(1)
    expect(quick.state.visible).toBe(true)
    expect(quick.state.busy).toBe(true)
    expect(quick.state.text).toBe('')
    finish(new Response('{"delta":"答案"}\n{"done":true}\n'))
    await vi.waitFor(() => expect(quick.state.text).toBe('答案'))
    quick.close()
  })
  it('cleans the listener after timeout even if IPC emit hangs', async () => {
    const off = vi.fn()
    native.listen.mockResolvedValue(off)
    native.emitTo.mockImplementation(() => new Promise(() => {}))
    const p=handoffQuickCapture('x',new Blob(['a'],{type:'image/png'}))
    const result=expect(p).rejects.toThrow('未就绪')
    await vi.waitFor(()=>expect(native.emitTo).toHaveBeenCalled())
    await result
    expect(off).toHaveBeenCalledOnce()
  }, 5000)
})
