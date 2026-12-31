import { afterEach, expect, it, vi } from 'vitest'
import { STT_PRESENTATION_EVENT, type STTPresentationDetail } from '@/composer/dictationPresentation'
import { REALTIME_VOICE_ACTIVITY } from '@/speech/realtimeVoiceDuck'
import { connectDesktopSubtitles } from '@/speech/desktopSubtitleLink'
import { desktopRealtimeController } from '../../desktop/src/realtimeSession'

const mock = vi.hoisted(() => ({ native: vi.fn(), mic: vi.fn() }))
vi.mock('@/split/native', () => ({ splitNative: mock.native }))
vi.mock('@/composer/dictationAudio', () => ({ capturePcm: mock.mic }))

const selected = { id:'ordinary-vision',label:'Selected voice vision',external:true }
const data = (value: object) => ({ok:true,json:async()=>value})

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  mock.native.mockReset()
  mock.mic.mockReset()
  Reflect.deleteProperty(navigator,'mediaDevices')
})

function harness({autoFrame = false, hearing = undefined as unknown} = {}) {
  vi.spyOn(navigator, 'userAgent', 'get').mockReturnValue('Windows NT 10.0')
  const picker = vi.fn()
  Object.defineProperty(navigator,'mediaDevices',{value:{getDisplayMedia:picker,getUserMedia:vi.fn()},configurable:true})
  vi.stubGlobal('AudioContext',class {})
  vi.stubGlobal('AudioWorkletNode',class {})
  const stopped = vi.fn(async()=>{}), muted = vi.fn()
  let play: ((pcm: Int16Array, rate: number)=>void) | undefined
  mock.mic.mockImplementation(async cb => {play=cb;return {stop:stopped,setMuted:muted}})
  const bodies: Array<Record<string, unknown>> = [], entrance: string[] = []
  const frameReceipts: Array<{id:string; reply: (ready: boolean)=>void}> = []
  const speechReceipts: Array<{offset:number; reply:()=>void}> = []
  const microphones = []
  let initial: (()=>Promise<object>) | undefined
  const marker = {turn:0,audio_ms:640,quiet_ms:320}
  mock.native.mockImplementation(async (command:string,args:any)=>{
    if(command==='realtime_screen_start') return initial ? initial() : {
      ok:true,state:'active',source:'opencode-go',modelLabel:selected.label,supportsIndependentFrames:true,supportsShortPauses:true,
      ...(autoFrame ? {firstFrameReceivedAt:1000} : {}),
    }
    if(command!=='native_dictation') throw Error('Unexpected native capture IPC: '+command)
    if(args.request.kind==='feed') {
      microphones.push(args.request)
      if (microphones.length === 1) return {text:'A😀B tail',speaking:true,short_pause:marker,
        speech_events:[{seq:0,turn:0,kind:'stt_commit',text:'A😀B'}],native_breaks:[{turn:0,audio_ms:640,offset:3}]}
      return {turn_done:'A😀B tail',speaking:false, hearing,
        speech_events:[{seq:1,turn:0,kind:'stt_commit',text:' tail'},
          {seq:2,turn:0,kind:'stt_turn_end',reason:'pause'}]}
    }
    return {ready:['mixed'],turns_ready:true}
  })
  vi.stubGlobal('fetch',vi.fn(async(url:URL, opts:RequestInit)=>{
    const row=JSON.parse(String(opts.body))
    if(url.pathname.endsWith('/realtime-intro')) {
      entrance.push(row.kind);return data({})
    }
    bodies.push(row)
    if(row.action==='model_options') return data({models:[selected]})
    if(row.action==='status' && !autoFrame) return new Promise(resolve=>frameReceipts.push({id:row.id,
      reply:ready=>resolve(data({ok:true,state:'active',...(ready ? {firstFrameReceivedAt:1000} : {})}))}))
    if(row.speechNode) return new Promise(resolve=>speechReceipts.push({offset:row.speechNode.offset,
      reply:()=>resolve(data({ok:true,state:'active',speechReceipt:{turn:row.speechNode.turn,offset:row.speechNode.offset}}))}))
    return data({ok:true,state:'active'})
  }))
  return {route:desktopRealtimeController('http://127.0.0.1:1234'),picker,muted,stopped,bodies,entrance,frameReceipts,speechReceipts,
    pcm:(samples=new Int16Array(320))=>play?.(samples,16000),
    startResponse:(fn:()=>Promise<object>)=>{initial=fn}}
}

it('lists the ordinary model records without starting native capture',async()=>{
  const f=harness()
  expect(await f.route.modelOptions?.(['ordinary-vision','no','no',''])).toEqual([selected])
  expect(f.bodies).toEqual([{action:'model_options',modelRecords:['ordinary-vision','no'],id:expect.stringMatching(/^[0-9a-f]{32}$/)}])
  expect(mock.native).not.toHaveBeenCalled()
  expect(mock.mic).not.toHaveBeenCalled()
})

