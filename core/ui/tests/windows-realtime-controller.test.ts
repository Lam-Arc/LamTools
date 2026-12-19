import { afterEach, describe, expect, it, vi } from 'vitest'
import { STT_PRESENTATION_EVENT, type STTPresentationDetail } from '@/composer/dictationPresentation'
import { desktopRealtimeController } from '../../desktop/src/realtimeSession'

const calls = vi.hoisted(() => ({
  native: vi.fn(),
  mic: vi.fn(),
}))
vi.mock('@/split/native', () => ({ splitNative: calls.native }))
vi.mock('@/composer/dictationAudio', () => ({ capturePcm: calls.mic }))

function frame(w: number, h: number) {
  const bytes = new ArrayBuffer(8 + w * h * 4)
  const header = new DataView(bytes)
  header.setUint32(0, w, true)
  header.setUint32(4, h, true)
  return bytes
}

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  calls.native.mockReset()
  calls.mic.mockReset()
})

describe('Sunday Windows realtime mode enters without a window picker', () => {
  it('discovers eligible records from the ordinary catalog without starting capture or sending a frame', async () => {
    vi.spyOn(navigator, 'userAgent', 'get').mockReturnValue('Windows NT 10.0')
    const models = [{id:'valid',label:'OpenCode vision',external:true}]
    const fetcher = vi.fn(async (_url: URL, _init: RequestInit) => ({ok:true, json:async () => ({models})}))
    vi.stubGlobal('fetch',fetcher)
    const route = desktopRealtimeController('http://127.0.0.1:1234')
    expect(await route.modelOptions(['valid','unsupported','unsupported',''])).toEqual(models)
    expect(fetcher).toHaveBeenCalledTimes(1)
    const body = JSON.parse(String(fetcher.mock.calls[0][1].body))
    expect(body).toEqual({action:'model_options', modelRecords:['valid','unsupported'],id:expect.stringMatching(/^[0-9a-f]{32}$/)})
    expect(route.getState().phase).toBe('idle')
    expect(calls.native).not.toHaveBeenCalled()
    expect(calls.mic).not.toHaveBeenCalled()
  })
  it('uses the whole screen with selected Tide; mute reaches the microphone and exit revokes capture', async () => {
    const selection = { id: 'ordinary-tide', label: 'Tide', external: false }
    const source = 'local' as const
    const picker = vi.fn()
    vi.spyOn(navigator, 'userAgent', 'get').mockReturnValue('Windows NT 10.0')
    Object.defineProperty(navigator, 'mediaDevices', {
      value: { getDisplayMedia: picker, getUserMedia: vi.fn() }, configurable: true,
    })
    vi.stubGlobal('AudioContext', class {})
    vi.stubGlobal('AudioWorkletNode', class {})
    vi.stubGlobal('ImageData', class {})
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({
      putImageData: vi.fn(),
    } as unknown as CanvasRenderingContext2D)
    vi.spyOn(HTMLCanvasElement.prototype, 'toDataURL').mockReturnValue('data:image/jpeg;base64,proof')
    const core = vi.fn(async (_url: URL, _init: RequestInit) => ({
      ok: true, json: async () => ({ state: 'active', source, warmReady: false }),
    }))
    vi.stubGlobal('fetch', core)
    const microphoneStop = vi.fn(async () => {})
    const setMuted = vi.fn()
    calls.mic.mockResolvedValue({ stop: microphoneStop, setMuted })
    calls.native.mockImplementation(async (command: string, args: Record<string, unknown>) => {
      if (command === 'native_dictation') return { ready: ['zh'], turns_ready: true }
      if (command === 'realtime_screen_begin') return [0, 0, 2560, 1440]
      if (command === 'realtime_screen_capture') return args.small ? frame(48, 27) : frame(896, 504)
      return null
    })

    const route = desktopRealtimeController('http://127.0.0.1:1234')
    expect(route.getState().phase).toBe('idle')
    expect(core).not.toHaveBeenCalled()

    try {
      await route.start(selection)
      await vi.waitFor(() => {
        expect(core.mock.calls.map(([, options]) => JSON.parse(String(options.body))).some(
          (payload) => payload.action === 'input' && payload.frame === 'proof',
        )).toBe(true)
      })
      expect(route.getState().phase).toBe('active')
      expect(route.getState().source).toBe(source)
      const startBody = core.mock.calls.map(([, options]) => JSON.parse(String(options.body))).find(
        (payload) => payload.action === 'start',
      )
      expect(startBody).toMatchObject({ modelRecord: selection.id, monitor: [0, 0, 2560, 1440] })
      expect(startBody).not.toHaveProperty('warm')
      await vi.waitFor(() => expect(core.mock.calls.filter(([url]) => url.pathname.endsWith('/realtime-intro'))
        .map(([, opts]) => JSON.parse(String(opts.body)).kind)).toEqual(['start','ready']))
      route.setMicMuted(true)
      route.setMicMuted(true)
      expect(route.getState().micMuted).toBe(true)
      route.setMicMuted(false)
      expect(route.getState().micMuted).toBe(false)
      expect(setMuted.mock.calls).toEqual([[true], [false]])
      expect(calls.mic).toHaveBeenCalledOnce()
      expect(picker).not.toHaveBeenCalled()
      expect(calls.native.mock.calls[0][0]).toBe('realtime_screen_begin')
    } finally {
      await route.stop()
      await vi.waitFor(() => expect(core.mock.calls.filter(([url]) => url.pathname.endsWith('/realtime-intro'))
        .map(([, opts]) => JSON.parse(String(opts.body)).kind)).toEqual(['start','ready','cancel']))
      Reflect.deleteProperty(navigator, 'mediaDevices')
    }
    expect(route.getState().phase).toBe('idle')
    expect(calls.native.mock.calls.some(([cmd]) => cmd === 'realtime_screen_stop')).toBe(true)
    expect(microphoneStop).toHaveBeenCalledOnce()
  })
})

