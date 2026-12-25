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
const label='Qwen3.5-35B-A3B-Heretic-Community-Q4_K_M-128K'
const first=label+' · Provider A',second=label+' · Provider B'
const fixture=`
import {createApp,h,ref} from 'vue'
import UiSelect from '@/components/UiSelect.vue'
import {SUNDAY_LIGHT_THEME,SUNDAY_DARK_THEME,themeToCSSVars} from '@/helpers/theme.ts'
import {setUiLanguage,t} from '@/i18n/index.ts'
import '@/styles/variables.css'
import '@/styles/base.css'
import '@/styles/layout.css'
import '@/styles/sunday-controls.css'
const params=new URLSearchParams(location.search),theme=params.get('theme')==='dark'?SUNDAY_DARK_THEME:SUNDAY_LIGHT_THEME
Object.entries(themeToCSSVars(theme)).forEach(([k,v])=>document.documentElement.style.setProperty(k,v))
setUiLanguage(params.get('lang'))
document.body.style.background=theme.mainStops[0].color;document.body.style.color=theme.mainText
const name=${JSON.stringify(label)}
const options=[
  {value:'',label:t('跟随默认模型')},{value:'first',label:name+' · Provider A'},
  {value:'second',label:name+' · Provider B'},
  {value:'third',label:'CommunityQuantizedVisionInstructionModel_35B_A3B_128K_Q4_K_M · Provider C'},
  {value:'disabled',label:'Unavailable · Provider D',disabled:true},
]
const selected=ref({ordinary:'second',disabled:'disabled',missing:'not-found',search:'second',directory:'second'})
window.fixtureEvents=[]
const picker=(id,props={})=>h('div',{id,style:{marginBottom:'12px'}},h(UiSelect,{
  modelValue:selected.value[id],options,ariaLabel:t('后台模型'),...props,
  'onUpdate:modelValue':value=>{window.fixtureEvents.push([id,value]);selected.value[id]=value}
}))
createApp({render:()=>h('div',{class:'fixture',style:{width:params.get('pane')+'px',maxWidth:'100%',margin:'16px auto'}},[
  picker('ordinary'),h('button',{id:'next',type:'button',style:{marginBottom:'12px'}},'Next control'),
  picker('disabled'),picker('missing'),picker('search',{searchPlaceholder:t('搜索')}),
  picker('directory',{searchPlaceholder:t('搜索'),directory:true}),
])}).mount('#app')
`

