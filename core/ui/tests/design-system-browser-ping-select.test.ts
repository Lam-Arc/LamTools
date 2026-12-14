// @vitest-environment node
import { describe, expect, it } from 'vitest'
import { createServer } from 'vite'
import { chromium } from 'playwright'

async function fixtureServer() {
  const server = await createServer({ configFile: 'vite.config.ts', server: { port: 0 } })
  server.middlewares.use('/local-ping-contract', (_request, response) => {
    response.setHeader('Content-Type', 'text/html; charset=utf-8')
    response.end('<!doctype html><meta charset="utf-8"><title>Desktop settings fixture</title>')
  })
  await server.listen()
  return server
}
describe('Ping shared select rendering', () => {
  it('uses the shared menu inside the single live desktop settings surface', async () => {
    const server = await fixtureServer()
    const browser = await chromium.launch({ headless: true })
    try {
      const page = await browser.newPage({ viewport: { width: 1400, height: 1000 }, reducedMotion: 'reduce' })
      page.setDefaultTimeout(5000)
      await page.goto(server.resolvedUrls!.local[0] + 'local-ping-contract')
      await page.addScriptTag({ type: 'module', url: server.resolvedUrls!.local[0] + 'tests/fixtures/design-system/ping.ts' })
      const editor = page.locator('#ping-fixture')
      const menu = editor.getByRole('button', { name: '真实遮挡模式' })
      await menu.click()
      await page.locator('.ui-select-menu .ui-select-option').getByText('压到窗口之下（整层被挡）', { exact: true }).click()
      expect(await menu.innerText()).toContain('压到窗口之下')
      expect(await editor.getByText('Ping 环', { exact: true }).count()).toBe(1)
      expect(await editor.getByText('Ping 工作台', { exact: true }).count()).toBe(0)
    } finally { await browser.close(); await server.close() }
  }, 30000)
  it('keeps the standalone capture editor full-screen', async () => {
    const server = await fixtureServer()
    const browser = await chromium.launch({ headless: true })
    try {
      const page = await browser.newPage({ viewport: { width: 1000, height: 700 } })
      await page.goto(server.resolvedUrls!.local[0] + 'local-ping-contract')
      await page.addScriptTag({ type: 'module', url: server.resolvedUrls!.local[0] + 'tests/fixtures/design-system/capture.ts' })
      const box = await page.locator('#capture-fixture .capture').boundingBox()
      expect(box).toMatchObject({ x: 0, y: 0, width: 1000, height: 700 })
    } finally { await browser.close(); await server.close() }
  }, 30000)

})
