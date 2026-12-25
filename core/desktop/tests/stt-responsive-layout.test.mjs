import test from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { createRequire } from 'node:module'
import { chromium } from 'playwright'

const requireUi = createRequire(new URL('../../ui/package.json', import.meta.url))
const { parse, compileStyle } = requireUi('@vue/compiler-sfc')
const read = name => readFile(new URL(`../../ui/src/${name}`, import.meta.url), 'utf8')
const scope = html => html.replace(/<([a-z][a-z0-9-]*)(?=[\s/>])/g, '<$1 data-v-qa')
const icon = size => `<svg width="${size}" height="${size}" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8"/></svg>`

// Reproduce the settings template's layout, with deterministic native status
// instead of an actual download. CSS is compiled from the actual component.
function fixture(en, downloading) {
  const l = (zh, english) => en ? english : zh
  return scope(`<section class="stt-settings">
    <header class="stt-hero"><span class="stt-icon hero-icon">${icon(21)}</span><div class="stt-copy"><h2>${l('语音识别','Speech recognition')}</h2><p>${l('将语音转为草稿，不会自动发送。','Turn speech into a draft. Nothing is sent automatically.')}</p></div><span class="stt-local">${icon(13)}${l('本地运行','On-device')}</span></header>
    <section class="stt-section"><div class="stt-line shortcut-line"><span class="stt-icon">${icon(19)}</span><div class="stt-copy"><h3>${l('听写快捷键','Dictation shortcut')}</h3><p>${l('在 Sunday 聊天窗口按一次开始，再按一次结束。','Press once to start, and again to finish, in the Sunday chat window.')}</p></div><div class="stt-shortcut-controls"><div class="stt-keys recording"><kbd>Ctrl</kbd><kbd>Shift</kbd><kbd>Space</kbd></div><button class="stt-button">${l('正在录制','Recording shortcut')}</button><button class="stt-button stt-quiet">${l('关闭快捷键','Turn off shortcut')}</button><button class="stt-button stt-quiet">${icon(12)}${l('恢复默认','Reset to default')}</button></div></div></section>
    <section class="stt-section stt-models"><header class="stt-line"><span class="stt-icon">${icon(19)}</span><div class="stt-copy"><h3>${l('语音识别模块','Speech recognition module')}</h3><p>${l('支持中文、英文和中英混说。下载后可离线使用。','Recognizes Chinese, English, and mixed speech. Works offline after download.')}</p></div></header>
    <div class="stt-issue"><span>${l('暂时无法查询语音识别模块状态。','Could not check speech recognition module status.')}</span><button class="stt-button" id="retry">${l('重试','Retry')}</button></div>
    ${downloading ? `<div class="stt-download"><div><strong>${l('下载状态待刷新','Download status awaiting refresh')}</strong><span>37%</span></div><progress value="37" max="100"></progress><button class="stt-button stt-quiet" id="cancel" disabled>${l('取消下载','Cancel download')}</button></div>` : `<div class="stt-assets"><div class="stt-asset"><div class="stt-copy"><p>${l('旧版中文包已保留，请下载新版语音识别模块。','Your old Chinese pack is kept. Download the new speech recognition module to continue.')}</p></div><div class="stt-asset-actions"><button class="stt-button" id="download">${icon(13)}${l('下载语音识别模块','Download speech recognition module')}<span class="stt-secondary">1,200 MB</span></button></div></div></div>`}
    </section></section>`)
}

// Exercise the conditional fallback with a modern engine by dropping the
// unsupported query and enabling only its fallback. This is not old-WebView QA.
function legacy(css) {
  assert.match(css, /@supports not\s*\(container-type:\s*inline-size\)/)
  return css.replace(/@container\s*\([^{}]+\)\s*\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}/g, '')
    .replace(/container-type:\s*inline-size;/g, '')
    .replace(/@supports not\s*\(container-type:\s*inline-size\)/, '@media all')
}

