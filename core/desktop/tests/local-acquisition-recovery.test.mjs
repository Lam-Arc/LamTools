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
const iconsDir=dirname(require.resolve('lucide-vue-next/package.json'))
const fixture=`
import {createApp,h} from 'vue'
import DesktopLocalAcquisition from '@/components/DesktopLocalAcquisition.vue'
import {SUNDAY_LIGHT_THEME,SUNDAY_DARK_THEME,themeToCSSVars} from '@/helpers/theme.ts'
import {setUiLanguage} from '@/i18n/index.ts'
import '@/styles/variables.css'
import '@/styles/base.css'
import '@/styles/layout.css'
import '@/styles/sunday-controls.css'
const params=new URLSearchParams(location.search),theme=params.get('theme')==='dark'?SUNDAY_DARK_THEME:SUNDAY_LIGHT_THEME
Object.entries(themeToCSSVars(theme)).forEach(([k,v])=>document.documentElement.style.setProperty(k,v))
document.documentElement.setAttribute('data-ms-theme-mode',params.get('theme'))
setUiLanguage(params.get('lang'))
document.body.style.background=theme.mainStops[0].color;document.body.style.color=theme.mainText
window.fixtureEvents=[]
const rec={id:'rec',name:'Recommended model',repo:'example/recommended',quant:'Q4',purpose:'general',context:131072,backend:'tide',bytes:1e9,filename:'recommended-Q4.gguf',revision:'rec-revision'}
createApp({render:()=>h('div',{class:'fixture',style:{width:params.get('pane')+'px',maxWidth:'100%',margin:'16px auto'}},[
  h(DesktopLocalAcquisition,{recommendations:[rec],library:[],device:{gpu:'Synthetic GPU',ramMiB:32768,vramMiB:8192}})
])}).mount('#app')
`
const native=`
const failures=new Set(),holds=new Map()
const row=(id,provider='huggingface')=>({provider,repo:'example/'+id,name:'Model '+id,url:'https://example.invalid/'+id,revision:'main',nativeContext:131072})
const result=(items,next=null)=>({catalog:{items,next}})
function failOnce(key){if(failures.has(key))return false;failures.add(key);return true}
function hold(key,value){return new Promise(resolve=>holds.set(key,()=>resolve(value)))}
window.fixtureHeld=key=>holds.has(key)
window.fixtureRelease=key=>{const done=holds.get(key);holds.delete(key);done?.()}
export async function splitNative(command,args){
  window.fixtureEvents.push([args.action,args.requestData]);const d=args.requestData||{}
  await new Promise(r=>setTimeout(r,40))
  if(args.action==='catalog_search'){
    if(d.provider==='modelscope'){
      if(!d.query&&failOnce('ms'))throw new Error('ModelScope offline')
      return result([row(d.query?'S-'+d.query:'S','modelscope')])
    }
    if(d.query==='old-search'||d.query==='old-filter'){
      if(!d.cursor)return result([row(d.query)],'old-next')
      if(failOnce(d.query))throw new Error('Next page offline')
      return hold(d.query,result([row(d.query+'-STALE')]))
    }
    if(d.query==='fresh')return result([row('Fresh-A'),row('Fresh-B')])
    if(d.cursor==='page2')return result([row('C'),row('D')],'page3')
    if(d.cursor==='page3'){
      if(failOnce('page3'))throw new Error('Network timeout while loading next page')
      return result([row('E'),row('F')])
    }
    return result([row('A'),row('B')],'page2')
  }
  if(args.action==='catalog_detail'){
    const id=d.repo.split('/').at(-1)
    if((id==='A'||id==='Fresh-A'||id==='recommended')&&failOnce('detail-'+id))throw new Error('Network unavailable while fetching model revision')
    const files=id==='recommended'?[{path:'recommended-Q8.gguf',format:'GGUF',role:'primary',bytes:2e9},{path:'recommended-Q4.gguf',format:'GGUF',role:'primary',bytes:1e9}]:[{path:'model-'+id+'.gguf',format:'GGUF',role:'primary',bytes:1e9}]
    const value={catalog:{...row(id),revision:d.revision||'main',files}}
    if(id==='Fresh-A')return hold('detail-Fresh-A',value)
    return value
  }
  throw new Error('Unexpected synthetic action '+args.action)
}
`