it('starts exactly the native monitor service; never uploads pixels from Windows WebView',async()=>{
  const f=harness({autoFrame:true})
  try {
    await f.route.start(selected)
    f.pcm()
    await vi.waitFor(()=>expect(f.route.getState()).toMatchObject({phase:'active',source:'opencode-go'}))
    expect(f.picker).not.toHaveBeenCalled()
    expect(mock.mic).toHaveBeenCalledOnce()
    expect(mock.mic.mock.calls[0][3]).toEqual({ echoCancellation: true })
    const starts=mock.native.mock.calls.filter(([cmd])=>cmd!=='native_dictation')
    expect(starts).toEqual([['realtime_screen_start',{id:expect.stringMatching(/^[0-9a-f]{32}$/),modelRecord:selected.id}]])
    expect(f.bodies.some(row=>row.action==='start'||row.action==='frame'||'frame' in row)).toBe(false)
    f.route.setMicMuted(true)
    f.route.setMicMuted(true)
    expect(f.route.getState().micMuted).toBe(true)
    f.route.setMicMuted(false)
    expect(f.muted.mock.calls).toEqual([[true],[false]])
    await vi.waitFor(()=>expect(f.entrance).toEqual(['start','ready']))
  }finally{await f.route.stop()}
  expect(f.bodies.filter(row=>row.action==='stop')).toHaveLength(1)
  await vi.waitFor(()=>expect(f.entrance).toEqual(['start','ready','cancel']))
  expect(f.stopped).toHaveBeenCalledOnce()
})

it('preserves the live draft until Core acknowledges the complete turn by its Unicode offset',async()=>{
  const f=harness({autoFrame:true})
  const samples: STTPresentationDetail[]=[]
  const receive = (event:Event)=>samples.push((event as CustomEvent<STTPresentationDetail>).detail)
  window.addEventListener(STT_PRESENTATION_EVENT,receive)
  try {
    await f.route.start(selected)
    f.pcm(new Int16Array([9000,8000,7000,6500]))
    await vi.waitFor(()=>expect(samples.some(x=>x.kind==='frame'&&x.text==='A😀B tail')).toBe(true))
    expect(f.speechReceipts).toHaveLength(0)
    f.pcm()
    await vi.waitFor(()=>expect(f.speechReceipts).toHaveLength(1))
    expect(f.speechReceipts[0].offset).toBe(8)
    expect(samples.some(x=>x.kind==='end'&&x.text==='A😀B tail')).toBe(true)
    expect(samples.some(x=>x.kind==='submit')).toBe(false)
    f.speechReceipts.shift()?.reply()
    await vi.waitFor(()=>expect(samples.find(x=>x.kind==='submit')).toMatchObject({submitted:'A😀B tail',text:''}))
    expect(f.bodies.every(row=>!('frame' in row))).toBe(true)
  }finally{await f.route.stop();window.removeEventListener(STT_PRESENTATION_EVENT,receive)}
})

it.each(['microphone','screen'] as const)('requires both sources when %s arrives first',async(first)=>{
  const f=harness()
  try {
    await f.route.start(selected)
    await vi.waitFor(()=>expect(f.frameReceipts).toHaveLength(1))
    const frame=f.frameReceipts.shift()!
    expect(f.route.getState().phase).toBe('starting')
    if(first==='microphone') f.pcm()
    else frame.reply(true)
    await vi.waitFor(()=>expect(f.route.getState()).toMatchObject({phase:'starting',status:first==='microphone'
      ? '麦克风就绪，正在等待共享画面。' : '已收到共享画面，正在准备麦克风。'}))
    expect(f.entrance).toEqual(['start'])
    if(first==='microphone') frame.reply(true)
    else f.pcm()
    await vi.waitFor(()=>expect(f.route.getState().phase).toBe('active'))
  }finally{await f.route.stop()}
})

it('an old successful status cannot mark a new run ready',async()=>{
  const f=harness()
  try {
    await f.route.start(selected)
    await vi.waitFor(()=>expect(f.frameReceipts).toHaveLength(1))
    const late=f.frameReceipts.shift()!
    await f.route.stop()
    await f.route.start(selected)
    await vi.waitFor(()=>expect(f.frameReceipts).toHaveLength(1))
    const now=f.frameReceipts.shift()!
    expect(now.id).not.toBe(late.id)
    f.pcm()
    late.reply(true)
    await vi.waitFor(()=>expect(f.entrance).toEqual(['start','cancel','start']))
    expect(f.route.getState()).toMatchObject({phase:'starting',status:'麦克风就绪，正在等待共享画面。'})
    now.reply(true)
    await vi.waitFor(()=>expect(f.entrance).toEqual(['start','cancel','start','ready']))
  }finally{await f.route.stop()}
})

it('exits instead of announcing ready when no valid native frame arrives',async()=>{
  vi.useFakeTimers()
  const f=harness()
  try {
    await f.route.start(selected)
    for(let i=0;i<11;i++){f.pcm();await vi.advanceTimersByTimeAsync(1000)}
    expect(f.route.getState()).toMatchObject({phase:'error',error:'未收到共享屏幕的第一帧，实时模式已停止。'})
    expect(f.entrance).toEqual(['start','cancel'])
    f.frameReceipts.shift()?.reply(true)
    await vi.advanceTimersByTimeAsync(0)
    expect(f.route.getState().phase).toBe('error')
  } finally { await f.route.stop() }
})

it('sends a stop for a native start acknowledgement arriving after exit',async()=>{
  const f=harness()
  let resolve!: (row:object)=>void
  f.startResponse(()=>new Promise(r=>{resolve=r}))
  const starting=f.route.start(selected)
  await vi.waitFor(()=>expect(resolve).toBeTypeOf('function'))
  await f.route.stop()
  resolve({ok:true,state:'active',firstFrameReceivedAt:1000})
  await starting
  await vi.waitFor(()=>expect(f.bodies.filter(row=>row.action==='stop')).toHaveLength(2))
  expect(mock.mic).not.toHaveBeenCalled()
  expect(f.route.getState().phase).toBe('idle')
})

