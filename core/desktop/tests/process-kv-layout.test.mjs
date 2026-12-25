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
const entries=[
  {key:"E:/Sunday/Library/HereticQwen35B_A3B_Instruct_Uncensored_Quantized_Experts_Q4_K_M.gguf",value:'file missing'},
  {key:'input_audio_transcription_latency_p95_ms',value:'1452'},
  {key:'diagnostic',value:"Connection reset while reading the long model file E:/Sunday/Library/model.gguf"},
  // A nested-looking *string* is a valid scalar. Actual nested JSON objects
  // remain in MessageView's existing non-KV output path, which is unchanged.
  {key:'serialized',value:"{\"scope\":{\"id\":\"example\"},\"status\":\"interrupted\",\"retry\":true}"},
  {key:'空值 / missing',value:''},
]
const fixture=`
import {createApp,h} from 'vue'
import ProcessKvPill from '@/components/process/ProcessKvPill.vue'
import {SUNDAY_LIGHT_THEME,SUNDAY_DARK_THEME,themeToCSSVars} from '@/helpers/theme.ts'
import {setUiLanguage} from '@/i18n/index.ts'
import '@/styles/variables.css'
import '@/styles/base.css'
import '@/styles/layout.css'
import '@/styles/sunday-controls.css'
const params=new URLSearchParams(location.search),theme=params.get('theme')==='dark'?SUNDAY_DARK_THEME:SUNDAY_LIGHT_THEME
Object.entries(themeToCSSVars(theme)).forEach(([k,v])=>document.documentElement.style.setProperty(k,v))
setUiLanguage(params.get('lang'))
document.body.style.background=theme.mainStops[0].color;document.body.style.color=theme.mainText
createApp({render:()=>h('div',{class:'fixture',style:{width:params.get('pane')+'px',maxWidth:'100%',margin:'16px auto'}},[
  h('section',{id:'long'},h(ProcessKvPill,{entries:${JSON.stringify(entries)},status:'error',durationMs:125300})),
  h('section',{id:'short'},h(ProcessKvPill,{entries:[{key:'status',value:'complete'},{key:'count',value:'5'}],status:'success',durationMs:1200})),
  h('section',{id:'running'},h(ProcessKvPill,{entries:[{key:'task',value:'running'}],status:'running',durationMs:500})),
  h('section',{id:'empty'},h(ProcessKvPill,{entries:[]})),
])}).mount('#app')
`
const labels={
  'zh-CN':['失败','成功','进行中','收起'],
  'zh-TW':['失敗','成功','進行中','收合'],
  en:['Failed','Succeeded','In progress','Collapse'],
  ja:['失敗','成功','進行中です','折りたたむ'],
}

