import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { chromium } from 'playwright'
import { parse, compileStyle } from '@vue/compiler-sfc'
import ts from 'typescript'

const read = name => readFileSync(new URL(`../../ui/src/${name}`, import.meta.url), 'utf8').replace(/^\uFEFF/, '')
function scoped(filename,id) {
  return parse(read(filename),{filename}).descriptor.styles.map(s => {
    const result = compileStyle({source:s.content,filename,id:`data-v-${id}`,scoped:s.scoped})
    assert.deepEqual(result.errors,[])
    return result.code
  }).join('\n')
}
const mod = {exports:{}}
new Function('exports','module',ts.transpileModule(read('helpers/theme.ts'),{
  compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}
}).outputText)(mod.exports,mod)
const { SUNDAY_LIGHT_THEME, SUNDAY_DARK_THEME, themeToCSSVars } = mod.exports
const variants = [
  ['light', SUNDAY_LIGHT_THEME],
  ['dark', SUNDAY_DARK_THEME],
  ['custom-light',{...SUNDAY_LIGHT_THEME,controlStops:[{color:'#D6DCEA',position:0}],controlText:'#2E3138'}],
  ['custom-dark',{...SUNDAY_DARK_THEME,controlStops:[{color:'#35383F',position:0}],controlText:'#FBF7F0'}],
]
const icon = size => `<svg width="${size}" height="${size}" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor"><rect x="4" y="5" width="16" height="12" rx="2"/></svg>`
const row = (name,active,meta) => `<li class="device-item${active?' is-active':''}"><span class="device-item__icon">${icon(18)}</span><span class="device-item__body"><span class="device-item__name">${name}</span><span class="device-item__meta">${meta}</span></span>${active?'<span class="device-item__badge is-here">当前</span>':'<button class="device-item__action">切换</button>'}</li>`
const scope = html => html.replace(/<([a-z][a-z0-9-]*)(?=[\s/>])/g,'<$1 data-v-qa').replace(/<(span|svg)(?= data-v-qa class="sunday-status)/g,'<$1 data-v-status')
const markup = scope(`<section class="device-page" data-remote-connection>
  <header class="device-page__head"><div class="device-page__intro"><h2 class="device-page__title">设备连接</h2><p class="device-page__sub">选择在哪里工作：这台手机，或一台配对过的电脑。</p></div><button class="device-page__refresh">${icon(14)}刷新</button></header>
  <p class="device-page__error"><span class="sunday-status"><svg class="sunday-status-mark" data-sunday-state="error" style="--status-size:18px" viewBox="0 0 40 46" aria-hidden="true"><path d="M20 .4 39.8 17.6 20 36 .2 17.6Z"/></svg><span class="sunday-status__text">连接失败，请检查网络后重试。</span></span></p>
  <ul class="device-list">${row('本机',false,'这台手机 · 不需要连接')}${row('DESKTOP-MOKOU5C · Constant',true,'电脑 · 已配对 · 连接正常')}${row('DESKTOP-MOKOU5C · Dev',false,'电脑 · 已配对 · 未连接')}</ul>
  <div class="device-page__actions"><button class="device-page__button is-primary">${icon(16)}扫码连接电脑</button><button class="device-page__button">粘贴长码</button></div>
  <p class="device-list__empty">暂无已配对设备</p></section>`)

test('mobile connection picker preserves instance identity, text contrast, and actions',async()=>{
  const css = ['styles/variables.css','styles/base.css','styles/layout.css'].map(read).join('\n') + '\n' +
    scoped('components/RemoteConnectionPanel.vue','qa') + '\n' + scoped('components/SundayStatus.vue','status') + '\n' + scoped('components/SundayStatusMark.vue','status')
  const browser = await chromium.launch({headless:true,executablePath:process.env.DESKTOP_TEXT_BROWSER})
  try {
    for (const [name,theme] of variants) for (const width of [320,390]) {
      const scenario = `${name} ${width}`
      const vars = Object.entries(themeToCSSVars(theme)).map(([k,v])=>`${k}:${v}`).join(';')
      const override = name.startsWith('custom') && width===390 ? `--settings-control-solid:${theme.controlStops[0].color};--settings-control-text:${theme.controlText}` : ''
      const page=await browser.newPage({viewport:{width,height:740},reducedMotion:'reduce'})
      await page.setContent(`<!doctype html><style>${css}\n:root{${vars};--settings-main-text:${theme.mainText};--settings-main-background:${theme.mainStops[0].color};--text:${theme.mainText};${override}}body{background:var(--theme-main-solid);color:var(--theme-main-text);margin:0;padding:16px;box-sizing:border-box}main{width:100%;min-width:0}</style><main>${markup}</main>`)
      const m=await page.evaluate(()=>{
        // Compute actual resolved colors, accounting for tinted/translucent surfaces.
        const ctx=document.createElement('canvas').getContext('2d',{willReadFrequently:true})
        ctx.canvas.width=ctx.canvas.height=1
        function rgba(s){ctx.clearRect(0,0,1,1);ctx.fillStyle=s;ctx.fillRect(0,0,1,1);const a=ctx.getImageData(0,0,1,1).data;return [a[0],a[1],a[2],a[3]/255]}
        function composite(f,b){return f.slice(0,3).map((v,i)=>f[3]*v+(1-f[3])*b[i]).concat(1)}
        function bg(el){const chain=[];for(let n=el;n;n=n.parentElement)chain.unshift(n);return chain.reduce((b,n)=>composite(rgba(getComputedStyle(n).backgroundColor),b),[255,255,255,1])}
        function lum(c){const [r,g,b]=c.map(x=>{const s=x/255;return s<=.04045?s/12.92:((s+.055)/1.055)**2.4});return .2126*r+.7152*g+.0722*b}
        const selectors={activeBadge:'.device-item__badge.is-here',activeMeta:'.device-item.is-active .device-item__meta',inactiveMeta:'.device-item:not(.is-active) .device-item__meta',subtitle:'.device-page__sub',error:'.device-page__error .sunday-status__text',primary:'.device-page__button.is-primary',empty:'.device-list__empty'}
        const contrast={}
        for(const [key,selector] of Object.entries(selectors)){
          const el=document.querySelector(selector),st=getComputedStyle(el),b=bg(el),f=rgba(st.color)
          f[3]*=Number(st.opacity)
          const L=[lum(composite(f,b)),lum(b)].sort((a,b)=>b-a)
          contrast[key]=(L[0]+.05)/(L[1]+.05)
        }
        const names=[...document.querySelectorAll('.device-item__name')].slice(1).map(el=>{
          const range=document.createRange();range.selectNodeContents(el)
          const box=el.getBoundingClientRect()
          return {name:el.textContent,visible:getComputedStyle(el).whiteSpace==='normal'&&[...range.getClientRects()].every(r=>r.left>=box.left-1&&r.right<=box.right+1&&r.bottom<=box.bottom+1)}
        })
        const refresh=document.querySelector('.device-page__refresh'),text=[...refresh.childNodes].find(n=>n.nodeType===Node.TEXT_NODE&&n.textContent.trim())
        const range=document.createRange();range.selectNodeContents(text)
        const buttons=[...document.querySelectorAll('.device-page button')]
        return {contrast,names,refreshLines:range.getClientRects().length,overflow:document.documentElement.scrollWidth-innerWidth,buttons:buttons.every(e=>{const b=e.getBoundingClientRect();return document.elementFromPoint(b.x+b.width/2,b.y+b.height/2)?.closest('button')===e})}
      })
      for(const [key,ratio] of Object.entries(m.contrast))assert.ok(ratio>=4.5,`${scenario} ${key}: ${ratio.toFixed(2)}:1`)
      assert.deepEqual(m.names,[{name:'DESKTOP-MOKOU5C · Constant',visible:true},{name:'DESKTOP-MOKOU5C · Dev',visible:true}],scenario)
      assert.equal(m.refreshLines,1,scenario)
      assert.ok(m.overflow<=1&&m.buttons,scenario)
      await page.close()
    }
  }finally{await browser.close()}
})
