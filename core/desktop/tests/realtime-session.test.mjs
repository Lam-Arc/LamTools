import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import ts from 'typescript'

const source = readFileSync(new URL('../src/realtimeSession.ts', import.meta.url), 'utf8')
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText
const runtime = js.replace(/^import .*;\r?\n/gm, '')
const code = `export function controllerForBrowserTest(stubs) {
  const { window, navigator, document, fetch, splitNative, capturePcm,
    preferredInstalledDictationPack, DictationPresentation, screenThumbnail, nextScreenSample,
    beginWindowsScreen, ImageData } = stubs;
  ${runtime.replace('export function desktopRealtimeController', 'function desktopRealtimeController')}
  return desktopRealtimeController('http://127.0.0.1:27001');
}`
const {controllerForBrowserTest} = await import(`data:text/javascript;base64,${Buffer.from(code).toString('base64')}`)
function harness(native = false) {
  const events = [], intervals = new Map()
  let unhold, releaseBegin = new Promise(resolve => { unhold = resolve })
  let next = 0
  let replyState = {}, sentFrames = 0, beginPayload, microphone
  const inputs = [], transcripts = [], dictationPackets = []
  const track = { readyState: 'live', getSettings: () => ({displaySurface:'monitor'}), addEventListener() {}, stop() { events.push('screen-stopped') } }
  const app = controllerForBrowserTest({
    window: {
      AudioContext: class {}, AudioWorkletNode: class {},
      addEventListener() {},
      setInterval(fn, delay) { intervals.set(++next, {fn, delay}); return next },
    },
    navigator: { userAgent: native ? 'Windows' : 'Linux', mediaDevices: {
      async getDisplayMedia(spec) {
        assert.equal(spec.video.displaySurface, 'monitor')
        assert.equal(spec.audio, false)
        events.push('real-picker')
        return { getTracks: () => [track], getVideoTracks: () => [track] }
      },
      getUserMedia() {},
    } },
    document: {
      body: { appendChild() {} },
      createElement(name) { return name === 'video' ? {
        setAttribute() {}, style: {}, play: async () => {}, pause() {}, remove() {},
        readyState: 2, videoWidth: 1920, videoHeight: 1080,
      } : {
        getContext: () => ({putImageData() {}, drawImage() {}, getImageData: () => ({data: new Uint8ClampedArray(4)})}),
        toDataURL: () => 'data:image/jpeg;base64,fixture',
      } },
    },
    async fetch(_url, options) {
      const payload = JSON.parse(options.body)
      const {action, frame, monitor} = payload
      if (action === "input") inputs.push(payload)
      if (action === "start") beginPayload = monitor
      if (action === "input" && frame) sentFrames++
      events.push(action)
      return { ok: true, json: async () => ({ ok: true, state: 'active', ...replyState }) }
    },
    async splitNative(_command, {request}) {
      events.push(`stt-${request.kind}`)
      if (request.kind === 'begin') return releaseBegin
      if (request.kind === 'feed') return dictationPackets.shift() ?? {}
      return {ready:['mixed'], turns_ready:true}
    },
    ImageData: class {},
    async beginWindowsScreen() {
      events.push('native-screen')
      return {
        monitor: [-1920, 0, 1920, 1080],
        capture: async () => ({width: 16, height: 16, rgba: new Uint8ClampedArray(1024)}),
        stop: async () => events.push('native-screen-stopped'),
      }
    },
    async capturePcm(callback) {
      microphone = callback; events.push('mic-open')
      return {stop: async () => events.push('mic-closed')}
    },
    DictationPresentation: class {
      start() {} audio() {} end() {}
      transcript(text) { transcripts.push(text) }
    },
    preferredInstalledDictationPack: ready => ready[0],
    screenThumbnail: () => new Uint8Array([1]),
    nextScreenSample: before => before === undefined,
  })
  return {inputs, transcripts, speak: packet => {
    dictationPackets.push(packet); microphone(new Int16Array([4000]), 16000)
  }, app, events, intervals, unblock: unhold, reply: state => {replyState = state}, frames: () => sentFrames, bounds: () => beginPayload}
}
const yieldWork = () => new Promise(resolve => setImmediate(resolve))