test('tool result key/value pills keep results visible and reveal complete expanded text',async()=>{
  const temp=await realpath(tmpdir()),root=await mkdtemp(join(temp,'sunday-process-kv-'))
  let browser,server
  try{
    await writeFile(join(root,'index.html'),'<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"></head><body><div id="app"></div><script type="module" src="/main.js"></script></body></html>')
    await writeFile(join(root,'main.js'),fixture)
    server=await createServer({root,configFile:false,plugins:[vue()],
      resolve:{alias:{'@':normalizePath(join(ui,'src')),'vue':normalizePath(join(vueDir,'dist/vue.runtime.esm-bundler.js'))}},
      server:{host:'127.0.0.1',port:0,hmr:false,fs:{allow:[root,ui,dirname(vueDir)]}},optimizeDeps:{noDiscovery:true,include:[]},cacheDir:join(root,'.vite')})
    await server.listen()
    const addr=server.httpServer.address()
    browser=await chromium.launch({headless:true,executablePath:process.env.DESKTOP_TEXT_BROWSER})
    for(const theme of ['light','dark'])for(const lang of Object.keys(labels))for(const [viewport,pane] of [[320,280],[1280,320],[1280,800]]){
      const scenario=`${theme}/${lang}/${viewport}/${pane}`
      const page=await browser.newPage({viewport:{width:viewport,height:700},reducedMotion:'reduce'})
      try{
        await page.goto(`http://127.0.0.1:${addr.port}/?theme=${theme}&lang=${lang}&pane=${pane}`)
        const kv=page.locator('#long .process-kv'),more=kv.locator('.process-kv__more')
        await kv.waitFor();await page.evaluate(()=>document.fonts.ready)
        const measure=()=>page.evaluate(()=>{
          const root=document.querySelector('#long .process-kv'),b=root.getBoundingClientRect(),ctx=document.createElement('canvas').getContext('2d',{willReadFrequently:true});ctx.canvas.width=ctx.canvas.height=1
          function rgba(s){ctx.clearRect(0,0,1,1);ctx.fillStyle=s;ctx.fillRect(0,0,1,1);const a=ctx.getImageData(0,0,1,1).data;return [a[0],a[1],a[2],a[3]/255]}
          function composite(f,b){return [...f.slice(0,3).map((v,i)=>f[3]*v+(1-f[3])*b[i]),1]}
          function lum(a){const [r,g,b]=a.map(v=>{const s=v/255;return s<=.04045?s/12.92:((s+.055)/1.055)**2.4});return .2126*r+.7152*g+.0722*b}
          const contrast=[...document.querySelectorAll('.process-kv__status,.process-kv__duration,.process-kv__key,.process-kv__value,.process-kv__more')].map(el=>{
            const surface=el.closest('.process-kv__status,.process-kv__entry,.process-kv__more')
            const bg=composite(rgba(getComputedStyle(surface).backgroundColor),rgba(getComputedStyle(document.body).backgroundColor))
            const fg=composite(rgba(getComputedStyle(el).color),bg),L=[lum(bg),lum(fg)].sort((a,b)=>b-a)
            return (L[0]+.05)/(L[1]+.05)
          })
          function full(el){const box=el.getBoundingClientRect(),r=document.createRange();r.selectNodeContents(el);return [...r.getClientRects()].every(t=>t.left>=b.left-1&&t.right<=b.right+1&&t.bottom<=box.bottom+1&&t.right<=box.right+1)}
          return {overflow:root.scrollWidth-root.clientWidth,contrast,rows:[...root.querySelectorAll('.process-kv__entry')].map(el=>{
            const k=el.querySelector('.process-kv__key'),v=el.querySelector('.process-kv__value')
            return {key:k.textContent,value:v.textContent,height:el.getBoundingClientRect().height,keyFull:full(k),valueFull:full(v),valueWidth:v.getBoundingClientRect().width,keyTitle:k.title,valueTitle:v.title}
          })}
        })
        let m=await measure()
        assert.ok(m.overflow<=1&&m.rows.length===3&&m.rows.every(r=>r.height===22),scenario)
        assert.ok(m.rows[0].valueFull&&m.rows[0].valueWidth>20,`${scenario} value lost`)
        assert.equal(m.rows[0].keyTitle,entries[0].key)
        assert.equal(m.rows[2].valueTitle,entries[2].value)
        assert.ok(m.contrast.every(c=>c>=4.5),`${scenario} contrast ${m.contrast}`)
        assert.equal(await more.textContent(),'+2')
        assert.equal(await more.getAttribute('aria-expanded'),'false')
        assert.equal(await page.locator('#short .process-kv__more').count(),0)
        assert.equal(await page.locator('#empty .process-kv').count(),0)
        await page.keyboard.press('Tab')
        assert.ok(await more.evaluate(e=>document.activeElement===e&&getComputedStyle(e).outlineStyle==='solid'),scenario)
        await page.keyboard.press('Enter')
        assert.equal(await more.getAttribute('aria-expanded'),'true')
        assert.equal(await more.textContent(),labels[lang][3])
        m=await measure()
        assert.ok(m.overflow<=1&&m.rows.length===5&&m.rows.every(r=>r.keyFull&&r.valueFull),`${scenario} expanded ${JSON.stringify(m)}`)
        assert.deepEqual(m.rows.map(r=>({key:r.key,value:r.value})),entries)
        assert.ok(m.contrast.every(c=>c>=4.5),scenario)
        assert.equal(m.rows[4].height,22,scenario)
        assert.ok(await page.locator('#short .process-kv__entry').evaluateAll(rows=>rows.every(e=>e.getBoundingClientRect().height===22)),scenario)
        if(pane<800)assert.ok(m.rows[0].height>22&&m.rows[2].height>22,scenario)
        const value=kv.locator('.process-kv__value').nth(2)
        const copied=await value.evaluate(el=>{const s=getSelection(),r=document.createRange();r.selectNodeContents(el);s.removeAllRanges();s.addRange(r);const text=s.toString();s.removeAllRanges();return text})
        assert.equal(copied,entries[2].value,scenario)
        assert.ok(await more.evaluate(e=>document.activeElement===e),scenario)
        await page.keyboard.press('Enter')
        assert.equal(await more.getAttribute('aria-expanded'),'false')
        assert.equal(await kv.locator('.process-kv__entry').count(),3)
        assert.equal(await more.textContent(),'+2')
        for(const [index,id,duration] of [[0,'long','2m05s'],[1,'short','1.2s'],[2,'running','500ms']]){
          const badge=page.locator('#'+id+' .process-kv__status')
          assert.ok((await badge.textContent()).includes(labels[lang][index]),scenario)
          assert.equal(await badge.locator('.process-kv__duration').textContent(),duration,scenario)
        }
      }finally{await page.close()}
    }
  }finally{
    await browser?.close()
    await server?.close()
    if(dirname(resolve(root))===resolve(temp)&&basename(root).startsWith('sunday-process-kv-'))await rm(root,{recursive:true,force:true})
  }
})