test('catalog retry resumes the failed page and model detail, without stale responses overriding new navigation',async()=>{
  const temp=await realpath(tmpdir()),root=await mkdtemp(join(temp,'sunday-acquisition-recovery-'))
  let browser,server
  try{
    await writeFile(join(root,'index.html'),'<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"></head><body><div id="app"></div><script type="module" src="/main.js"></script></body></html>')
    await writeFile(join(root,'main.js'),fixture)
    await writeFile(join(root,'native.js'),native)
    const icons={ArrowLeft:'arrow-left',ArrowRight:'arrow-right',Download:'download',FolderOpen:'folder-open',FileBox:'file-box',FolderSearch:'folder-search',Link2:'link-2',Monitor:'monitor',Search:'search',RefreshCw:'refresh-cw',LoaderCircle:'loader-circle',Check:'check',PackageOpen:'package-open'}
    await writeFile(join(root,'icons.js'),Object.entries(icons).map(([n,f])=>`export {default as ${n}} from ${JSON.stringify(normalizePath(join(iconsDir,'dist/esm/icons',f+'.js')))};`).join('\n'))
    server=await createServer({root,configFile:false,plugins:[vue()],
      resolve:{alias:[{find:'@/split/native',replacement:normalizePath(join(root,'native.js'))},{find:'@',replacement:normalizePath(join(ui,'src'))},{find:'vue',replacement:normalizePath(join(vueDir,'dist/vue.runtime.esm-bundler.js'))},{find:'lucide-vue-next',replacement:normalizePath(join(root,'icons.js'))}]},
      server:{host:'127.0.0.1',port:0,hmr:false,fs:{allow:[root,ui,dirname(vueDir),dirname(iconsDir)]}},optimizeDeps:{noDiscovery:true,include:[]},cacheDir:join(root,'.vite')})
    await server.listen();const addr=server.httpServer.address()
    browser=await chromium.launch({headless:true,executablePath:process.env.DESKTOP_TEXT_BROWSER})
    for(const theme of ['light','dark'])for(const lang of ['zh-CN','zh-TW','en','ja'])for(const pane of [320,800]){
      const scenario=`${theme}/${lang}/${pane}`
      const page=await browser.newPage({viewport:{width:1280,height:900},reducedMotion:'reduce'})
      try{
        await page.goto(`http://127.0.0.1:${addr.port}/?theme=${theme}&lang=${lang}&pane=${pane}`)
        await page.locator('.acq-rows .acq-row').first().click()
        const hf=page.locator('.acq-source').filter({has:page.locator('h3',{hasText:'Hugging Face'})})
        const ms=page.locator('.acq-source').filter({has:page.locator('h3',{hasText:'ModelScope'})})
        const rows=section=>section.locator('.acq-row')
        const names=section=>section.locator('.acq-row b').allTextContents()
        const more=section=>section.locator(':scope > button:not(.acq-row)')
        const retry=section=>section.locator('.acq-bar button')
        const error=section=>section.locator('[role=alert]')
        const count=async(section,n)=>{await page.waitForFunction(({provider,n})=>[...document.querySelectorAll('.acq-source')].find(e=>e.querySelector('h3')?.textContent===provider)?.querySelectorAll('.acq-row')?.length===n,{provider:await section.locator('h3').textContent(),n})}
        const events=()=>page.evaluate(()=>window.fixtureEvents)
        await count(hf,2);await error(ms).waitFor()
        await retry(ms).click();await count(ms,1)
        assert.deepEqual(await names(hf),['Model A','Model B'],scenario)
        assert.equal((await events()).filter(e=>e[0]==='catalog_search'&&e[1].provider==='modelscope').at(-1)[1].cursor,null)
        await more(hf).click();await count(hf,4)
        await more(hf).click();await error(hf).waitFor()
        assert.deepEqual(await names(hf),['Model A','Model B','Model C','Model D'],scenario)
        assert.equal(await more(hf).count(),0,scenario)
        await retry(hf).focus()
        assert.ok(await retry(hf).evaluate(e=>document.activeElement===e),scenario)
        await retry(hf).evaluate(e=>{e.click();e.dispatchEvent(new MouseEvent('click',{bubbles:true}))})
        await count(hf,6)
        assert.deepEqual(await names(hf),['Model A','Model B','Model C','Model D','Model E','Model F'],scenario)
        assert.deepEqual((await events()).filter(e=>e[0]==='catalog_search'&&e[1].provider==='huggingface').map(e=>e[1].cursor),[null,'page2','page3','page3'],scenario)
        await rows(hf).first().click()
        const detailRetry=page.locator('[data-acq-retry-detail]'),detail=page.locator('.acq-paper h1')
        await detailRetry.waitFor()
        assert.equal(await page.locator('.acq-error').textContent(),'Network unavailable while fetching model revision')
        assert.ok(await detailRetry.evaluate(e=>{const r=e.getBoundingClientRect();return document.elementFromPoint(r.x+r.width/2,r.y+r.height/2)?.closest('button')===e}),scenario)
        await detailRetry.focus();await page.keyboard.press('Enter')
        await detail.waitFor()
        assert.equal(await detail.textContent(),'Model A',scenario)
        assert.equal(await detailRetry.count(),0,scenario)
        const details=(await events()).filter(e=>e[0]==='catalog_detail')
        assert.deepEqual(details[0][1],details[1][1],scenario)
        await page.locator('.acq > header button').first().click()
        await count(hf,6)
        if(pane===320&&['zh-CN','en'].includes(lang)){
          const search=async query=>{await page.locator('.acq-inputrow input').fill(query);await page.locator('.acq-inputrow button').click()}
          const source=async name=>{await page.locator('.acq-select .ui-select-trigger').click();await page.locator('.ui-select-menu:not([inert]) .ui-select-option').filter({hasText:name}).click()}
          const held=key=>page.waitForFunction(key=>window.fixtureHeld(key),key)
          const release=key=>page.evaluate(key=>window.fixtureRelease(key),key)
          await search('old-search');await count(hf,1)
          await more(hf).click();await error(hf).waitFor()
          await retry(hf).click();await held('old-search')
          await search('fresh');await count(hf,2)
          await release('old-search');await page.waitForTimeout(80)
          assert.deepEqual(await names(hf),['Model Fresh-A','Model Fresh-B'],scenario+' stale query')
          assert.equal(await error(hf).count(),0)
          await search('old-filter');await count(hf,1)
          await more(hf).click();await error(hf).waitFor()
          await retry(hf).click();await held('old-filter')
          await source('ModelScope');await hf.waitFor({state:'hidden'});await count(ms,1)
          await release('old-filter');await page.waitForTimeout(80)
          assert.deepEqual(await names(ms),['Model S-old-filter'],scenario+' stale source')
          // Only the model scope changes, so the next selection reloads the
          // catalog from the current query, never the abandoned page retry.
          await page.locator('.acq-select .ui-select-trigger').click()
          await page.locator('.ui-select-menu:not([inert]) .ui-select-option').first().click()
          await count(hf,1);assert.deepEqual(await names(hf),['Model old-filter'])
          await search('fresh');await count(hf,2)
          await rows(hf).first().click();await detailRetry.waitFor()
          await detailRetry.click();await held('detail-Fresh-A')
          await page.locator('.acq > header button').first().click();await count(hf,2)
          await rows(hf).last().click();await detail.waitFor()
          assert.equal(await detail.textContent(),'Model Fresh-B',scenario)
          await release('detail-Fresh-A');await page.waitForTimeout(80)
          assert.equal(await detail.textContent(),'Model Fresh-B',scenario+' stale detail')
          await page.locator('.acq > header button').first().click();await count(hf,2)
        }
        await page.locator('.acq > header button').first().click()
        await page.locator('.acq-recommend').first().click()
        await detailRetry.waitFor();await detailRetry.click();await detail.waitFor()
        assert.equal(await detail.textContent(),'Model recommended',scenario)
        const file=page.locator('.acq-file').filter({hasText:'recommended-Q4.gguf'})
        assert.equal(await file.locator('input').isChecked(),true,scenario)
        assert.equal(await file.locator('button').getAttribute('aria-pressed'),'true',scenario)
        assert.ok(await page.locator('.acq').evaluate(e=>e.scrollWidth<=e.clientWidth+1),scenario)
      }finally{await page.close()}
    }
  }finally{
    await browser?.close();await server?.close()
    if(dirname(resolve(root))===resolve(temp)&&basename(root).startsWith('sunday-acquisition-recovery-'))await rm(root,{recursive:true,force:true})
  }
})
