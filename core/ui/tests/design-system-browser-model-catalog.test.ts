// @vitest-environment node
import { describe, expect, it } from 'vitest'
import { createServer } from 'vite'
import { chromium } from 'playwright'

describe('model catalog geometry', () => {
  it('uses the shared card and control radii while preserving model inspection', async () => {
    const server = await createServer({ configFile: 'vite.config.ts', server: { port: 0, strictPort: false } })
    await server.listen()
    const browser = await chromium.launch({ headless: true })
    try {
      const page = await browser.newPage({ viewport: { width: 1400, height: 1000 }, reducedMotion: 'reduce' })
      page.setDefaultTimeout(5000)
      page.setDefaultNavigationTimeout(60000)
      await page.goto(server.resolvedUrls!.local[0] + 'design-system.html')
      await page.getByLabel('搜索组件').fill('CoreModelCatalog')
      const primary = page.locator('.mc-primary')
      const secondary = page.locator('.mc-secondary')
      expect(await primary.locator('[data-model-catalog-search]').count()).toBe(1)
      expect(await primary.locator('[data-provider-create]').count()).toBe(1)
      expect(await secondary.locator('[data-model-filter-toggle]').count()).toBe(1)
      const rowGeometry = await page.locator('[data-model-catalog]').evaluate(element => {
        const box = (selector: string) => {
          const { left, right, top, bottom } = element.querySelector(selector)!.getBoundingClientRect()
          return { left, right, top, bottom }
        }
        return { search: box('.mc-search'), action: box('[data-provider-create]'), secondary: box('.mc-secondary'), chips: box('.mc-chips'), usage: box('.mc-signal') }
      })
      expect(Math.abs(rowGeometry.search.top - rowGeometry.action.top)).toBeLessThan(1)
      expect(rowGeometry.secondary.top).toBeGreaterThan(rowGeometry.search.bottom)
      expect(rowGeometry.chips.top).toBeGreaterThanOrEqual(rowGeometry.secondary.bottom)
      expect(rowGeometry.usage.top).toBeGreaterThanOrEqual(rowGeometry.chips.bottom)
      expect(Math.abs(rowGeometry.search.left - rowGeometry.usage.left)).toBeLessThan(1)
      expect(Math.abs(rowGeometry.action.right - rowGeometry.usage.right)).toBeLessThan(1)
      const usage = page.locator('.mc-signal')
      const usageGeometry = await usage.evaluate(element => {
        const style = getComputedStyle(element)
        return {
          radius: style.borderRadius,
          border: [style.borderTopWidth, style.borderRightWidth, style.borderBottomWidth, style.borderLeftWidth],
          corner: style.getPropertyValue('corner-shape'),
          supportsG2: CSS.supports('corner-shape', 'superellipse(2)'),
        }
      })
      expect(usageGeometry.radius).toBe('12px')
      expect(usageGeometry.border).toEqual(['1px', '1px', '1px', '1px'])
      if (usageGeometry.supportsG2) expect(usageGeometry.corner).toMatch(/^(superellipse\(2\)|squircle)$/)
      const card = page.locator('[data-model-card="example-model"]')
      expect(await card.evaluate(element => getComputedStyle(element).borderRadius)).toBe('12px')
      await page.locator('.mc-spark-slot').first().hover()
      expect(await page.locator('.mc-spark-tip').evaluate(element => getComputedStyle(element).borderRadius)).toBe('6px')
      await card.click()
      const providerButton = page.locator('.mc-insp-provider-btn')
      await providerButton.waitFor({ state: 'visible' })
      expect(await providerButton.evaluate(element => getComputedStyle(element).borderRadius)).toBe('6px')
      await page.getByLabel('显示示例模型').uncheck()
      expect(await page.locator('.mc-shelf-empty').evaluate(element => getComputedStyle(element).borderRadius)).toBe('12px')
      await page.locator('[data-model-catalog-view="group"]').click()
      expect(await page.locator('.mc-group-new').evaluate(element => getComputedStyle(element).borderRadius)).toBe('6px')
      await page.getByLabel('显示示例供应商').uncheck()
      expect(await page.locator('.mc-preset').first().evaluate(element => getComputedStyle(element).borderRadius)).toBe('12px')
      await page.close()
    } finally {
      await browser.close()
      await server.close()
    }
  }, 90000)
})