it('starts exactly one checked recognition request while the native screen is still starting', async()=>{
  const f=harness({autoFrame:true})
  let screenReady!: (row:object)=>void
  f.startResponse(()=>new Promise(resolve=>{screenReady=resolve}))
  const starting=f.route.start(selected)
  try {
    await vi.waitFor(()=>expect(mock.native.mock.calls.filter(([command])=>command==='native_dictation')).toEqual([
      ['native_dictation',{request:{kind:'begin',id:expect.stringMatching(/^[0-9a-f]{32}$/),pack:'mixed',turns:true,boundarySource:'stt_native_endpoint'}}],
    ]))
    expect(mock.mic).not.toHaveBeenCalled()
  }finally{
    screenReady({ok:true,state:'active',firstFrameReceivedAt:1000})
    await starting
    await f.route.stop()
  }
})

it('sends the late recognition session back to idle when stopped during startup',async()=>{
  const f=harness({autoFrame:true})
  const base=mock.native.getMockImplementation()!
  let acknowledge!: (row:object)=>void
  mock.native.mockImplementation((command,args)=>command==='native_dictation'&&args.request.kind==='begin'
    ? new Promise(resolve=>{acknowledge=resolve}) : base(command,args))
  const opening=f.route.start(selected)
  await vi.waitFor(()=>expect(acknowledge).toBeTypeOf('function'))
  await f.route.stop()
  acknowledge({boundarySource:'stt_native_endpoint'})
  await opening
  expect(mock.mic).not.toHaveBeenCalled()
  const native=mock.native.mock.calls.filter(([command])=>command==='native_dictation')
  const begin=native.find(([,a])=>a.request.kind==='begin')?.[1].request
  const cancelled=native.filter(([,a])=>a.request.kind==='abort').map(([,a])=>a.request.id)
  expect(cancelled).toContain(begin?.id)
  expect(f.route.getState().phase).toBe('idle')
})

it('retires a cancelled cold stream before starting recognition for the next run',async()=>{
  const f=harness({autoFrame:true})
  const base=mock.native.getMockImplementation()!
  let cold!: (row:object)=>void
  let begins=0
  mock.native.mockImplementation((command,args)=>{
    if(command==='native_dictation'&&args.request.kind==='begin'&&++begins===1)
      return new Promise(resolve=>{cold=resolve})
    return base(command,args)
  })
  const abandoned=f.route.start(selected)
  await vi.waitFor(()=>expect(cold).toBeTypeOf('function'))
  await f.route.stop()
  const resumed=f.route.start(selected)
  try{
    await Promise.resolve()
    expect(begins).toBe(1)
    cold({boundarySource:'stt_native_endpoint'})
    await abandoned
    await resumed
    const requests=mock.native.mock.calls.filter(([command])=>command==='native_dictation').map(([,a])=>a.request)
    const [old,abort,current]=requests
    expect(requests.map(r=>r.kind)).toEqual(['begin','abort','begin'])
    expect(abort.id).toBe(old.id)
    expect(current.id).not.toBe(old.id)
    expect(mock.mic).toHaveBeenCalledOnce()
  }finally{await f.route.stop()}
})
// user:“原生停顿是指 STT 发出的停顿信号”+(草稿不发，原始字数与声纹上下文一起交给核心)
it('routes native hearing spans once without changing Unicode offsets',async()=>{
  const hearing={boundary:'native_endpoint',start_ms:0,end_ms:800,spans:[
    {role:'user',text:'A😀B',start_ms:0,confidence:'supported'},
    {role:'other',text:' tail',start_ms:480,confidence:'low'}]}
  const f=harness({autoFrame:true,hearing})
  try{
    await f.route.start(selected)
    expect(mock.mic.mock.calls[0][3]).toEqual({echoCancellation:true})
    f.pcm()
    await vi.waitFor(()=>expect(mock.native.mock.calls.some(([,v])=>v.request?.kind==='feed')).toBe(true))
    expect(f.speechReceipts).toHaveLength(0)
    f.pcm()
    await vi.waitFor(()=>expect(f.speechReceipts).toHaveLength(1))
    expect(f.bodies.find(b=>b.speechNode)).toMatchObject({text:'A😀B tail',speechNode:{offset:8,hearing}})
    f.speechReceipts.shift()?.reply()
  }finally{await f.route.stop()}
})

// user:“原生停顿是指 STT 发出的停顿信号”+(用同一真实控制器验证原生停顿、尾句、回执和重复回包)
function nativeReply(text: string, reason: 'pause' | 'stop' = 'pause') {
  return {
    speaking: false, turn_done: text,
    hearing: { boundary: reason === 'pause' ? 'native_endpoint' : 'stop', start_ms: 0, end_ms: 640,
      spans: [{ role: 'unknown', confidence: 'unknown', start_ms: 100, text }] },
    speech_events: [{ seq: 0, turn: 0, kind: 'stt_commit', text },
      { seq: 1, turn: 0, kind: 'stt_turn_end', reason }],
  }
}

