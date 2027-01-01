// @vitest-environment node
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { expect, it } from 'vitest'
import { createServer } from 'vite'
import { chromium } from 'playwright'

it('preserves the hierarchy and keeps previews inside the Library at desktop panel widths', async () => {
  const cacheDir = await mkdtemp(join(tmpdir(), 'library-layout-'))
  let server: Awaited<ReturnType<typeof createServer>> | undefined
  let browser: Awaited<ReturnType<typeof chromium.launch>> | undefined
  try {
    server = await createServer({
      configFile: 'vite.config.ts',
      cacheDir,
      server: { host: '127.0.0.1', port: 0, watch: null, hmr: false },
    })
    await server.listen()
    browser = await chromium.launch({ headless: true, executablePath: process.env.LAMTOOLS_TEST_BROWSER })
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
    await page.addInitScript(() => localStorage.setItem('sunday.library.notes-directory', 'C:/示例笔记'))
    await page.goto(server.resolvedUrls!.local[0] + 'design-system.html?q=LibraryHomeView')
    const library = page.locator('[data-ui-id="library.root"]')
    const parent = library.locator('..')
    await parent.evaluate(el => { el.setAttribute('style', 'position:fixed;inset:20px auto auto 20px;width:1040px;height:760px;z-index:99999;background:var(--theme-main-solid)') })
    const localTab = library.getByRole('tab', { name: '本机文件', exact: true })
    await localTab.click()
    expect(await localTab.getAttribute('aria-selected')).toBe('true')
    expect(await library.getByRole('heading', { name: '本机文件', exact: true }).count()).toBe(0)
    // user:“优化现有的，但是不加新功能”+(搜索框与文件工具已移到同一行，实际搜索后再检查预览。)
    const bar = library.locator('.library-bar')
    const search = bar.getByRole('searchbox', { name: '搜索本机文件' })
    expect(await search.isVisible()).toBe(true)
    const searchRect = (await search.boundingBox())!
    const navRect = (await bar.getByRole('group', { name: '资料库导航' }).boundingBox())!
    expect(searchRect.x).toBeGreaterThan(navRect.x + navRect.width)
    expect(Math.abs(searchRect.y + searchRect.height / 2 - navRect.y - navRect.height / 2)).toBeLessThan(2)
    const addressBar = library.locator('.lf-browse-bar')
    const home = library.getByRole('button', { name: '全部磁盘', exact: true })
    expect(await home.count()).toBe(1)
    expect(await addressBar.getByRole('button', { name: '全部磁盘', exact: true }).count()).toBe(1)
    for (const label of ['新建文件', '新建文件夹', '刷新', '保存为集合']) {
      const action = library.getByRole('button', { name: label, exact: true })
      expect(await action.locator('svg').count()).toBe(1)
      expect(await action.textContent()).toBe('')
    }
    // Navigation and view choices invert the theme colors. File and note rows use a gray inset.
    async function expectInvertedChoice(element: typeof localTab) {
      await expect.poll(() => element.evaluate(el => {
        const style = getComputedStyle(el)
        const ctx = document.createElement('canvas').getContext('2d')!
        const color = (value: string) => {
          if (!CSS.supports('color', value)) throw new Error('Invalid selection color: ' + value)
          ctx.fillStyle = value
          return ctx.fillStyle
        }
        return style.boxShadow === 'none' && style.color !== style.backgroundColor
          && color(style.backgroundColor) === color(style.getPropertyValue('--theme-main-text'))
          && color(style.color) === color(style.getPropertyValue('--theme-raised-face') || style.getPropertyValue('--theme-main-solid'))
      })).toBe(true)
    }
    await expectInvertedChoice(localTab)
    const filter = bar.getByRole('button', { name: '筛选', exact: true })
    expect(await filter.locator('svg').count()).toBe(1)
    expect(await filter.getByText('筛选').isVisible()).toBe(true)
    await filter.click()
    const views = bar.getByRole('group', { name: '展示方式' })
    const listChoice = views.getByRole('button', { name: '列表' })
    expect(await listChoice.getAttribute('aria-pressed')).toBe('true')
    await expectInvertedChoice(listChoice)
    await filter.click()
    expect(await views.count()).toBe(0)
    await addressBar.getByRole('button', { name: '直接输入路径' }).click()
    const pathInput = addressBar.getByRole('textbox', { name: '直接输入路径' })
    expect(await pathInput.evaluate(el => el === document.activeElement)).toBe(true)
    await pathInput.press('Escape')
    await search.fill('预算.csv')
    await search.press('Enter')
    const results = library.locator('[data-path]')
    await expect.poll(() => results.count()).toBe(1)
    const row = results.filter({ hasText: '预算.csv' })
    await row.waitFor()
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
    expect(await row.getAttribute('aria-pressed')).toBe('true')
    expect(await row.locator('svg').count()).toBeGreaterThan(0)
    const preview = library.getByRole('complementary', { name: '文件预览' })
    await preview.getByText('教材', { exact: true }).waitFor()
    const rect = async (selector: string) => (await library.locator(selector).boundingBox())!
    const rail = await rect('.lf-rail')
    const list = await rect('.lf-main')
    expect(list.x).toBeGreaterThan(rail.x + rail.width - 1)
    expect(Math.abs(list.y - rail.y)).toBeLessThan(2)
    const inline = (await preview.boundingBox())!
    expect(inline.x).toBeGreaterThanOrEqual(list.x + list.width)
    await parent.evaluate(el => { el.style.width = '620px' })
    const narrow = (await preview.boundingBox())!
    const shell = await rect('.lf-shell')
    expect(narrow.x).toBeGreaterThanOrEqual(shell.x)
    expect(narrow.x + narrow.width).toBeLessThanOrEqual(shell.x + shell.width + 1)
    expect(narrow.y + narrow.height).toBeLessThanOrEqual(shell.y + shell.height + 1)
    expect(await filter.isVisible()).toBe(true)
    expect(await filter.getByText('筛选').isVisible()).toBe(false)
    expect(await library.getByRole('button', { name: '位置', exact: true }).isVisible()).toBe(true)
    await library.getByRole('button', { name: '关闭预览' }).click()
    await parent.evaluate(el => { el.style.width = '1040px' })
    await library.getByRole('tab', { name: '笔记', exact: true }).click()
    const note = library.locator('[data-library-note="索引.md"]')
    await note.click()
    await expectGraySelection(note)
    await library.getByRole('button', { name: '笔记关联' }).click()
    expect(await library.locator('.notes-relations h3 svg').count()).toBeGreaterThan(0)
    const notesList = await rect('.notes-list')
    // user:“优化现有的，但是不加新功能”+(区分笔记区域坐标和页面的 document。)
    const documentRect = await rect('.notes-document')
    const relations = await rect('.notes-relations')
    expect(documentRect.x).toBeGreaterThan(notesList.x)
    expect(relations.x).toBeGreaterThan(documentRect.x)
  } finally {
    await browser?.close()
    await server?.close()
    await rm(cacheDir, { recursive: true, force: true })
  }
}, 40_000)
