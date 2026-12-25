import test from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { chromium } from 'playwright'

const readStyle = async name => (await readFile(new URL(`../../ui/src/styles/${name}`, import.meta.url), 'utf8')).replace(/^\uFEFF/, '')
const variants = [
  { backdrop:'#D2D8E6', surface:'#FDFBF7', ink:'#2E3138' },
  { backdrop:'#3A3B3F', surface:'#1B1D22', ink:'#FBF7F0' },
  { backdrop:'#40312B', surface:'#231C17', ink:'#F3E6D5' },
]
const markup = `<main style="background:var(--theme-main-solid);color:var(--theme-main-text);padding:16px;max-width:100%;box-sizing:border-box">
  <div style="box-shadow:var(--shadow-xs);width:100px;height:24px">Small</div>
  <button style="box-shadow:var(--shadow-sm)">Control</button>
  <div class="ui-select-menu" style="position:relative;width:100%;max-width:280px;box-sizing:border-box"><button class="ui-select-option">Model</button></div>
  <div class="dialog" style="box-shadow:var(--shadow-lg);width:min(280px,100%);height:90px;box-sizing:border-box">Dialog</div>
  <div class="alias" style="box-shadow:var(--shadow);width:100px">Legacy</div></main>`

// CSSOM serializes both color(... / alpha) and rgba(...,alpha), so split only
// top-level commas; otherwise a color channel would be counted as a layer.
function luminance(rgb) {
  const [r,g,b]=rgb.match(/\d+(?:\.\d+)?/g).slice(0,3).map(Number).map(c=>{
    const v=c/255
    return v<=.04045?v/12.92:((v+.055)/1.055)**2.4
  })
  return .2126*r+.7152*g+.0722*b
}
function shadowLayers(value) {
  let depth=0, start=0, result=[]
  for(let i=0;i<value.length;i++) {
    if(value[i]==='(')depth++
    else if(value[i]===')')depth--
    else if(value[i]===','&&depth===0){result.push(value.slice(start,i).trim()); start=i+1}
  }
  result.push(value.slice(start).trim())
  return result.map(layer=>{
    const match=layer.match(/^(.*?)(-?\d+(?:\.\d+)?)px\s+(-?\d+(?:\.\d+)?)px\s+(-?\d+(?:\.\d+)?)px(?:\s+(-?\d+(?:\.\d+)?)px)?$/)
    assert.ok(match,`Unexpected computed shadow: ${layer}`)
    return {color:match[1].trim(), x:Number(match[2]), y:Number(match[3]), blur:Number(match[4])}
  })
}

test('shared elevation uses subdued ambient/contact layers and theme tint without changing layout', async()=>{
  const css = await readStyle('variables.css')
  const selectCSS = await readStyle('ui-select.css')
  const browser=await chromium.launch({headless:true,executablePath:process.env.DESKTOP_TEXT_BROWSER})
  const tints=[]
  try{
    for(const {backdrop,surface,ink} of variants){
      for(const width of [390,900]){
        const page=await browser.newPage({viewport:{width,height:700},reducedMotion:'reduce'})
        await page.setContent(`<!doctype html><style>${css}\n${selectCSS}\n:root{--theme-backdrop-solid:${backdrop};--theme-main-solid:${surface};--theme-main-text:${ink};--theme-control-solid:${surface};--theme-control-background:${surface};--theme-control-text:${ink}} body {margin:0}</style>${markup}`)
        const computed=await page.evaluate(()=>({
          shadows:[...document.querySelector('main').children].map(el=>getComputedStyle(el).boxShadow),
          overflow:document.documentElement.scrollWidth>window.innerWidth,
          ink:getComputedStyle(document.querySelector('main')).color,
          surface:getComputedStyle(document.querySelector('main')).backgroundColor,
        }))
        assert.equal(computed.overflow,false)
        const colors=[luminance(computed.ink),luminance(computed.surface)].sort((a,b)=>b-a)
        assert.ok((colors[0]+.05)/(colors[1]+.05)>=4.5,'fixture body text contrast must remain legible')
        const shadows=computed.shadows.map(shadowLayers)
        assert.equal(computed.shadows[3],computed.shadows[4],'legacy alias must match lg')
        for(const [ambient,contact,...rest] of shadows){
          assert.equal(rest.length,0)
          assert.ok(ambient && contact)
          assert.equal(ambient.x,0);assert.equal(contact.x,0)
          assert.ok(ambient.y>contact.y && contact.y>0 && ambient.blur>contact.blur)
        }
        assert.ok(shadows[0][0].blur<shadows[1][0].blur && shadows[1][0].blur<shadows[2][0].blur && shadows[2][0].blur<shadows[3][0].blur)
        if(width===900)tints.push(shadows[2][0].color)
        await page.close()
      }
    }
    assert.equal(new Set(tints).size,variants.length,'theme shadows must not all be the same black')
    // Browser keeps the base recipe if color-mix support is absent; verify it
    // directly with the conditional enhancement removed, not a UA spoof.
    const fallback=css.split('@supports (color: color-mix(in srgb, black, transparent))')[0]
    const page=await browser.newPage()
    await page.setContent(`<!doctype html><style>${fallback}\n${selectCSS}</style>${markup}`)
    const computed=await page.evaluate(()=>[...document.querySelector('main').children].map(el=>getComputedStyle(el).boxShadow))
    assert.ok(computed.every(value=>shadowLayers(value).length===2))
    await page.close()
  }finally{await browser.close()}
})

