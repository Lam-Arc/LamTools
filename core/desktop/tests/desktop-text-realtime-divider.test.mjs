import test from 'node:test'
import assert from 'node:assert/strict'
import {createServer} from 'node:http'
import {mkdir, readFile, stat} from 'node:fs/promises'
import {join, extname} from 'node:path'
import {fileURLToPath} from 'node:url'
import {chromium} from 'playwright'

const dist = process.env.DESKTOP_TEXT_DIST || fileURLToPath(new URL('../dist/', import.meta.url))
const evidence = process.env.DESKTOP_TEXT_DIVIDER_EVIDENCE
const mime = {'.html':'text/html','.js':'text/javascript','.css':'text/css'}

test('the real desktop renderer keeps the realtime divider visible without changing entry or text fade', async () => {
  await stat(join(dist, 'desktop-text.html'))
  const state = {subtitle: null, danmaku: null, canvas: null}
  const skips = []
  let stallOverlay = false
  let stalledRequests = 0
  const captionStreams = new Set()
  const push = event => { for (const stream of captionStreams) stream.write("data: "+JSON.stringify(event)+"\n\n") }
  const viewport = {width: 1280, height: 768}
  const server = createServer(async (request, response) => {
    const path = new URL(request.url, 'http://127.0.0.1').pathname
    if (path === '/api/core/realtime' && request.method === 'POST') {
      let body = ''
      for await (const chunk of request) body += chunk
      skips.push(JSON.parse(body))
      response.setHeader('Content-Type', 'application/json')
      response.end('{"ok":true}')
      return
    }
    if (path === '/api/core/overlay/presets/realtime-captions') {
      response.writeHead(200, {'Content-Type':'text/event-stream','Cache-Control':'no-store'})
      response.write(': ready\n\n')
      captionStreams.add(response)
      response.on('close',()=>captionStreams.delete(response))
      return
    }
    if (path === '/api/core/overlay/presets') {
      if (stallOverlay) {
        stalledRequests++
        await new Promise(resolve => setTimeout(resolve, 1000))
      }
      response.setHeader('Content-Type', 'application/json')
      response.end(JSON.stringify(state))
      return
    }
    try {
      const data = await readFile(join(dist, path))
      response.setHeader('Content-Type', mime[extname(path)] ?? 'application/octet-stream')
      response.end(data)
    } catch { response.writeHead(404).end() }
  })
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve))
  let browser
  try {
    browser = await chromium.launch(process.env.DESKTOP_TEXT_BROWSER
      ? {headless: true, executablePath: process.env.DESKTOP_TEXT_BROWSER} : {headless: true})
    const origin = 'http://127.0.0.1:' + server.address().port
    const page = await browser.newPage({viewport})
    await page.addInitScript(origin => {
      window.__hoverSpace = {level: null, reads: 0, rect: null}
      window.__TAURI_INTERNALS__ = {
        transformCallback: () => 1,
        invoke: (command, args) => {
          const sample = window.__hoverSpace
          if (command === 'desktop_text_space_sample') {
            sample.reads++
            sample.rect = args.rect
            return Promise.resolve(sample.level)
          }
          return Promise.resolve(command === 'get_api_base' ? origin : 1)
        },
      }
    }, origin)
    await page.goto(origin + '/desktop-text.html')
    const subtitle = page.locator('#subtitle')
    const intro = page.locator('#realtime-intro')
    const words = page.locator('#subtitle-text')
    const screenshot = async (name) => {
      if (!evidence) return
      await mkdir(evidence, {recursive: true})
      await page.screenshot({path: join(evidence, name + '.png'), omitBackground: true})
    }
    const divider = page.locator('#subtitle-divider')
    const geometry = locator => locator.evaluate(node => {
      const left = getComputedStyle(node, '::before')
      const right = getComputedStyle(node, '::after')
      const {x, y, width, height} = node.getBoundingClientRect()
      const mark = node.firstElementChild.getBoundingClientRect()
      return {left:parseFloat(left.width), right:parseFloat(right.width), lineWeight:left.height, outline:left.boxShadow,
        x, y, width, height, markWidth:mark.width, markHeight:mark.height,
        centerX:mark.x+mark.width/2, centerY:mark.y+mark.height/2,
        font:parseFloat(getComputedStyle(node).fontSize)}
    })
    const closeTo = (value, expected, message) => assert.ok(Math.abs(value - expected) < .05,
      `${message}: was ${value}; expected ${expected}`)
    const normalArm = line => Math.min(viewport.width * .22, line.font * 8)
    const longerArms = line => {
      closeTo(line.left, normalArm(line) * 1.2, 'the left realtime arm is 20% longer')
      closeTo(line.right, normalArm(line) * 1.2, 'the right realtime arm is 20% longer')
      closeTo(line.centerX, viewport.width / 2, 'the clover stays centered')
    }
    const dividerStyle = () => divider.evaluate(node => ({
      scale: getComputedStyle(node, '::before').transform,
      clover: getComputedStyle(node.querySelector('svg')).opacity,
      panel: getComputedStyle(node.parentElement).opacity,
    }))
    const solid = async ({clover = true} = {}) => {
      const styles = await dividerStyle()
      assert.equal(styles.scale, 'matrix(1, 0, 0, 1, 0, 0)')
      assert.equal(styles.panel, '1')
      if (clover) assert.equal(styles.clover, '1')
    }

    assert.ok(await subtitle.isHidden())
    const session = 'e'.repeat(32)
    state.realtime_sharing = {monitor: null}
    state.realtime_intro = {session, locale: 'zh-CN'}
    await intro.waitFor({state:'visible'})
    assert.ok(await subtitle.isHidden())
    assert.equal(await page.locator('#realtime-share-badge').count(), 0, 'do not render a separate share badge during opening')
    const entranceGeometry = await geometry(intro.locator('#realtime-intro-divider'))
    longerArms(entranceGeometry)
    state.realtime_intro.ready_at = Date.now() / 1000
    state.realtime_sharing.subtitle_divider = true
    state.realtime_sharing.subtitle_session = session
    await page.waitForFunction(() => document.querySelector('#realtime-intro-words').textContent.includes('准备好'))
    assert.ok(await subtitle.isHidden(), 'Do not overlap the entrance animation')
    assert.equal(await page.evaluate(() => window.__hoverSpace.reads), 0)
    await intro.waitFor({state:'hidden'})
    await subtitle.waitFor({state:'visible', timeout:1700})
    delete state.realtime_intro
    assert.equal(await words.textContent(), '')
    assert.equal(await page.locator('#realtime-share-badge').count(), 0, 'the divider alone marks the ready overlay')
    await solid()
    const idle = await geometry(divider)
    closeTo(idle.width, Math.min(viewport.width*.76,idle.font*10), 'empty realtime holds the short line')
    closeTo(idle.centerX, entranceGeometry.centerX, 'the clover stays put')
    closeTo(idle.left, idle.right, 'idle arms stay symmetrical')
    assert.equal(idle.lineWeight, '2px')
    await screenshot('01-ready-idle')
    if (evidence) {
      // Evidence-only neutral background and crop; the production overlay remains transparent.
      await page.evaluate(() => { document.documentElement.style.background = '#252c37' })
      await page.screenshot({path:join(evidence, 'realtime-divider-longer.png'), clip:{
        x:viewport.width / 2 - 350, y:Math.floor(idle.centerY - 65), width:700, height:130,
      }})
      await page.evaluate(() => document.documentElement.style.removeProperty('background'))
    }


    // This dedicated browser represents normal foreground input. The microphone
    // and Win32 sampler are fixtures; the built overlay itself runs unmodified.
    await page.evaluate(() => {
      const input = document.createElement('textarea')
      input.id = 'ordinary-input'
      input.style.opacity = '0'
      document.body.append(input)
      input.focus()
    })
    await page.keyboard.type('ordinary text')
    assert.equal(await page.locator('#ordinary-input').inputValue(), 'ordinary text')
    async function nativeLevel(level, samples = 3) {
      const start = await page.evaluate(level => {
        window.__hoverSpace.level = level
        return window.__hoverSpace.reads
      }, level)
      await page.waitForFunction(n => window.__hoverSpace.reads >= n, start + samples)
    }
    await nativeLevel(null)
    assert.equal(skips.length, 0)
    const [left, , right] = await page.evaluate(() => window.__hoverSpace.rect)
    closeTo(left, idle.x, 'hover starts at the extended left edge')
    closeTo(right, idle.x + idle.width, 'hover ends at the extended right edge')
    assert.ok(right - left < 450, 'only the line and its center, not the whole subtitle container')
    await nativeLevel(true, 4)  // already held outside when the cursor enters
    assert.equal(skips.length, 0)
    await nativeLevel(false)
    await page.keyboard.down('Space')
    await nativeLevel(true, 37)  // hold past a normal repeat delay, still only one skip
    await page.keyboard.up('Space')
    assert.deepEqual(skips, [{id: session, action: 'speech', command: 'skip'}])
    assert.equal(await page.locator('#ordinary-input').inputValue(), 'ordinary text ')
    await nativeLevel(null)     // moving out resets, even if Space stays down
    await nativeLevel(true)
    assert.equal(skips.length, 1)
    await nativeLevel(false)
    await nativeLevel(true)
    assert.equal(skips.length, 2)
    await nativeLevel(false)

    const speechAt = Date.now() / 1000
    state.subtitle = {id:'live', pages:[], listening:{
      session:'mic', started_at:speechAt-.4, frozen_at:speechAt, realtime:true,
      levels:[.24,.44,.66,1,.65,.44,.24], text:'我现在正在说话',
    }}
    await page.waitForFunction(() => document.querySelector('.subtitle-listening-transcript').textContent === '我现在正在说话')
    assert.ok(await page.locator('.subtitle-listening-mark').isVisible())
    assert.equal(await words.textContent(), '')
    await solid({clover:false})
    await screenshot('02-speaking')

    const cueAt = Date.now() / 1000
    state.subtitle = {id:'ordered-voice', pages:[
      {text:'这里是实时回复。', starts_at:cueAt-.5, full_at:cueAt-.5, fade_at:cueAt+1, ends_at:cueAt+2, entrance:false, awaiting_playback:true},
    ]}
    await page.waitForFunction(() => document.querySelector('#subtitle-text').textContent === '这里是实时回复。')
    await solid()
    const liveReply = await geometry(divider)
    await screenshot('03-reply')

    // Inject genuine request timeouts while a realtime caption is held.
    // Every frame must preserve the backdrop, divider and latest caption.
    state.realtime_sharing.subtitle_backdrop = true
    const heldAt = Date.now() / 1000
    state.subtitle = {id:'held',pages:[{text:'held caption',starts_at:heldAt,full_at:heldAt,
      fade_at:heldAt+1,ends_at:heldAt+1,entrance:false,realtime_latest:true}]}
    await page.waitForFunction(() => {
      const panel = document.querySelector('#subtitle')
      return panel.hasAttribute('data-subtitle-backdrop') &&
        document.querySelector('#subtitle-text').textContent === 'held caption'
    })
    await page.evaluate(() => {
      window.__overlayLost = false
      const panel = document.querySelector('#subtitle')
      const divider = document.querySelector('#subtitle-divider')
      const words = document.querySelector('#subtitle-text')
      const sample = () => {
        if (panel.hidden || !panel.hasAttribute('data-subtitle-backdrop') ||
            !divider.hasAttribute('data-realtime') || words.textContent !== 'held caption') {
          window.__overlayLost = true
        }
      }
      window.__overlayObserver = new MutationObserver(sample)
      window.__overlayObserver.observe(panel,{subtree:true,attributes:true,childList:true,characterData:true})
    })
    stallOverlay = true
    const deadline = Date.now() + 5000
    while (stalledRequests < 2 && Date.now() < deadline) await new Promise(r=>setTimeout(r,30))
    assert.ok(stalledRequests >= 2)
    await page.waitForTimeout(750)
    assert.equal(await page.evaluate(() => {
      window.__overlayObserver.disconnect()
      return window.__overlayLost
    }), false, 'request timeouts must not remove any active realtime overlay state')
    stallOverlay = false
    const replacementAt = Date.now() / 1000
    state.subtitle = {id:'replacement',pages:[{text:'next caption',starts_at:replacementAt,full_at:replacementAt,
      fade_at:replacementAt+1,ends_at:replacementAt+1,entrance:false,realtime_latest:true}]}
    await page.waitForFunction(() => document.querySelector('#subtitle-text').textContent === 'next caption')
    await solid()
    // Actual busy state changes only the center glyph; no model/voice event
    // is fabricated, and the latest subtitle remains intact.
    const beforeBusy = await geometry(divider)
    state.realtime_sharing.tool_busy = true
    await page.waitForFunction(() => document.querySelector('#subtitle-divider').hasAttribute('data-tool-busy'))
    const status = divider.locator('[data-tool-status]')
    assert.ok(await status.isVisible())
    assert.equal(await words.textContent(), 'next caption')
    assert.equal(await status.locator('path').first().evaluate(n=>getComputedStyle(n).animationName), 'realtime-tool-relay')
    assert.equal(await divider.locator('svg').first().evaluate(n=>getComputedStyle(n).transform), 'matrix(1, 0, 0, 1, 0, 0)')
    const duringBusy = await geometry(divider)
    closeTo(duringBusy.centerX, beforeBusy.centerX, 'busy mark keeps its center')
    await screenshot('03b-tool-running')
    state.realtime_sharing.tool_busy = false
    await page.waitForFunction(() => !document.querySelector('#subtitle-divider').hasAttribute('data-tool-busy'))
    assert.ok(await status.isHidden())
    assert.equal(await words.textContent(), 'next caption')
    delete state.realtime_sharing.subtitle_backdrop

    // Push two real caption snapshots while the regular polling endpoint is
    // stalled. Neither can be delivered by the polling route or typewriter.
    const streamDeadline = Date.now()+2000
    while (!captionStreams.size && Date.now()<streamDeadline) await new Promise(r=>setTimeout(r,10))
    assert.ok(captionStreams.size)
    stallOverlay = true
    const pushedAt = Date.now()/1000
    const makePage = text => ({text,starts_at:pushedAt,full_at:pushedAt,fade_at:pushedAt,
      ends_at:pushedAt,entrance:false,realtime_latest:true})
    push({revision:1,page:makePage('stream')})
    await page.waitForFunction(()=>document.querySelector('#subtitle-text').textContent==='stream',
      null,{timeout:450})
    push({revision:2,page:makePage('stream update')})
    await page.waitForFunction(()=>document.querySelector('#subtitle-text').textContent==='stream update',
      null,{timeout:450})
    // Real streamed formatting: text appears immediately even before the
    // closing emphasis delimiter; formatting is applied when it arrives.
    push({revision:2,page:makePage('**正在检查')})
    await page.waitForFunction(()=>document.querySelector('#subtitle-text').textContent==='正在检查',null,{timeout:450})
    push({revision:2,page:makePage('**正在检查**，\x60click delivered\x60')})
    await page.waitForFunction(()=>document.querySelector('#subtitle-text strong')?.textContent==='正在检查',null,{timeout:450})
    assert.equal(await words.textContent(), '正在检查，click delivered')
    assert.equal(await words.locator('code').textContent(),'click delivered')
    const longText = '完整长回复。'.repeat(55)
    push({revision:2,page:makePage('**结果**：'+longText+'\n\n1. 完整保留\n2. [说明](https://example.invalid)')})
    await page.waitForFunction(long=>document.querySelector('#subtitle-text').textContent.includes(long),longText,{timeout:450})
    assert.equal(await words.locator('a').count(),0)
    assert.ok((await words.textContent()).includes('2. 说明'))
    push({revision:2,page:makePage('<img src=x onerror=alert(1)>')})
    await page.waitForFunction(()=>document.querySelector('#subtitle-text').textContent.includes('<img'),null,{timeout:450})
    assert.equal(await words.locator('img').count(),0)
    push({revision:2,page:makePage('stream update')})
    await page.waitForFunction(()=>document.querySelector('#subtitle-text').textContent==='stream update',null,{timeout:450})
    // A delayed snapshot cannot regress the newer stream revision.
    state.realtime_caption_revision = 1
    stallOverlay = false
    await page.waitForTimeout(1000)
    assert.equal(await words.textContent(),'stream update')
    state.realtime_caption_revision = 3
    state.subtitle = null
    push({revision:3,page:null})
    await page.waitForFunction(()=>!document.querySelector('#subtitle-text').textContent)

    const fadeAt = Date.now() / 1000 - .2
    state.subtitle = {id:'text-fade',pages:[{text:'只淡出文字。', starts_at:fadeAt-1.5, full_at:fadeAt-1,
      fade_at:fadeAt, ends_at:fadeAt+1.9, entrance:false}]}
    await page.waitForFunction(() => {
      const node = document.querySelector('#subtitle-text')
      return node.textContent === '只淡出文字。' && Number(node.style.opacity) > 0 && Number(node.style.opacity) < .9
    })
    await solid()
    await words.waitFor({state:'visible'})
    await page.waitForFunction(() => !document.querySelector('#subtitle-text').textContent)
    await solid()
    assert.equal(await page.locator('body').evaluate(node => getComputedStyle(node).pointerEvents), 'none')

    state.subtitle = null
    delete state.realtime_sharing
    await subtitle.waitFor({state:'hidden'})
    const stopped = await page.evaluate(() => {
      window.__hoverSpace.level = true
      return window.__hoverSpace.reads
    })
    await page.keyboard.type('still ordinary')
    assert.equal(await page.locator('#ordinary-input').inputValue(), 'ordinary text still ordinary')
    assert.equal(await page.evaluate(() => window.__hoverSpace.reads), stopped)
    assert.equal(skips.length, 2)
    await screenshot('04-exited')

    const ordinaryAt = Date.now() / 1000
    state.subtitle = {id:'outside-live',pages:[{
      text:'普通字幕', starts_at:ordinaryAt-.2, full_at:ordinaryAt-.1, fade_at:ordinaryAt+3, ends_at:ordinaryAt+4, entrance:false,
    }]}
    await page.waitForFunction(() => document.querySelector('#subtitle-text').textContent === '普通字幕')
    const ordinary = await geometry(divider)
    closeTo(ordinary.left, normalArm(ordinary), 'ordinary subtitles still use the original length')
    closeTo(ordinary.right, normalArm(ordinary), 'ordinary subtitles still use the original length')
    for (const stable of ['centerX', 'centerY', 'markWidth', 'markHeight', 'height'])
      closeTo(liveReply[stable], ordinary[stable], `${stable} is not changed by length`)
    assert.equal(idle.lineWeight, ordinary.lineWeight)
    assert.equal(idle.outline, ordinary.outline)
    assert.equal(await page.evaluate(() => window.__hoverSpace.reads), stopped, 'ordinary subtitles do not activate hover Space')

  } finally {
    await browser?.close()
    await new Promise(resolve => server.close(resolve))
  }
})
