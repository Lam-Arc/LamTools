// @vitest-environment node
import { mkdir } from 'node:fs/promises'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import { createServer } from 'vite'
import { chromium } from 'playwright'

// user:“确保视觉、功能和交互不退化”+(核对消息运行过程与历史展开状态)。
describe('message process browser', () => {
  // user:“字和行没对应上”+(工具说明、图标、状态与展开箭头在同一行，组件挂载与样式加载顺序不影响对齐)。
  it('aligns goal and command headers in chat and standalone previews', async () => {
    const server = await createServer({ configFile: 'vite.config.ts', server: { port: 0 } })
    await server.listen()
    try {
      const browser = await chromium.launch({ executablePath: process.env.LAMTOOLS_TEST_BROWSER })
      try {
        const page = await browser.newPage({ viewport: { width: 1280, height: 900 }, reducedMotion: 'reduce' })
        page.setDefaultTimeout(4000)
        await page.goto(server.resolvedUrls!.local[0] + 'design-system.html')
        await page.getByLabel('搜索组件').fill('MessageView')
        const sample = page.locator('[data-gallery-process]')
        await sample.locator('.process-summary').click()
        const groups = await sample.locator('.process-group-summary[aria-expanded="false"]').all()
        for (const group of groups.reverse()) await group.click()
        for (const inThread of [true, false]) {
          await sample.evaluate((element, inThread) => element.classList.toggle('thread', inThread), inThread)
          const rows = sample.locator('.tool-card-header')
          const goal = rows.filter({ hasText: '管理目标' })
          const command = rows.filter({ has: page.locator('.process-tool-flag') })
          for (const row of [goal, command]) {
            const columns = await row.evaluate(element => {
              const selectors = ['.process-card-state-icon', '.process-card-preview', '.process-tool-flag', '.process-card-chevron']
              const children = selectors.map(selector => element.querySelector(selector)).filter(child => child !== null)
              return children.map(child => {
                const { x, y, height } = child.getBoundingClientRect()
                return { x, y: y + height / 2 }
              })
            })
            expect(columns.length).toBe(row === command ? 4 : 3)
            expect(columns.map(column => column.x)).toEqual(columns.map(column => column.x).sort((left, right) => left - right))
            expect(Math.max(...columns.map(column => column.y)) - Math.min(...columns.map(column => column.y))).toBeLessThan(1)
          }
          const captures = process.env.LAMTOOLS_PROCESS_LAYOUT_CAPTURES
          if (inThread && captures) {
            await mkdir(captures, { recursive: true })
            for (const [name, declarations] of [
              ['01-no-text', '[data-gallery-process] :is(.process-card-preview, .process-tool-flag-text) { visibility: hidden; }'],
              ['02-primary-text', '[data-gallery-process] .process-tool-flag-text { visibility: hidden; }'],
              ['03-blurred', '[data-gallery-process] { filter: blur(4px); }'],
              ['04-grayscale', '[data-gallery-process] { filter: grayscale(1); }'],
              ['05-original', ''],
            ]) {
              const style = declarations ? await page.addStyleTag({ content: declarations }) : null
              await sample.screenshot({ path: join(captures, `${name}.png`), animations: 'disabled' })
              // user:“优化现有的，但是不加新功能”+(通过父节点移除临时样式，兼容浏览器返回的普通节点。)
              await style?.evaluate(element => { element.parentNode?.removeChild(element) })
            }
          }
        }
      } finally { await browser.close() }
    } finally { await server.close() }
  }, 60000)

  it('expands completed process and shows the running variant in both themes', async () => {
    const server = await createServer({ configFile: 'vite.config.ts', server: { port: 0 } }); await server.listen()
    const browser = await chromium.launch({ headless: true })
    try {
      const page = await browser.newPage({ viewport: { width: 1280, height: 900 } })
      await page.goto(server.resolvedUrls!.local[0] + 'design-system.html')
      await page.getByLabel('搜索组件').fill('MessageView')
      for (const theme of ['深色', '浅色']) {
        await page.getByLabel('预览主题').click(); await page.getByRole('button', { name: theme, exact: true }).click()
        const sample = page.locator('[data-gallery-process]'); const toggle = sample.locator('.process-summary')
        await toggle.waitFor(); expect(await toggle.getAttribute('aria-expanded')).toBe('false')
        await toggle.click(); expect(await toggle.getAttribute('aria-expanded')).toBe('true')
        expect(await sample.locator('.process-stream').count()).toBe(1)
        await page.locator('[data-message-live]').check()
        expect(await sample.locator('.process-stream--live').count()).toBe(1)
        await page.locator('[data-message-live]').uncheck(); await toggle.click()
      }
    } finally { await browser.close(); await server.close() }
  }, 60000)
})