it('native hearing never sends a manual ending', async () => {
  const f = harness({ autoFrame: true })
  try {
    await f.route.start(selected)
    mock.native.mockResolvedValueOnce(nativeReply('保留尾句', 'stop'))
    f.pcm()
    await vi.waitFor(() => expect(mock.native.mock.calls.some(([,v])=>v.request?.kind==='feed')).toBe(true))
    expect(f.bodies.filter(b => b.speechNode)).toEqual([])
  } finally { await f.route.stop() }
})

it('native hearing retries the same sequence once on lost receipt and ignores replayed events', async () => {
  const f = harness({ autoFrame: true })
  try {
    await f.route.start(selected)
    const original = globalThis.fetch
    const sends: any[] = []
    vi.stubGlobal('fetch', vi.fn(async (url: URL, opts: RequestInit) => {
      const row = JSON.parse(String(opts.body))
      if (!row.speechNode) return original(url, opts)
      sends.push(row)
      if (sends.length === 1) throw new TypeError('response lost')
      return data({ ok: true, state: 'active', speechReceipt: { turn: 0, offset: 3 } })
    }))
    const reply = nativeReply('继续吧')
    mock.native.mockResolvedValueOnce({replies:[reply,reply]})
    f.pcm()
    await vi.waitFor(() => expect(sends).toHaveLength(2))
    expect(sends[0]).toEqual(sends[1])
    expect(f.route.getState().phase).toBe('active')
  } finally { await f.route.stop() }
})

it('native hearing preserves one long Unicode turn until a native endpoint', async () => {
  const f = harness({ autoFrame: true })
  try {
    await f.route.start(selected)
    const text = '原文😀'.repeat(600)
    mock.native.mockResolvedValueOnce(nativeReply(text))
    f.pcm()
    await vi.waitFor(() => expect(f.speechReceipts).toHaveLength(1))
    expect(f.speechReceipts[0].offset).toBe(1800)
    expect(f.bodies.find(b=>b.speechNode)?.text).toBe(text)
    f.speechReceipts.shift()?.reply()
  } finally { await f.route.stop() }
})

it('native hearing rejects a mismatched receipt without silently losing speech', async () => {
  const f = harness({ autoFrame: true })
  try {
    await f.route.start(selected)
    const original = globalThis.fetch
    vi.stubGlobal('fetch', vi.fn(async (url: URL, opts: RequestInit) => {
      const row = JSON.parse(String(opts.body))
      return row.speechNode
        ? data({ ok: true, state: 'active', speechReceipt: { turn: 1, offset: 2 } })
        : original(url, opts)
    }))
    mock.native.mockResolvedValueOnce(nativeReply('原文'))
    f.pcm()
    await vi.waitFor(() => expect(f.route.getState().phase).toBe('error'))
  } finally { await f.route.stop() }
})

it('native hearing shows attribution and pause only after the matching receipt', async () => {
  const f = harness({autoFrame:true})
  const notices: STTPresentationDetail[] = []
  const receive = (event: Event) => notices.push((event as CustomEvent<STTPresentationDetail>).detail)
  window.addEventListener(STT_PRESENTATION_EVENT, receive)
  try {
    await f.route.start(selected)
    const response = nativeReply('听到了，好的')
    response.hearing.spans = [
      {role:'user', confidence:'supported', text:'听到了，', start_ms:20},
      {role:'other', confidence:'low', text:'好的', start_ms:400},
    ]
    mock.native.mockResolvedValueOnce({replies:[response,response]})
    f.pcm(new Int16Array([8000,9000]))
    await vi.waitFor(()=>expect(f.speechReceipts).toHaveLength(1))
    expect(notices.filter(e=>e.kind==='submit')).toHaveLength(0)
    expect(f.bodies.find(x=>x.speechNode)).toMatchObject({text:'听到了，好的',speechNode:{offset:6}})
    f.speechReceipts.shift()?.reply()
    await vi.waitFor(()=>expect(notices.find(e=>e.kind==='submit')).toMatchObject({
      submitted:'【用户】听到了，【其他人·低置信】好的 ||'
    }))
    expect(notices.filter(e=>e.kind==='submit')).toHaveLength(1)
  } finally {
    window.removeEventListener(STT_PRESENTATION_EVENT,receive)
    await f.route.stop()
  }
})

