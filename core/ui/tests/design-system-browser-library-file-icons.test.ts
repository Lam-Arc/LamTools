// @vitest-environment node
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { chromium } from 'playwright'
import { build, preview } from 'vite'
import { expect, it } from 'vitest'

it('uses distinct Fluent filled symbols for file types in the local file list', async () => {
  const configFile = 'vite.config.design-system.ts'
  const outDir = await mkdtemp(join(tmpdir(), 'library-file-icons-'))
  let server: Awaited<ReturnType<typeof preview>> | undefined
  let browser: Awaited<ReturnType<typeof chromium.launch>> | undefined
  try {
    await build({ configFile, logLevel: 'error', build: { outDir } })
    server = await preview({ configFile, logLevel: 'error', build: { outDir }, preview: { host: '127.0.0.1', port: 0 } })
    browser = await chromium.launch()
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
    await page.goto(server.resolvedUrls!.local[0] + 'design-system.html?q=LibraryHomeView')
    const library = page.locator('[data-ui-id="library.root"]')
    await library.locator('..').evaluate(el => {
      el.setAttribute('style', 'position:fixed;inset:20px auto auto 20px;width:1140px;height:740px;z-index:450')
    })
    await library.getByRole('tab', { name: '本机文件' }).click()
    const files = library.locator('[data-ui-id="library.local-files"]')
    await files.getByRole('button', { name: '直接输入路径' }).click()
    const path = files.getByRole('textbox', { name: '直接输入路径' })
    await path.fill('E:\\图标示例')
    await path.press('Enter')
    for (const [name, icon] of [
      ['应用程序.EXE', 'application'], ['动态库.dll', 'library'], ['扩展模块.pyd', 'library'],
      ['阅读.pdf', 'pdf'], ['文稿.docx', 'document'], ['数据.xlsx', 'spreadsheet'],
      ['归档.zip', 'archive'], ['笔记.md', 'markdown'], ['图片.png', 'image'],
    ]) {
      const row = files.locator('.lf-item').filter({ has: page.getByText(name, { exact: true }) })
      const symbol = row.locator(`svg[data-file-icon="${icon}"] path`)
      await symbol.waitFor()
      expect(await symbol.getAttribute('d')).toBeTruthy()
    }
  } finally {
    await browser?.close()
    const httpServer = server?.httpServer
    if (httpServer) await new Promise<void>((resolve, reject) => httpServer.close(err => err ? reject(err) : resolve()))
    await rm(outDir, { recursive: true, force: true })
  }
}, 40_000)
