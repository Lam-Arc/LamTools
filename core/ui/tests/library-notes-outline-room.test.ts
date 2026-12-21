// @vitest-environment node
import { readFileSync } from 'node:fs'
import { chromium } from 'playwright'
import { expect, it } from 'vitest'

const readSource = (path: string) => readFileSync(new URL('../src/' + path, import.meta.url), 'utf8')

it('gives the Notes outline its own column at desktop and split widths', async () => {
  const component = readSource('components/LibraryNotesView.vue')
  const notesStyle = component.match(/<style scoped>([\s\S]+)<\/style>/)![1]
  const outlineClass = component.match(/<aside v-if="outlineVisible" class="([^"]+)"/)![1]
  expect(component).toContain("'wiki-view--with-toc': inspectorVisible")
  expect(component).toContain('inspectorVisible = computed(() => outlineVisible.value')
  const browser = await chromium.launch()
  try {
    const page = await browser.newPage()
    await page.setContent(`
      <style>${readSource('styles/variables.css')}${readSource('styles/library-reader.css')}${notesStyle}</style>
      <section class="library-notes" style="height: 600px">
        <div class="wiki-view notes-workspace">
          <aside class="wiki-rail">笔记列表</aside>
          <section class="wiki-main">
            <header class="wiki-main-head">笔记</header>
            <div class="wiki-scroll"><article class="wiki-article"><h1>正文</h1></article></div>
          </section>
        </div>
      </section>
    `)
    const workspace = page.locator('.notes-workspace')
    for (const width of [1330, 960, 620, 440]) {
      await workspace.evaluate((el, size) => {
        const container = el.parentElement!
        container.style.width = size + 'px'
        el.classList.toggle('notes-workspace--list-hidden', size <= 580)
        el.querySelector('aside')!.style.display = size <= 580 ? 'none' : ''
      }, width)
      const pane = page.locator('.wiki-scroll')
      const closed = (await pane.boundingBox())!
      await workspace.evaluate((el, className) => {
        const aside = document.createElement('aside')
        aside.className = className
        aside.textContent = '目录'
        el.classList.add('wiki-view--with-toc')
        el.append(aside)
      }, outlineClass)
      const opened = (await pane.boundingBox())!
      const right = (await workspace.locator('.wiki-toc').boundingBox())!
      expect(closed.width - opened.width, `room for the outline at ${width}px`).toBeGreaterThanOrEqual(right.width)
      expect(opened.x + opened.width, `the document edge at ${width}px`).toBeLessThanOrEqual(right.x)
      await workspace.evaluate(el => {
        el.classList.remove('wiki-view--with-toc')
        el.querySelector('.wiki-toc')!.remove()
      })
      expect((await pane.boundingBox())!.width).toBe(closed.width)
    }
  } finally {
    await browser.close()
  }
}, 25_000)
