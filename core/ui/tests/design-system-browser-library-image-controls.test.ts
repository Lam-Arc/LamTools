// @vitest-environment node
import { expect, it } from 'vitest'
import { createServer } from 'vite'
import { chromium } from 'playwright'

it('keeps fullscreen close below the desktop controls and gives fit and fullscreen distinct icons', async () => {
  const server = await createServer({ configFile: 'vite.config.ts', server: { port: 0 } })
  await server.listen()
  const browser = await chromium.launch()
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
    await page.route('**/api/core/library/raw?*', route => route.fulfill({
      contentType: 'image/svg+xml',
      body: '<svg xmlns="http://www.w3.org/2000/svg" width="500" height="700"><rect width="500" height="700" fill="gray"/></svg>',
    }))
    await page.goto(server.resolvedUrls!.local[0] + 'design-system.html')
    await page.getByLabel('搜索组件').fill('LibraryHomeView')
    const library = page.locator('[data-ui-id="library.root"]')
    await library.locator('..').evaluate(el => {
      el.setAttribute('style', 'position:fixed;inset:20px auto auto 20px;width:1040px;height:760px;z-index:99999')
    })
    await page.addStyleTag({ content: ':root { --window-corner-height: 48px; --titlebar-offset: 40px }' })
    await library.getByRole('tab', { name: '本机文件', exact: true }).click()
    await library.getByRole('button', { name: '直接输入路径' }).click()
    const address = library.getByRole('textbox', { name: '直接输入路径' })
    await address.fill('C:\\示例')
    await address.press('Enter')
    await library.locator('[data-path$="无法读取的图片.png"]').click()
    const tools = library.locator('.lf-image-tools')
    await tools.getByRole('button', { name: '放大' }).click()
    const fit = tools.getByRole('button', { name: '适屏' })
    const fullscreen = tools.getByRole('button', { name: '全屏' })
    await fit.click()
    expect(await tools.textContent()).toContain('100%')
    expect(await fit.locator('svg.lucide-image').count()).toBe(1)
    expect(await fullscreen.locator('svg.lucide-expand').count()).toBe(1)
    await fullscreen.click()
    const dialog = library.getByRole('dialog', { name: '图片全屏' })
    const close = dialog.getByRole('button', { name: '关闭全屏' })
    expect((await dialog.boundingBox())!.y).toBeGreaterThanOrEqual(48)
    expect((await close.boundingBox())!.height).toBeGreaterThanOrEqual(34)
    expect(await close.locator('svg.lucide-x').isVisible()).toBe(true)
    expect(await close.evaluate(el => {
      const box = el.getBoundingClientRect()
      return el.contains(document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2))
    })).toBe(true)
    await close.click()
    expect(await dialog.count()).toBe(0)
    expect(await tools.isVisible()).toBe(true)
  } finally {
    await browser.close()
    await server.close()
  }
}, 40_000)
