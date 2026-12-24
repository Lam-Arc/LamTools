// user:“切到broswer后左侧栏会闪烁一下，修掉”+(实际点布局菜单，观察侧栏状态与动画；设备服务仅用内存样例。)
import { createServer } from 'vite'
import { chromium } from 'playwright'
import { readFileSync, mkdirSync, mkdtempSync, rmSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { tmpdir } from 'node:os'
import assert from 'node:assert/strict'

const cache = mkdtempSync(join(tmpdir(), 'sunday-desktop-cards-'))
const output = process.env.SUNDAY_UI_SHOTS
if (output) mkdirSync(output, { recursive: true })
const entry = `
import { createApp, h, ref, reactive } from 'vue'
import { overlayDepth } from '@/split/browserOverlays'
import { useWorkspace } from '@/workspace/useWorkspace'
import { Search } from 'lucide-vue-next'
import TitleBar from '@/components/TitleBar.vue'
import CoreWorkspaceTabDrawer from '@/components/CoreWorkspaceTabDrawer.vue'
import WorkspaceShell from '@/components/WorkspaceShell.vue'
import CoreContentRoot from '@/components/CoreContentRoot.vue'
import AppRail from '@/components/AppRail.vue'
import SessionSidebar from '@/components/SessionSidebar.vue'
import ContextMenuHost from '@/components/context-menu/ContextMenuHost.vue'
import DeviceConnectionCard from '@/components/DeviceConnectionCard.vue'
import RemoteConnectionPanel from '@/components/RemoteConnectionPanel.vue'
import OnboardingWizard from '@/components/OnboardingWizard.vue'
import { setUiLanguage } from '@/i18n'
import { DEFAULT_THEME, SUNDAY_LIGHT_THEME, themeToCSSVars } from '@/helpers/theme'
import '@/styles/variables.css'
import '@/styles/base.css'
import '@/styles/layout.css'
import '@/styles/workspace-v2.css'
import '@/styles/sunday-controls.css'
import '@/styles/raised-actions.css'

const shell = ref()
const state = reactive({ layout:'agent', update:true, picked:'', events:[], collapsed:false })
window.demo = state
window.drawerDepth=overlayDepth
const controller = { state,canSplit:()=>false, areas:ref([]), floats:ref([]), parkedFloats:ref([]) }
const theme = location.search.includes('light') ? SUNDAY_LIGHT_THEME : DEFAULT_THEME
Object.assign(document.body.style, { backgroundColor: theme.mainBackground })
const group = { id:'proj', name:'MyProject', sessions:[{ id:'s1', title:'新会话' }] }
const services = {
  async invoke(cmd, args) {
    state.events.push(cmd)
    if (cmd === 'p2p_status') return { running:false, serving:false, autoConnect:false, localDeviceName:'工作电脑' }
    if (cmd === 'p2p_devices') return { devices:[{ id:'phone', name:'Phone' }], revoked:[] }
    if (cmd === 'p2p_config_set') return args
    return {}
  }, copy:async()=>{}
}
createApp({setup(){
  const split=useWorkspace(ref('narrow'),undefined,undefined,{persist:false,singleColumn:()=>shell.value?.desktopSingleColumn===true})
  split.setBounds({x:0,y:0,width:1200,height:720})
  const aux=split.split('main','right')
  split.add('browser','','临时标签',aux)
  window.splitLayout=()=>{
    split.setBounds({x:0,y:0,width:window.innerWidth,height:680})
    return {areas:split.areas.value.length,side:split.areaVisible(aux),tabs:split.tabs.value.length,canSplit:split.canSplit(),width:split.geometry.value.areas.main.rect.width}
  }
},render(){
  if (location.search.includes('legacy')) return [
    h(DeviceConnectionCard,{name:'本机',status:'当前使用',kind:'mobile'}),
    h(DeviceConnectionCard,{name:'电脑',status:'已配对',kind:'computer'},{
      actions:()=>h('button',{class:'device-pill'},'文件传输'),
      more:()=>h('details',[h('summary','更多操作'),h('button','切换工作设备')])
    })
  ]
  if (location.search.includes('wizard')) return h(OnboardingWizard,{theme, firstRun:true, onSkip:()=>state.events.push('skip'), save:async()=>{}, saveLanguage:async l=>setUiLanguage(l)})
  if (location.search.includes('cards')) return h('main',{style:{...themeToCSSVars(theme), background:'var(--theme-main-background)',color:'var(--theme-main-text)',padding:'20px',minHeight:'100vh'}},[
    h(RemoteConnectionPanel,{platform:'desktop',services,desktopBento:true,hideTitle:true,openDeviceConnection:()=>{}})
  ])
  return [h(ContextMenuHost),h(WorkspaceShell,{
    ref:shell,theme,class:['workspace-shell--split',{'workspace-shell--main-replaced':state.layout==='browser'}], platform:'desktop',productName:'Sunday',compactChrome:true,hideAppRail:true,hideComposer:true,
    showSidebarHeader:false,showSidebarSearchAction:false,showSidebarPluginsAction:false,showSidebarSettingsAction:false,
    collapseLeftSidebar:state.collapsed, showRightPanel:false,storageKey:'sunday-test-sidebar',
  },{
    'window-controls':({singleColumn})=>h(TitleBar,{showInPreview:true},()=>singleColumn?null:h(CoreWorkspaceTabDrawer,{controller})),
    'root-entry':()=>h(CoreContentRoot,{controller,variant:'axis',selectLayout:to=>shell.value.switchWorkspaceLayout(state.layout,to,()=>{state.layout=to})}),
    'root-utilities':()=>h(AppRail,{utilitiesOnly:true,updateAvailable:state.update,onUpdate:()=>state.events.push('update'),onOpen:()=>state.events.push('account')}),
    primary:()=>h('div',{class:'core-project-primary-actions'},[h('div',{class:'core-sidebar-mode-row'},[
      h('span',{class:'core-sidebar-mode-spacer'}),h('button',{class:'core-sidebar-search-entry'},[h(Search,{size:15})])
    ]),h('div',{class:'core-project-primary-row'},[h('button',{class:'sidebar-create-project'},'＋  新建项目')])]),
    'sidebar-body':()=>h(SessionSidebar,{projectGroups:[group],activeSessionId:'s1',allowProjectNewSession:true,onSelectSession:id=>state.picked=id}),
    'main-content':()=>h('section',{class:'thread'},[
      h('div',{style:'width:64%;height:68px;align-self:end;background:#4e76bc;color:white;padding:14px;border-radius:24px;margin:24px'},'检查一下这份报告。'),
      h('p',{style:'padding:24px'},'已检查正文、图表和附录。')
    ])
  })]
}}).mount('#app')
`
const server = await createServer({
  configFile:'vite.config.core-app.ts',cacheDir:cache,logLevel:'error',
  optimizeDeps:{ entries:['src/components/WorkspaceShell.vue', 'src/components/RemoteConnectionPanel.vue','src/components/OnboardingWizard.vue'] },
  server:{host:'127.0.0.1',port:0,hmr:false,watch:null},
  plugins:[{
    name:'desktop-card-review',
    configureServer(s){s.middlewares.use((req,res,next)=>{
      if (!req.url.startsWith('/__review.html')) return next()
      res.setHeader('Content-Type','text/html; charset=utf-8')
      res.end('<!doctype html><meta charset=utf-8><div id="app"></div><script type=module src="/__review.js"></script>')
    })},
    resolveId(id){ if (id==='/__review.js') return id },
    load(id){ if(id==='/__review.js') return entry },
  }]
})
let browser
try {
  await server.listen()
  await server.transformRequest('/src/app/LamToolsApp.vue')
  const url=server.resolvedUrls.local[0]+'__review.html?'
  browser=await chromium.launch({headless:true})
  const page=await browser.newPage({viewport:{width:1152,height:720}})
  page.setDefaultTimeout(6500)
  const errors=[]
  const check=(v,k)=>{if (!v) errors.push(k)}
  const snap=async(name,clip)=>{if(output) await page.screenshot({path:join(output,name+'.png'),clip})}
  const optical = async (name, clip) => {
    if(!output || !process.env.SUNDAY_UI_OPTICAL) return
    for(const [key,style] of [
      ['shape','body * { -webkit-text-fill-color:transparent !important }'],
      ['heading','body :not(h1,h2,h3,h1 *,h2 *,h3 *,.content-root__label) { -webkit-text-fill-color:transparent !important } body :is(h1,h2,h3,h1 *,h2 *,h3 *,.content-root__label){-webkit-text-fill-color:currentColor !important}'],
      ['blur','html { filter:blur(10px) }'],
      ['gray','html { filter:grayscale(1) }']
    ]) {
      const node = await page.addStyleTag({content:style})
      await snap(name+'-'+key,clip)
      await node.evaluate(e=>e.remove())
    }
  }
  page.on('pageerror',e=>{console.error(e.message);errors.push(e.message)})
  page.on('console',msg=>{if(msg.type()==='error')console.error(msg.text().slice(0,150))})
  await page.goto(url+'wizard')
  const label=page.locator('.onboarding-language-label')
  check((await label.innerText()).includes('Language'),'Language caption')
  const direct=page.locator('[data-onboarding-direct]')
  check((await direct.innerText()).trim()==='稍后配置，直接开始','updated CTA')
  check(!await page.locator('.onboarding-direct-content > p').count(),'removed duplicate onboarding copy')
  const verifyCTA=async()=>{
    for(const width of [640,480,360]){
      await page.setViewportSize({width,height:710})
      const sizes = await page.evaluate(()=>[...document.querySelectorAll('.onboarding-direct,.onboarding-language,[data-onboarding-direct]')].map(e=>e.scrollWidth-e.clientWidth))
      check(sizes.every(diff=>diff<=1),'onboarding clipping '+width+' '+sizes)
      if(width!==480) await snap('onboarding-'+width+'-'+(await page.locator('html').getAttribute('lang')||'zh'))
    }
    await page.setViewportSize({width:1152,height:720})
  }
  await snap('onboarding')
  await optical('onboarding')
  await verifyCTA()
  await page.locator('.ui-select-trigger').first().click()
  await page.getByText('English',{exact:true}).last().click()
  check((await label.innerText()).trim()==='Interface language','no duplicate English label')
  await page.waitForTimeout(260)
  await verifyCTA()
  await direct.click()
  check(await page.evaluate(()=>demo.events.includes('skip')),'original skip action')
  await page.goto(url+'shell')
  const drawer=page.locator('.drawer-left')
  const toggle=page.locator('[data-project-sidebar-toggle]')
  await drawer.waitFor()
  check((await page.locator('[data-sidebar-recent-row]').innerText()).trim()==='新会话','recent title only')
  await page.locator('[data-sidebar-recent-select]').click()
  check(await page.evaluate(()=>demo.picked==='s1'),'session event')
  check(!readFileSync('src/app/LamToolsApp.vue','utf8').includes('remote-entry-compact'),'removed narrow-only button')
  const chrome = page.locator('[data-window-controls]')
  // user:“去掉窗口操作的胶囊吧，简单一些”+(三个独立透明按钮，保留原热区、悬停与键盘焦点。)
  const verifyControls=async()=>{
    const buttons=chrome.locator('[data-window-control]')
    check(await chrome.locator('[data-window-control-capsule],.window-control-capsule').count()===0,'no window capsule')
    check(await buttons.evaluateAll(nodes=>nodes.length===3 && nodes.every(el=>{
      const b=el.getBoundingClientRect()
      return el.parentElement.matches('[data-window-controls]') && b.width>=24 && b.height>=24 &&
        getComputedStyle(el).backgroundColor==='rgba(0, 0, 0, 0)' && el.contains(document.elementFromPoint(b.left+b.width/2,b.top+b.height/2))
    })),'independent controls')
    for(const b of await buttons.all()){
      await b.hover()
      await page.waitForTimeout(200)
      check(await b.evaluate(el=>getComputedStyle(el).backgroundColor!=='rgba(0, 0, 0, 0)'),'individual hover')
    }
    await page.mouse.move(0,160)
    await buttons.first().focus()
    await page.keyboard.press('Tab')
    check(await buttons.nth(1).evaluate(el=>document.activeElement===el && getComputedStyle(el).outlineStyle!=='none'),'keyboard feedback')
    await buttons.nth(1).evaluate(el=>el.blur())
    await page.waitForTimeout(200)
  }
  await verifyControls()
  check(await chrome.evaluate(e=>getComputedStyle(e).backgroundImage==='none' && getComputedStyle(e).backgroundColor==='rgba(0, 0, 0, 0)'),'plain titlebar background')
  check(await chrome.locator('[data-window-control]').count()===3 && await chrome.locator('[data-ws2-tab-drawer-trigger]').isVisible(),'system buttons and tabs')
  check(await page.locator('.session-seam').evaluate(e=>getComputedStyle(e).boxShadow!=='none'),'visible separator')
  await snap('footer-update',{x:0,y:610,width:260,height:110})
  await snap('titlebar',{x:0,y:0,width:1152,height:100})
  await page.locator('[data-rail-entry=account]').click()
  await page.locator('[data-rail-update]').click()
  check(await page.evaluate(()=>demo.events.join(',')==='account,update'),'utility events')
  check(await drawer.locator('footer [data-rail-entry=account], footer [data-rail-update]').count()===2,'footer actions')
  await page.evaluate(()=>{demo.update=false;window.animated=[];document.addEventListener('transitionstart',e=>{if(e.target.matches('.drawer-left'))animated.push(e.propertyName)}); const orig=Element.prototype.animate;Element.prototype.animate=function(...args){if(this.matches('.drawer-left'))animated.push('waapi');return orig.apply(this,args)}})
  await page.locator('[data-rail-update]').waitFor({state:'detached'})
  const centers=async()=>page.evaluate(()=>['[data-project-sidebar-toggle] svg','.content-root__label','.content-root__chevron','.core-sidebar-search-entry svg'].map(s=>{const b=document.querySelector(s).getBoundingClientRect();return b.top+b.height/2}))
  const mode=async(text)=>{
    await page.locator('[data-content-root]').click()
    await page.getByText(text,{exact:true}).last().click()
    await page.waitForFunction(t=>demo.layout===t,text.toLowerCase())
  }
  await snap('sidebar',{x:0,y:0,width:480,height:720})
  await optical('sidebar',{x:0,y:0,width:360,height:720})
  check(await page.locator('.content-root__label').evaluate(e=>parseFloat(getComputedStyle(e).fontSize)>=16),'mode font')
  for (const [name,scale] of [['Browser',1],['Agent',1.25]]){
    await page.evaluate(value=>document.body.style.zoom=value,scale)
    await mode(name)
    const ys=await centers()
    console.log(name,ys)
    check(Math.max(...ys)-Math.min(...ys)<=1,'aligned '+name)
    check(await page.evaluate(()=>animated.length===0),'unexpected sidebar animation '+name)
    check(await page.evaluate(()=>document.querySelector('[data-ws2-root-anchor]').getBoundingClientRect().right <= document.querySelector('.core-sidebar-search-entry').getBoundingClientRect().left),'mode and search separation '+name)
  }
  await page.evaluate(()=>document.body.style.zoom=1)
  await toggle.click()
  await page.waitForTimeout(580)
  check(await page.evaluate(()=>animated.filter(x=>x==='transform').length===1),'collapse transition')
  check(await drawer.getAttribute('aria-hidden')==='true','closed')
  check(await page.locator('[data-rail-entry=account]:visible').count()===1,'collapsed access')
  await page.evaluate(()=>animated.length=0)
  await mode('Browser')
  check(await page.evaluate(()=>animated.length===0),'already closed')
  await toggle.click()
  await page.setViewportSize({width:720,height:700})
  await page.waitForTimeout(360)
  check(await drawer.getAttribute('aria-hidden')==='true','narrow')
  // user:“窄屏下也不显示分屏”+(从已打开分屏、已有副屏标签开始，缩窄后不丢标签，拉宽可恢复。)
  await page.evaluate(()=>demo.update=true)
  await page.setViewportSize({width:641,height:680})
  await page.locator('[data-ws2-tab-drawer-trigger]').click()
  await page.locator('[data-ws2-tab-drawer]').waitFor()
  check(await page.evaluate(()=>drawerDepth()===1),'drawer registered')
  const wide=await page.evaluate(()=>splitLayout())
  check(wide.areas===2 && wide.side && wide.tabs>=2,'original split '+JSON.stringify(wide))
  for(const width of [640,480,360]){
    await page.setViewportSize({width,height:680})
    await page.waitForTimeout(150)
    if (width===360) await verifyControls()
    await snap('narrow-'+width,{x:0,y:0,width,height:88})
    check(await chrome.locator('button:visible').evaluateAll(bs=>bs.map(b=>b.dataset.windowControl).join(',')==='minimize,maximize,close'),'native controls only '+width)
    check(await page.locator('[data-ws2-root-anchor] button').count()===1 && await toggle.isVisible(),'only sidebar trigger '+width)
    check(await page.evaluate(()=>drawerDepth()===0),'overlays released')
    const single=await page.evaluate(()=>splitLayout())
    check(single.areas===1 && !single.side && single.width===width && !single.canSplit && single.tabs===wide.tabs,'single '+JSON.stringify(single))
    await toggle.click()
    check(await drawer.getAttribute('aria-hidden')==='false','narrow opened')
    check(await drawer.locator('footer [data-rail-entry=account]').isVisible() && await drawer.locator('[data-content-root]').isVisible(),'narrow utilities')
    check(await drawer.evaluate(el=>{
      const box=el.getBoundingClientRect(), backdrop=getComputedStyle(document.querySelector('[data-desktop-sidebar-backdrop]'))
      return box.left===0 && box.top===0 && box.width===innerWidth && box.height===innerHeight && backdrop.backdropFilter.includes('blur') && window.drawerDepth()===1
    }),'full glass drawer '+width)
    check(await page.evaluate(()=>[...document.querySelectorAll('[data-window-control], [data-project-sidebar-toggle], [data-content-root], .core-sidebar-search-entry, [data-rail-entry=account]')].every(el=>{
      const r=el.getBoundingClientRect()
      return el.contains(document.elementFromPoint(r.left+r.width/2,r.top+r.height/2))
    })),'controls reachable '+width)
    await snap('drawer-'+width,{x:0,y:0,width,height:680})
    await toggle.click()
    check(await page.evaluate(()=>drawerDepth()===0),'glass released')
    check(!await drawer.isVisible(),'no residual drawer '+width)
  }
  await toggle.click()
  await mode('Agent')
  check(await drawer.getAttribute('aria-hidden')==='true','close after mode select')
  await page.emulateMedia({reducedMotion:'reduce'})
  check(await drawer.evaluate(el=>getComputedStyle(el).transitionDuration==='0s'),'reduced motion')
  await page.setViewportSize({width:641,height:680})
  await page.locator('[data-ws2-tab-drawer-trigger]').waitFor()
  const restored=await page.evaluate(()=>splitLayout())
  check(restored.side && restored.areas===2 && restored.tabs===wide.tabs && restored.canSplit,'restore split')
  await page.setViewportSize({width:970,height:690})
  await page.goto(url+'shelllight')
  await page.locator('footer [data-rail-update]').waitFor()
  await snap('sidebar-light',{x:0,y:0,width:340,height:690})
  await verifyControls()
  await snap('titlebar-light',{x:0,y:0,width:970,height:90})
  check(await chrome.evaluate(e=>getComputedStyle(e).backgroundColor==='rgba(0, 0, 0, 0)'),'plain titlebar light')
  for(const suffix of ['','light']){
    await page.goto(url+'cards'+suffix)
    const cards=page.locator('[data-device-card]')
    await cards.nth(1).waitFor()
    const local=cards.first(),peer=cards.nth(1)
    await snap('devices'+suffix)
    if(!suffix) await optical('devices')
    check(await local.evaluate(e=>parseFloat(getComputedStyle(e).borderTopWidth)>0),'card boundary')
    await local.getByRole('button',{name:'本机更多操作'}).click()
    const pref=local.locator('[data-p2p-autoconnect]')
    check(await pref.isVisible(),'local options')
    if(await pref.isVisible()){
      await pref.click()
      await page.waitForFunction(()=>demo.events.includes('p2p_config_set'))
      check(await pref.isChecked(),'local setting saved')
      await snap('local-more'+suffix)
    }
    const pills=peer.locator('.connection-device__actions button')
    const n=await pills.count()
    // user:“本机主要功能是被连接，其他设备是访问/管理”+(未保存桌面凭证的手机只显示文件和管理)。
    check(n===2 && await peer.locator('[data-device-files]').count()===1,'file access and management for phone')
    check(await peer.locator('[data-device-invite],[data-open-local-invite],[data-device-desktop]').count()===0,'no proxy pass or unsupported phone desktop')
    if(n===2){
      await pills.last().click()
      check(await peer.locator('[data-device-revoke]').isVisible(),'remote options')
      await snap('peer-more'+suffix)
      await peer.locator('[data-device-revoke]').click()
      await page.locator('dialog[data-sunday-app-dialog][open] [data-sunday-dialog-cancel]').click()
      check(!await page.evaluate(()=>demo.events.includes('p2p_revoke')),'cancel preserved')
      await page.keyboard.press('Escape')
      check(await pills.last().evaluate(el=>document.activeElement===el),'focus returned')
      check(!await peer.locator('[data-device-revoke]').isVisible(),'remote menu closes')
    }
    await page.setViewportSize({width:360,height:700})
    await snap('devices-narrow'+suffix)
    check(await cards.evaluateAll(list=>list.every(e=>e.scrollWidth<=e.clientWidth+1 && Array.from(e.querySelectorAll('.device-pill')).every(el=>el.scrollWidth<=el.clientWidth+1))),'narrow card fit')
    await page.setViewportSize({width:970,height:690})
  }
  await page.goto(url+'legacy')
  const legacy = page.locator('[data-device-card]')
  await legacy.nth(1).waitFor()
  check(await legacy.first().locator('.connection-device__actions').count()===0,'empty legacy action')
  check(await legacy.locator('.device-pill--more').count()===0,'legacy no duplicate trigger')
  if(await legacy.locator('summary').count()) await legacy.locator('summary').click()
  check(await page.getByText('切换工作设备').isVisible(),'legacy more slot')
  assert.deepEqual(errors,[])
  console.log('PASS')
} finally {
  await browser?.close()
  await server.close()
  if (dirname(resolve(cache))===resolve(tmpdir())) rmSync(cache,{recursive:true,force:true})
}
