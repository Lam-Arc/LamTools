// @vitest-environment node
import { describe, expect, it } from 'vitest'
import { createServer } from 'vite'
import { chromium } from 'playwright'

// user:“直接渲染项目真实组件…交互测试”+(浏览器导航和外部打开仅作用于展厅内存)。
describe('split browser gallery', () => {
  // user:“而且无法进入全屏，不知道为什么？点一下就跳转然后刷新”+(校验全屏宿主占满真实视口，退出后回到已打开的网页)。
  it('shows the player fullscreen preview and restores the browser gallery on Escape', async () => {
    const server = await createServer({ configFile: 'vite.config.ts', server: { port: 0 } })
    await server.listen()
    try {
      const browser = await chromium.launch({ headless: true })
      try {
        const page = await browser.newPage({ viewport: { width: 1100, height: 720 } })
        await page.goto(server.resolvedUrls!.local[0] + 'design-system.html')
        await page.getByLabel('搜索组件').fill('CoreSplitBrowser')
        const address = page.getByRole('textbox', { name: '网页地址' })
        await address.fill('example.invalid')
        await address.press('Enter')
        await page.getByRole('button', { name: '模拟播放器全屏' }).click()
        const player = page.locator('body > .split-browser-host.is-player-fullscreen')
        await player.waitFor()
        expect(await player.boundingBox()).toEqual({ x: 0, y: 0, width: 1100, height: 720 })
        expect(await address.isVisible()).toBe(false)
        await page.keyboard.press('Escape')
        await player.waitFor({ state: 'detached' })
        expect(await address.inputValue()).toBe('https://example.invalid/')
        expect(await address.isVisible()).toBe(true)
      } finally { await browser.close() }
    } finally { await server.close() }
  }, 60000)

  it('validates and simulates navigation, external open and failure', async () => {
    const server = await createServer({ configFile: 'vite.config.ts', server: { port: 0 } }); await server.listen()
    const browser = await chromium.launch({ headless: true })
    try {
      const page = await browser.newPage({ viewport: { width: 1400, height: 1000 } }); page.setDefaultTimeout(10000)
      await page.goto(server.resolvedUrls!.local[0] + 'design-system.html')
      await page.getByLabel('搜索组件').fill('CoreSplitBrowser')
      const field = page.getByRole('textbox', { name: '网页地址' })
      await field.fill('javascript:alert(1)'); await field.press('Enter')
      expect(await page.getByRole('alert').innerText()).toContain('仅支持 HTTP 或 HTTPS')
      await field.fill('example.invalid'); await field.press('Enter')
      expect(await page.locator('.preview').innerText()).toContain('本地导航：https://example.invalid/')
      await page.getByRole('button', { name: '在默认浏览器打开' }).click()
      expect(await page.locator('.preview').innerText()).toContain('本地外部打开：https://example.invalid/')
      await page.getByLabel('模拟导航失败').check(); await field.fill('other.invalid'); await field.press('Enter')
      expect(await page.getByRole('alert').innerText()).toContain('示例导航失败')
    } finally { await browser.close(); await server.close() }
  }, 60000)
})
