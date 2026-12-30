// @vitest-environment node
import { mkdir } from 'node:fs/promises'
import { join } from 'node:path'
import { chromium } from 'playwright'
import { createServer } from 'vite'
import { expect, it } from 'vitest'

// user:“UI一起改”+(用生产组件的本地示例走一遍桌面首次配对；截图只使用展厅假码)。
it('lays out the actual desktop pairing component at normal and narrow widths', async () => {
  const server = await createServer({
    configFile: 'vite.config.design-system.ts',
    logLevel: 'error',
    server: { host: '127.0.0.1', port: 0, strictPort: true },
  })
  await server.listen()
  const browser = await chromium.launch()
  try {
    const folder = process.env.SUNDAY_PAIRING_QA_SCREENSHOTS
    if (folder) await mkdir(folder, { recursive: true })
    const base = server.resolvedUrls!.local[0]
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
    await page.route('**/*', route => new URL(route.request().url()).host === new URL(base).host ? route.continue() : route.abort())
    for (const width of [1440, 900]) {
      await page.setViewportSize({ width, height: width > 1000 ? 900 : 720 })
      await page.goto(base + 'design-system.html?q=AccountShell', { waitUntil: 'domcontentloaded', timeout: 75_000 })
      const fixture = page.locator('.account-preview')
      const surface = fixture.locator('.account-preview__surface')
      const panel = surface.locator('[data-desktop-pairing]')
      await panel.waitFor()
      await surface.evaluate((el, size) => {
        const panelWidth = size > 1000 ? 760 : 420
        el.setAttribute('style', `position:fixed;inset:20px auto auto 20px;width:min(calc(100vw - 40px),${panelWidth}px);height:min(calc(100vh - 40px),690px);z-index:900;background:var(--theme-main-solid,#1b1d23)`)
      }, width)
      expect(await panel.locator('[data-remote-ticket]').count()).toBe(0)
      expect(await panel.getByRole('button').count()).toBe(1)
      const generate = panel.getByRole('button', { name: '生成配对二维码' })
      await generate.focus()
      expect(await generate.evaluate(el => el === document.activeElement)).toBe(true)
      if (folder) await surface.screenshot({ path: join(folder, `${width}-idle.png`) })
      await generate.press('Enter')
      const qr = panel.locator('.pair-card__qr')
      await qr.waitFor()
      const box = await qr.boundingBox()
      expect(box?.width).toBeGreaterThanOrEqual(176)
      expect(box?.height).toBeGreaterThanOrEqual(176)
      expect(await surface.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true)
      expect(await panel.locator('[data-remote-ticket]').isVisible()).toBe(false)
      const copy = panel.getByRole('button', { name: '复制配对码', exact: true })
      expect(await copy.count()).toBe(1)
      expect(await copy.isVisible()).toBe(true)
      await copy.focus()
      await copy.press('Enter')
      await panel.getByRole('button', { name: '已复制', exact: true }).waitFor()
      expect(await panel.locator('[data-remote-ticket]').isVisible()).toBe(false)
      if (folder) await surface.screenshot({ path: join(folder, `${width}-scan-fixture.png`) })
      await fixture.getByLabel('生成二维码后模拟设备扫码').evaluate((el: HTMLInputElement) => el.click())
      await panel.getByRole('button', { name: '重新生成' }).click()
      const pending = panel.locator('[data-p2p-pending]')
      await pending.getByText('示例手机').waitFor()
      expect(await pending.getByText('设备标识 exampl…hone').isVisible()).toBe(true)
      expect(await qr.count()).toBe(0)
      expect(await panel.locator('[data-p2p-reissue]').count()).toBe(0)
      expect(await panel.locator('[data-p2p-copy]').count()).toBe(0)
      expect(await surface.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true)
      if (folder) await surface.screenshot({ path: join(folder, `${width}-confirm-fixture.png`) })
      await pending.getByRole('button', { name: '确认' }).click()
      await panel.getByText('已确认 示例手机，它会自动连接。').waitFor()
      expect(await pending.count()).toBe(0)
      expect(await surface.getByText('已配对设备').isVisible()).toBe(true)
      expect(await panel.getByRole('button', { name: '停止本次远程访问' }).isVisible()).toBe(true)
      if (folder) await surface.screenshot({ path: join(folder, `${width}-confirmed-fixture.png`) })
    }
  } finally {
    await browser.close()
    await server.close()
  }
}, 90_000)
