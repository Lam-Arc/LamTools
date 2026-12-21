// @vitest-environment node
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { chromium } from 'playwright'
import { build, preview } from 'vite'
import { expect, it } from 'vitest'

it('enables bundled search from the local files status banner', async () => {
  const configFile = 'vite.config.design-system.ts'
  const outDir = await mkdtemp(join(tmpdir(), 'bundled-library-search-'))
  let server: Awaited<ReturnType<typeof preview>> | undefined
  let browser: Awaited<ReturnType<typeof chromium.launch>> | undefined
  try {
    await build({ configFile, logLevel: 'error', build: { outDir } })
    server = await preview({ configFile, logLevel: 'error', build: { outDir }, preview: { host: '127.0.0.1', port: 0 } })
    browser = await chromium.launch()
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
    await page.goto(server.resolvedUrls!.local[0] + 'design-system.html?q=LibraryHomeView&bundledSearch=1')
    await page.locator('[data-ui-id="library.root"]').getByRole('tab', { name: '本机文件' }).click()
    const files = page.locator('[data-ui-id="library.local-files"]')
    await files.getByText('全盘搜索尚未启用').waitFor()
    expect(await files.getByRole('button', { name: '下载 Everything' }).count()).toBe(0)
    await files.getByRole('button', { name: '启用全盘搜索' }).click()
    await files.getByText('Everything 索引可用', { exact: true }).waitFor()
    expect(await files.getByRole('button', { name: '启用全盘搜索' }).count()).toBe(0)
  } finally {
    await browser?.close()
    const httpServer = server?.httpServer
    if (httpServer) await new Promise<void>((resolve, reject) => httpServer.close(err => err ? reject(err) : resolve()))
    await rm(outDir, { recursive: true, force: true })
  }
}, 40_000)