test('ordinary model pickers preserve full option identity and selected keyboard focus',async()=>{
  const temp=await realpath(tmpdir()),root=await mkdtemp(join(temp,'sunday-select-identity-'))
  let browser,server
  try{
    await writeFile(join(root,'index.html'),'<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"></head><body><div id="app"></div><script type="module" src="/main.js"></script></body></html>')
    await writeFile(join(root,'main.js'),fixture)
    await writeFile(join(root,'icons.js'),`export {default as Search} from ${JSON.stringify(normalizePath(join(iconsDir,'dist/esm/icons/search.js')))};`)
    server=await createServer({root,configFile:false,plugins:[vue()],
      resolve:{alias:{'@':normalizePath(join(ui,'src')),'vue':normalizePath(join(vueDir,'dist/vue.runtime.esm-bundler.js')),'lucide-vue-next':normalizePath(join(root,'icons.js'))}},
      server:{host:'127.0.0.1',port:0,hmr:false,fs:{allow:[root,ui,dirname(vueDir),dirname(iconsDir)]}},optimizeDeps:{noDiscovery:true,include:[]},cacheDir:join(root,'.vite')})
    await server.listen()
    const addr=server.httpServer.address()
    browser=await chromium.launch({headless:true,executablePath:process.env.DESKTOP_TEXT_BROWSER})
    for(const theme of ['light','dark'])for(const lang of ['zh-CN','zh-TW','en','ja'])for(const [viewport,pane] of [[320,280],[1280,320],[1280,800]]){
      const scenario=`${theme}/${lang}/${viewport}/${pane}`
      const page=await browser.newPage({viewport:{width:viewport,height:620},reducedMotion:'reduce'})
      try{
        await page.goto(`http://127.0.0.1:${addr.port}/?theme=${theme}&lang=${lang}&pane=${pane}`)
        await page.locator('#ordinary .ui-select-trigger').waitFor()
        await page.evaluate(()=>document.fonts.ready)
        const trigger=id=>page.locator('#'+id+' .ui-select-trigger')
        const menu=page.locator('.ui-select-menu:not([inert])')
        const options=()=>menu.locator('.ui-select-option')
        const focusText=()=>page.evaluate(()=>document.activeElement.textContent.trim())
        const open=async id=>{await trigger(id).focus();await page.keyboard.press('Enter');await menu.waitFor();await menu.locator('.ui-select-option').first().waitFor();await page.waitForFunction(()=>document.querySelector('.ui-select-menu:not([inert])')?.style.visibility==='visible')}
        const close=async id=>{await page.keyboard.press('Escape');await menu.waitFor({state:'hidden'});assert.ok(await trigger(id).evaluate(e=>document.activeElement===e),scenario)}
        await open('ordinary')
        assert.equal(await focusText(),second,scenario)
        assert.equal(await options().nth(2).getAttribute('aria-pressed'),'true')
        assert.equal(await options().nth(1).getAttribute('aria-pressed'),'false')
        assert.equal(await options().nth(4).isDisabled(),true)
        const m=await menu.evaluate(el=>{
          const b=el.getBoundingClientRect()
          return {inViewport:b.left>=0&&b.right<=innerWidth+1,rows:[...el.querySelectorAll('.ui-select-option')].map(e=>{const box=e.getBoundingClientRect(),range=document.createRange();range.selectNodeContents(e);return {height:box.height,visible:[...range.getClientRects()].every(t=>t.left>=box.left-1&&t.right<=box.right+1&&t.bottom<=box.bottom+1),overflow:e.scrollWidth-e.clientWidth}})}
        })
        assert.ok(m.inViewport&&m.rows.every(r=>r.visible&&r.overflow<=1),`${scenario} ${JSON.stringify(m)}`)
        assert.equal(m.rows[0].height,30,scenario)
        assert.equal(m.rows[4].height,30,scenario)
        if(pane===800)assert.ok(m.rows.every(r=>r.height===30),scenario)
        if(pane<800)assert.ok(m.rows[1].height>30&&m.rows[2].height>30,scenario)
        await page.keyboard.press('ArrowDown')
        assert.ok((await focusText()).includes('Provider C'),scenario)
        await page.keyboard.press('ArrowDown')
        assert.equal(await focusText(),await options().first().textContent(),scenario)
        await page.keyboard.press('ArrowUp')
        assert.ok((await focusText()).includes('Provider C'),scenario)
        await page.keyboard.press('Home')
        assert.equal(await focusText(),await options().first().textContent(),scenario)
        await page.keyboard.press('End')
        assert.ok((await focusText()).includes('Provider C'),scenario)
        await close('ordinary')
        assert.deepEqual(await page.evaluate(()=>window.fixtureEvents),[])
        await open('ordinary')
        await page.keyboard.press('Enter')
        await menu.waitFor({state:'hidden'})
        assert.deepEqual(await page.evaluate(()=>window.fixtureEvents),[['ordinary','second']],scenario)
        assert.ok(await trigger('ordinary').evaluate(e=>document.activeElement===e),scenario)
        await trigger('ordinary').click()
        await menu.waitFor()
        const target=options().nth(1)
        assert.ok(await target.evaluate(e=>{const r=e.getBoundingClientRect();return document.elementFromPoint(r.x+r.width/2,r.y+r.height/2)?.closest('button')===e}),scenario)
        await target.click()
        await menu.waitFor({state:'hidden'})
        assert.deepEqual(await page.evaluate(()=>window.fixtureEvents),[['ordinary','second'],['ordinary','first']],scenario)
        await open('ordinary')
        assert.equal(await focusText(),first,scenario)
        await page.keyboard.press('Tab')
        await menu.waitFor({state:'hidden'})
        assert.ok(await page.locator('#next').evaluate(e=>document.activeElement===e),scenario)
        for(const id of ['disabled','missing']){
          await open(id)
          assert.equal(await focusText(),await options().first().textContent(),scenario)
          await close(id)
        }
        await open('search')
        let search=menu.locator('input')
        assert.ok(await search.evaluate(e=>e===document.activeElement),scenario)
        await search.fill('no matching model')
        await menu.locator('[role="status"]').waitFor()
        assert.equal(await options().count(),0,scenario)
        await page.keyboard.press('Enter')
        assert.equal((await page.evaluate(()=>window.fixtureEvents)).length,2,scenario)
        await search.fill('second')
        assert.equal(await options().count(),1,scenario)
        await page.keyboard.press('ArrowDown')
        assert.equal(await focusText(),second,scenario)
        await page.keyboard.press('Enter')
        await menu.waitFor({state:'hidden'})
        await open('directory')
        search=menu.locator('input')
        assert.ok(await search.evaluate(e=>e===document.activeElement),scenario)
        assert.ok(await menu.locator('.ui-select-caption > span').first().evaluate(e=>getComputedStyle(e).whiteSpace==='nowrap'),scenario)
        assert.ok((await options().nth(2).getAttribute('title')).includes('Provider B'),scenario)
        assert.equal(await options().nth(2).getAttribute('aria-pressed'),'true')
        await search.fill('first')
        assert.equal(await options().count(),1,scenario)
        await page.keyboard.press('Enter')
        await menu.waitFor({state:'hidden'})
        assert.deepEqual((await page.evaluate(()=>window.fixtureEvents)).slice(2),[['search','second'],['directory','first']],scenario)
        assert.equal(await page.locator('select').count(),0,scenario)
      }finally{await page.close()}
    }
  }finally{
    await browser?.close()
    await server?.close()
    if(dirname(resolve(root))===resolve(temp)&&basename(root).startsWith('sunday-select-identity-'))await rm(root,{recursive:true,force:true})
  }
})