// user:“无论我轻声说话、突然提高音量”+(轻声草稿先显示，既不代替停顿，也不压低播放器音量。)
it('native hearing shows a quiet draft before an endpoint without ducking or sending it', async () => {
  const f = harness({autoFrame:true})
  const notices: STTPresentationDetail[] = [], duck: boolean[] = []
  const receive = (event: Event) => notices.push((event as CustomEvent<STTPresentationDetail>).detail)
  const activity = (event: Event) => duck.push((event as CustomEvent<boolean>).detail)
  window.addEventListener(STT_PRESENTATION_EVENT, receive)
  window.addEventListener(REALTIME_VOICE_ACTIVITY, activity)
  try {
    await f.route.start(selected)
    const clock = vi.spyOn(performance, 'now').mockReturnValue(5000)
    const soft = new Int16Array(2560).fill(64)
    mock.native.mockResolvedValueOnce({text:'嗯', speaking:false})
    f.pcm(soft)
    await vi.waitFor(()=>expect(notices.find(e=>e.kind==='frame')).toMatchObject({text:'嗯'}))
    expect(notices.some(e=>e.kind==='end')).toBe(false)
    clock.mockReturnValue(6200)
    mock.native.mockResolvedValueOnce({text:'嗯好'})
    f.pcm(soft)
    await vi.waitFor(()=>expect(notices.some(e=>e.kind==='frame' && e.text==='嗯好')).toBe(true))
    expect(notices.filter(e=>e.kind==='start')).toHaveLength(1)
    expect(duck).not.toContain(true)
    expect(f.bodies.some(b=>b.speaking || b.speechNode)).toBe(false)
    clock.mockReturnValue(6400)
    mock.native.mockResolvedValueOnce(nativeReply('嗯好的'))
    f.pcm(soft)
    await vi.waitFor(()=>expect(f.speechReceipts).toHaveLength(1))
    expect(f.bodies.filter(b=>b.speechNode).map(b=>b.text)).toEqual(['嗯好的'])
    f.speechReceipts.shift()!.reply()
    await vi.waitFor(()=>expect(notices.find(e=>e.kind==='submit')).toMatchObject({submitted:'【未确定】嗯好的 ||'}))
  } finally {
    window.removeEventListener(STT_PRESENTATION_EVENT, receive)
    window.removeEventListener(REALTIME_VOICE_ACTIVITY, activity)
    await f.route.stop()
  }
})

it('native hearing expires a stale quiet draft once and ignores punctuation and muted drafts', async () => {
  const f = harness({autoFrame:true})
  const notices: STTPresentationDetail[] = []
  const receive = (event: Event) => notices.push((event as CustomEvent<STTPresentationDetail>).detail)
  window.addEventListener(STT_PRESENTATION_EVENT, receive)
  try {
    await f.route.start(selected)
    const clock = vi.spyOn(performance, 'now')
    const feed = async (ms:number, text:string) => {
      clock.mockReturnValue(ms)
      mock.native.mockResolvedValueOnce({text, speaking:false})
      f.pcm(new Int16Array(2560).fill(64))
      await new Promise(resolve=>setTimeout(resolve,0))
    }
    await feed(5000, '，')
    await vi.waitFor(()=>expect(f.route.getState().phase).toBe('active'))
    f.route.setMicMuted(true)
    await feed(5200, '静音中')
    expect(notices).toEqual([])
    f.route.setMicMuted(false)
    await feed(5400, '再')
    await feed(8200, '再来')
    await feed(9200, '再来')
    expect(notices.filter(e=>e.kind==='start')).toHaveLength(1)
    expect(notices.some(e=>e.kind==='end')).toBe(false)
    await feed(11600, '再来')
    await feed(11900, '再来')
    expect(notices.filter(e=>e.kind==='end')).toHaveLength(1)
    expect(notices.filter(e=>e.kind==='start')).toHaveLength(1)
    await feed(12100, '再来一次')
    expect(notices.filter(e=>e.kind==='start')).toHaveLength(2)
    expect(f.bodies.some(b=>b.speechNode)).toBe(false)
  } finally {
    window.removeEventListener(STT_PRESENTATION_EVENT, receive)
    await f.route.stop()
  }
})

// user:“朋友插话时，它知道那是朋友”+(较早的身份回执仍要显示，不能抹去新发言。)
function linkNotices() {
  const notices: STTPresentationDetail[] = []
  const stop = connectDesktopSubtitles({
    eventTarget:window, client:'native-window', enabled:false,
    voice:{events:new EventTarget(), paused:()=>false, open:()=>({close(){}})},
    post:async (channel,body)=>{
      if(channel==='subtitle-listening') notices.push(body as STTPresentationDetail)
      return {accepted:true}
    },
  })
  return {notices,stop}
}

it('quiet draft survives a prior receipt and duplicate native reply on the desktop link', async () => {
  const f = harness({autoFrame:true})
  const link = linkNotices()
  try {
    await f.route.start(selected)
    const clock = vi.spyOn(performance, 'now').mockReturnValue(5000)
    const first = nativeReply('先')
    mock.native.mockResolvedValueOnce(first)
    f.pcm()
    await vi.waitFor(()=>expect(f.speechReceipts).toHaveLength(1))
    clock.mockReturnValue(5200)
    mock.native.mockResolvedValueOnce({text:'后',speaking:false})
    f.pcm()
    await vi.waitFor(()=>expect(link.notices.at(-1)).toMatchObject({kind:'frame',text:'后'}))
    const session = link.notices.at(-1)!.session
    f.speechReceipts.shift()!.reply()
    await vi.waitFor(()=>expect(link.notices.at(-1)).toMatchObject({
      kind:'submit',session,text:'后',submitted:'【未确定】先 ||',
    }))
    mock.native.mockResolvedValueOnce(first)
    clock.mockReturnValue(5400)
    f.pcm()
    await new Promise(resolve=>setTimeout(resolve,0))
    expect(link.notices.some(e=>e.kind==='end' && e.session===session)).toBe(false)
    expect(f.bodies.filter(b=>b.speechNode).map(b=>b.text)).toEqual(['先'])
  } finally { await f.route.stop(); link.stop() }
})

