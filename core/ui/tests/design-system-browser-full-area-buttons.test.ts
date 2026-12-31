// @vitest-environment node
import { describe, expect, it } from 'vitest'
import { createServer } from 'vite'
import { chromium, type Locator } from 'playwright'

function buttonStyle(button: Locator) {
  return button.evaluate(el => {
    const style = getComputedStyle(el)
    return { background: style.backgroundColor, color: style.color, radius: style.borderRadius, padding: style.padding }
  })
}

describe('full-area buttons', () => {
  // user:“优化现有的，但是不加新功能”+(在排程列表与桌面表单间核对按钮样式、主题及导航。)
  it('preserves themed buttons between the schedule list and the new task form', async () => {
    const server = await createServer({ configFile: 'vite.config.ts', server: { port: 0 } })
    let browser
    try {
      await server.listen()
      browser = await chromium.launch({ headless: true, executablePath: process.env.LAMTOOLS_TEST_BROWSER })
      const page = await browser.newPage({ viewport: { width: 1280, height: 900 } })
      await page.goto(server.resolvedUrls!.local[0] + 'design-system.html')
      await page.getByLabel('搜索组件').fill('CoreArrangeManager')
      const view = page.locator('.arrange-view')
      const open = view.locator('.arrange-local-header .primary-button')
      const create = view.locator('.arrange-create-actions .primary-button')
      const backgrounds = new Set<string>()
      for (const theme of ['深色', '浅色']) {
        await page.getByLabel('预览主题').click()
        await page.getByRole('button', { name: theme, exact: true }).click()
        await page.emulateMedia({ reducedMotion: 'reduce' })
        const style = await buttonStyle(open)
        expect(style.radius).toBe('6px')
        expect(style.background).not.toBe(style.color)
        backgrounds.add(style.background)
        expect(await open.evaluate(el => getComputedStyle(el).transitionDuration)).toBe('0s')
        await open.click()
        expect(await view.locator('textarea').inputValue()).toBe('')
        expect(await buttonStyle(create)).toEqual(style)
        expect(await create.evaluate(el => getComputedStyle(el).transitionDuration)).toBe('0s')
        expect(await create.isDisabled()).toBe(true)
        await page.emulateMedia({ reducedMotion: 'no-preference' })
        await view.getByRole('button', { name: '返回', exact: true }).click()
        await view.locator('.template-card').first().click()
        expect(await view.locator('textarea').inputValue()).toContain('汇总昨天以来')
        await view.getByRole('button', { name: '返回', exact: true }).click()
        await view.locator('[data-arrange-empty]').waitFor()
      }
      expect(backgrounds.size).toBe(2)
    } finally { await browser?.close(); await server.close() }
  }, 60000)
})
