// @vitest-environment node
import { chromium } from 'playwright'
import { createServer } from 'vite'
import { expect, it } from 'vitest'

// user:“优化现有的，但是不加新功能”+(在真实主题上合成半透明提示色，并验证分屏下仍能点到每个编辑工具。)
it('keeps question hints legible and the document toolbar usable in narrow panes', async () => {
  const server = await createServer({ configFile: 'vite.config.ts', server: { host: '127.0.0.1', port: 0 } })
  let browser
  try {
    await server.listen()
    browser = await chromium.launch({ headless: true, executablePath: process.env.LAMTOOLS_TEST_BROWSER })
    const page = await browser.newPage({ viewport: { width: 1280, height: 900 } })
    await page.goto(server.resolvedUrls!.local[0] + 'design-system.html')
    const search = page.getByLabel('搜索组件')
    for (const theme of ['浅色', '深色']) {
      await page.getByLabel('预览主题').click()
      await page.getByRole('button', { name: theme, exact: true }).click()
      await search.fill('MessageView')
      const ratios = await page.locator('[data-question-group]').first().evaluate(card => {
        const canvas = document.createElement('canvas')
        const ctx = canvas.getContext('2d', { willReadFrequently: true })!
        function paint(color: string) {
          ctx.fillStyle = color
          ctx.fillRect(0, 0, 1, 1)
          return [...ctx.getImageData(0, 0, 1, 1).data].slice(0, 3).reduce((sum, value, i) => {
            const v = value / 255
            return sum + [0.2126, 0.7152, 0.0722][i] * (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)
          }, 0)
        }
        return ['.question-group__ghead span', '.question-group__ghead b', '.question-group__tag', '.question-group__link', '.question-group__entry'].map(selector => {
          const el = card.querySelector(selector)!
          paint(getComputedStyle(card).getPropertyValue('--theme-main-solid'))
          const bg = paint(getComputedStyle(el).backgroundColor)
          const fg = paint(getComputedStyle(el, el.tagName === 'TEXTAREA' ? '::placeholder' : null).color)
          return { selector, ratio: (Math.max(bg, fg) + 0.05) / (Math.min(bg, fg) + 0.05) }
        })
      })
      for (const { selector, ratio } of ratios) expect.soft(ratio, theme + selector).toBeGreaterThanOrEqual(4.5)
      await search.fill('PlanLibraryView')
      const plan = page.locator('.plan-library-view')
      await plan.locator('[data-library-entry]').first().click()
      await plan.getByRole('button', { name: '编辑', exact: true }).click()
      const toolbar = plan.getByRole('toolbar')
      for (const width of [388, 288]) {
        const dimensions = await toolbar.evaluate((bar, size) => {
          bar.style.width = size + 'px'
          const buttons = Array.from(bar.querySelectorAll('button'))
          const toggle = bar.querySelector('.doc-editor-preview-toggle')!
          const range = document.createRange()
          range.selectNodeContents(toggle.lastChild!)
          return { overflow: bar.scrollWidth - bar.clientWidth, lines: range.getClientRects().length,
            smallest: Math.min(...buttons.map(item => item.getBoundingClientRect().width)) }
        }, width)
        expect.soft(dimensions.overflow).toBe(0)
        expect.soft(dimensions.lines).toBe(1)
        expect.soft(dimensions.smallest).toBeGreaterThanOrEqual(28)
      }
      const preview = toolbar.locator('.doc-editor-preview-toggle')
      await preview.focus()
      await page.keyboard.press('Enter')
      expect(await preview.getAttribute('aria-pressed')).toBe('true')
      await preview.click()
      expect(await preview.getAttribute('aria-pressed')).toBe('false')
    }
  } finally {
    await browser?.close()
    await server.close()
  }
}, 60000)