test('cold STT does not open or queue the mic, but the granted real screen keeps a backend lease', async () => {
  const {app, events, intervals, unblock} = harness()
  const opening = app.start()
  await yieldWork()
  assert.deepEqual(events.slice(0,4), ['real-picker', 'stt-status', 'start', 'stt-begin'])
  assert.equal(app.getState().phase, 'starting')
  assert.match(app.getState().status,/正在准备本机语音识别/)
  assert.equal(events.includes('mic-open'), false)
  const heartbeat = [...intervals.values()].find(({delay}) => delay === 340)
  await heartbeat.fn()
  assert.equal(events.includes('status'), true)
  unblock({})
  await opening
  assert.equal(events.includes('mic-open'), true)
  assert.equal(app.getState().phase, 'active')
  await app.stop()
})

test('leaving while STT validates never starts a microphone later', async () => {
  const {app, events, unblock} = harness()
  const opening = app.start()
  await yieldWork()
  await app.stop()
  unblock({})
  await opening
  assert.equal(events.includes('screen-stopped'), true)
  assert.equal(events.includes('stt-abort'), true)
  assert.equal(events.includes('mic-open'), false)
  assert.equal(app.getState().phase, 'idle')
})

test('a failed recognizer initialization exits visibly without ever opening the mic', async () => {
  const {app, events, unblock} = harness()
  const opening = app.start()
  await yieldWork()
  unblock({issue:'timeout'})
  await opening
  assert.equal(events.includes('screen-stopped'), true)
  assert.equal(events.includes('mic-open'), false)
  assert.equal(app.getState().phase, 'error')
  assert.match(app.getState().error, /timeout/)
})


test('one fresh static frame on each newly accepted watch revision', async () => {
  const {app, intervals, unblock, reply, frames} = harness()
  const opening = app.start()
  await yieldWork()
  unblock({})
  await opening
  const status = [...intervals.values()].find(({delay}) => delay === 340)
  const screen = [...intervals.values()].find(({delay}) => delay === 260)
  screen.fn()
  await yieldWork()
  assert.equal(frames(), 1)
  screen.fn()
  await yieldWork()
  assert.equal(frames(), 1)
  reply({watching:true, watchRevision:1})
  await status.fn()
  screen.fn()
  await yieldWork()
  assert.equal(frames(), 2)
  await status.fn()
  screen.fn()
  await yieldWork()
  assert.equal(frames(), 2)
  reply({watching:true, watchRevision:2})
  await status.fn()
  screen.fn()
  await yieldWork()
  assert.equal(frames(), 3)
  await app.stop()
})


test('Windows entry uses the whole native display and binds its physical bounds to Core', async () => {
  const {app, events, unblock, bounds, frames} = harness(true)
  const opening = app.start()
  await yieldWork()
  assert.equal(events.includes('real-picker'), false)
  assert.equal(events[0], 'native-screen')
  assert.deepEqual(bounds(), [-1920, 0, 1920, 1080])
  assert.equal(frames(), 1)
  assert.equal(events.includes('mic-open'), false)
  unblock({})
  await opening
  await app.stop()
  assert.equal(events.includes('native-screen-stopped'), true)
})

for (const supported of [true, false]) {
  test('short pause displays one space without changing stable text, with compatible transport: ' + supported, async () => {
    const {app, unblock, reply, speak, inputs, transcripts} = harness()
    if (supported) reply({supportsShortPauses: true})
    unblock({})
    await app.start()
    try {
      speak({speaking: true, text: '打开浏览器', speech_events: [
        {kind: 'stt_commit', seq: 0, turn: 0, text: '打开浏览器'},
      ]})
      await yieldWork()
      assert.deepEqual(inputs.filter(p => p.text).map(p => p.text), ['打开浏览器'])
      const mark = {turn: 0, audio_ms: 1440, quiet_ms: 320}
      speak({speaking: false, text: '打开浏览器', speech_events: [], short_pause: mark})
      await yieldWork()
      assert.deepEqual(inputs.filter(p => p.shortPauses).flatMap(p => p.shortPauses), supported ? [mark] : [])
      assert.equal(inputs.at(-1).speaking, true)
      speak({speaking: true, text: '打开浏览器搜索 hello world', display_breaks: [5], speech_events: [
        {kind: 'stt_commit', seq: 1, turn: 0, text: '搜索 hello world'},
      ]})
      await yieldWork()
      assert.deepEqual(inputs.filter(p => p.text).map(p => p.text), ['打开浏览器', '搜索 hello world'])
      assert.equal(transcripts.at(-1), '打开浏览器 搜索 hello world')
    } finally { await app.stop() }
  })
}