it('does not remove words from the live preview until Core accepts that exact speech offset', async () => {
  vi.spyOn(navigator, 'userAgent', 'get').mockReturnValue('Windows NT')
  Object.defineProperty(navigator, 'mediaDevices', {value:{getUserMedia:vi.fn()},configurable:true})
  vi.stubGlobal('AudioContext', class {})
  vi.stubGlobal('AudioWorkletNode', class {})
  vi.stubGlobal('ImageData', class {})
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({putImageData:vi.fn()} as any)
  vi.spyOn(HTMLCanvasElement.prototype, 'toDataURL').mockReturnValue('data:image/jpeg;base64,proof')
  let play!: (data: Int16Array, rate: number) => void
  calls.mic.mockImplementation(async (cb) => {play = cb;return {stop:async()=>{},setMuted:vi.fn()}})
  const marker = {turn:0,audio_ms:640,quiet_ms:320}
  calls.native.mockImplementation(async (command: string, args: any) => {
    if (command === 'native_dictation') return args.request.kind === 'feed'
      ? {text:'A😀B tail', speaking:true, short_pause:marker,
         speech_events:[{seq:0,turn:0,kind:'stt_commit',text:'A😀B'}],
         aligned_breaks:[{turn:0,audio_ms:640,offset:3}]}
      : {ready:['zh'],turns_ready:true}
    if (command === 'realtime_screen_begin') return [0,0,1920,1080]
    if (command === 'realtime_screen_capture') return frame(48,27)
    return null
  })
  let release!: (data: object) => void
  const send = vi.fn(async (_: unknown, opts: RequestInit) => {
    const payload = JSON.parse(String(opts.body))
    if (payload.speechNode) return new Promise(resolve => {release = data => resolve({ok:true,json:async()=>data})})
    return {ok:true,json:async()=>({ok:true,state:'active',warmReady:true})}
  })
  vi.stubGlobal('fetch',send)
  const samples: STTPresentationDetail[] = []
  const receive = (event: Event) => samples.push((event as CustomEvent<STTPresentationDetail>).detail)
  window.addEventListener(STT_PRESENTATION_EVENT,receive)
  const route=desktopRealtimeController('http://127.0.0.1:1234')
  try {
    await route.start({id:'ordinary-tide',label:'Tide',external:false})
    play(new Int16Array([9000,8000,7000,6500]),16000)
    await vi.waitFor(()=>expect(release).toBeTypeOf('function'))
    await vi.waitFor(()=>expect(samples.some(x=>x.kind==='frame' && x.text==='A😀B tail')).toBe(true))
    expect(samples.some(x=>x.kind==='submit')).toBe(false)
    release({ok:true,state:'active',speechReceipt:{turn:0,offset:3}})
    await vi.waitFor(()=>expect(samples.find(x=>x.kind==='submit')).toMatchObject({
      kind:'submit',submitted:'A😀B',text:'tail',
    }))
    play(new Int16Array([9000,4000,2000,6500]),16000)
    await vi.waitFor(()=>expect(samples.filter(x=>x.kind==='frame').at(-1)).toMatchObject({text:'tail'}))
    expect(samples.filter(x=>x.kind==='submit')).toHaveLength(1)
  } finally {
    await route.stop()
    window.removeEventListener(STT_PRESENTATION_EVENT,receive)
    Reflect.deleteProperty(navigator,'mediaDevices')
  }
})
