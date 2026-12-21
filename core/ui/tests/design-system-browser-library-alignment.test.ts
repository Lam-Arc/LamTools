// @vitest-environment node
import { expect, it } from 'vitest'
import { createServer } from 'vite'
import { chromium, type Locator } from 'playwright'

async function bounds(locator: Locator) {
  await locator.waitFor()
  return (await locator.boundingBox())!
}

it('keeps Library navigation compact and aligns memory and plan content at desktop widths', async () => {
  const server = await createServer({ configFile: 'vite.config.ts', server: { port: 0 } })
  await server.listen()
  const browser = await chromium.launch()
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
    await page.goto(server.resolvedUrls!.local[0] + 'design-system.html')
    await page.getByLabel('搜索组件').fill('LibraryHomeView')
    const library = page.locator('[data-ui-id="library.root"]')
    const frame = library.locator('..')
    await frame.evaluate(el => {
      el.setAttribute('style', 'position:fixed;inset:20px auto auto 20px;width:1320px;height:760px;z-index:450')
    })
    await library.getByRole('tab', { name: '知识', exact: true }).click()
    const primary = library.getByRole('tablist', { name: '资料库分类' })
    const secondary = library.getByRole('tablist', { name: '知识', exact: true })
    const a = await bounds(primary)
    const b = await bounds(secondary)
    expect(b.x).toBeGreaterThan(a.x + a.width)
    expect(Math.abs((a.y + a.height / 2) - (b.y + b.height / 2))).toBeLessThan(1)

    await library.getByRole('tab', { name: '记忆', exact: true }).click()
    const header = await bounds(library.locator('.memory-view .library-workspace-header'))
    const search = await bounds(library.locator('[data-memory-toolbar] .library-search'))
    const location = await bounds(library.locator('[data-memory-global]'))
    expect(header.x).toBeCloseTo(location.x, 0)
    expect(search.x).toBeCloseTo(location.x, 0)
    expect(header.x + header.width).toBeCloseTo(location.x + location.width, 0)
    await library.locator('[data-memory-global]').click()
    await library.locator('[data-memory-core-open]').click()
    const reader = library.locator('[data-memory-reader]')
    const readerTitle = await bounds(reader.locator('.library-reader-title'))
    const readerMeta = await bounds(reader.locator('.library-reader-meta'))
    const readerBody = await bounds(reader.locator('.library-document'))
    const historyPanel = await bounds(reader.locator('[data-memory-core-panel]'))
    expect(readerTitle.x).toBeCloseTo(readerBody.x, 0)
    expect(readerMeta.x).toBeCloseTo(readerBody.x, 0)
    expect(historyPanel.x).toBeCloseTo(readerBody.x, 0)

    await library.getByRole('tab', { name: '方案', exact: true }).click()
    const planHeader = await bounds(library.locator('.plan-library-view .library-workspace-header'))
    const planPicker = await bounds(library.locator('[data-plan-projects]'))
    expect(planHeader.x).toBeCloseTo(planPicker.x, 0)
    expect(planHeader.width).toBeCloseTo(planPicker.width, 0)

    await library.getByRole('tab', { name: '知识', exact: true }).click()
    await frame.evaluate(el => { el.style.width = '250px' })
    const narrowPrimary = await bounds(primary)
    const narrowSecondary = await bounds(secondary)
    expect(narrowSecondary.y).toBeGreaterThanOrEqual(narrowPrimary.y + narrowPrimary.height)
    expect(narrowSecondary.x).toBeCloseTo(narrowPrimary.x, 0)
    expect(await secondary.getByRole('tab', { name: 'Wiki' }).isVisible()).toBe(true)
  } finally {
    await browser.close()
    await server.close()
  }
}, 40_000)
