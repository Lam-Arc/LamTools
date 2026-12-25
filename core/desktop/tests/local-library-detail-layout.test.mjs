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
const name='HereticQwen35B_A3B_Instruct_Uncensored_Quantized_Experts_Q4_K_M'
const filename=name+'.gguf'
const fixture=`
import { createApp,h } from 'vue'
import DesktopLocalLibrary from '@/components/DesktopLocalLibrary.vue'
import { SUNDAY_LIGHT_THEME,SUNDAY_DARK_THEME,themeToCSSVars } from '@/helpers/theme.ts'
import { setUiLanguage } from '@/i18n/index.ts'
import '@/styles/variables.css'
import '@/styles/base.css'
import '@/styles/layout.css'
import '@/styles/sunday-controls.css'
const params=new URLSearchParams(location.search)
const theme=params.get('theme')==='dark'?SUNDAY_DARK_THEME:SUNDAY_LIGHT_THEME
Object.entries(themeToCSSVars(theme)).forEach(([k,v])=>document.documentElement.style.setProperty(k,v))
document.documentElement.setAttribute('data-ms-theme-mode',params.get('theme'))
setUiLanguage(params.get('lang'))
document.body.style.background=theme.mainStops[0].color
document.body.style.color=theme.mainText
const name=${JSON.stringify(name)},filename=name+'.gguf',path='E:/Sunday/Models/'+filename
const source={provider:'huggingface',repo:'example-community/'+name,revision:'0123456789abcdef'.repeat(4),url:'https://example.invalid/model'}
const rows=[
  {ref:'installed',name,path,engine:'llama',configured:true,runtimeState:'stopped',bytes:21e9,context:131072,source,files:[],assetFiles:[{path,repositoryPath:filename,bytes:21e9},{path:'E:/Sunday/Models/mmproj_'+filename,repositoryPath:'mmproj_'+filename,bytes:1e9}]},
  {ref:'interrupted',name:'Model transfer interrupted',path:'E:/Sunday/Downloads/'+filename,engine:'llama',configured:false,runtimeState:'unconfigured',acquisition:'interrupted',source,context:131072,bytes:21e9,issue:'Connection reset while contacting '+source.repo,files:[{path:'E:/Sunday/Downloads/'+filename,repositoryPath:filename,totalBytes:21e9,completedBytes:13e9,status:'error',gid:'fixture-transfer',error:'Failed to fetch '+source.repo+'/'+filename}],assetFiles:[]},
  {ref:'short',name:'Model',path:'E:/Sunday/Models/model.gguf',engine:'llama',configured:true,runtimeState:'stopped',bytes:1e9,context:131072,files:[],assetFiles:[{path:'E:/Sunday/Models/model.gguf',repositoryPath:'model.gguf',bytes:1e9}]},
]
window.fixtureEvents=[]
window.addEventListener('sunday:local-model-download',e=>window.fixtureEvents.push(['handoff',e.detail.gid]))
createApp({render:()=>h('div',{class:'fixture',style:{width:params.get('pane')+'px',maxWidth:'100%',margin:'16px auto'}},[
  h(DesktopLocalLibrary,{items:rows,loading:false,error:'',busy:false,managedRefs:[],selectedRef:'installed',onAcquire:()=>window.fixtureEvents.push(['acquire']),onStart:m=>window.fixtureEvents.push(['start',m.ref]),onConfigure:m=>window.fixtureEvents.push(['configure',m.ref]),onRefresh:()=>window.fixtureEvents.push(['refresh'])})
])}).mount('#app')
`

