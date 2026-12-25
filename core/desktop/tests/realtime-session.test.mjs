import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import ts from 'typescript'

const activitySource = readFileSync(new URL('../../ui/src/speech/realtimeVoiceDuck.ts', import.meta.url), 'utf8')
const activity = ts.transpileModule(activitySource, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText
const { REALTIME_VOICE_ACTIVITY } = await import(`data:text/javascript;base64,${Buffer.from(activity).toString('base64')}`)

const source = readFileSync(new URL('../src/realtimeSession.ts', import.meta.url), 'utf8')
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText
const runtime = js.replace(/^import .*;\r?\n/gm, '')
const code = 'export function make(stubs) {\n' +
  'const { speechSettingLabel = x=>x, window, navigator, document, fetch, splitNative, capturePcm, DICTATION_MODULE, DictationPresentation, screenThumbnail, nextScreenSample, visibleUnsentSpeech, t, uiLanguage, REALTIME_VOICE_ACTIVITY }=stubs;\n' +
  runtime.replace('export function desktopRealtimeController','function desktopRealtimeController') +
  '\nreturn desktopRealtimeController("http://127.0.0.1:27001");\n}'
const {make} = await import('data:text/javascript;base64,'+Buffer.from(code).toString('base64'))
const turn = () => new Promise(resolve=>setImmediate(resolve))
const selection = {id:'tide-record',label:'Tide',external:false}

function fallback(surface = 'monitor', onAudio = () => ({}), onRequest = () => undefined) {
  const trace=[], requests=[], voiceActivity=[]
  let timer, feed, endCold, onSharingEnded
  const cold = new Promise(resolve=>{endCold=resolve})
  const track = {readyState:'live',getSettings:()=>({displaySurface:surface}),
    addEventListener(name, handler) { if(name==='ended')onSharingEnded=handler },stop(){trace.push('display-stop')}}
  const app = make({ REALTIME_VOICE_ACTIVITY,
    window:{AudioContext:class{},AudioWorkletNode:class{},addEventListener(){},dispatchEvent(event){assert.equal(event.type,REALTIME_VOICE_ACTIVITY);voiceActivity.push(event.detail);return true},setTimeout(){return 0},
      setInterval(fn,delay){if(delay===260)timer=fn;return 0}},
    navigator:{userAgent:'Linux',mediaDevices:{getUserMedia(){},getDisplayMedia:async spec=>{
      assert.equal(spec.video.displaySurface,'monitor')
      assert.equal(spec.audio,false)
      trace.push('display-picker')
      return {getTracks:()=>[track],getVideoTracks:()=>[track]}
    }}},
    document:{body:{appendChild(){}},createElement(tag){return tag==='video'
      ?{setAttribute(){},style:{},play:async()=>{},pause(){},remove(){},readyState:2,videoWidth:1920,videoHeight:1080}
      :{getContext:()=>({drawImage(){},getImageData:()=>({data:new Uint8ClampedArray(4)})}),
         toDataURL:()=> 'data:image/jpeg;base64,fixture'}
    }},
    fetch:async (_url,options)=>{
      const row=JSON.parse(options.body);requests.push(row)
      const override = await onRequest(row)
      if (override !== undefined) return override
      return {ok:true,json:async()=>({ok:true,state:'active',supportsIndependentFrames:true,supportsShortPauses:true,
        ...(row.speechNode?{speechReceipt:row.speechNode}:{}),
        ...(row.action==='frame'?{firstFrameReceivedAt:1000}:{})})}
    },
    splitNative:async (command,{request})=>{
      assert.equal(command,'native_dictation','browser fallback cannot call native capture')
      trace.push('dictation-'+request.kind)
      if(request.kind==='begin') {
        assert.equal(request.boundarySource,'stt_native_punctuation')
        return cold
      }
      if(request.kind==='feed'||request.kind==='finish') return onAudio(request)
      return {ready:['mixed'],turns_ready:true}
    },
    capturePcm:async cb=>{feed=cb;trace.push('microphone-open');return {stop:async()=>trace.push('microphone-stop')}},
    t:x=>x,uiLanguage:{value:'zh'},
    DictationPresentation:class{start(){}audio(){}transcript(){}end(){}submitted(){}},
    DICTATION_MODULE:'mixed',
    screenThumbnail:()=>new Uint8Array([1]),
    nextScreenSample:previous=>previous===undefined,
    visibleUnsentSpeech:()=> '',
  })
  return {app,trace,requests,voiceActivity,endCold,sample:()=>timer(),revokeSharing:()=>onSharingEnded(),
    pcm:(samples=new Int16Array(4))=>feed(samples,16000)}
}

test('full-display browser fallback uploads one observation even while the recognizer is cold',async()=>{
  const f=fallback()
  const opening=f.app.start(selection)
  await turn()
  assert.ok(f.trace.includes('dictation-begin'))
  assert.ok(!f.trace.includes('microphone-open'))
  f.sample();await turn()
  assert.equal(f.requests.filter(p=>p.action==='frame').length,1)
  assert.equal(f.app.getState().phase,'starting')
  assert.ok(!('monitor' in f.requests.find(x=>x.action==='start')))
  f.endCold({})
  await opening
  f.pcm()
  assert.equal(f.app.getState().phase,'active')
  f.sample();await turn()
  assert.equal(f.requests.filter(p=>p.action==='frame').length,1)
  await f.app.stop()
  assert.ok(f.trace.includes('display-stop'))
})

test('closing the fallback during cold start does not open the microphone later',async()=>{
  const f=fallback()
  const opening=f.app.start(selection)
  await turn()
  await f.app.stop()
  f.endCold({})
  await opening
  assert.ok(f.trace.includes('display-stop'))
  assert.ok(!f.trace.includes('microphone-open'))
  assert.equal(f.app.getState().phase,'idle')
})

test('a browser window or tab never stands in for an entire display',async()=>{
  const f=fallback('window')
  await f.app.start(selection)
  assert.equal(f.app.getState().phase,'error')
  assert.match(f.app.getState().error,/整个屏幕/)
  assert.ok(f.trace.includes('display-stop'))
  assert.ok(!f.requests.some(x=>x.action==='start'))
})

async function readyWithMic(f) {
  const opening=f.app.start(selection)
  await turn()
  f.sample()
  await turn()
  f.endCold({})
  await opening
}

test('revoking native screen sharing still ends the same realtime session and stops sending frames',async()=>{
  const f=fallback()
  assert.deepEqual(f.trace, [], 'do not start capture just by opening the app')
  await readyWithMic(f)
  f.pcm()
  await turn()
  assert.equal(f.app.getState().phase,'active')
  const frameCount=f.requests.filter(r=>r.action==='frame').length
  f.revokeSharing()
  await turn()
  assert.equal(f.app.getState().phase,'error')
  assert.match(f.app.getState().error,/屏幕共享已停止/)
  assert.ok(f.trace.includes('microphone-stop'))
  assert.equal(f.requests.filter(r=>r.action==='stop').length,1)
  f.sample()
  await turn()
  assert.equal(f.requests.filter(r=>r.action==='frame').length,frameCount)
})

test('PCM arriving during a feed is sent together, byte-for-byte and in the original order',async()=>{
  let release
  const first=new Promise(resolve=>{release=resolve})
  const calls=[]
  const f=fallback('monitor',request=>{
    calls.push(request)
    if(calls.length===1)return first
    return {replies:request.chunks.map(()=>({}))}
  })
  await readyWithMic(f)
  for(const word of [12,34,56,78])f.pcm(new Int16Array([word,0]))
  assert.equal(calls.length,1)
  assert.equal(calls[0].chunks,undefined)
  release({})
  await turn()
  assert.equal(calls.length,2)
  assert.deepEqual(calls[1].chunks,[2,2,2])
  assert.deepEqual([...new Int16Array(Uint8Array.from(Buffer.from(calls[1].pcm,'base64')).buffer)],[34,0,56,0,78,0])
  assert.deepEqual(calls.map(c=>c.seq),[0,1])
  await f.app.stop()
})

test('audio overload drains all captured samples without stopping sharing or the submitted task',async()=>{
  let release
  const slow=new Promise(resolve=>{release=resolve})
  const calls=[]
  const f=fallback('monitor',request=>{
    calls.push(request)
    if(request.kind==='finish')return {}
    if(request.seq===0)return {text:'打开测试网站',turn_done:'打开测试网站',speech_events:[
      {seq:0,turn:0,kind:'stt_commit',text:'打开测试网站'},
      {seq:1,turn:0,kind:'stt_turn_end',reason:'pause'},
    ]}
    if(request.seq===1)return slow
    return {replies:request.chunks?.map(()=>({})) ?? [{}]}
  })
  await readyWithMic(f)
  f.pcm(new Int16Array(2560))
  await turn()
  assert.ok(f.requests.some(r=>r.action==='input' && r.text==='打开测试网站'))
  for(let i=1;i<=76;i++) f.pcm(new Int16Array(2560).fill(i))
  assert.equal(f.app.getState().phase,'active')
  assert.equal(f.app.getState().micMuted,true)
  assert.ok(f.trace.includes('microphone-stop'))
  assert.ok(!f.trace.includes('display-stop'))
  assert.ok(!f.requests.some(r=>r.action==='stop'))
  release({})
  for(let i=0;i<25 && !calls.some(c=>c.kind==='finish');i++)await turn()
  const blocks=calls.filter(c=>c.kind==='feed')
  const raw=Buffer.concat(blocks.map(c=>Buffer.from(c.pcm,'base64')))
  assert.equal(raw.length,77*2560*2)
  for(let i=0;i<77;i++)assert.equal(raw.readInt16LE(i*2560*2),i)
  assert.ok(blocks.length<77)
  assert.equal(calls.at(-1).kind,'finish')
  assert.equal(f.app.getState().phase,'active')
  assert.ok(!f.requests.some(r=>r.action==='stop'))
  await f.app.stop()
  assert.ok(f.trace.includes('display-stop'))
  assert.equal(f.requests.filter(r=>r.action==='stop').length,1)
})

test('a transcript write warning still allows live speech to reach Core',async()=>{
  const f=fallback('monitor',request=>request.kind==='feed'?{
    transcript_issue:'transcript_disk',text:'继续操作',turn_done:'继续操作',speech_events:[
      {seq:0,turn:0,kind:'stt_commit',text:'继续操作'},
      {seq:1,turn:0,kind:'stt_turn_end',reason:'pause'},
    ]
  }:{})
  await readyWithMic(f)
  f.pcm()
  await turn()
  assert.equal(f.app.getState().phase,'active')
  assert.match(f.app.getState().status,/文字记录写入失败/)
  assert.ok(f.requests.some(r=>r.action==='input' && r.text==='继续操作'))
  assert.ok(!f.requests.some(r=>r.action==='stop'))
  assert.ok(!f.trace.includes('display-stop'))
  await f.app.stop()
})


test('continuous realtime speech sends once at STT turn end, not at a comma or a draft pause',async()=>{
  const speech = '去图书馆，'
  const suffix = '借一本书。'
  const offset = Array.from(speech).length
  const full = speech+suffix
  const f=fallback('monitor',request=>{
    if(request.kind!=='feed')return {}
    if(request.seq===0)return {
      text:full, speaking:true,
      speech_events:[{seq:0,turn:0,kind:'stt_commit',text:'去图书'}],
      native_breaks:[{turn:0,offset,audio_ms:900}],
      // A draft mark, even if supplied alongside a compatible legacy marker, cannot send a partial word.
      short_pause:{turn:0,audio_ms:320,quiet_ms:320},
      aligned_breaks:[{turn:0,offset:3,audio_ms:320}],
    }
    if(request.seq===1)return {
      text:full, speaking:true,
      speech_events:[{seq:1,turn:0,kind:'stt_commit',text:'馆，'}],
      native_breaks:[{turn:0,offset,audio_ms:900}],
    }
    if(request.seq===2)return {
      text:full, speaking:true,
      speech_events:[{seq:2,turn:0,kind:'stt_commit',text:suffix}],
      native_breaks:[{turn:0,offset,audio_ms:940},{turn:0,offset:full.length,audio_ms:1220}],
      short_pause:{turn:0,audio_ms:1500,quiet_ms:320},
      aligned_breaks:[{turn:0,offset:full.length,audio_ms:1500}],
    }
    return {turn_done:full,speech_events:[{seq:3,turn:0,kind:'stt_turn_end',reason:'pause'}]}
  })
  await readyWithMic(f)
  const sent=()=>f.requests.filter(req=>req.action==='input' && req.speechNode)
  f.pcm(new Int16Array([1,0])); await turn()
  assert.deepEqual(sent(),[])
  f.pcm(new Int16Array([2,0])); await turn()
  assert.deepEqual(sent(),[])
  f.pcm(new Int16Array([3,0])); await turn()
  assert.deepEqual(sent(),[])
  f.pcm(new Int16Array([4,0])); await turn()
  assert.deepEqual(sent().map(x=>[x.text,x.speechNode,x.shortPauses]),[
    [full,{turn:0,reason:'turn_end',offset:Array.from(full).length},undefined],
  ])
  await f.app.stop()
})


test('loud noise does not mute voice; recognized speech pauses voice and ending releases it', async()=>{
  const f=fallback('monitor',request=>{
    if(request.seq===0)return {speaking:true,text:''}
    if(request.seq===1)return {speaking:true,text:'test speech'}
    if(request.seq===2)return {speaking:false,text:'test speech',speech_events:[
      {seq:0,turn:0,kind:'stt_commit',text:'test speech'},{seq:1,turn:0,kind:'stt_turn_end',reason:'pause'}]}
    return {}
  })
  await readyWithMic(f)
  const loud=new Int16Array(2560).fill(1300)
  f.pcm(loud);await turn();assert.deepEqual(f.voiceActivity,[])
  f.pcm(loud);await turn();assert.deepEqual(f.voiceActivity,[true])
  f.pcm();await turn();assert.deepEqual(f.voiceActivity,[true,false])
  assert.equal(f.requests.filter(r=>r.action==='input' && r.text==='test speech').length,1)
  await f.app.stop()
})


test('model choice failures retain the request stage and actual cause', async () => {
  const failures = [
    [() => { throw new DOMException('signal timed out', 'TimeoutError') }, /读取实时模式模型.*5 秒.*未返回/],
    [() => { throw new TypeError('Failed to fetch') }, /读取实时模式模型.*无法与本机服务通信/],
    [() => ({ok:false,status:409,json:async()=>({detail:'模型不支持图像'})}), /读取实时模式模型.*模型不支持图像/],
    [() => ({ok:false,status:503,json:async()=>{throw SyntaxError('bad JSON')}}), /读取实时模式模型.*HTTP 503/],
    [() => ({ok:true,status:200,json:async()=>{throw SyntaxError('bad JSON')}}), /读取实时模式模型.*无法解析/],
    [() => ({ok:true,status:200,json:async()=>({})}), /未返回有效模型列表/],
  ]
  for (const [response, expected] of failures) {
    const f = fallback('monitor', undefined, response)
    await assert.rejects(f.app.modelOptions(['tide-record']), expected)
  }
})

test('a real startup rejection is not mislabeled as a model or network timeout', async () => {
  const f = fallback('monitor', undefined, row => row.action === 'start'
    ? {ok:false,status:409,json:async()=>({detail:'另一个实时会话仍在运行'})} : undefined)
  const opening = f.app.start(selection)
  await turn()
  f.endCold({})
  await opening
  assert.equal(f.app.getState().phase, 'error')
  assert.match(f.app.getState().error, /建立实时会话.*另一个实时会话仍在运行/)
})

test('speech engine failure is distinct from a speech engine response timeout', async () => {
  for (const [issue, message] of [['engine', /语音识别引擎运行异常/], ['timeout', /语音识别引擎未及时返回/], ['integrity', /完整性校验失败/]]) {
    const f = fallback('monitor', () => ({issue}))
    await readyWithMic(f)
    f.pcm()
    await turn()
    assert.equal(f.app.getState().phase, 'active')
    assert.equal(f.app.getState().micMuted, true)
    assert.match(f.app.getState().status, message)
    await f.app.stop()
  }
})
