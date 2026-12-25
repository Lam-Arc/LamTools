import test from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { chromium } from 'playwright'

const read = async name => (await readFile(new URL(`../../ui/src/${name}`, import.meta.url), 'utf8')).replace(/^\uFEFF/, '')
const scoped = async name => (await read(`components/${name}.vue`)).match(/<style scoped>([\s\S]*?)<\/style>/)[1]
const mark=(size=18,kind='error')=>`<svg class="sunday-status-mark" style="--status-size:${size}px" viewBox="0 0 40 46" data-sunday-state="${kind}" aria-hidden="true"><path d="M20 .4 39.8 17.6 20 36 .2 17.6Z"/><path d="M.25 19.45 19.34 37.2 19.34 45.6 3.56 29.15Z"/><path d="M39.75 19.45 20.66 37.2 20.66 45.6 36.44 29.15Z"/></svg>`
const status=(id,text,stacked=false,kind='error')=>`<span id="${id}" class="sunday-status${stacked?' sunday-status--stacked':''}">${mark(stacked?40:18,kind)}<span class="sunday-status__text">${text}</span></span>`
const text='Unable to connect. Check your local model and configuration, then retry. 无法连接至模型服务，请重新加载配置。'
const html=`<main><div class="sample">${status('single','Ready')}${status('wrapped',text)}${status('stacked','No records',true,'empty')}${status('loading','Loading',false,'loading')}</div><div class="sample"><p id="page-single" class="sunday-page-status">${mark()}<span>Ready</span></p><p id="page-multi" class="sunday-page-status">${mark()}<span>${text}</span></p><div class="sunday-page-status">${status('action',text)}<button style="flex:none;min-height:30px" type="button">Retry</button></div></div><div class="ui-select-menu sample" style="position:relative"><button id="selected" class="ui-select-option active">Selected</button><button class="ui-select-option" disabled>Unavailable</button><button id="other" class="ui-select-option">Other</button></div><div class="ui-select-menu ui-select-menu--directory sample" style="position:relative"><button id="directory" class="ui-select-option">Directory</button></div></main>`
function contrast(a,b){const lum=str=>{const v=str.match(/\d+(?:\.\d+)?/g).slice(0,3).map(Number).map(c=>{const x=c/255;return x<=.04045?x/12.92:((x+.055)/1.055)**2.4});return .2126*v[0]+.7152*v[1]+.0722*v[2]};const [light,dark]=[lum(a),lum(b)].sort((a,b)=>b-a);return (light+.05)/(dark+.05)}

test('status mark first-line layout and keyboard-only dropdown focus remain consistent',async()=>{
  const css=(await Promise.all(['styles/variables.css','styles/base.css','styles/page-surfaces.css','styles/ui-select.css'].map(read))).join('\n')+'\n'+(await scoped('SundayStatus'))+'\n'+(await scoped('SundayStatusMark'))
  const browser=await chromium.launch({headless:true,executablePath:process.env.DESKTOP_TEXT_BROWSER})
  try{
    for(const [surface,ink] of [['#F7F4EE','#2E3138'],['#282B31','#FBF7F0']])for(const width of [390,900]){
      const page=await browser.newPage({viewport:{width,height:900},reducedMotion:'no-preference'})
      await page.setContent(`<!doctype html><style>${css}\n:root{--theme-main-text:${ink};--theme-main-solid:${surface};--theme-main-background:${surface};--theme-control-solid:${surface};--theme-control-background:${surface};--theme-control-text:${ink};--text:${ink}}body{background:${surface};color:${ink};padding:16px;font-size:13px}.sample{width:min(260px,100%);box-sizing:border-box;margin-bottom:20px}.sample>.sunday-status,.sample>.sunday-page-status{margin-bottom:12px}</style>${html}`)
      const m=await page.evaluate(()=>{const get=id=>{const row=document.getElementById(id),i=row.querySelector('svg').getBoundingClientRect(),text=row.querySelector('span'),t=text.getBoundingClientRect(),lh=parseFloat(getComputedStyle(text).lineHeight);return{lines:t.height/lh,delta:i.y+i.height/2-(t.y+lh/2),height:i.height}};const stacked=document.getElementById('stacked'),s=stacked.querySelector('svg').getBoundingClientRect(),t=stacked.querySelector('span').getBoundingClientRect();return{single:get('single'),wrapped:get('wrapped'),pageSingle:get('page-single'),pageMulti:get('page-multi'),action:get('action'),stacked:{height:s.height,delta:s.x+s.width/2-(t.x+t.width/2),vertical:s.bottom<t.top},animation:[...document.querySelectorAll('#loading path')].map(p=>({name:getComputedStyle(p).animationName,delay:getComputedStyle(p).animationDelay})),overflow:document.documentElement.scrollWidth>innerWidth}})
      assert.equal(m.overflow,false);assert.ok(m.wrapped.lines>=2&&m.pageMulti.lines>=2&&m.action.lines>=2)
      for(const key of ['single','wrapped','pageSingle','pageMulti','action']){assert.equal(m[key].height,18);assert.ok(Math.abs(m[key].delta)<.5,`${key} mark ${m[key].delta}px off first line`)}
      assert.equal(m.stacked.height,40);assert.ok(m.stacked.vertical&&Math.abs(m.stacked.delta)<.5)
      assert.deepEqual(m.animation.map(a=>a.name),['sunday-relay','sunday-relay','sunday-relay']);assert.equal(new Set(m.animation.map(a=>a.delay)).size,3)
      await page.emulateMedia({reducedMotion:'reduce'});assert.deepEqual(await page.locator('#loading path').evaluateAll(paths=>paths.map(p=>getComputedStyle(p).animationName)),['none','none','none'])
      const focus=id=>page.locator('#'+id).evaluate(el=>{const st=getComputedStyle(el);return{outline:st.outlineStyle,width:st.outlineWidth,color:st.outlineColor,offset:st.outlineOffset,focused:document.activeElement===el}})
      await page.locator('#selected').click();assert.equal((await focus('selected')).outline,'none')
      await page.keyboard.press('Shift+Tab');await page.keyboard.press('Tab')
      const selected=await focus('selected');assert.ok(selected.focused);assert.equal(selected.outline,'solid');assert.equal(selected.width,'2px');assert.equal(selected.offset,'-2px')
      const background=await page.locator('.ui-select-menu').first().evaluate(el=>getComputedStyle(el).backgroundColor);assert.ok(contrast(selected.color,background)>=3)
      await page.keyboard.press('Tab');assert.ok((await focus('other')).focused);assert.equal((await focus('other')).outline,'solid')
      await page.keyboard.press('Tab');const dir=await focus('directory');assert.ok(dir.focused);assert.equal(dir.width,'1px')
      await page.close()
    }
  }finally{await browser.close()}
})
