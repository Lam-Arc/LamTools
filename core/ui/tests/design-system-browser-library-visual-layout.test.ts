// @vitest-environment node
import { expect, it } from 'vitest'
import { createServer } from 'vite'
import { chromium } from 'playwright'

it('preserves the hierarchy and keeps previews inside the Library at desktop panel widths', async () => {
  const server = await createServer({ configFile: 'vite.config.ts', server: { port: 0 } })
  await server.listen()
  const browser = await chromium.launch({ headless: true })
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
    await page.addInitScript(() => localStorage.setItem('sunday.library.notes-directory', 'C:/示例笔记'))
    await page.goto(server.resolvedUrls!.local[0] + 'design-system.html')
    await page.getByLabel('搜索组件').fill('LibraryHomeView')
    const library = page.locator('[data-ui-id="library.root"]')
    const parent = library.locator('..')
    await parent.evaluate(el => { el.setAttribute('style', 'position:fixed;inset:20px auto auto 20px;width:1040px;height:760px;z-index:99999') })
    const localTab = library.getByRole('tab', { name: '本机文件', exact: true })
    await localTab.click()
    expect(await localTab.getAttribute('aria-selected')).toBe('true')
    expect(await library.getByRole('heading', { name: '本机文件', exact: true }).count()).toBe(0)
    const firstControlRow = library.locator('[data-ui-id="library.local-files"] > :first-child')
    expect(await firstControlRow.getByRole('searchbox', { name: '搜索本机文件' }).isVisible()).toBe(true)
    const addressBar = library.locator('.lf-browse-bar')
    const home = library.getByRole('button', { name: '全部磁盘', exact: true })
    expect(await home.count()).toBe(1)
    expect(await addressBar.getByRole('button', { name: '全部磁盘', exact: true }).count()).toBe(1)
    for (const label of ['筛选', '新建文件', '新建文件夹', '刷新', '保存为集合']) {
      const action = library.getByRole('button', { name: label, exact: true })
      expect(await action.locator('svg').count()).toBe(1)
      expect(await action.textContent()).toBe('')
    }
    await addressBar.getByRole('button', { name: '直接输入路径' }).click()
    const pathInput = addressBar.getByRole('textbox', { name: '直接输入路径' })
    expect(await pathInput.evaluate(el => el === document.activeElement)).toBe(true)
    await pathInput.press('Escape')
    const row = library.locator('[data-path]').first()
    const rowBefore = await row.boundingBox()
    await row.click()
    async function expectGraySelection(element: typeof row) {
      const readStyle = () => element.evaluate(el => {
        const { boxShadow, backgroundColor } = getComputedStyle(el)
        const canvas = document.createElement('canvas')
        const ctx = canvas.getContext('2d')!
        const pixel = (color: string) => {
          ctx.clearRect(0, 0, 1, 1)
          ctx.fillStyle = color
          ctx.fillRect(0, 0, 1, 1)
          return [...ctx.getImageData(0, 0, 1, 1).data]
        }
        return {
          boxShadow,
          edge: pixel(boxShadow.split(' 0px 0px 0px 1.5px inset')[0]),
          fill: pixel(backgroundColor),
        }
      })
      await expect.poll(async () => (await readStyle()).fill[3]).toBeGreaterThan(0)
      const style = await readStyle()
      expect(style.boxShadow).toMatch(/ 0px 0px 0px 1\.5px inset$/)
      for (const [red, green, blue, alpha] of [style.edge, style.fill]) {
        expect(Math.max(red, green, blue) - Math.min(red, green, blue)).toBeLessThanOrEqual(2)
        expect(alpha).toBeGreaterThan(0)
      }
      expect(style.edge[3]).toBeGreaterThan(style.fill[3])
    }
    await expectGraySelection(row)
    expect((await row.boundingBox())?.height).toBe(rowBefore?.height)
    await expectGraySelection(library.locator('[data-library-section="local"]'))
    await expectGraySelection(library.locator('.lf-view-switch button.active'))
    expect(await row.locator('svg').count()).toBeGreaterThan(0)
    const preview = library.getByRole('complementary', { name: '文件预览' })
    const rect = async (selector: string) => (await library.locator(selector).boundingBox())!
    const rail = await rect('.lf-rail')
    const list = await rect('.lf-main')
    expect(list.x).toBeGreaterThan(rail.x + rail.width - 1)
    expect(Math.abs(list.y - rail.y)).toBeLessThan(2)
    const inline = (await preview.boundingBox())!
    expect(inline.x).toBeGreaterThan(list.x)
    await parent.evaluate(el => { el.style.width = '620px' })
    const narrow = (await preview.boundingBox())!
    const shell = await rect('.lf-shell')
    expect(narrow.x + narrow.width).toBeLessThanOrEqual(shell.x + shell.width + 1)
    expect(await library.getByRole('button', { name: '位置', exact: true }).isVisible()).toBe(true)
    await library.getByRole('button', { name: '关闭预览' }).click()
    await parent.evaluate(el => { el.style.width = '1040px' })
    await library.locator('[data-library-category="knowledge"]').click()
    const note = library.locator('[data-library-note]').first()
    await note.click()
    await expectGraySelection(note)
    await library.getByRole('button', { name: '笔记关联' }).click()
    expect(await library.locator('.notes-relations h3 svg').count()).toBeGreaterThan(0)
    const notesList = await rect('.notes-list')
    const document = await rect('.notes-document')
    const relations = await rect('.notes-relations')
    expect(document.x).toBeGreaterThan(notesList.x)
    expect(relations.x).toBeGreaterThan(document.x)
  } finally { await browser.close(); await server.close() }
}, 40_000)
