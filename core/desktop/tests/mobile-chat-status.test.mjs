import test from 'node:test'
import assert from 'node:assert/strict'
import { mkdtemp, writeFile, rm, realpath } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { dirname, join, resolve, basename } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'
import { createServer, normalizePath } from 'vite'
import vue from '@vitejs/plugin-vue'
import { chromium } from 'playwright'

const ui = fileURLToPath(new URL('../../ui/', import.meta.url))
const require = createRequire(new URL('../../ui/package.json', import.meta.url))
const vueDir = dirname(require.resolve('vue/package.json'))
const iconsDir = dirname(require.resolve('lucide-vue-next/package.json'))
const fixture = `
import { createApp, h } from 'vue'
import MobileChatList from '@/components/MobileChatList.vue'
import { SUNDAY_LIGHT_THEME, SUNDAY_DARK_THEME, themeToCSSVars } from '@/helpers/theme.ts'
import { setUiLanguage } from '@/i18n/index.ts'
import '@/styles/variables.css'
import '@/styles/base.css'
import '@/styles/layout.css'
const params = new URLSearchParams(location.search)
const theme = params.get('theme')==='dark' ? SUNDAY_DARK_THEME : SUNDAY_LIGHT_THEME
Object.entries(themeToCSSVars(theme)).forEach(([k,v]) => document.documentElement.style.setProperty(k,v))
setUiLanguage(params.get('lang'))
const date = new Date().toISOString()
const session = (id, status, updatedAt=date) => ({id,title:'Complete realtime engineering task '+id,status,updatedAt})
const groups = [
  {id:'long',name:'Sunday · Long term project · Rust and realtime engineering',sessions:[
    session('error','failed'),session('waiting','waiting'),session('running','RUNNING'),session('idle','idle')]},
  {id:'short',name:'Lab',sessions:[
    session('paused','paused'),session('group-running','running'),session('group-error','error'),session('group-agents','sub_agents'),session('group-pending','pending'),session('group-idle','idle','')]},
]
window.fixtureEvents=[]
createApp({render:()=>h(MobileChatList,{
  groups,pinnedSessionIds:['error','waiting','running','idle','paused'],activeSessionId:'error',activeProjectId:'long',
  environmentName:'DESKTOP-SUNDAY',onOpen:id=>window.fixtureEvents.push(['open',id]),onSessionMenu:id=>window.fixtureEvents.push(['menu',id])
})}).mount('#app')
`

