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
const diagnostic='Connection reset while reading the long model file E:/Sunday/Library/model.gguf'
const longKey='E:/Sunday/Library/HereticQwen35B_A3B_Instruct_Uncensored_Quantized_Experts_Q4_K_M.gguf'
const fixture=`
import {createApp,h,ref,nextTick} from 'vue'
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
// Count real ResizeObserver lifecycle calls; the native implementation still
// measures actual geometry and delivers its own notifications.
const Native=window.ResizeObserver,stats=window.roStats={created:0,observeCalls:0,activeTargets:0,callbacks:0}
window.ResizeObserver=class {
  constructor(cb){this.targets=new Set();stats.created++;this.native=new Native(entries=>{stats.callbacks++;cb(entries,this)})}
  observe(el){if(!this.targets.has(el)){this.targets.add(el);stats.activeTargets++}stats.observeCalls++;this.native.observe(el)}
  unobserve(el){if(this.targets.delete(el))stats.activeTargets--;this.native.unobserve(el)}
  disconnect(){stats.activeTargets-=this.targets.size;this.targets.clear();this.native.disconnect()}
}
const pane=ref(320),short=ref([{key:'status',value:'complete'}])
const diag=${JSON.stringify(diagnostic)},longKey=${JSON.stringify(longKey)}
const app=createApp({render:()=>h('div',{class:'fixture',style:{width:pane.value+'px',maxWidth:'100%',margin:'16px auto'}},[
 h('section',{id:'long'},h(ProcessKvPill,{entries:[{key:'diagnostic',value:diag},{key:'status',value:'interrupted'}],status:'error'})),
 h('section',{id:'width'},h(ProcessKvPill,{entries:[{key:longKey,value:'file missing'}],status:'error'})),
 h('section',{id:'short'},h(ProcessKvPill,{entries:short.value,status:'success'})),
 h('section',{id:'many'},h(ProcessKvPill,{entries:['a','b','c','d'].map(k=>({key:k,value:'1'}))})),
])})
window.setFixturePane=value=>pane.value=value
window.setShortEntries=value=>short.value=value
window.repeatShort=async()=>{for(let i=0;i<8;i++){short.value=[{key:'status',value:'complete'}];await nextTick()}}
window.rapidShort=async()=>{for(let i=0;i<8;i++){short.value=[{key:'diagnostic',value:diag}];await nextTick();short.value=[{key:'status',value:'complete'}];await nextTick()}}
window.unmountFixture=()=>app.unmount()
app.mount('#app')
`
const words={'zh-CN':['展开','收起'],'zh-TW':['展開','收合'],en:['Expand','Collapse'],ja:['展開','折りたたむ']}

