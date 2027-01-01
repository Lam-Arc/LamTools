// @vitest-environment node
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { chromium } from 'playwright'
import { build } from 'vite'
import { expect, it } from 'vitest'

// user:“优化现有的，但是不加新功能”+(启动失败文案要真正绘制在启动背景之上，含减弱动效模式。)
it('paints the startup error above the desktop splash and keeps long messages readable', async () => {
  const html = readFileSync('../desktop/index.html', 'utf8')
    .replace('<script type="module" src="/src/main.ts"></script>', '')
  const result = await build({
    configFile: false, publicDir: false, logLevel: 'error',
    resolve: { alias: { '@': resolve('src') } },
    build: {
      write: false,
      lib: { entry: resolve('src/motion/startupSplash.ts'), name: 'Startup', formats: ['iife'] },
    },
  })
  const entry = (Array.isArray(result) ? result : [result])
    .flatMap(item => 'output' in item ? item.output : [])
    .find(item => item.type === 'chunk' && item.isEntry)
  if (entry?.type !== 'chunk') throw new Error('Missing startup bundle')
  const browser = await chromium.launch({ headless: true, executablePath: process.env.LAMTOOLS_TEST_BROWSER })
  try {
    for (const reducedMotion of ['reduce', 'no-preference'] as const) {
      for (const colorScheme of ['light', 'dark'] as const) {
        const page = await browser.newPage({ colorScheme, reducedMotion })
        await page.setContent(html)
        await page.addScriptTag({ content: entry.code })
        await page.evaluate('Startup.startStartupSplash(); Startup.showStartupFailure("测试服务不可用")')
        const line = page.getByRole('alert')
        expect(await line.textContent()).toContain('测试服务不可用')
        const shown = await line.screenshot()
        await line.evaluate(el => { el.style.color = 'transparent' })
        expect((await line.screenshot()).equals(shown), colorScheme + ' ' + reducedMotion).toBe(false)
        await page.setViewportSize({ width: 390, height: 480 })
        await page.evaluate('Startup.showStartupFailure("X".repeat(1000))')
        await line.evaluate(el => { el.style.removeProperty('color'); el.scrollTop = el.scrollHeight })
        const bounds = await line.evaluate(el => ({
          top: el.getBoundingClientRect().top, bottom: el.getBoundingClientRect().bottom,
          mark: document.querySelector('[data-startup-mark]')!.getBoundingClientRect().bottom,
          overflows: el.scrollWidth > el.clientWidth || el.scrollTop + el.clientHeight + 1 < el.scrollHeight,
        }))
        expect(bounds.top).toBeGreaterThan(bounds.mark)
        expect(bounds.bottom).toBeLessThanOrEqual(480)
        expect(bounds.overflows).toBe(false)
        await page.close()
      }
    }
  } finally {
    await browser.close()
  }
}, 30_000)
