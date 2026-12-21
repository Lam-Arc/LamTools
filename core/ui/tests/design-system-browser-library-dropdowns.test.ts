// @vitest-environment node
import { expect, it } from 'vitest'
import { createServer } from 'vite'
import { chromium } from 'playwright'

it('uses the shared dropdown for projects, local file controls, and plan forms', async () => {
  const server = await createServer({ configFile: 'vite.config.ts', server: { port: 0 } })
  await server.listen()
  const browser = await chromium.launch()
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
    await page.goto(server.resolvedUrls!.local[0] + 'design-system.html')
    await page.getByLabel('搜索组件').fill('LibraryHomeView')
    const library = page.locator('[data-ui-id="library.root"]')
    await library.locator('..').evaluate(el => {
      el.setAttribute('style', 'position:fixed;inset:20px auto auto 20px;width:1040px;height:760px;z-index:450')
    })
    const menu = page.locator('.ui-select-menu:not([inert])')
    const project = library.getByRole('button', { name: '按项目筛选' })
    await project.click()
    await menu.getByRole('button', { name: '示例项目', exact: true }).click()
    expect(await project.textContent()).toContain('示例项目')
    await project.click()
    await menu.getByRole('button', { name: '全部项目', exact: true }).click()
    expect(await project.textContent()).toContain('全部项目')
    expect(await library.locator('select').count()).toBe(0)

    await library.getByRole('tab', { name: '本机文件' }).click()
    const sort = library.getByRole('button', { name: '排序', exact: true })
    await sort.press('Enter')
    const first = menu.getByRole('button', { name: '相关度', exact: true })
    await first.waitFor()
    await first.press('ArrowDown')
    await page.keyboard.press('Enter')
    expect(await sort.textContent()).toContain('名称')
    await library.getByRole('button', { name: '筛选', exact: true }).click()
    expect(await library.locator('select').count()).toBe(0)
    await library.getByRole('button', { name: '最低评分' }).click()
    await menu.getByRole('button', { name: '4 ★' }).click()
    expect(await library.getByRole('button', { name: '最低评分' }).textContent()).toContain('4 ★')

    await library.getByRole('tab', { name: '方案' }).click()
    await library.locator('[data-plan-project]').first().click()
    await library.locator('[data-library-create]').click()
    const dialog = library.locator('[data-library-dialog]')
    const type = dialog.getByRole('button', { name: '类型（可选）' })
    await type.click()
    await menu.getByRole('button', { name: /PRD/ }).press('Escape')
    expect(await dialog.isVisible()).toBe(true)
    await type.click()
    await menu.getByRole('button', { name: /PRD/ }).click()
    expect(await type.textContent()).toContain('PRD')
    expect(await library.locator('select').count()).toBe(0)
  } finally {
    await browser.close()
    await server.close()
  }
}, 50_000)