test('STT settings fit their pane, retain control icons, and keep the download size visible', async () => {
  const filename = 'components/settings/SpeechRecognitionSettings.vue'
  const descriptor = parse(await read(filename), { filename }).descriptor
  const compiled = compileStyle({ source: descriptor.styles[0].content, filename, id: 'data-v-qa', scoped: true })
  assert.deepEqual(compiled.errors, [])
  const shared = (await Promise.all(['styles/variables.css','styles/base.css','styles/layout.css'].map(read))).join('\n')
  const browser = await chromium.launch({ headless: true, executablePath: process.env.DESKTOP_TEXT_BROWSER })
  try {
    for (const fallback of [false, true]) for (const en of [false, true]) for (const downloading of [false, true]) {
      for (const [view, pane] of fallback ? [[320,320],[1280,320]] : [[320,320],[1280,280],[900,320],[1280,800]]) {
        const page = await browser.newPage({ viewport: { width:view, height:900 }, reducedMotion:'reduce' })
        try {
          await page.setContent(`<!doctype html><style>${shared}\n${fallback ? legacy(compiled.code) : compiled.code}\nbody{margin:0}.fixture{width:${pane}px;max-width:100%;height:900px;margin-inline:auto;overflow:hidden}.settings-page,.settings-main{height:100%}.settings-main{overflow-y:auto}.settings-main .settings-content{width:100%;max-width:100%}</style><div class="fixture settings-surface--narrow"><div class="settings-page settings-page--no-nav"><main class="settings-main"><div class="settings-content">${fixture(en, downloading)}</div></main></div></div>`)
          const result = await page.evaluate(() => {
            const root = document.querySelector('.stt-settings'), r = root.getBoundingClientRect()
            const main = document.querySelector('.settings-main')
            const issue = [...root.querySelectorAll('.stt-hero,.stt-local,.stt-copy,.stt-button,.stt-asset-actions,.stt-download,progress')].flatMap(e => {
              const b = e.getBoundingClientRect(), p = e.parentElement.getBoundingClientRect()
              return b.left < r.left-1 || b.right > r.right+1 || b.right > p.right+1 || e.scrollWidth > e.clientWidth+2 ? [e.className || e.localName] : []
            })
            const badge = root.querySelector('.stt-local'), label = root.querySelector('.stt-hero .stt-copy'), download = root.querySelector('#download'), size = download?.querySelector('.stt-secondary')
            const icons = [...root.querySelectorAll('.stt-button svg,.stt-local svg')].map(e=>[e.getBoundingClientRect().width, Number(e.getAttribute('width'))])
            return { issue, icons, rootOverflow: root.scrollWidth-root.clientWidth, mainOverflow:main.scrollWidth-main.clientWidth,
              badgeBelow: badge.getBoundingClientRect().top >= label.getBoundingClientRect().bottom-1,
              sizeVisible: !size || (size.getBoundingClientRect().right <= download.getBoundingClientRect().right && size.scrollWidth <= size.clientWidth+1 && getComputedStyle(size).whiteSpace === 'nowrap') }
          })
          const scenario = `${fallback?'fallback':'modern'} ${en?'en':'zh'} ${downloading?'busy':'install'} ${view}/${pane}`
          assert.deepEqual(result.issue, [], scenario)
          assert.ok(result.rootOverflow <= 1 && result.mainOverflow <= 1, `${scenario}: horizontal overflow`)
          assert.ok(result.icons.every(([actual, expected]) => Math.abs(actual-expected)<1), `${scenario}: icon compressed`)
          assert.ok(result.sizeVisible, `${scenario}: size clipped`)
          if (!fallback) assert.equal(result.badgeBelow, pane < 400, scenario)
          for (const id of ['retry', downloading?'cancel':'download']) {
            const control = page.locator('#'+id)
            await control.scrollIntoViewIfNeeded()
            assert.ok(await control.evaluate(e=>{const b=e.getBoundingClientRect();return document.elementFromPoint(b.x+b.width/2,b.y+b.height/2)?.closest('button')===e}), `${scenario}: ${id} clipped`)
          }
        } finally { await page.close() }
      }
    }
  } finally { await browser.close() }
})