test('model library details preserve opaque identifiers and all recovery actions within the actual pane',async()=>{
  const temp=await realpath(tmpdir()),root=await mkdtemp(join(temp,'sunday-library-detail-'))
  let server,browser
  try{
    await writeFile(join(root,'index.html'),'<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"></head><body><div id="app"></div><script type="module" src="/main.js"></script></body></html>')
    await writeFile(join(root,'main.js'),fixture)
    // The only mocked product boundary is the native RPC. No model files,
    // service configuration, downloads, or destructive commands are touched.
    await writeFile(join(root,'native.js'),"export async function splitNative(command,args){window.fixtureEvents.push([command,args]);throw new Error('Synthetic transfer retry failed: connection refused.')}")
    const icons={ArrowRight:'arrow-right',FileBox:'file-box',FolderOpen:'folder-open',Power:'power',RefreshCw:'refresh-cw',Settings2:'settings-2',Trash2:'trash-2',Download:'download',Monitor:'monitor',Check:'check'}
    await writeFile(join(root,'icons.js'),Object.entries(icons).map(([n,f])=>`export {default as ${n}} from ${JSON.stringify(normalizePath(join(iconsDir,'dist/esm/icons',f+'.js')))};`).join('\n'))
    server=await createServer({root,configFile:false,plugins:[vue()],
      resolve:{alias:[{find:'@/split/native',replacement:normalizePath(join(root,'native.js'))},{find:'@',replacement:normalizePath(join(ui,'src'))},{find:'vue',replacement:normalizePath(join(vueDir,'dist/vue.runtime.esm-bundler.js'))},{find:'lucide-vue-next',replacement:normalizePath(join(root,'icons.js'))}]},
      server:{host:'127.0.0.1',port:0,hmr:false,fs:{allow:[root,ui,dirname(vueDir),dirname(iconsDir)]}},optimizeDeps:{noDiscovery:true,include:[]},cacheDir:join(root,'.vite')})
    await server.listen()
    const addr=server.httpServer.address()
    browser=await chromium.launch({headless:true,executablePath:process.env.DESKTOP_TEXT_BROWSER})
    for(const legacy of [false,true])for(const theme of ['light','dark'])for(const lang of legacy?['zh-CN','en']:['zh-CN','zh-TW','en','ja'])for(const pane of legacy?[320,800]:[320,420,800]){
      const scenario=`${legacy?'no-container':'modern'}/${theme}/${lang}/${pane}`
      const page=await browser.newPage({viewport:{width:1280,height:1000},reducedMotion:'reduce'})
      try{
        await page.goto(`http://127.0.0.1:${addr.port}/?theme=${theme}&lang=${lang}&pane=${pane}`)
        await page.locator('.local-library').waitFor()
        await page.evaluate(()=>document.fonts.ready)
        // Simulate ignored container queries; the identifier containment itself
        // must work without this modern feature.
        if(legacy)await page.addStyleTag({content:'.local-library{container-type:normal!important}'})
        const detail=page.locator('.ll-detail')
        const close=detail.locator('.ll-bar button').first()
        const open=async index=>{await page.locator('.ll-row:not(.ll-asset)').nth(index).locator('button').first().click();await detail.waitFor()}
        const hit=async button=>{await button.scrollIntoViewIfNeeded();return button.evaluate(e=>{const b=e.getBoundingClientRect();return document.elementFromPoint(b.x+b.width/2,b.y+b.height/2)?.closest('button')===e})}
        const measure=()=>page.evaluate(()=>{
          const root=document.querySelector('.local-library'),d=root.querySelector('.ll-detail'),b=root.getBoundingClientRect()
          const textNodes=[...d.querySelectorAll('.ll-bar h2,.ll-bar span,.ll-bar small,.ll-asset > div:not(.ll-actions)')]
          return {width:d.getBoundingClientRect().width,overflow:root.scrollWidth-root.clientWidth,allText:textNodes.every(el=>{
            const box=el.getBoundingClientRect(),r=document.createRange();r.selectNodeContents(el)
            return [...r.getClientRects()].every(t=>t.left>=b.left-1&&t.right<=b.right+1&&t.bottom<=box.bottom+1)
          }),outside:[...d.querySelectorAll('button')].filter(e=>{const r=e.getBoundingClientRect();return r.left<b.left-1||r.right>b.right+1}).map(e=>e.textContent.trim())}
        })
        await open(0)
        let m=await measure()
        assert.ok(m.overflow<=1&&m.width<=pane+1&&m.allText,`${scenario}: installed ${JSON.stringify(m)}`)
        assert.deepEqual(m.outside,[],scenario)
        assert.equal(await detail.locator('h2').textContent(),name)
        assert.deepEqual(await detail.locator('.ll-bar > span').allTextContents(),[filename,'mmproj_'+filename])
        assert.deepEqual(await detail.locator('.ll-bar > small').allTextContents(),['21.00 GB','1.00 GB'])
        const copied=await detail.locator('.ll-bar > span').first().evaluate(el=>{const s=getSelection(),r=document.createRange();r.selectNodeContents(el);s.removeAllRanges();s.addRange(r);const v=s.toString();s.removeAllRanges();return v})
        assert.equal(copied,filename)
        const actions=detail.locator('.ll-actions').first().locator('button')
        assert.equal(await actions.count(),4)
        for(const button of [...await actions.all(),close]) assert.ok(await hit(button),scenario)
        // Open and cancel the destructive confirmation; never press confirm.
        await actions.nth(3).click()
        await detail.locator('.ll-confirm').waitFor()
        assert.ok(await hit(detail.locator('.ll-confirm button').first()),scenario)
        await detail.locator('.ll-confirm button').first().click()
        assert.deepEqual(await page.evaluate(()=>window.fixtureEvents),[])
        await close.click()
        await open(1)
        m=await measure()
        assert.ok(m.overflow<=1&&m.width<=pane+1&&m.allText,`${scenario}: interrupted ${JSON.stringify(m)}`)
        assert.deepEqual(m.outside,[],scenario)
        const transfer=detail.locator('.ll-asset button')
        assert.equal(await transfer.count(),2)
        assert.ok(await hit(transfer.first()),scenario)
        await transfer.first().click()
        await detail.locator('p[role="alert"]').last().filter({hasText:'Synthetic transfer retry failed'}).waitFor()
        assert.ok((await measure()).overflow<=1,scenario)
        await transfer.last().click()
        const events=await page.evaluate(()=>window.fixtureEvents)
        assert.equal(events[0][0],'native_local_models')
        assert.equal(events[0][1].action,'library_transfer')
        assert.equal(events[0][1].requestData.operation,'retry')
        assert.deepEqual(events[1],['handoff','fixture-transfer'])
        await close.click()
        await open(2)
        assert.ok((await measure()).overflow<=1,scenario)
        assert.equal(await detail.locator('h2').textContent(),'Model')
        if(pane===800)assert.ok(await detail.locator('.ll-bar').first().evaluate(el=>{const a=el.querySelector('h2').getBoundingClientRect(),b=el.querySelector('button').getBoundingClientRect();return b.top<a.bottom&&a.top<b.bottom}),scenario)
        await close.click()
      }finally{await page.close()}
    }
  }finally{
    await browser?.close()
    await server?.close()
    if(dirname(resolve(root))===resolve(temp)&&basename(root).startsWith('sunday-library-detail-'))await rm(root,{recursive:true,force:true})
  }
})
