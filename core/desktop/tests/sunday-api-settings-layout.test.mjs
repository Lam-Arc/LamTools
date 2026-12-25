import test from 'node:test'
import assert from 'node:assert/strict'
import { mkdtemp,writeFile,rm,realpath } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { dirname,join,resolve,basename } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'
import { createServer,normalizePath } from 'vite'
import vue from '@vitejs/plugin-vue'
import { chromium } from 'playwright'

const ui=fileURLToPath(new URL('../../ui/',import.meta.url))
const require=createRequire(new URL('../../ui/package.json',import.meta.url))
const vueDir=dirname(require.resolve('vue/package.json'))
const savedPath='E:/Synthetic/Testing/'+'LongDirectoryNameWithoutSpaces_'.repeat(5)+'sunday-api-skills.zip'
const fakeKey='fixture-not-a-real-key-012345678901234567890123456789'
const rotatedKey='fixture-not-a-real-key-rotated'
const fixture=`
import {createApp,h} from 'vue'
import SundayApiSettings from '@/components/settings/SundayApiSettings.vue'
import {SUNDAY_LIGHT_THEME,SUNDAY_DARK_THEME,themeToCSSVars} from '@/helpers/theme.ts'
import {setUiLanguage} from '@/i18n/index.ts'
import '@/styles/variables.css'
import '@/styles/base.css'
import '@/styles/layout.css'
import '@/styles/sunday-controls.css'
const params=new URLSearchParams(location.search)
const theme=params.get('theme')==='dark'?SUNDAY_DARK_THEME:SUNDAY_LIGHT_THEME
Object.entries(themeToCSSVars(theme)).forEach(([k,v])=>document.documentElement.style.setProperty(k,v))
document.documentElement.setAttribute('data-ms-theme-mode',params.get('theme'))
setUiLanguage(params.get('lang'))
document.body.style.background=theme.mainStops[0].color;document.body.style.color=theme.mainText
window.fixtureEvents=[]
window.fixtureClipboard=[]
Object.defineProperty(navigator,'clipboard',{value:{writeText:async s=>window.fixtureClipboard.push(s)},configurable:true})
createApp({render:()=>h('div',{class:'fixture',style:{width:params.get('pane')+'px',maxWidth:'100%',margin:'16px auto'}},[h(SundayApiSettings)])}).mount('#app')
`
const native=`
let calls=0
const base={base_url:'http://127.0.0.1:12345',key_file:'E:/Synthetic/Testing/sunday-api.key'}
export async function splitNative(command,args){
  window.fixtureEvents.push([command,args.action])
  if(args.action==='status'){
    calls++;await new Promise(r=>setTimeout(r,100))
    if(calls===1)throw new Error('Sunday API unavailable: '+${JSON.stringify(savedPath)})
    if(calls===2)return {}
    return base
  }
  if(args.action==='export_skills')return {...base,saved:${JSON.stringify(savedPath)}}
  if(args.action==='reveal')return {...base,api_key:${JSON.stringify(fakeKey)}}
  if(args.action==='rotate')return {...base,api_key:${JSON.stringify(rotatedKey)}}
  throw new Error('Unexpected mock action')
}
`
const labels={
  'zh-CN':['连接异常','正在连接','已就绪','重试'],
  'zh-TW':['連線異常','正在連線','已就緒','重試'],
  en:['Connection exception','Connecting','Ready','Try again'],
  ja:['接続例外','接続中','準備完了','再試行してください'],
}