it('quiet draft clears on withdrawal, can return, and never reveals muted updates', async () => {
  const f = harness({autoFrame:true})
  const link = linkNotices()
  try {
    await f.route.start(selected)
    const clock = vi.spyOn(performance, 'now')
    const feed = async (ms:number,text:string,speaking=false)=>{
      clock.mockReturnValue(ms)
      mock.native.mockResolvedValueOnce({text,speaking})
      f.pcm()
      await new Promise(resolve=>setTimeout(resolve,0))
    }
    await feed(5000,'嗯')
    await vi.waitFor(()=>expect(f.route.getState().phase).toBe('active'))
    await feed(5200,'')
    await feed(8500,'')
    expect(link.notices.at(-1)).toMatchObject({kind:'end',text:''})
    await feed(8700,'嗯')
    expect(link.notices.filter(e=>e.kind==='start')).toHaveLength(2)
    expect(link.notices.at(-1)).toMatchObject({kind:'frame',text:'嗯'})
    f.route.setMicMuted(true)
    await feed(9000,'静音后迟到的草稿',true)
    await feed(9200,'另一条迟到草稿')
    expect(link.notices.some(e=>'text' in e && e.text.includes('迟到'))).toBe(false)
    expect(f.bodies.some(b=>b.speaking || b.speechNode)).toBe(false)
  } finally { await f.route.stop(); link.stop() }
})

it('quiet draft ignores a stale feed across mute and unmute without hiding a native receipt', async () => {
  const f = harness({autoFrame:true})
  const link = linkNotices()
  try {
    await f.route.start(selected)
    const clock = vi.spyOn(performance,'now').mockReturnValue(5000)
    let release!: (value:object)=>void
    mock.native.mockImplementationOnce(()=>new Promise(resolve=>{release=resolve}))
    f.pcm()
    await vi.waitFor(()=>expect(f.route.getState().phase).toBe('active'))
    f.route.setMicMuted(true)
    f.route.setMicMuted(false)
    release({text:'迟到',speaking:true})
    await new Promise(resolve=>setTimeout(resolve,0))
    expect(link.notices).toEqual([])
    mock.native.mockResolvedValueOnce(nativeReply('前一句'))
    clock.mockReturnValue(5200)
    f.pcm()
    await vi.waitFor(()=>expect(f.speechReceipts).toHaveLength(1))
    clock.mockReturnValue(7600)
    f.speechReceipts.shift()!.reply()
    await vi.waitFor(()=>expect(link.notices.find(e=>e.kind==='submit')).toMatchObject({
      submitted:'【未确定】前一句 ||',text:'',
    }))
    expect(link.notices.filter(e=>e.kind==='start')).toHaveLength(2)
    expect(f.bodies.filter(b=>b.speechNode).map(b=>b.text)).toEqual(['前一句'])
  } finally {await f.route.stop();link.stop()}
})

it('never attaches a confirmed receipt to an empty withdrawn preview', async () => {
  const f = harness({autoFrame:true})
  const link = linkNotices()
  try {
    await f.route.start(selected)
    const clock = vi.spyOn(performance,'now').mockReturnValue(5000)
    mock.native.mockResolvedValueOnce(nativeReply('已确认'))
    f.pcm()
    await vi.waitFor(()=>expect(f.speechReceipts).toHaveLength(1))
    clock.mockReturnValue(5200)
    mock.native.mockResolvedValueOnce({text:'旧',speaking:true})
    f.pcm()
    await vi.waitFor(()=>expect(link.notices.at(-1)).toMatchObject({kind:'frame',text:'旧'}))
    const old = link.notices.at(-1)!.session
    clock.mockReturnValue(6200)
    mock.native.mockResolvedValueOnce({text:'',speaking:false})
    f.pcm()
    await vi.waitFor(()=>expect(link.notices.at(-1)).toMatchObject({kind:'end',text:''}))
    f.speechReceipts.shift()!.reply()
    await vi.waitFor(()=>expect(link.notices.find(e=>e.kind==='submit')).toMatchObject({submitted:'【未确定】已确认 ||'}))
    expect(link.notices.find(e=>e.kind==='submit')!.session).not.toBe(old)
  } finally {await f.route.stop();link.stop()}
})

it('native hearing surfaces a quiet accepted turn even without a volume trigger', async () => {
  const f = harness({autoFrame:true})
  const notices: STTPresentationDetail[] = []
  const receive = (event: Event) => notices.push((event as CustomEvent<STTPresentationDetail>).detail)
  window.addEventListener(STT_PRESENTATION_EVENT, receive)
  try {
    await f.route.start(selected)
    mock.native.mockResolvedValueOnce(nativeReply('好'))
    f.pcm(new Int16Array(2560))
    await vi.waitFor(()=>expect(f.speechReceipts).toHaveLength(1))
    f.speechReceipts.shift()?.reply()
    await vi.waitFor(()=>expect(notices.find(e=>e.kind==='submit')).toMatchObject({submitted:'【未确定】好 ||'}))
  } finally {
    window.removeEventListener(STT_PRESENTATION_EVENT,receive)
    await f.route.stop()
  }
})

it.each([new TypeError('body connection lost'), new DOMException('body timed out', 'TimeoutError')])(
  'native hearing retries the identical input if reading the receipt body fails (%s)', async error => {
    const f = harness({autoFrame:true})
    try {
      await f.route.start(selected)
      const original = globalThis.fetch
      const sends: string[] = []
      vi.stubGlobal('fetch', vi.fn(async (url: URL, opts: RequestInit) => {
        const body = String(opts.body)
        const row = JSON.parse(body)
        if (!row.speechNode) return original(url, opts)
        sends.push(body)
        if (sends.length === 1) return {ok:true, json:async()=>{throw error}}
        return data({ok:true,state:'active',speechReceipt:{turn:0,offset:2}})
      }))
      mock.native.mockResolvedValueOnce(nativeReply('继续'))
      f.pcm()
      await vi.waitFor(()=>expect(sends).toHaveLength(2))
      expect(sends[1]).toBe(sends[0])
      expect(f.route.getState().phase).toBe('active')
    } finally { await f.route.stop() }
  }
)