const statusText = {
  'zh-CN':['执行失败','等待你确认','正在执行','已暂停','子代理执行中'],
  'zh-TW':['執行失敗','等待你確認','正在執行','已暫停','子代理執行中'],
  en:['Execution failed','Waiting for your confirmation','Running','Paused','Sub-agent running'],
  ja:['実行に失敗しました','確認を待っています','実行中','一時停止','サブエージェント実行中'],
}
test('mobile pinned and ordinary conversation task states remain readable across widths and locales', async () => {
  const temp = await realpath(tmpdir())
  const root = await mkdtemp(join(temp,'sunday-chat-status-'))
  let server, browser
  try {
    await writeFile(join(root,'index.html'),'<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"></head><body><div id="app"></div><script type="module" src="/main.js"></script></body></html>')
    await writeFile(join(root,'main.js'),fixture)
    // Re-export the real icon files used by these components, avoiding a scan of
    // the whole Lucide icon pack. The list, glyph component and CSS are real.
    const icons = {ChevronDown:'chevron-down',ChevronRight:'chevron-right',FolderPlus:'folder-plus',MonitorSmartphone:'monitor-smartphone',MoreHorizontal:'ellipsis',Plus:'plus',Search:'search',BookOpen:'book-open',BriefcaseBusiness:'briefcase-business',Code2:'code-xml',Folder:'folder',Lightbulb:'lightbulb',Palette:'palette',Rocket:'rocket',Sparkles:'sparkles'}
    const iconSource = Object.entries(icons).map(([name,file])=>`export {default as ${name}} from ${JSON.stringify(normalizePath(join(iconsDir,'dist/esm/icons',file+'.js')))};`).join('\n')
    await writeFile(join(root,'icons.js'),iconSource)
    server=await createServer({
      root,configFile:false,plugins:[vue()],
      resolve:{alias:{'@':normalizePath(join(ui,'src')),'vue':normalizePath(join(vueDir,'dist/vue.runtime.esm-bundler.js')),'lucide-vue-next':normalizePath(join(root,'icons.js'))}},
      server:{host:'127.0.0.1',port:0,hmr:false,fs:{allow:[root,ui,dirname(vueDir),dirname(iconsDir)]}},
      optimizeDeps:{noDiscovery:true,include:[]},cacheDir:join(root,'.vite'),
    })
    await server.listen()
    const addr=server.httpServer.address()
    browser=await chromium.launch({headless:true,executablePath:process.env.DESKTOP_TEXT_BROWSER})
    for(const theme of ['light','dark']) for(const [lang,labels] of Object.entries(statusText)) for(const width of [320,390]){
      const scenario=`${theme}/${lang}/${width}`
      const page=await browser.newPage({viewport:{width,height:900},reducedMotion:'reduce'})
      try {
        await page.goto(`http://127.0.0.1:${addr.port}/?theme=${theme}&lang=${lang}`)
        await page.locator('[data-mobile-chat-session="error"]').waitFor()
        await page.evaluate(()=>document.fonts.ready)
        const m=await page.evaluate(()=>{
          const ctx=document.createElement('canvas').getContext('2d',{willReadFrequently:true});ctx.canvas.width=ctx.canvas.height=1
          function rgba(s){ctx.clearRect(0,0,1,1);ctx.fillStyle=s;ctx.fillRect(0,0,1,1);const a=ctx.getImageData(0,0,1,1).data;return [a[0],a[1],a[2],a[3]/255]}
          function composite(f,b){return [...f.slice(0,3).map((v,i)=>f[3]*v+(1-f[3])*b[i]),1]}
          function bg(el){const chain=[];for(let n=el;n;n=n.parentElement)chain.unshift(n);let c=[255,255,255,1];for(const n of chain){c=composite(rgba(getComputedStyle(n).backgroundColor),c);if(n.matches('.mobile-chat-row'))c=composite(rgba(getComputedStyle(n,'::before').backgroundColor),c)}return c}
          function lum(a){const [r,g,b]=a.map(v=>{const s=v/255;return s<=.04045?s/12.92:((s+.055)/1.055)**2.4});return .2126*r+.7152*g+.0722*b}
          const states={}
          for(const row of document.querySelectorAll('[data-mobile-chat-session]')){
            const title=row.querySelector('.mobile-chat-card__title'),sub=row.querySelector('.mobile-chat-card__sub--status'),status=row.querySelector('.mobile-chat-card__status-text'),id=row.dataset.mobileChatSession
            const project=status?.parentElement.nextElementSibling
            if(!status){states[id]={mark:row.querySelector('[data-sunday-state]')?.dataset.sundayState||null,subCount:row.querySelectorAll('.mobile-chat-card__sub').length};continue}
            const box=sub.getBoundingClientRect(),statusBox=status.getBoundingClientRect(),range=document.createRange()
            range.selectNodeContents(status)
            const visible=[...range.getClientRects()].every(r=>r.left>=box.left-1&&r.right<=Math.min(box.right,statusBox.right)+1&&r.bottom<=box.bottom+1)
            const b=bg(status),st=getComputedStyle(status),f=rgba(st.color);f[3]*=Number(st.opacity)
            const L=[lum(composite(f,b)),lum(b)].sort((a,b)=>b-a)
            states[id]={text:status.textContent.trim(),visible,mark:sub.querySelector('[data-sunday-state]')?.dataset.sundayState,contrast:(L[0]+.05)/(L[1]+.05),titleAbove:title.getBoundingClientRect().bottom<=box.top+1,project:project?.textContent,projectBelow:!project||project.getBoundingClientRect().top>=box.bottom-1}
          }
          return {states,overflow:document.documentElement.scrollWidth-innerWidth}
        })
        const expected={error:[labels[0],'error'],waiting:[labels[1],'notice'],running:[labels[2],'loading'],paused:[labels[3],'paused'],'group-running':[labels[2],'loading'],'group-error':[labels[0],'error'],'group-agents':[labels[4],'notice'],'group-pending':[labels[1],'notice']}
        for(const [id,[label,mark]] of Object.entries(expected)){
          const s=m.states[id]
          assert.equal(s.text,label,`${scenario} ${id} translated status`)
          assert.equal(s.mark,mark,`${scenario} ${id} mark`)
          assert.ok(s.visible&&s.titleAbove&&s.projectBelow,`${scenario} ${id} clipping or order`)
          assert.ok(s.contrast>=4.5,`${scenario} ${id}: ${s.contrast.toFixed(2)}:1`)
        }
        for(const id of ['error','waiting','running']) assert.equal(m.states[id].project,'Sunday · Long term project · Rust and realtime engineering')
        assert.equal(m.states.paused.project,'Lab')
        for(const id of ['group-running','group-error','group-agents','group-pending'])assert.equal(m.states[id].project,undefined)
        for(const id of ['idle','group-idle']) assert.deepEqual(m.states[id],{mark:null,subCount:1})
        assert.ok(m.overflow<=1,scenario)
        const card=page.locator('[data-mobile-chat-session="waiting"]'),more=page.locator('[data-mobile-session-more="waiting"]')
        for(const button of [card,more]){
          await button.scrollIntoViewIfNeeded()
          assert.ok(await button.evaluate(e=>{const r=e.getBoundingClientRect();return document.elementFromPoint(r.x+r.width/2,r.y+r.height/2)?.closest('button')===e}),scenario)
          await button.click()
        }
        assert.deepEqual(await page.evaluate(()=>window.fixtureEvents),[['open','waiting'],['menu','waiting']],scenario)
      }finally{await page.close()}
    }
  }finally{
    await browser?.close()
    await server?.close()
    // Only remove the uniquely-created fixture under the OS temp directory.
    if(dirname(resolve(root))===resolve(temp)&&basename(root).startsWith('sunday-chat-status-'))await rm(root,{recursive:true,force:true})
  }
})
