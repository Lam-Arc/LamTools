import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import vm from 'node:vm'
import ts from 'typescript'
import { waitForBackendApiBase } from '../src/backendReady.ts'

// user:“优化现有的，但是不加新功能”+(用真实入口验证注册监听前后恰好发生的重启。)
const source = readFileSync(new URL('../src/main.ts', import.meta.url), 'utf8')
const script = new vm.Script(ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText)
const first = 'http://127.0.0.1:5001'
const second = 'http://127.0.0.1:5002'
const tick = () => new Promise(resolve => setImmediate(resolve))

async function boot(addresses, duringRetry) {
  let reads = 0
  const events = new Map()
  const calls = []
  const window = Object.assign(new EventTarget(), {
    __TAURI_INTERNALS__: {},
    requestAnimationFrame() {},
    location: { reload: () => calls.push('reload') },
  })
  const services = {
    handleDesktopContextMenu() {},
    waitForBackendApiBase: (get, options) => waitForBackendApiBase(get, { ...options, attempts: 4, delayMs: 0 }),
    startStartupSplash() {},
    setPluginAssetBase() {},
    completeStartupSplash: () => calls.push('ready'),
    showStartupFailure: error => calls.push(String(error)),
    createDirectTransport: ({ apiBase }) => calls.push(apiBase),
    createApp: () => ({ provide() {}, mount() {} }),
    createLamToolsRuntime() {},
    createDesktopFilePicker() {},
    installDesktopSubtitleLink: () => () => {},
    desktopRealtimeController() {},
    listen: async (name, fn) => {
      events.set(name, fn)
      return () => events.delete(name)
    },
    invoke: async command => {
      if (command !== 'get_api_base') return {}
      const address = addresses[reads++]
      if (address instanceof Error) throw address
      if (address === 'wait') {
        duringRetry?.(window, events)
        throw 'backend not yet started'
      }
      return address
    },
  }
  script.runInNewContext({
    exports: {}, require: () => services, window, AbortController,
    console: { log() {}, error() {} },
  })
  await tick()
  // A readiness retry uses the real timer and is bounded by the test fixture.
  for (let i = 0; i < 4 && !calls.length; i++) await new Promise(resolve => setTimeout(resolve, 2))
  return { calls, reads, events }
}

test('same-port recovery during the second lookup finishes startup', async () => {
  const result = await boot([first, 'wait', first])
  assert.deepEqual(result.calls, [first + '/api/core', 'ready'])
  assert.equal(result.reads, 3)
})

test('a replacement port reloads once without mounting the old transport', async () => {
  const result = await boot([first, 'wait', second])
  result.events.get('backend-address-changed')?.()
  assert.deepEqual(result.calls, ['reload'])
})

test('an address event while retrying does not cause a second reload or failure page', async () => {
  const result = await boot([first, 'wait', second], (_, events) => events.get('backend-address-changed')())
  assert.deepEqual(result.calls, ['reload'])
  assert.equal(result.reads, 2)
})

test('pagehide cancels startup, its retry and the address listener', async () => {
  const result = await boot([first, 'wait', second], window => window.dispatchEvent(new Event('pagehide')))
  result.events.get('backend-address-changed')?.()
  assert.deepEqual(result.calls, [])
  assert.equal(result.reads, 2)
})

test('a missing address or terminal error fails immediately without reloading', async () => {
  for (const [failure, expected] of [[null, /地址无效/], [new Error('failed'), /failed/]]) {
    const result = await boot([first, failure, second])
    result.events.get('backend-address-changed')?.()
    assert.equal(result.calls.length, 1)
    assert.match(result.calls[0], expected)
    assert.equal(result.reads, 2)
  }
})
