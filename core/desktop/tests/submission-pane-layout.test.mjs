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
const raw = '(sqlite3.OperationalError) no such column: core_thread_snapshot_items.item_type [SQL: SELECT\n'+
  'core_thread_snapshot_items.item_id FROM core_thread_snapshot_items\n[parameters: '+'synthetic-id'.repeat(40)+']\n'
const fixture = `
import { createApp, h } from 'vue'
import CoreSubmissionStatus from '@/components/CoreSubmissionStatus.vue'
import { SUNDAY_LIGHT_THEME, SUNDAY_DARK_THEME, themeToCSSVars } from '@/helpers/theme.ts'
import { setUiLanguage } from '@/i18n/index.ts'
import '@/styles/variables.css'
import '@/styles/base.css'
import '@/styles/layout.css'
const params = new URLSearchParams(location.search)
const theme = params.get('theme')==='dark' ? SUNDAY_DARK_THEME : SUNDAY_LIGHT_THEME
Object.entries(themeToCSSVars(theme)).forEach(([k,v]) => document.documentElement.style.setProperty(k,v))
setUiLanguage(params.get('lang'))
document.body.style.background=theme.mainStops[0].color
const raw=${JSON.stringify(raw)}
const attachments=Array(12).fill({type:'attachment',attachment_id:'a',filename:'notes.txt'})
const rows=[
  {id:'sending',threadId:'thread',state:'sending',text:'Example long outgoing message with multiple attachments',attachments},
  {id:'failed',threadId:'thread',state:'failed',text:'Test submission',error:raw,attachments},
  {id:'unknown',threadId:'thread',state:'unknown',text:'Test submission',error:'Response lost before the server could confirm the request. '+raw,attachments},
  {id:'short',threadId:'thread',state:'failed',text:'Test submission',error:'Network timeout',attachments:[]},
  {id:'tiny',threadId:'thread',state:'failed',text:'Test submission',error:'404',attachments:[]},
]
window.fixtureEvents=[]
createApp({render:()=>h('div',{class:'fixture',style:{width:params.get('pane')+'px',maxWidth:'100%',margin:'20px auto'}},[
  h(CoreSubmissionStatus,{submissions:rows,canEdit:true,busy:false,onRetry:id=>window.fixtureEvents.push(['retry',id]),onEdit:id=>window.fixtureEvents.push(['edit',id])})
])}).mount('#app')
`
const labels={
  'zh-CN':['正在发送','发送失败','接收结果待确认','确认接收结果','重新编辑','12 个附件'],
  'zh-TW':['正在傳送','傳送失敗','接收結果待確認','確認接收結果','重新編輯','12 個附件'],
  en:['Sending','Send failed','Receipt unconfirmed','Confirm receipt','Edit again','12 attachments'],
  ja:['送信中','送信失敗','受信結果の確認待ち','受信結果を確認','再編集','添付ファイル 12 件'],
}
test('submission recoverability follows pane width, not just the viewport',async()=>{
  const temp=await realpath(tmpdir()),root=await mkdtemp(join(temp,'sunday-submission-pane-'))
  let browser,server
  try {
    await writeFile(join(root,'index.html'),'<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"></head><body><div id="app"></div><script type="module" src="/main.js"></script></body></html>')
    await writeFile(join(root,'main.js'),fixture)
    // The real dialog uses only this Lucide icon; use the original icon file
    // without loading the entire package barrel in this isolated fixture.
    await writeFile(join(root,'icons.js'),`export {default as TriangleAlert} from ${JSON.stringify(normalizePath(join(iconsDir,'dist/esm/icons/triangle-alert.js')))};`)
    server=await createServer({root,configFile:false,plugins:[vue()],
      resolve:{alias:{'@':normalizePath(join(ui,'src')),'vue':normalizePath(join(vueDir,'dist/vue.runtime.esm-bundler.js')),'lucide-vue-next':normalizePath(join(root,'icons.js'))}},
      server:{host:'127.0.0.1',port:0,hmr:false,fs:{allow:[root,ui,dirname(vueDir),dirname(iconsDir)]}},
      optimizeDeps:{noDiscovery:true,include:[]},cacheDir:join(root,'.vite')})
    await server.listen()
    const addr=server.httpServer.address()
    browser=await chromium.launch({headless:true,executablePath:process.env.DESKTOP_TEXT_BROWSER})
    for(const theme of ['light','dark']) for(const [lang,tr] of Object.entries(labels))for(const [viewport,pane] of [[1280,320],[1280,420],[1280,800],[320,280]]){
      const scenario=`${theme}/${lang}/${viewport}/${pane}`
      const page=await browser.newPage({viewport:{width:viewport,height:720},reducedMotion:'reduce'})
      try {
        await page.goto(`http://127.0.0.1:${addr.port}/?theme=${theme}&lang=${lang}&pane=${pane}`)
        await page.locator('[data-submission-id="failed"]').waitFor()
        await page.evaluate(()=>document.fonts.ready)
        const m=await page.evaluate(()=>{
          const result={}
          const ctx=document.createElement('canvas').getContext('2d',{willReadFrequently:true});ctx.canvas.width=ctx.canvas.height=1
          function rgba(s){ctx.clearRect(0,0,1,1);ctx.fillStyle=s;ctx.fillRect(0,0,1,1);const a=ctx.getImageData(0,0,1,1).data;return [a[0],a[1],a[2],a[3]/255]}
          function composite(f,b){return [...f.slice(0,3).map((v,i)=>f[3]*v+(1-f[3])*b[i]),1]}
          function lum(a){const [r,g,b]=a.map(v=>{const s=v/255;return s<=.04045?s/12.92:((s+.055)/1.055)**2.4});return .2126*r+.7152*g+.0722*b}
          for(const row of document.querySelectorAll('.submission-status')){
            const box=row.getBoundingClientRect(),error=row.querySelector('.submission-status__error'),details=row.querySelector('.submission-status__error-details'),preview=row.querySelector('.submission-status__error-preview')
            const b=composite(rgba(getComputedStyle(row).backgroundColor),rgba(getComputedStyle(document.body).backgroundColor))
            const contrast=[...row.querySelectorAll('.submission-status__error-details, .submission-status__action, .submission-status__meta')].map(el=>{const L=[lum(composite(rgba(getComputedStyle(el).color),b)),lum(b)].sort((a,b)=>b-a);return (L[0]+.05)/(L[1]+.05)})
            const actions=[...row.querySelectorAll('button')].map(el=>{const r=el.getBoundingClientRect();return {inside:r.left>=box.left-1&&r.right<=box.right+1,hit:document.elementFromPoint(r.x+r.width/2,r.y+r.height/2)?.closest('button')===el}})
            result[row.dataset.submissionId]={height:row.offsetHeight,width:row.offsetWidth,overflow:row.scrollWidth-row.clientWidth,detailsVisible:!details||details.getBoundingClientRect().right<=error.getBoundingClientRect().right+1,previewWidth:preview?.offsetWidth||0,actions,contrast}
          }
          return result
        })
        for(const [id,r] of Object.entries(m)){
          assert.ok(r.width<=pane+1&&r.overflow<=1,`${scenario} ${id} overflow`)
          assert.ok(r.actions.every(a=>a.inside&&a.hit),`${scenario} ${id} action clipped`)
          assert.ok(r.detailsVisible,`${scenario} ${id} details clipped`)
          if(id!=='sending')assert.ok(r.previewWidth>=20,`${scenario} ${id} preview collapsed`)
          assert.ok(r.contrast.every(c=>c>=4.5),`${scenario} ${id} contrast ${r.contrast}`)
          if(pane===800)assert.ok(r.height<=35,`${scenario} ${id} wide row expanded: ${r.height}px`)
        }
        assert.equal(await page.locator('[data-submission-id="sending"] .submission-status__label').textContent(),tr[0])
        assert.equal(await page.locator('[data-submission-id="failed"] .submission-status__label').textContent(),tr[1])
        assert.equal(await page.locator('[data-submission-id="unknown"] .submission-status__label').textContent(),tr[2])
        assert.equal((await page.locator('[data-submission-retry="unknown"]').textContent()).trim(),tr[3])
        assert.equal((await page.locator('[data-submission-edit="failed"]').textContent()).trim(),tr[4])
        assert.equal(await page.locator('[data-submission-id="sending"] .submission-status__meta').textContent(),tr[5])
        if(pane===320){
          const details=page.locator('[data-submission-id="failed"] .submission-status__error')
          await page.keyboard.press('Tab')
          assert.ok(await details.evaluate(el=>document.activeElement===el&&getComputedStyle(el).outlineStyle==='solid'&&parseFloat(getComputedStyle(el).outlineOffset)<=0),scenario)
          await page.keyboard.press('Enter')
          const dialog=page.locator('dialog[open]')
          await dialog.waitFor()
          assert.equal(await dialog.locator('pre').textContent(),raw)
          await page.keyboard.press('Escape')
          await dialog.waitFor({state:'hidden'})
          assert.ok(await details.evaluate(el=>document.activeElement===el),`${scenario} focus not restored`)
          await page.keyboard.press('Tab')
          assert.ok(await page.locator('[data-submission-retry="failed"]').evaluate(el=>document.activeElement===el),scenario)
          await page.keyboard.press('Enter')
          await page.keyboard.press('Tab')
          await page.keyboard.press('Enter')
          await page.locator('[data-submission-retry="unknown"]').click()
          assert.deepEqual(await page.evaluate(()=>window.fixtureEvents),[['retry','failed'],['edit','failed'],['retry','unknown']],scenario)
        }
      }finally{await page.close()}
    }
  }finally{
    await browser?.close()
    await server?.close()
    if(dirname(resolve(root))===resolve(temp)&&basename(root).startsWith('sunday-submission-pane-'))await rm(root,{recursive:true,force:true})
  }
})
