// @vitest-environment node
import { resolve } from 'node:path'
import { chromium } from 'playwright'
import { expect, it } from 'vitest'
import { build } from 'vite'

// user:“优化现有的，但是不加新功能”+(按桌面发布方式构建资料库样本，防止打开资料库后相邻页面的同名样式改变。)
it('keeps component styles inside library specimens under the desktop style policy', async () => {
  const result = await build({
    configFile: false, publicDir: false, logLevel: 'error',
    build: { write: false, rollupOptions: { input: resolve('src/library/style-runtime.ts') } },
  })
  const files = (Array.isArray(result) ? result : [result]).flatMap(item => 'output' in item ? item.output : [])
  const browser = await chromium.launch({ headless: true, executablePath: process.env.LAMTOOLS_TEST_BROWSER })
  try {
    const page = await browser.newPage()
    const sample = '<form class="config-form"><input><input></form><div class="plugin-toolbar"></div><div class="mc-secondary"></div>'
    await page.route('**/*', async route => {
      const path = new URL(route.request().url()).pathname.slice(1)
      if (!path) {
        const tags = files.map(file => file.type === 'chunk' && file.isEntry
          ? `<script type="module" src="/${file.fileName}"></script>`
          : file.fileName.endsWith('.css') ? `<link rel="stylesheet" href="/${file.fileName}">` : '').join('')
        await route.fulfill({
          contentType: 'text/html',
          headers: { 'Content-Security-Policy': "default-src 'self'; style-src 'self' 'nonce-YWJjZGVmZ2g='" },
          body: `<!doctype html>${tags}<main>${sample}</main><div class="style-specimen-item">${sample}</div>`,
        })
        return
      }
      const file = files.find(item => item.fileName === path)
      if (!file) return route.abort()
      await route.fulfill(file.type === 'chunk'
        ? { contentType: 'text/javascript', body: file.code }
        : { contentType: 'text/css', body: String(file.source) })
    })
    await page.goto('http://library-preview.test/')
    const layouts = (root: string) => page.locator(root + ' > *').evaluateAll(items =>
      items.map(item => getComputedStyle(item).display))
    expect(await layouts('.style-specimen-item')).toEqual(['grid', 'flex', 'flex'])
    expect(await layouts('main')).toEqual(['block', 'block', 'block'])
  } finally {
    await browser.close()
  }
}, 30_000)
