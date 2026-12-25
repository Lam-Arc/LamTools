import test from 'node:test'
import assert from 'node:assert/strict'
import { createServer } from 'node:http'
import { mkdir, readFile } from 'node:fs/promises'
import { join, extname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { chromium } from 'playwright'

const dist = process.env.DESKTOP_TEXT_DIST || fileURLToPath(new URL('../dist/', import.meta.url))
const evidence = process.env.DESKTOP_TEXT_SHADOW_EVIDENCE
const mime = { '.html':'text/html', '.js':'text/javascript', '.css':'text/css' }
const short = '我在，屏幕上的内容我看到了。'
const long = '这一句用来检查较长的实时字幕。开启暗底后，正常的文字换行和位置仍应该保持原样，顶部的讲话预览和两条横线也不能受影响。'.repeat(2)
const cue = text => {
  const t = Date.now()/1000
  return { pages:[{ text, starts_at:t-.9, full_at:t-.5, fade_at:t+30, ends_at:t+45, entrance:false, awaiting_playback:true }] }
}

test('real desktop subtitle renderer only adds the chosen backdrop, including on HiDPI and multiline text', async () => {
  const state = { subtitle:null, canvas:null, danmaku:null }
  const skips = []
  const server = createServer(async (request,response) => {
    const path = new URL(request.url,'http://127.0.0.1').pathname
    if (path === '/api/core/overlay/presets') {
      response.setHeader('content-type','application/json')
      response.end(JSON.stringify(state))
      return
    }
    if (path === '/api/core/realtime') {
      let body=''
      for await (const chunk of request) body+=chunk
      skips.push(JSON.parse(body))
      response.end('{}')
      return
    }
    try {
      response.setHeader('content-type',mime[extname(path)] ?? 'application/octet-stream')
      response.end(await readFile(join(dist,path)))
    } catch { response.writeHead(404).end() }
  })
  await new Promise(resolve => server.listen(0,'127.0.0.1',resolve))
  let browser
  try {
    browser=await chromium.launch({headless:true, executablePath:process.env.DESKTOP_TEXT_BROWSER})
    const origin='http://127.0.0.1:'+server.address().port
    for (const [width,height,dpr,bg] of [[1280,720,1,'#ffffff'],[768,900,1.5,'#18212e'],[390,844,2,'#ffffff']]) {
      delete state.realtime_sharing
      state.subtitle=cue(short)
      const page = await browser.newPage({viewport:{width,height},deviceScaleFactor:dpr,reducedMotion:'reduce'})
      await page.addInitScript(origin => {
        window.__shadowTest={rect:null, space:false, reads:0, rasters:0}
        const put = CanvasRenderingContext2D.prototype.putImageData
        CanvasRenderingContext2D.prototype.putImageData = function(...args) {
          if (this.canvas.classList.contains('subtitle-backdrop-middle')) window.__shadowTest.rasters++
          return put.apply(this,args)
        }
        window.__TAURI_INTERNALS__={
          transformCallback:()=>1,
          invoke:async (command,args)=>{
            if(command==='get_api_base') return origin
            if(command==='desktop_text_space_sample') {
              Object.assign(window.__shadowTest,{rect:args.rect,reads:window.__shadowTest.reads+1})
              return window.__shadowTest.space
            }
            return 1
          },
        }
      },origin)
      page.setDefaultTimeout(8000)
      await page.goto(origin+'/desktop-text.html')
      await page.evaluate(bg=>{document.documentElement.style.background=bg},bg)
      const caption = page.locator('#subtitle-text'), backdrop=page.locator('.subtitle-backdrop')
      const waitWords = text => page.waitForFunction(value => document.querySelector('#subtitle-text').textContent===value,text)
      await waitWords(short)
      assert.equal(await backdrop.count(),0,'ordinary desktop captions are unchanged')
      state.realtime_sharing={subtitle_divider:true,subtitle_session:'e'.repeat(32)}
      await page.locator('#subtitle-divider[data-realtime]').waitFor()
      await page.waitForFunction(()=>window.__shadowTest.reads>0)
      const geometry=async ()=>{
        await page.waitForFunction(()=>{
          const r=document.querySelector('#subtitle-divider').getBoundingClientRect(), q=window.__shadowTest.rect
          return q && q[0]===r.left && q[2]===r.right && q[1]===r.top-3 && q[3]===r.bottom+3
        })
        return page.evaluate(()=>{
        const box=s=>{const {x,y,width,height}=document.querySelector(s).getBoundingClientRect();return {x,y,width,height}}
        return [box('#subtitle'),box('#subtitle-divider'),box('#subtitle-divider svg'),box('#subtitle-text'),window.__shadowTest.rect]
        })
      }
      const idle=await geometry()
      const font=await page.locator('#subtitle').evaluate(el=>parseFloat(getComputedStyle(el).fontSize))
      const idleWidth=Math.min(width*.76,10*font)
      assert.ok(idle[1].width>idleWidth,'short reply expands from idle')
      const measured=await caption.evaluate(el=>{const r=new Range();r.selectNodeContents(el);return Math.max(...Array.from(r.getClientRects(),run=>run.width))})
      assert.ok(Math.abs(idle[1].width-Math.max(idleWidth,Math.min(width*.86,measured+font*2.8)))<.2)
      assert.equal(await backdrop.count(),0,'backdrop is off by default')
      state.realtime_sharing.subtitle_backdrop=true
      await page.waitForFunction(()=>document.querySelector('.subtitle-backdrop')?.width>300)
      const readCanvas=()=>backdrop.evaluate(el=>{
        const {width,height}=el.getBoundingClientRect()
        const row=el.getContext('2d').getImageData(Math.floor(el.width/2),0,1,el.height).data
        const alpha=Array.from({length:el.height},(_,i)=>row[i*4+3])
        const style=getComputedStyle(el.parentElement,'::after')
        return {width,height,w:el.width,h:el.height,
          alpha,lower:Number.parseFloat(style.width),pointer:getComputedStyle(el).pointerEvents}
      })
      const on=await readCanvas()
      assert.deepEqual(await geometry(),idle,'toggle does not move text, line, clover or hover/space area')
      assert.equal(on.w, Math.round(on.width*dpr))
      assert.equal(on.h, Math.round(on.height*dpr))
      assert.ok(Math.abs(on.lower-idle[1].width)<.06)
      assert.equal(on.pointer,'none')
      assert.equal(await backdrop.evaluate(el=>getComputedStyle(el).opacity),'0.9')
      assert.ok(on.alpha[0]<=11, "transparent top edge: "+on.alpha[0])
      assert.ok(on.alpha.at(-1)<=11, "transparent bottom edge: "+on.alpha.at(-1))
      assert.ok(Math.max(...on.alpha)>149)
      const mid=on.alpha[Math.floor(on.h/2)]
      assert.ok(mid>115 && mid<130)
      if (evidence && width===1280) {
        await mkdir(evidence,{recursive:true})
        await page.screenshot({path:join(evidence,'adaptive-short.png'),clip:{x:48,y:498,width:1184,height:195}})
      }

      // A held space behaves exactly as it did with the single-line divider.
      const old=skips.length
      await page.evaluate(()=>{window.__shadowTest.space=true})
      await page.waitForFunction(n => window.__shadowTest.reads>n,await page.evaluate(()=>window.__shadowTest.reads+1))
      assert.equal(skips.length,old+1)
      await page.evaluate(()=>{window.__shadowTest.space=false})

      const now=Date.now()/1000
      state.subtitle={pages:[],listening:{session:'mic',started_at:now-.2,frozen_at:now,realtime:true,
        levels:[.2,.4,.8,1,.6,.4,.2],text:'上方讲话预览'}}
      await page.waitForFunction(()=>document.querySelector('.subtitle-listening-transcript').textContent.includes('上方讲话预览'))
      const voice=await page.locator('.subtitle-listening-transcript').boundingBox()
      assert.ok(voice && voice.y+voice.height<=idle[1].y+.02)
      assert.equal(await caption.textContent(),'')
      assert.ok(await backdrop.isVisible())

      const voiceLong='这条正在识别的语音比回复长，用来确认顶部讲话也能带动横线。'.repeat(3)
      state.subtitle={...cue(short),listening:{session:'mic',started_at:now-.2,frozen_at:now,realtime:true,levels:[.2],text:voiceLong}}
      await page.waitForFunction(text=>document.querySelector('.subtitle-listening-transcript').textContent===text,voiceLong)
      await page.waitForFunction(old=>document.querySelector('#subtitle-divider').getBoundingClientRect().width>old+5,on.lower)
      assert.equal(await caption.textContent(),short,'listening and reply can coexist without replacing one another')
      const side=await page.locator('.subtitle-listening-transcript').boundingBox()
      const below=await caption.boundingBox()
      assert.ok(side.y+side.height<below.y)

      state.subtitle=cue(long)
      await waitWords(long)
      await page.waitForFunction(h=>document.querySelector('.subtitle-backdrop').height>h,on.h)
      const many=await readCanvas()
      assert.equal(many.w,on.w,'backbuffer is kept when only the line width changes')
      assert.ok(many.lower>on.lower)
      assert.ok(many.h>on.h)
      const longOn=await geometry()
      const longRuns=await caption.evaluate(el=>{const r=new Range();r.selectNodeContents(el);return Array.from(r.getClientRects(),run=>run.width)})
      assert.ok(longRuns.length>1)
      assert.ok(Math.abs(longOn[1].width-Math.max(idleWidth,Math.min(width*.86,Math.max(...longRuns)+font*2.8)))<.2)
      assert.ok(Math.abs(many.lower-longOn[1].width)<.06)
      state.realtime_sharing.subtitle_backdrop=false
      await backdrop.waitFor({state:'detached'})
      assert.deepEqual(await geometry(),longOn,'closing the effect restores the single line completely')
      const content=await page.locator('#subtitle').evaluate(el=>getComputedStyle(el,'::after').content)
      assert.equal(content,'none')

      state.realtime_sharing.subtitle_backdrop=true
      await page.waitForFunction(()=>document.querySelector('.subtitle-backdrop')?.width>300)
      if (evidence && width===768) {
        const b=await page.locator('#subtitle').boundingBox()
        await page.screenshot({path:join(evidence,'subtitle-shadow-dark-long.png'),clip:{x:42,y:Math.floor(b.y-40),width:684,height:Math.ceil(b.height+68)}})
      }
      if (width===1280) {
        if(evidence) await page.screenshot({path:join(evidence,'adaptive-long.png'),clip:{x:48,y:498,width:1184,height:195}})
        // Exercise the actual rendered tween, not only the reduced-motion switch.
        await page.emulateMedia({reducedMotion:'no-preference'})
        await page.evaluate(()=>{
          window.__lineWidths=[]
          const start=performance.now()
          function record(now) {
            window.__lineWidths.push(document.querySelector('#subtitle-divider').getBoundingClientRect().width)
            if (now-start<1000) requestAnimationFrame(record)
          }
          requestAnimationFrame(record)
        })
        state.subtitle=cue(short)
        await waitWords(short)
        await page.waitForFunction(()=>window.__lineWidths.length>27)
        await page.waitForFunction(expected=>Math.abs(document.querySelector('#subtitle-divider').getBoundingClientRect().width-expected)<.08,idle[1].width)
        const widths=await page.evaluate(()=>window.__lineWidths)
        assert.ok(widths.filter(w=>w< longOn[1].width-1 && w> idle[1].width+1).length>5)
        assert.ok(widths.every((w,i)=>!i||w<=widths[i-1]+.04), 'one target settles without overshoot')
        const draws=await page.evaluate(()=>window.__shadowTest.rasters)
        state.subtitle=cue('收到。')
        await waitWords('收到。')
        await page.waitForFunction(expected=>Math.abs(document.querySelector('#subtitle-divider').getBoundingClientRect().width-expected)<.08,idleWidth)
        assert.equal(await page.evaluate(()=>window.__shadowTest.rasters),draws,'width animation does not rerasterize the shade')
        await page.emulateMedia({reducedMotion:'reduce'})
        await page.setViewportSize({width:920,height:height})
        await page.waitForFunction(()=>{const h=document.querySelector('#subtitle'), d=document.querySelector('#subtitle-divider')
          return Math.abs(d.getBoundingClientRect().width-10*parseFloat(getComputedStyle(h).fontSize))<.08})
        await page.setViewportSize({width,height})
      }
      state.subtitle=null
      await waitWords('')
      await page.waitForFunction(expected=>Math.abs(document.querySelector('#subtitle-divider').getBoundingClientRect().width-expected)<.06,idleWidth)
      if(evidence && width===1280) {
        await page.screenshot({path:join(evidence,'adaptive-idle.png'),clip:{x:48,y:498,width:1184,height:195}})
      }
      assert.equal(await backdrop.evaluate(el=>getComputedStyle(el).opacity),'0','idle has no dark backdrop')
      assert.equal(await page.locator('#subtitle').evaluate(el=>getComputedStyle(el,'::after').opacity),'0','idle has no lower line')
      if(width===1280){
        await page.emulateMedia({reducedMotion:'no-preference'})
        await page.evaluate(()=>{
          window.__splitFrames=[]
          const start=performance.now()
          const node=document.querySelector('#subtitle')
          const canvas=document.querySelector('.subtitle-backdrop')
          function frame(now){
            const line=getComputedStyle(node,'::after')
            window.__splitFrames.push({t:now-start,split:+line.opacity,shade:+getComputedStyle(canvas).opacity,
              text:document.querySelector('#subtitle-text').textContent,sameCanvas:canvas===document.querySelector('.subtitle-backdrop')})
            if(now-start<1300)requestAnimationFrame(frame)
          }
          requestAnimationFrame(frame)
        })
        state.subtitle=cue(short)
        await waitWords(short)
        // A next subtitle is accepted immediately; the motion must not restart.
        state.subtitle=cue(short+'。')
        await waitWords(short+'。')
        await page.waitForFunction(()=>window.__splitFrames.at(-1)?.t>=1300)
        const frames=await page.evaluate(()=>window.__splitFrames)
        assert.ok(frames.some(f=>f.text && f.split<.95),'text does not wait for geometric animation')
        assert.ok(frames.filter(f=>f.split>.01 && f.split<.99).length>=3,'lower line actually moves through intermediate states')
        assert.ok(frames.every(f=>f.shade<=.00001 || f.split>=.99999),'backdrop appears only after split')
        assert.ok(frames.every((f,i)=>!i || f.split>=frames[i-1].split-.00001),'replacement does not restart split')
        assert.ok(frames.every(f=>f.sameCanvas),'one stable canvas throughout transition')
        assert.ok(frames.at(-1).shade>.89)
        await page.emulateMedia({reducedMotion:'reduce'})
        state.subtitle=null
        await waitWords('')
      }
      delete state.realtime_sharing
      await backdrop.waitFor({state:'detached'})
      assert.equal(await caption.textContent(),'')
      await page.close()
    }
  } finally {
    await browser?.close()
    await new Promise(resolve=>server.close(resolve))
  }
})
