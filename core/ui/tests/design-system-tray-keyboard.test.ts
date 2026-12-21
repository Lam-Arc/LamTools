// @vitest-environment node
import { expect, it } from 'vitest'
import { createServer } from 'vite'
import { chromium } from 'playwright'

it('opens sessions with the keyboard and returns focus with Escape', async () => {
  const server = await createServer({ configFile: 'vite.config.ts', server: { port: 0 } })
  await server.listen()
  const browser = await chromium.launch({ headless: true, executablePath: process.env.SUNDAY_TRAY_TEST_CHROMIUM })
  try {
    const page = await browser.newPage(); page.setDefaultTimeout(30000)
    await page.goto(server.resolvedUrls!.local[0] + 'design-system.html')
    await page.getByLabel('搜索组件').fill('TrayPanel')
    const row = page.getByRole('button', { name: /会话 2/ })
    await row.waitFor(); await row.focus()
    await page.keyboard.press('ArrowRight')
    const target = page.getByRole('button', { name: /代码审查/ })
    await target.waitFor()
    expect(await target.evaluate(el => el === document.activeElement)).toBe(true)
    await page.keyboard.press('Escape')
    expect(await row.evaluate(el => el === document.activeElement)).toBe(true)
    expect(await row.getAttribute('aria-expanded')).toBe('false')
  } finally { await browser.close(); await server.close() }
}, 120000)