// user:“我希望整个过程足够自然、流畅、迅速”+(麦克风结束后立即释放听觉状态，已确认的原生发言继续等待回执。)
it('native hearing recovery clears failed listening while retaining a pending native receipt', async () => {
  const f = harness({autoFrame:true})
  const notices: STTPresentationDetail[] = [], duck: boolean[] = []
  const receive = (e: Event) => notices.push((e as CustomEvent<STTPresentationDetail>).detail)
  const activity = (e: Event) => duck.push((e as CustomEvent<boolean>).detail)
  window.addEventListener(STT_PRESENTATION_EVENT, receive)
  window.addEventListener(REALTIME_VOICE_ACTIVITY, activity)
  const base = mock.native.getMockImplementation()!
  let feeds = 0
  mock.native.mockImplementation((command, args) => {
    if (command === 'native_dictation' && args.request.kind === 'feed') {
      if (++feeds === 1) return Promise.resolve(nativeReply('已提交'))
      return Promise.reject(Error('feed failed'))
    }
    if (command === 'native_dictation' && args.request.kind === 'abort') return Promise.reject(Error('abort failed'))
    return base(command,args)
  })
  try {
    await f.route.start(selected)
    f.pcm(new Int16Array(320).fill(9000))
    await vi.waitFor(()=>expect(f.speechReceipts).toHaveLength(1))
    f.pcm(new Int16Array(320).fill(9000))
    await vi.waitFor(()=>expect(f.route.getState().micMuted).toBe(true))
    expect(duck.at(-1)).toBe(false)
    const latest = notices.filter(n=>n.kind==='start').at(-1)?.session
    expect(notices.some(n=>n.kind==='end' && n.session===latest)).toBe(true)
    expect(f.bodies.filter(b=>b.action==='stop')).toHaveLength(0)
    f.speechReceipts.shift()!.reply()
    await vi.waitFor(()=>expect(notices.some(n=>n.kind==='submit' && n.submitted.includes('已提交'))).toBe(true))
    await vi.waitFor(()=>expect(notices.some(n=>n.kind==='submit')).toBe(true))
    await Promise.resolve()
    expect(f.bodies.filter(b=>b.action==='input').at(-1)?.speaking).toBe(false)
    expect(f.bodies.filter(b=>b.speechNode)).toHaveLength(1)
    expect(f.route.getState().phase).toBe('active')
  } finally {
    window.removeEventListener(STT_PRESENTATION_EVENT, receive)
    window.removeEventListener(REALTIME_VOICE_ACTIVITY, activity)
    await f.route.stop()
  }
})

// user:“朋友插话时，它知道那是朋友”+(手动收音尾句只用于结束听写，不作为原生停顿提交。)
it('native hearing recovery discards finish-only tail after backlog without losing queued native turns', async () => {
  const f = harness({autoFrame:true})
  const notices: STTPresentationDetail[] = [], duck: boolean[] = []
  const receive = (e: Event) => notices.push((e as CustomEvent<STTPresentationDetail>).detail)
  const activity = (e: Event) => duck.push((e as CustomEvent<boolean>).detail)
  window.addEventListener(STT_PRESENTATION_EVENT, receive)
  window.addEventListener(REALTIME_VOICE_ACTIVITY, activity)
  const base = mock.native.getMockImplementation()!
  let feedCount = 0, first!: (reply: object)=>void, finished = false
  mock.native.mockImplementation((command,args) => {
    if (command === 'native_dictation' && args.request.kind === 'feed') {
      if (++feedCount === 1) return new Promise(resolve=>{first=resolve})
      return Promise.resolve({text:'未封口尾句',speaking:true,speech_events:[]})
    }
    if (command === 'native_dictation' && args.request.kind === 'finish') {
      finished = true
      return Promise.resolve({text:'手动尾句',turn_done:'手动尾句',speaking:false,
        hearing:{boundary:'stop',start_ms:0,end_ms:640,spans:[]},speech_events:[]})
    }
    return base(command,args)
  })
  try {
    await f.route.start(selected)
    const loud = new Int16Array(1600).fill(9000)
    f.pcm(loud)
    await vi.waitFor(()=>expect(first).toBeTypeOf('function'))
    for (let i=0; i<121; i++) f.pcm(loud)
    await vi.waitFor(()=>expect(f.route.getState().micMuted).toBe(true))
    first(nativeReply('原生发言'))
    await vi.waitFor(()=>expect(finished).toBe(true))
    await vi.waitFor(()=>{
      const latest = notices.filter(n=>n.kind==='start').at(-1)?.session
      expect(notices.some(n=>n.kind==='end' && n.session===latest)).toBe(true)
    })
    expect(duck.at(-1)).toBe(false)
    await vi.waitFor(()=>expect(f.speechReceipts).toHaveLength(1))
    f.speechReceipts.shift()!.reply()
    await vi.waitFor(()=>expect(notices.some(n=>n.kind==='submit' && n.submitted.includes('原生发言'))).toBe(true))
    await vi.waitFor(()=>expect(f.bodies.some(b=>b.action==='input' && b.speaking===false)).toBe(true))
    expect(f.bodies.filter(b=>b.speechNode).map(b=>b.text)).toEqual(['原生发言'])
    expect(f.bodies.filter(b=>b.action==='stop')).toHaveLength(0)
    expect(f.route.getState().phase).toBe('active')
  } finally {
    window.removeEventListener(STT_PRESENTATION_EVENT, receive)
    window.removeEventListener(REALTIME_VOICE_ACTIVITY, activity)
    await f.route.stop()
  }
})

