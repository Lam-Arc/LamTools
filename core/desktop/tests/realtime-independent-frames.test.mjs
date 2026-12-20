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
const code = `export function make(stubs) {
  const { window, navigator, document, fetch, splitNative, capturePcm, preferredInstalledDictationPack,
    DictationPresentation, screenThumbnail, nextScreenSample, visibleUnsentSpeech, t, uiLanguage, REALTIME_VOICE_ACTIVITY } = stubs;
  ${runtime.replace('export function desktopRealtimeController', 'function desktopRealtimeController')}
  return desktopRealtimeController('http://127.0.0.1:27001');
}`
const { make } = await import(`data:text/javascript;base64,${Buffer.from(code).toString('base64')}`)
const tick = () => new Promise(resolve => setImmediate(resolve))

test('pending video upload does not hold committed voice or share its native punctuation marker', async () => {
  const requests = [], timers = [], voiceActivity = []
  let pcm, closeFrame
  const pendingFrame = new Promise(resolve => { closeFrame = resolve })
  const app = make({ REALTIME_VOICE_ACTIVITY, t: text=>text, uiLanguage: { value: "zh-CN" },
    window: { AudioContext: class {}, AudioWorkletNode: class {}, addEventListener() {}, dispatchEvent(event) {
      assert.equal(event.type, REALTIME_VOICE_ACTIVITY); voiceActivity.push(event.detail); return true
    }, setTimeout() { return 0 },
      setInterval(fn, delay) { timers.push([fn, delay]); return timers.length } },
    navigator: {userAgent:'Linux',mediaDevices:{ getUserMedia(){},getDisplayMedia:async()=>{
      const track={readyState:'live',getSettings:()=>({displaySurface:'monitor'}),addEventListener(){},stop(){}}
      return {getTracks:()=>[track],getVideoTracks:()=>[track]}
    } }},
    document: {body:{appendChild(){}},createElement:tag=>tag==='video'
      ? {setAttribute(){},style:{},play:async()=>{},pause(){},remove(){},readyState:2,videoWidth:480,videoHeight:320}
      : {getContext:()=>({drawImage(){},getImageData:()=>({data:new Uint8ClampedArray(4)})}),toDataURL:()=>'data:image/jpeg;base64,test'} },
    ImageData: class {},
    screenThumbnail:()=>new Uint8Array([1]), nextScreenSample:()=>true,
    capturePcm: async cb => { pcm=cb; return {stop:async()=>{}} },
    preferredInstalledDictationPack: pack=>pack[0],
    visibleUnsentSpeech:()=>'', DictationPresentation: class {start(){} audio(){} transcript(){} submitted(){} end(){}},
    async fetch(_url, options) {
      const row=JSON.parse(options.body)
      requests.push(row)
      if (row.action==='frame' && row.seq===2) await pendingFrame
      if (row.action==='frame') return {ok:true,json:async()=>({ok:true,firstFrameReceivedAt:Date.now()})}
      return {ok:true,json:async()=>({ok:true,supportsIndependentFrames:true,supportsShortPauses:true,
        ...(row.speechNode ? { speechReceipt: {turn:row.speechNode.turn,offset:row.speechNode.offset} } : {})})}
    },
    async splitNative(_command,{request}) {
      if(request.kind==='feed') return {speaking:true, text:'请继续。',
        speech_events:[{kind:'stt_commit',seq:1,text:'请继续。',turn:0}],
        native_breaks:[{turn:0,audio_ms:800,offset:4}]}
      return {ready:['mixed'],turns_ready:true}
    },
  })
  try {
    await app.start({id:'fixture',label:'local fixture',external:false})
    const sample = timers.find(([,delay])=>delay===260)[0]
    sample()
    await tick()
    sample()
    await tick()
    assert.ok(requests.some(x=>x.action==='frame' && x.seq===2))
    pcm(new Int16Array([4096]),16000)
    await tick()
    assert.deepEqual(voiceActivity, [true])
    const spoken=requests.find(x=>x.speechNode)
    assert.ok(spoken,'voice must reach its endpoint while video is still held')
    assert.equal(spoken.text,'请继续。')
    assert.equal(spoken.speechNode.reason,'native_punctuation')
    assert.equal(spoken.speechNode.audio_ms,800)
    assert.ok(!('frame' in spoken) && !('shortPauses' in spoken))
  } finally {
    closeFrame()
    await app.stop()
  }
  assert.deepEqual(voiceActivity, [true, false])
})
