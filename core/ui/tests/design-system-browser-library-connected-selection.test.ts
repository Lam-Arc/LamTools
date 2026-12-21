// @vitest-environment node
import { expect, it } from 'vitest'
import { createServer } from 'vite'
import { chromium, type Locator } from 'playwright'

function rowFrame(row: Locator) {
  return row.evaluate(el => {
    const row = getComputedStyle(el)
    const frame = getComputedStyle(el, '::before')
    const divider = getComputedStyle(el, '::after')
    return {
      shadow: row.boxShadow,
      topRadius: row.borderTopLeftRadius,
      bottomRadius: row.borderBottomLeftRadius,
      frame: frame.boxShadow,
      start: frame.top,
      end: frame.bottom,
      divider: divider.content === 'none' ? null : divider.height,
    }
  })
}

it('joins consecutive selected rows and keeps selection groups separate', async () => {
  const server = await createServer({ configFile: 'vite.config.ts', server: { port: 0 } })
  await server.listen()
  const browser = await chromium.launch()
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 })
    await page.goto(server.resolvedUrls!.local[0] + 'design-system.html')
    await page.getByLabel('搜索组件').fill('LibraryHomeView')
    const library = page.locator('[data-ui-id="library.root"]')
    await library.locator('..').evaluate(el => {
      el.setAttribute('style', 'position:fixed;inset:20px auto auto 20px;width:1040px;height:760px;z-index:99999')
    })
    await library.getByRole('tab', { name: '本机文件', exact: true }).click()
    await library.getByRole('button', { name: '直接输入路径' }).click()
    const address = library.getByRole('textbox', { name: '直接输入路径' })
    await address.fill('C:\\示例')
    await address.press('Enter')
    const rows = library.locator('.lf-results > .lf-item')
    const first = rows.nth(0)
    const middle = rows.nth(1)
    const last = rows.nth(2)
    for (const row of [first, middle, last]) await row.click({ modifiers: ['Control'] })
    expect(await rowFrame(first)).toMatchObject({ shadow: 'none', start: '0px', end: '-1.5px', bottomRadius: '0px', divider: null })
    expect(await rowFrame(middle)).toMatchObject({ start: '-1.5px', end: '-1.5px', topRadius: '0px', bottomRadius: '0px', divider: '0.5px' })
    expect(await rowFrame(last)).toMatchObject({ start: '-1.5px', end: '0px', topRadius: '0px', divider: '0.5px' })
    expect((await rowFrame(first)).frame).toMatch(/ 1\.5px inset$/)
    expect((await rowFrame(first)).topRadius).not.toBe('0px')
    expect((await rowFrame(last)).bottomRadius).not.toBe('0px')
    const firstRect = (await first.boundingBox())!
    expect((await middle.boundingBox())!.y).toBeCloseTo(firstRect.y + firstRect.height)
    await library.getByRole('button', { name: '详细信息', exact: true }).click()
    expect((await rowFrame(middle)).divider).toBe('0.5px')
    await library.getByRole('button', { name: '网格', exact: true }).click()
    expect((await rowFrame(middle)).shadow).toMatch(/ 1\.5px inset$/)
    expect((await rowFrame(middle)).divider).toBeNull()
    await library.getByRole('button', { name: '列表', exact: true }).click()
    await middle.click({ modifiers: ['Control'] })
    for (const row of [first, last]) {
      expect((await rowFrame(row)).shadow).toMatch(/ 1\.5px inset$/)
      expect((await rowFrame(row)).divider).toBeNull()
    }
    await library.getByRole('button', { name: '查找重复文件' }).click()
    await page.locator('.ui-select-menu').getByRole('button', { name: '内容相同' }).click()
    const groupButtons = library.getByRole('button', { name: '选择本组' })
    await groupButtons.first().click()
    await rows.nth(2).click({ modifiers: ['Control'] })
    expect((await rowFrame(rows.nth(1))).end).toBe('0px')
    expect((await rowFrame(rows.nth(2))).shadow).toMatch(/ 1\.5px inset$/)
    expect((await rowFrame(rows.nth(2))).divider).toBeNull()
  } finally {
    await browser.close()
    await server.close()
  }
}, 40_000)
