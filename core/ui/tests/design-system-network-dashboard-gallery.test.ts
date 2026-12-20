// @vitest-environment node
import { expect, it } from 'vitest'
import { createServer } from 'vite'
import { chromium } from 'playwright'

// user:“直接渲染项目真实组件…交互测试”+(加速与网站检查只在内存中模拟)。
it('exercises acceleration, download routing and navigation in isolation', async () => {
  const server = await createServer({ configFile: 'vite.config.ts', server: { port: 0 } }); await server.listen()
  const browser = await chromium.launch({ headless: true })
  try {
    const page = await browser.newPage({ viewport: { width: 1400, height: 1000 } }); page.setDefaultTimeout(10000)
    await page.goto(server.resolvedUrls!.local[0] + 'design-system.html')
    await page.getByLabel('搜索组件').fill('NetworkDashboard')
    await page.locator('[data-acceleration]').click()
    expect(await page.locator('[data-acceleration] input').isChecked()).toBe(true)
    expect(await page.locator('.nx-accel-control').innerText()).toContain('已开启')
    expect(await page.locator('.nx-accel-control').innerText()).toContain('指定直连或代理的任务保持原选择')
    await page.getByRole('button', { name: '管理代理' }).click()
    expect(await page.locator('.preview').innerText()).toContain('本地导航：proxy')
    await page.getByLabel('模拟处理中').check()
    expect(await page.locator('[data-acceleration] input').isDisabled()).toBe(true)
    expect(await page.locator('[data-source-path="core/src/lamtools_core/plugins/bundled/network-exploration/ui/src/DashboardView.vue"]').count()).toBe(1)
  } finally { await browser.close(); await server.close() }
}, 120000)