test('only actually truncated short tool results offer touch and keyboard expansion',async()=>{
  const temp=await realpath(tmpdir()),root=await mkdtemp(join(temp,'sunday-kv-reveal-'))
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
    for(const touch of [true,false])for(const theme of ['light','dark'])for(const [lang,tr] of Object.entries(words)){
      const scenario=`${touch?'touch':'keyboard'}/${theme}/${lang}`
      const page=await browser.newPage({viewport:{width:touch?320:1280,height:780},isMobile:touch,hasTouch:touch,reducedMotion:'reduce'})
      try{
        await page.goto(`http://127.0.0.1:${addr.port}/?theme=${theme}&lang=${lang}`)
        const toggle=id=>page.locator('#'+id+' .process-kv__more')
        const long=toggle('long'),width=toggle('width'),short=toggle('short'),many=toggle('many')
        await long.waitFor();await width.waitFor()
        assert.equal(await long.textContent(),tr[0])
        assert.equal(await width.textContent(),tr[0])
        assert.equal(await short.count(),0)
        assert.equal(await many.textContent(),'+1')
        if(touch)assert.ok(await page.evaluate(()=>matchMedia('(hover: none)').matches),scenario)
        const stats=()=>page.evaluate(()=>({...window.roStats}))
        const initial=await stats();assert.equal(initial.created,3,scenario)
        assert.ok(initial.activeTargets>0,scenario)
        const content=page.locator('#long .process-kv__value').first()
        assert.ok(await content.evaluate(e=>e.scrollWidth>e.clientWidth),scenario)
        if(!touch){
          await page.keyboard.press('Tab')
          assert.ok(await long.evaluate(e=>document.activeElement===e&&getComputedStyle(e).outlineStyle==='solid'),scenario)
        }
        for(let cycle=0;cycle<3;cycle++){
          if(touch)await long.tap();else await page.keyboard.press('Enter')
          assert.equal(await long.textContent(),tr[1])
          assert.equal(await long.getAttribute('aria-expanded'),'true')
          assert.ok(await content.evaluate(e=>e.scrollWidth<=e.clientWidth+1),scenario)
          assert.equal(await content.textContent(),diagnostic)
          const copied=await content.evaluate(e=>{const s=getSelection(),r=document.createRange();r.selectNodeContents(e);s.removeAllRanges();s.addRange(r);const v=s.toString();s.removeAllRanges();return v})
          assert.equal(copied,diagnostic)
          const expanded=await stats();assert.ok(expanded.activeTargets<initial.activeTargets,scenario)
          if(touch)await long.tap();else {assert.ok(await long.evaluate(e=>document.activeElement===e),scenario);await page.keyboard.press('Enter')}
          assert.equal(await long.textContent(),tr[0])
          assert.equal(await long.getAttribute('aria-expanded'),'false')
          assert.ok(await content.evaluate(e=>e.scrollWidth>e.clientWidth),scenario)
        }
        assert.equal((await stats()).created,initial.created,scenario)
        // Actual width changes, not identifier length or a breakpoint,
        // determine whether an otherwise short result gets the extra control.
        if(touch)await page.setViewportSize({width:800,height:780})
        await page.evaluate(()=>window.setFixturePane(800))
        await width.waitFor({state:'hidden'})
        assert.equal(await long.textContent(),tr[0])
        await page.evaluate(()=>window.setFixturePane(320))
        if(touch)await page.setViewportSize({width:320,height:780})
        await width.waitFor()
        // Re-emitting identical arrays must not reconnect the observers while
        // an assistant is streaming unrelated timeline updates.
        const beforeRepeat=await stats()
        await page.evaluate(()=>window.repeatShort())
        assert.equal((await stats()).observeCalls,beforeRepeat.observeCalls,scenario)
        await page.evaluate(value=>window.setShortEntries([{key:'diagnostic',value}]),diagnostic)
        await short.waitFor()
        assert.equal(await short.textContent(),tr[0])
        await page.evaluate(()=>window.setShortEntries([{key:'status',value:'complete'}]))
        await short.waitFor({state:'hidden'})
        await page.evaluate(()=>window.rapidShort())
        await short.waitFor({state:'hidden'})
        assert.equal((await stats()).created,initial.created,scenario)
        assert.equal(await many.textContent(),'+1')
        if(touch)await many.tap();else await many.click()
        assert.equal(await many.textContent(),tr[1])
        if(touch)await many.tap();else await many.click()
        assert.equal(await many.textContent(),'+1')
        // Let native resize notifications settle, then require stable state.
        await page.waitForTimeout(80)
        const settled=await stats();await page.waitForTimeout(100)
        assert.equal((await stats()).callbacks,settled.callbacks,scenario+' observer loop')
        await page.evaluate(()=>window.unmountFixture())
        await page.locator('.fixture').waitFor({state:'hidden'})
        assert.equal((await stats()).activeTargets,0,scenario+' observer leak')
        const final=await stats();await page.setViewportSize({width:900,height:800});await page.waitForTimeout(100)
        assert.equal((await stats()).callbacks,final.callbacks,scenario+' callback after unmount')
      }finally{await page.close()}
    }
  }finally{
    await browser?.close()
    await server?.close()
    if(dirname(resolve(root))===resolve(temp)&&basename(root).startsWith('sunday-kv-reveal-'))await rm(root,{recursive:true,force:true})
  }
})
