import test from 'node:test'
import assert from 'node:assert/strict'
import { createServer } from 'node:http'
import { readFile, stat } from 'node:fs/promises'
import { join, extname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { chromium } from 'playwright'

const dist = process.env.DESKTOP_TEXT_DIST || fileURLToPath(new URL('../dist/', import.meta.url))
const mime = {'.html':'text/html','.js':'text/javascript','.css':'text/css'}

test('packaged passive text and drawing render without swallowing input', async () => {
  const fixture = now => { return {
    subtitle: {id:'s', pages:[
      {text:'潮声渐远，灯火仍明。', starts_at:now-1, ends_at:now+2.5},
      {text:'第二页，继续向前。', starts_at:now+2.5, ends_at:now+12},
    ]},
    danmaku: {id:'d', items:Array.from({length:6}, (_,lane) => ({
      text:'彼此错开 · '+lane, lane, starts_at:now-1, ends_at:now+12,
    }))},
    canvas: {id:'canvas-1',expires_at:now+12,shapes:[
      {tag:'circle',attrs:{cx:'500',cy:'280',r:'55',fill:'none',stroke:'white'}},
      {tag:'text',attrs:{x:'500',y:'300','text-anchor':'middle'},text:'<script>普通文字</script>'},
    ]},
  }}
  let state
  assert.ok(await stat(join(dist,'desktop-text.html')))
  const server = createServer(async (req,res) => {
    try {
      const path = new URL(req.url, 'http://127.0.0.1').pathname
      if (path === '/api/core/overlay/presets') {
        state ??= fixture(Date.now() / 1000)
        res.setHeader('Content-Type','application/json')
        res.end(JSON.stringify(state))
        return
      }
      const data = await readFile(join(dist,path))
      res.setHeader('Content-Type',mime[extname(path)] ?? 'application/octet-stream')
      res.end(data)
    } catch { res.writeHead(404).end() }
  })
  await new Promise(resolve => server.listen(0,'127.0.0.1',resolve))
  const origin = 'http://127.0.0.1:' + server.address().port
  const browser = await chromium.launch({headless:true})
  try {
    const page = await browser.newPage({viewport:{width:1280,height:384}})
    await page.addInitScript(origin => {
      const callbacks = new Map(), listeners = new Map()
      let next = 0
      window.__TAURI_INTERNALS__ = {
        transformCallback(callback) { callbacks.set(++next, callback); return next },
        invoke(cmd,args) {
          if (cmd === 'get_api_base') return Promise.resolve(origin)
          if (cmd === 'plugin:event|listen') { listeners.set(args.event,args.handler); return Promise.resolve(1) }
          return Promise.resolve()
        },
      }
      window.__dismissCanvas = id => callbacks.get(listeners.get('desktop-presets://dismiss-canvas'))?.({id:1,event:'desktop-presets://dismiss-canvas',payload:id})
    }, origin)
    await page.goto(origin+'/desktop-text.html')
    await page.waitForSelector('#drawing circle')
    assert.equal(await page.locator('#drawing text').textContent(), '<script>普通文字</script>')
    assert.equal(await page.locator('#drawing script').count(), 0)
    await page.waitForFunction(() => document.querySelector('#subtitle-text').textContent.includes('灯火'))
    const dimensions = await page.locator('.danmaku-line').evaluateAll(nodes => ({
      bounds:nodes.map(n => n.getBoundingClientRect().toJSON()),
      pointer:getComputedStyle(document.body).pointerEvents,
      bg:getComputedStyle(document.body).backgroundColor,
      height:innerHeight,
    }))
    assert.equal(dimensions.bounds.length, 6)
    assert.equal(dimensions.pointer,'none')
    assert.equal(dimensions.bg,'rgba(0, 0, 0, 0)')
    for (const [i, box] of dimensions.bounds.entries()) {
      assert.ok(box.bottom < dimensions.height*.33)
      if (i) assert.ok(box.top >= dimensions.bounds[i-1].bottom)
    }
    await page.evaluate(() => window.__dismissCanvas('canvas-1'))
    await page.waitForFunction(() => !document.querySelector('#drawing circle'))
    assert.equal(await page.locator('.danmaku-line').count(), 6)
    assert.ok(await page.locator('#subtitle').isVisible())
    await page.waitForFunction(() => document.querySelector('#subtitle-text').textContent.includes('第二页'))
    // A hidden/background WebView can miss polls. A held subtitle must not
    // disappear merely because its previous finite schedule has passed.
    const now = Date.now() / 1000
    const held = {text:'等实际声音播完。',starts_at:now-5,full_at:now-4,
      fade_at:now-2,ends_at:now-1,entrance:false,awaiting_playback:true}
    state.subtitle = {id:'held',pages:[held]}
    await page.waitForFunction(() => document.querySelector('#subtitle-text').textContent.includes('声音播完'))
    assert.ok(await page.locator('#subtitle').isVisible())
    assert.equal(await page.locator('#subtitle').evaluate(node => node.style.opacity), '1')
    state.subtitle = {id:'held',pages:[{...held,awaiting_playback:false}]}
    await page.waitForFunction(() => document.querySelector('#subtitle').hidden)
    const frozen = Date.now() / 1000 - 3
    const listenState = { session:'voice-1', started_at:frozen, frozen_at:frozen,
      levels:[0,.2,.5,1,.5,.2,0], text:'live transcript' }
    state.subtitle = {id:'frozen', listening: listenState,
      pages:[{text:'Frozen original',starts_at:frozen-.7,full_at:frozen-.1,
        fade_at:frozen+.5,ends_at:frozen+.75,entrance:false}]}
    const root = page.locator('#subtitle')
    await page.waitForFunction(() => document.querySelector('#subtitle').dataset.listeningPhase === 'listening')
    assert.equal(await page.locator('#subtitle-text').textContent(), 'Frozen original')
    assert.equal(await page.locator('.subtitle-listening-transcript').textContent(), 'live transcript')
    assert.ok(await page.locator('.subtitle-listening-mark').isVisible())
    assert.equal(await root.evaluate(n => n.style.getPropertyValue('--listening-gap')), '1.2400em')
    state.subtitle.listening = {...listenState, ended_at:Date.now()/1000, reason:'completed'}
    await page.waitForFunction(() => document.querySelector('#subtitle').dataset.listeningPhase === 'seal')
    await page.waitForFunction(() => document.querySelector('#subtitle').dataset.listeningPhase === 'running')
    await page.waitForFunction(() => document.querySelector('#subtitle').dataset.listeningPhase === 'complete')
    await page.waitForFunction(() => document.querySelector('.subtitle-listening-mark').hidden)
    state.danmaku = null
    state.subtitle = null
    await page.waitForFunction(() => document.querySelector('#subtitle').hidden && !document.querySelector('.danmaku-line'))
  } finally {
    await browser.close()
    await new Promise(resolve => server.close(resolve))
  }
})
