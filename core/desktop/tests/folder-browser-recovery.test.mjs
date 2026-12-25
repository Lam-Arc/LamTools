import test from 'node:test'
import assert from 'node:assert/strict'
import { mkdtemp,writeFile,rm,realpath,mkdir } from 'node:fs/promises'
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
import {createApp,h,shallowRef,ref} from 'vue'
import FolderBrowserDialog from '@/components/FolderBrowserDialog.vue'
import {SUNDAY_LIGHT_THEME,SUNDAY_DARK_THEME,themeToCSSVars} from '@/helpers/theme.ts'
import {setUiLanguage} from '@/i18n/index.ts'
import '@/styles/variables.css'
import '@/styles/base.css'
import '@/styles/sunday-controls.css'
import '@/styles/sunday-motion.css'
const params=new URLSearchParams(location.search),theme=params.get('theme')==='dark'?SUNDAY_DARK_THEME:SUNDAY_LIGHT_THEME
Object.entries(themeToCSSVars(theme)).forEach(([k,v])=>document.documentElement.style.setProperty(k,v))
document.documentElement.setAttribute('data-ms-theme-mode',params.get('theme'))
document.body.style.color=theme.mainText
setUiLanguage(params.get('lang')||'zh-CN')
const dir=(name,path)=>({name,path,type:'directory',size:0,ext:''})
const paths={'':[dir('Root-A','/library')],'/':[dir('Root-A','/library')],'/library':[dir('Parent-A','/library/child')],'/library/child':[dir('Child-A','/library/child/leaf')],'/library/child/leaf':[]}
const failures=new Set(),holds=new Map()
window.events=[];window.selections=[]
window.fail=key=>failures.add(key)
window.hold=key=>holds.set(key,null)
window.held=key=>typeof holds.get(key)==='function'
window.release=key=>{const release=holds.get(key);holds.delete(key);release?.()}
const transport={request:async req=>{
  const path=new URL(req.path,'http://fixture.invalid').searchParams.get('path')||''
  window.events.push(path)
  if(holds.has(path))await new Promise(resolve=>holds.set(path,resolve))
  if(failures.delete(path))return {status:503,body:new TextEncoder().encode('Network unavailable: '+(path||'root'))}
  return {status:200,body:new TextEncoder().encode(JSON.stringify({entries:paths[path]||[]}))}
}}
const open=ref(false),initialPath=ref('')
window.openAt=path=>{initialPath.value=path;open.value=true}
createApp({render:()=>h('div',[h('button',{id:'opener',onClick:()=>window.openAt(initialPath.value)},'Open'),h(FolderBrowserDialog,{modelValue:open.value,initialPath:initialPath.value,transport,'onUpdate:modelValue':v=>{open.value=v},onSelected:p=>window.selections.push(p)})])}).mount('#app')
`

test('folder picker recovers browsing failure in place and never shows or selects stale directory results', async()=>{
  const temp=await realpath(tmpdir()),root=await mkdtemp(join(temp,'sunday-folder-browser-recovery-'))
  let browser,server
  const evidence=process.env.SUNDAY_UI_EVIDENCE
  if(evidence)await mkdir(evidence,{recursive:true})
  try{
    await writeFile(join(root,'index.html'),'<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"></head><body><div id="app"></div><script type="module" src="/main.js"></script></body></html>')
    await writeFile(join(root,'main.js'),fixture)
    const icons={ArrowUp:'arrow-up',ChevronDown:'chevron-down',ChevronRight:'chevron-right',EyeOff:'eye-off',FileText:'file-text',Image:'image',Lock:'lock',Music:'music',Video:'video'}
    await writeFile(join(root,'icons.js'),Object.entries(icons).map(([n,f])=>`export {default as ${n}} from ${JSON.stringify(normalizePath(join(iconsDir,'dist/esm/icons',f+'.js')))};`).join('\n'))
    server=await createServer({root,configFile:false,plugins:[vue()],resolve:{alias:[{find:'@',replacement:normalizePath(join(ui,'src'))},{find:'vue',replacement:normalizePath(join(vueDir,'dist/vue.runtime.esm-bundler.js'))},{find:'lucide-vue-next',replacement:normalizePath(join(root,'icons.js'))}]},server:{host:'127.0.0.1',port:0,hmr:false,fs:{allow:[root,ui,dirname(vueDir),dirname(iconsDir)]}},optimizeDeps:{noDiscovery:true,include:[]},cacheDir:join(root,'.vite')})
    await server.listen()
    const addr=server.httpServer.address()
    browser=await chromium.launch({headless:true,executablePath:process.env.DESKTOP_TEXT_BROWSER})
    const url='http://127.0.0.1:'+addr.port
    const capture=async(page,name)=>{if(evidence){await page.waitForTimeout(350);await page.screenshot({path:join(evidence,name+'.png')})}}
    for(const theme of ['light','dark'])for(const width of [320,900]){
      const page=await browser.newPage({viewport:{width,height:700},hasTouch:width===320})
      try{
        await page.goto(url+'?theme='+theme)
        await page.locator('#opener').waitFor()
        await page.evaluate(()=>window.fail(''))
        await page.locator('#opener').click()
        await page.getByText('Network unavailable: root').waitFor()
        const contrast=await page.locator('.fb-tree-error p').evaluate(el=>{
          const c=document.createElement('canvas').getContext('2d',{willReadFrequently:true})
          function rgb(value){c.clearRect(0,0,1,1);c.fillStyle=value;c.fillRect(0,0,1,1);return [...c.getImageData(0,0,1,1).data].slice(0,3)}
          const linear=x=>{x/=255;return x<=.04045?x/12.92:((x+.055)/1.055)**2.4}
          const luminance=v=>v.map(linear).reduce((s,x,i)=>s+x*[.2126,.7152,.0722][i],0)
          const fg=luminance(rgb(getComputedStyle(el).color)),bg=luminance(rgb(getComputedStyle(el.closest('.fb-dialog')).backgroundColor))
          return (Math.max(fg,bg)+.05)/(Math.min(fg,bg)+.05)
        })
        assert.ok(contrast>=4.5,'error text contrast '+contrast)
        await capture(page,theme+'-'+width+'-root-error')
        assert.equal(await page.locator('.fb-tree-error button').count(),1,'root error must expose retry action')
        await page.locator('.fb-tree-error button').click()
        await page.getByRole('button',{name:'Root-A'}).waitFor()
        assert.deepEqual(await page.evaluate(()=>window.events),['',''])
        await capture(page,theme+'-'+width+'-root-recovered')
        await page.getByRole('button',{name:'Root-A'}).click()
        await page.getByRole('button',{name:'Parent-A'}).waitFor()
        await page.locator('.fb-btn-select').click()
        assert.deepEqual(await page.evaluate(()=>window.selections),['/library'])
      }finally{await page.close()}
    }
    const page=await browser.newPage({viewport:{width:390,height:700},hasTouch:true})
    try{
      await page.goto(url+'?theme=dark&lang=en')
      await page.locator('#opener').waitFor()
      await page.evaluate(()=>window.openAt('/library/child'))
      await page.getByRole('button',{name:'Child-A'}).waitFor()
      await page.getByRole('button',{name:'Child-A'}).click()
      assert.equal(await page.locator('.fb-btn-select').isEnabled(),true)

      // A late parent response after a second Up must not be selectable under root.
      await page.evaluate(()=>window.hold('/library'))
      await page.locator('.fb-tree-up').click()
      await page.waitForFunction(()=>window.held('/library'))
      assert.equal(await page.locator('.fb-btn-select').isDisabled(),true)
      assert.equal(await page.getByRole('button',{name:'Child-A'}).count(),0)
      await page.locator('.fb-tree-up').click()
      await page.getByRole('button',{name:'Root-A'}).waitFor()
      await page.evaluate(()=>window.release('/library'))
      await page.waitForTimeout(80)
      await capture(page,'latest-root-after-stale')
      assert.equal(await page.getByRole('button',{name:'Parent-A'}).count(),0)
      assert.equal(await page.getByRole('button',{name:'Root-A'}).count(),1)
      assert.equal(await page.locator('.fb-btn-select').isDisabled(),true)

      // Closing and opening a different path invalidates a held error.
      await page.keyboard.press('Escape')
      await page.getByRole('dialog').waitFor({state:'detached'})
      await page.evaluate(()=>{window.hold('/library');window.fail('/library');window.openAt('/library')})
      await page.waitForFunction(()=>window.held('/library'))
      await page.locator('.fb-dialog-close').click()
      await page.getByRole('dialog').waitFor({state:'detached'})
      await page.evaluate(()=>window.openAt('/library/child'))
      await page.getByRole('button',{name:'Child-A'}).waitFor()
      await page.evaluate(()=>window.release('/library'))
      await page.waitForTimeout(80)
      assert.equal(await page.getByRole('alert').count(),0)
      assert.equal(await page.getByRole('button',{name:'Child-A'}).count(),1)

      // Parent failure also retries the current path using a keyboard-accessible
      // action. No stale selection or stale error remains after recovery.
      await page.evaluate(()=>window.fail('/library'))
      await page.locator('.fb-tree-up').click()
      await page.getByRole('alert').waitFor()
      assert.equal(await page.locator('.fb-btn-select').isDisabled(),true)
      const retry=page.locator('.fb-tree-error button')
      assert.equal(await retry.textContent(),'Try again')
      await retry.focus();await page.keyboard.press('Enter')
      await page.getByRole('button',{name:'Parent-A'}).waitFor()
      assert.equal(await page.getByRole('alert').count(),0)
      assert.equal(await page.getByRole('dialog').evaluate(el=>el.contains(document.activeElement)),true)
      assert.equal((await page.evaluate(()=>window.events)).at(-1),'/library')
    }finally{await page.close()}
  }finally{
    await browser?.close();await server?.close()
    if(dirname(resolve(root))===resolve(temp)&&basename(root).startsWith('sunday-folder-browser-recovery-'))await rm(root,{recursive:true,force:true})
  }
})
