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
import RemoteFileTransfer from '@/components/RemoteFileTransfer.vue'
import {SUNDAY_LIGHT_THEME,SUNDAY_DARK_THEME,themeToCSSVars} from '@/helpers/theme.ts'
import '@/styles/variables.css'
import '@/styles/base.css'
import '@/styles/sunday-controls.css'
import '@/styles/sunday-button.css'
const params=new URLSearchParams(location.search),theme=params.get('theme')==='dark'?SUNDAY_DARK_THEME:SUNDAY_LIGHT_THEME
Object.entries(themeToCSSVars(theme)).forEach(([k,v])=>document.documentElement.style.setProperty(k,v))
document.documentElement.setAttribute('data-ms-theme-mode',params.get('theme'))
document.body.style.color=theme.mainText
const folder=(path,name)=>({path,name,folder:true,size:0})
const file=(path,name)=>({path,name,folder:false,size:64})
const home={path:'',parent:'',entries:[folder('/library','Library-A')]}
const library={path:'/library',parent:'',entries:[folder('/library/child','Folder A'),file('/library/current.txt','current.txt')]}
const child={path:'/library/child',parent:'/library',entries:[file('/library/child/ready.txt','ready.txt')]}
const failures=new Set(),holds=new Map()
window.events=[]
window.fail=key=>failures.add(key)
window.hold=key=>holds.set(key,null)
window.held=key=>typeof holds.get(key)==='function'
window.release=key=>{const release=holds.get(key);holds.delete(key);release?.()}
async function action(key,value){
  window.events.push(key)
  if(holds.has(key))await new Promise(resolve=>holds.set(key,resolve))
  if(failures.delete(key))throw new Error('Network unavailable: '+key)
  return value
}
const serviceA={list:path=>action('A:list:'+path,[home,library,child].find(d=>d.path===path)),send:()=>action('A:send'),download:e=>action('A:download:'+e.path)}
const serviceB={list:path=>action('B:list:'+path,{path:'',parent:'',entries:[folder('/new','Device B only')]}),send:()=>action('B:send'),download:e=>action('B:download:'+e.path)}
const service=shallowRef(serviceA),open=ref(true)
window.switchDevice=()=>{service.value=serviceB}
window.remount=()=>{open.value=true}
createApp({render:()=>open.value?h(RemoteFileTransfer,{service:service.value,targetName:service.value===serviceA?'Device A':'Device B',onClose:()=>{open.value=false}}):null}).mount('#app')
`

test('remote Library recovery repeats the failed directory; transfer errors cannot contaminate another mode or device', async()=>{
  const temp=await realpath(tmpdir()),root=await mkdtemp(join(temp,'sunday-remote-file-recovery-'))
  let browser,server
  const evidence=process.env.SUNDAY_UI_EVIDENCE
  if(evidence)await mkdir(evidence,{recursive:true})
  try{
    await writeFile(join(root,'index.html'),'<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"></head><body><div id="app"></div><script type="module" src="/main.js"></script></body></html>')
    await writeFile(join(root,'main.js'),fixture)
    const icons={ArrowLeft:'arrow-left',ChevronRight:'chevron-right',Download:'download',Folder:'folder',Upload:'upload'}
    await writeFile(join(root,'icons.js'),Object.entries(icons).map(([n,f])=>`export {default as ${n}} from ${JSON.stringify(normalizePath(join(iconsDir,'dist/esm/icons',f+'.js')))};`).join('\n'))
    server=await createServer({root,configFile:false,plugins:[vue()],resolve:{alias:[{find:'@',replacement:normalizePath(join(ui,'src'))},{find:'vue',replacement:normalizePath(join(vueDir,'dist/vue.runtime.esm-bundler.js'))},{find:'lucide-vue-next',replacement:normalizePath(join(root,'icons.js'))}]},server:{host:'127.0.0.1',port:0,hmr:false,fs:{allow:[root,ui,dirname(vueDir),dirname(iconsDir)]}},optimizeDeps:{noDiscovery:true,include:[]},cacheDir:join(root,'.vite')})
    await server.listen()
    const addr=server.httpServer.address()
    browser=await chromium.launch({headless:true,executablePath:process.env.DESKTOP_TEXT_BROWSER})
    const url='http://127.0.0.1:'+addr.port
    const capture=async(page,name)=>{if(evidence)await page.screenshot({path:join(evidence,name+'.png')})}
    for(const theme of ['light','dark'])for(const width of [320,900]){
      const page=await browser.newPage({viewport:{width,height:700},hasTouch:width===320})
      try{
        await page.goto(url+'?theme='+theme)
        await page.getByRole('radio',{name:'下载文件'}).click()
        await page.getByRole('button',{name:'Library-A'}).click()
        await page.evaluate(()=>window.fail('A:list:/library/child'))
        await page.getByRole('button',{name:'Folder A'}).click()
        await page.getByRole('alert').waitFor()
        await capture(page,theme+'-'+width+'-directory-error')
        await page.getByRole('button',{name:/重试|刷新/}).click()
        await page.waitForFunction(()=>window.events.length>=4)
        const events=await page.evaluate(()=>window.events)
        assert.equal(events.at(-1),'A:list:/library/child')
        await page.getByRole('button',{name:'下载 ready.txt'}).waitFor()
        await capture(page,theme+'-'+width+'-recovered')
        await page.evaluate(()=>window.fail('A:download:/library/child/ready.txt'))
        await page.getByRole('button',{name:'下载 ready.txt'}).click()
        await page.getByRole('alert').waitFor()
        await page.getByRole('button',{name:'刷新'}).click()
        await page.waitForFunction(()=>window.events.length>=6)
        assert.equal((await page.evaluate(()=>window.events)).at(-1),'A:list:/library/child')
        await page.getByRole('button',{name:'下载 ready.txt'}).waitFor()
        assert.equal(await page.getByRole('alert').count(),0)
      }finally{await page.close()}
    }
    // A failed root refresh, and a failed return to parent, must both retry
    // the exact requested path (including the empty root path).
    const page=await browser.newPage({viewport:{width:390,height:700},hasTouch:true})
    try{
      await page.goto(url+'?theme=light')
      await page.getByRole('radio',{name:'发送文件'}).waitFor()
      await page.evaluate(()=>window.fail('A:list:'))
      await page.getByRole('radio',{name:'下载文件'}).click()
      await page.getByRole('alert').waitFor()
      await page.getByRole('button',{name:'重试'}).focus()
      await page.keyboard.press('Enter')
      await page.getByRole('button',{name:'Library-A'}).click()
      await page.getByRole('button',{name:'Folder A'}).click()
      await page.evaluate(()=>window.fail('A:list:/library'))
      await page.getByRole('button',{name:'上一级'}).click()
      await page.getByRole('alert').waitFor()
      await page.getByRole('button',{name:'重试'}).click()
      await page.getByRole('button',{name:'Folder A'}).waitFor()
      assert.equal((await page.evaluate(()=>window.events)).at(-1),'A:list:/library')

      // Choosing a different file after failed navigation supersedes the old
      // folder retry; a download error refreshes the currently visible directory.
      await page.evaluate(()=>window.fail('A:list:/library/child'))
      await page.getByRole('button',{name:'Folder A'}).click()
      await page.getByRole('alert').waitFor()
      await page.evaluate(()=>window.fail('A:download:/library/current.txt'))
      await page.getByRole('button',{name:'下载 current.txt'}).click()
      await page.getByRole('alert').getByText(/A:download:/).waitFor()
      await page.getByRole('button',{name:'刷新'}).click()
      await page.getByRole('button',{name:'Folder A'}).waitFor()
      assert.equal((await page.evaluate(()=>window.events)).at(-1),'A:list:/library')

      // Browse failure arriving while the send tab is visible stays in download.
      await page.evaluate(()=>{window.hold('A:list:/library/child');window.fail('A:list:/library/child')})
      await page.getByRole('button',{name:'Folder A'}).click()
      await page.waitForFunction(()=>window.held('A:list:/library/child'))
      await page.getByRole('radio',{name:'发送文件'}).click()
      await page.evaluate(()=>window.release('A:list:/library/child'))
      await page.waitForTimeout(80)
      assert.equal(await page.getByRole('alert').count(),0)
      await page.getByRole('radio',{name:'下载文件'}).click()
      await page.getByRole('alert').waitFor()
      await page.getByRole('button',{name:'重试'}).click()
      await page.getByRole('button',{name:'下载 ready.txt'}).waitFor()

      // A send error arriving after mode switch must not become a browse retry.
      await page.getByRole('radio',{name:'发送文件'}).click()
      await page.evaluate(()=>{window.hold('A:send');window.fail('A:send')})
      await page.getByRole('button',{name:'选择本机文件'}).click()
      await page.waitForFunction(()=>window.held('A:send'))
      await page.getByRole('radio',{name:'下载文件'}).click()
      await page.evaluate(()=>window.release('A:send'))
      await page.waitForTimeout(80)
      assert.equal(await page.getByRole('alert').count(),0)

      // Device A's late list failure cannot replace Device B's new Library.
      await page.evaluate(()=>{window.hold('A:list:/library');window.fail('A:list:/library')})
      await page.getByRole('button',{name:'上一级'}).click()
      await page.waitForFunction(()=>window.held('A:list:/library'))
      await page.evaluate(()=>window.switchDevice())
      await page.getByRole('button',{name:'Device B only'}).waitFor()
      await page.evaluate(()=>window.release('A:list:/library'))
      await page.waitForTimeout(80)
      assert.equal(await page.getByRole('alert').count(),0)
      assert.equal(await page.getByRole('button',{name:'Device B only'}).count(),1)
      // Closing while a transfer is active doesn't surface its late response
      // in a newly opened instance.
      await page.getByRole('radio',{name:'发送文件'}).click()
      await page.evaluate(()=>{window.hold('B:send');window.fail('B:send')})
      await page.getByRole('button',{name:'选择本机文件'}).click()
      await page.waitForFunction(()=>window.held('B:send'))
      await page.keyboard.press('Escape')
      await page.getByRole('dialog').waitFor({state:'detached'})
      await page.evaluate(()=>{window.remount();window.release('B:send')})
      await page.getByRole('dialog').waitFor()
      await page.waitForTimeout(80)
      assert.equal(await page.getByRole('alert').count(),0)
      assert.equal(await page.getByRole('button',{name:'选择本机文件'}).isEnabled(),true)
    }finally{await page.close()}
  }finally{
    await browser?.close();await server?.close()
    if(dirname(resolve(root))===resolve(temp)&&basename(root).startsWith('sunday-remote-file-recovery-'))await rm(root,{recursive:true,force:true})
  }
})