it('native hearing recovery keeps queued turns and ignores a feed arriving after microphone failure', async () => {
  const f = harness({autoFrame:true})
  const base = mock.native.getMockImplementation()!
  let feeds = 0, late!: (reply: object)=>void
  const turn = (text: string, id: number) => ({...nativeReply(text), speech_events:[
    {seq:id*2,turn:id,kind:'stt_commit',text},
    {seq:id*2+1,turn:id,kind:'stt_turn_end',reason:'pause'},
  ]})
  mock.native.mockImplementation((command,args) => {
    if (command === 'native_dictation' && args.request.kind === 'feed') {
      feeds++
      if (feeds <= 2) return Promise.resolve(turn(feeds===1 ? '第一句' : '第二句', feeds-1))
      if (feeds === 3) return new Promise(resolve=>{late=resolve})
      return Promise.resolve({})
    }
    return base(command,args)
  })
  let rejectStop!: (error: Error)=>void
  f.stopped.mockImplementationOnce(()=>new Promise((_,reject)=>{rejectStop=reject}))
  try {
    await f.route.start(selected)
    f.pcm(new Int16Array(320).fill(9000))
    await vi.waitFor(()=>expect(f.speechReceipts).toHaveLength(1))
    f.pcm(new Int16Array(320).fill(9000))
    await vi.waitFor(()=>expect(feeds).toBe(2))
    f.pcm(new Int16Array(320).fill(9000))
    await vi.waitFor(()=>expect(late).toBeTypeOf('function'))
    const loud = new Int16Array(1600).fill(9000)
    for (let i=0; i<121; i++) f.pcm(loud)
    await vi.waitFor(()=>expect(rejectStop).toBeTypeOf('function'))
    rejectStop(Error('microphone stop failed'))
    await vi.waitFor(()=>expect(f.route.getState().status).toContain('本机听写中断'))
    late(turn('迟到的未确认文字', 2))
    f.speechReceipts.shift()!.reply()
    await vi.waitFor(()=>expect(f.speechReceipts).toHaveLength(1))
    f.speechReceipts.shift()!.reply()
    await vi.waitFor(()=>expect(f.bodies.filter(b=>b.speechNode).map(b=>b.text)).toEqual(['第一句','第二句']))
    await new Promise(resolve=>setTimeout(resolve,0))
    expect(f.speechReceipts).toHaveLength(0)
    expect(f.bodies.filter(b=>b.speechNode).map(b=>b.text)).toEqual(['第一句','第二句'])
    expect(f.route.getState()).toMatchObject({phase:'active',micMuted:true})
    expect(f.bodies.filter(b=>b.action==='stop')).toHaveLength(0)
  } finally { await f.route.stop() }
})

it('native hearing recovery sends the silent state after a pending speaking update', async () => {
  const f = harness({autoFrame:true})
  const notices: STTPresentationDetail[] = []
  const receive = (e: Event) => notices.push((e as CustomEvent<STTPresentationDetail>).detail)
  window.addEventListener(STT_PRESENTATION_EVENT, receive)
  const base = mock.native.getMockImplementation()!
  let feeds = 0, acknowledge!: (reply: ReturnType<typeof data>)=>void
  mock.native.mockImplementation((command,args) => {
    if (command === 'native_dictation' && args.request.kind === 'feed') {
      return ++feeds === 1
        ? Promise.resolve({text:'未封口',speaking:true,speech_events:[]})
        : Promise.reject(Error('feed failed'))
    }
    return base(command,args)
  })
  try {
    await f.route.start(selected)
    const original = globalThis.fetch
    vi.stubGlobal('fetch', vi.fn(async (url: URL, opts: RequestInit) => {
      const row = JSON.parse(String(opts.body))
      if (row.action === 'input' && row.speaking === true)
        return new Promise(resolve=>{acknowledge=resolve})
      return original(url,opts)
    }))
    f.pcm(new Int16Array(320).fill(9000))
    await vi.waitFor(()=>expect(acknowledge).toBeTypeOf('function'))
    f.pcm(new Int16Array(320).fill(9000))
    await vi.waitFor(()=>expect(f.route.getState().micMuted).toBe(true))
    expect(notices.some(n=>n.kind==='end' && n.reason==='cancelled')).toBe(true)
    acknowledge(data({ok:true,state:'active'}))
    await vi.waitFor(()=>expect(f.bodies.some(b=>b.action==='input' && b.speaking===false)).toBe(true))
    expect(f.bodies.filter(b=>b.speechNode)).toHaveLength(0)
    expect(f.route.getState().phase).toBe('active')
  } finally {
    window.removeEventListener(STT_PRESENTATION_EVENT, receive)
    await f.route.stop()
  }
})