test('API settings expose connection failures and recovery without letting paths enlarge the form',async()=>{
  const temp=await realpath(tmpdir()),root=await mkdtemp(join(temp,'sunday-api-settings-'))
  let server,browser
  try{
    await writeFile(join(root,'index.html'),'<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"></head><body><div id="app"></div><script type="module" src="/main.js"></script></body></html>')
    await writeFile(join(root,'main.js'),fixture)
    await writeFile(join(root,'native.js'),native)
    server=await createServer({root,configFile:false,plugins:[vue()],
      resolve:{alias:[{find:'@/split/native',replacement:normalizePath(join(root,'native.js'))},{find:'@',replacement:normalizePath(join(ui,'src'))},{find:'vue',replacement:normalizePath(join(vueDir,'dist/vue.runtime.esm-bundler.js'))}]},
      server:{host:'127.0.0.1',port:0,hmr:false,fs:{allow:[root,ui,dirname(vueDir)]}},optimizeDeps:{noDiscovery:true,include:[]},cacheDir:join(root,'.vite')})
    await server.listen()
    const addr=server.httpServer.address()
    browser=await chromium.launch({headless:true,executablePath:process.env.DESKTOP_TEXT_BROWSER})
    for(const legacy of [false,true])for(const theme of ['light','dark'])for(const lang of legacy?['zh-CN','en']:Object.keys(labels))for(const pane of legacy?[280,800]:[280,320,800]){
      const scenario=`${legacy?'break-word':'modern'}/${theme}/${lang}/${pane}`
      const page=await browser.newPage({viewport:{width:1280,height:900},reducedMotion:'reduce'})
      try{
        await page.goto(`http://127.0.0.1:${addr.port}/?theme=${theme}&lang=${lang}&pane=${pane}`)
        const rootEl=page.locator('.sunday-api-settings'),status=rootEl.locator('.api-availability'),msg=rootEl.locator('.api-message'),retry=rootEl.locator('[data-api-retry]')
        await rootEl.waitFor()
        await page.evaluate(()=>document.fonts.ready)
        // Simulate older WebView ignoring overflow-wrap:anywhere and color-mix.
        if(legacy)await page.addStyleTag({content:'.sunday-api-settings :is(.api-message,code),.sunday-api-settings header > div{overflow-wrap:break-word!important}.api-message--error{color:inherit!important}'})
        await retry.waitFor()
        const measure=()=>page.evaluate(()=>{
          const root=document.querySelector('.sunday-api-settings'),b=root.getBoundingClientRect(),message=root.querySelector('.api-message')
          const inside=e=>{const r=e.getBoundingClientRect();return r.left>=b.left-1&&r.right<=b.right+1}
          let allText=true
          for(const el of root.querySelectorAll('.api-message,code')){
            const range=document.createRange();range.selectNodeContents(el)
            allText &&= [...range.getClientRects()].every(r=>r.left>=b.left-1&&r.right<=b.right+1)
          }
          const ctx=document.createElement('canvas').getContext('2d',{willReadFrequently:true});ctx.canvas.width=ctx.canvas.height=1
          function rgba(s){ctx.clearRect(0,0,1,1);ctx.fillStyle=s;ctx.fillRect(0,0,1,1);const a=ctx.getImageData(0,0,1,1).data;return [a[0],a[1],a[2],a[3]/255]}
          function lum(a){const [r,g,b]=a.map(v=>{const s=v/255;return s<=.04045?s/12.92:((s+.055)/1.055)**2.4});return .2126*r+.7152*g+.0722*b}
          let contrast=Infinity
          if(message){
            const st=getComputedStyle(message),bg=rgba(getComputedStyle(document.body).backgroundColor),f=rgba(st.color);f[3]*=Number(st.opacity)
            const L=[lum(f.slice(0,3).map((v,i)=>f[3]*v+(1-f[3])*bg[i])),lum(bg)].sort((a,b)=>b-a)
            contrast=(L[0]+.05)/(L[1]+.05)
          }
          return {overflow:root.scrollWidth-root.clientWidth,allText,badge:inside(root.querySelector('.api-availability')),actions:[...root.querySelectorAll('button,code,input')].every(inside),contrast}
        })
        let m=await measure()
        assert.ok(m.overflow<=1&&m.allText&&m.badge&&m.actions&&m.contrast>=4.5,`${scenario} initial ${JSON.stringify(m)}`)
        assert.equal((await status.textContent()).trim(),labels[lang][0])
        assert.equal(await status.locator('svg').getAttribute('data-sunday-state'),'error')
        assert.equal(await msg.getAttribute('role'),'alert')
        assert.equal((await retry.textContent()).trim(),labels[lang][3])
        assert.equal(await rootEl.locator('input').count(),0)
        await page.keyboard.press('Tab')
        assert.ok(await retry.evaluate(e=>document.activeElement===e&&getComputedStyle(e).outlineStyle==='solid'),scenario)
        // The second invocation is dispatched before the native reply, even
        // if a caller bypasses the DOM disabled property.
        await retry.evaluate(e=>{e.click();e.dispatchEvent(new MouseEvent('click',{bubbles:true}))})
        assert.ok(await retry.isDisabled(),scenario)
        assert.equal(await status.locator('svg').getAttribute('data-sunday-state'),'loading')
        assert.equal((await status.textContent()).trim(),labels[lang][1])
        await msg.filter({hasText:'Sunday API 地址不可用'}).waitFor()
        assert.equal(await page.evaluate(()=>window.fixtureEvents.length),2)
        await retry.click()
        await rootEl.locator('input').waitFor()
        assert.equal(await retry.count(),0)
        assert.equal((await status.textContent()).trim(),labels[lang][2])
        assert.equal(await status.locator('svg').getAttribute('data-sunday-state'),'success')
        assert.equal(await page.evaluate(()=>window.fixtureEvents.length),3)
        const apiActions=rootEl.locator('.api-endpoints .api-actions'),keyInput=rootEl.locator('input')
        assert.ok((await keyInput.inputValue()).includes('•'))
        await apiActions.last().locator('button').last().click()
        await msg.filter({hasText:savedPath}).waitFor()
        assert.equal(await msg.textContent(),'已导出：'+savedPath)
        m=await measure()
        assert.ok(m.overflow<=1&&m.allText&&m.badge&&m.actions&&m.contrast>=4.5,`${scenario} export ${JSON.stringify(m)}`)
        const payload=await msg.evaluate(el=>{const s=getSelection(),r=document.createRange();r.selectNodeContents(el);s.removeAllRanges();s.addRange(r);const text=s.toString();s.removeAllRanges();return text})
        assert.equal(payload,'已导出：'+savedPath)
        const firstActions=apiActions.first().locator('button')
        for(const button of await firstActions.all()){
          await button.scrollIntoViewIfNeeded()
          assert.ok(await button.evaluate(e=>{const r=e.getBoundingClientRect();return document.elementFromPoint(r.x+r.width/2,r.y+r.height/2)?.closest('button')===e}),scenario)
        }
        await firstActions.nth(0).click()
        await page.waitForFunction(value=>document.querySelector('.api-endpoints input')?.value===value,fakeKey)
        await firstActions.nth(0).click()
        assert.ok((await keyInput.inputValue()).includes('•'))
        await firstActions.nth(1).click()
        await page.waitForFunction(()=>window.fixtureClipboard.length===1)
        assert.equal(await page.evaluate(()=>window.fixtureClipboard[0]),fakeKey)
        await apiActions.last().locator('button').first().click()
        await page.waitForFunction(()=>window.fixtureClipboard.length===2)
        const shell=await page.evaluate(()=>window.fixtureClipboard[1])
        assert.ok(shell.includes('E:/Synthetic/Testing/sunday-api.json')&&!shell.includes(fakeKey))
        await firstActions.nth(2).click()
        const confirm=rootEl.locator('.api-rotate')
        await confirm.waitFor()
        assert.ok((await measure()).overflow<=1,scenario)
        await confirm.locator('button').last().click()
        assert.equal((await page.evaluate(()=>window.fixtureEvents)).filter(x=>x[1]==='rotate').length,0)
        await firstActions.nth(2).click()
        await confirm.locator('button').first().click()
        await page.waitForFunction(value=>document.querySelector('.api-endpoints input')?.value===value,rotatedKey)
        assert.deepEqual((await page.evaluate(()=>window.fixtureEvents)).map(x=>x[1]),['status','status','status','export_skills','reveal','reveal','rotate'])
      }finally{await page.close()}
    }
  }finally{
    await browser?.close()
    await server?.close()
    if(dirname(resolve(root))===resolve(temp)&&basename(root).startsWith('sunday-api-settings-'))await rm(root,{recursive:true,force:true})
  }
})
