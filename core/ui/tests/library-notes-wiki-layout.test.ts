// @vitest-environment node
import { expect, it } from 'vitest'
import { createServer } from 'vite'
import { chromium } from 'playwright'

it('shares Wiki reading geometry and keeps Notes editing and panel controls', async () => {
  const server = await createServer({ configFile: 'vite.config.ts', server: { port: 0 } })
  await server.listen()
  const browser = await chromium.launch()
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
    await page.addInitScript(() => localStorage.setItem('sunday.library.notes-directories', JSON.stringify(['C:/示例笔记', 'C:/灵感笔记'])))
    await page.goto(server.resolvedUrls!.local[0] + 'design-system.html?q=LibraryHomeView')
    const library = page.locator('[data-ui-id="library.root"]')
    await library.locator('..').evaluate(el => {
      el.setAttribute('style', 'position:fixed;inset:20px auto auto 20px;width:1330px;height:820px;z-index:450')
    })
    await library.getByRole('tab', { name: '知识', exact: true }).click()
    const notes = library.locator('[data-ui-id="library.notes"]')
    const railHeader = notes.locator('.wiki-rail-head')
    const search = (await railHeader.getByRole('searchbox').boundingBox())!
    const picker = (await railHeader.getByRole('button', { name: '添加笔记文件夹' }).boundingBox())!
    expect(picker.x).toBeGreaterThan(search.x + search.width)
    expect(picker.y).toBe(search.y)
    await notes.locator('[data-notes-library="C:/灵感笔记"]').waitFor()
    expect(await notes.locator('[data-notes-library]').count()).toBe(2)
    await notes.locator('[data-library-note="项目/调研/调研摘记.md"]').click()
    const outline = notes.getByRole('complementary', { name: '文档目录' })
    await outline.getByRole('button', { name: '观察' }).waitFor()
    expect(await notes.locator('.notes-reader h1').allTextContents()).toEqual(['调研摘记'])
    const geometry = () => library.locator('.wiki-view:visible').evaluate(el => {
      const box = (selector: string) => el.querySelector(selector)!.getBoundingClientRect()
      const viewport = el.getBoundingClientRect()
      const article = box('.wiki-article')
      return [
        box('.wiki-rail').width, box('.wiki-main-head').height,
        box('.wiki-toc').width, article.width, article.x - viewport.x, article.y - viewport.y,
      ]
    })
    const notesGeometry = await geometry()
    const measure = async (section: string) => {
      await library.getByRole('tab', { name: section, exact: true }).click()
      await library.locator('.wiki-article h1').waitFor()
      return geometry()
    }
    expect(await measure('Wiki')).toEqual(notesGeometry)
    await measure('笔记')
    await notes.getByRole('button', { name: '文档目录', exact: true }).click()
    expect(await outline.count()).toBe(0)
    await notes.getByRole('button', { name: '文档目录', exact: true }).click()
    await outline.getByRole('button', { name: '验证' }).click()
    await notes.getByRole('button', { name: '笔记列表' }).click()
    expect(await notes.getByRole('complementary', { name: '笔记列表' }).isVisible()).toBe(false)
    await notes.getByRole('button', { name: '全屏', exact: true }).click()
    expect(await notes.evaluate(el => el.matches(':popover-open'))).toBe(true)
    await page.keyboard.press('Escape')
    await notes.locator('[data-note-edit]').click()
    await notes.getByRole('textbox', { name: '编辑 调研摘记' }).fill('更新后的内容')
    await notes.locator('[data-note-save]').click()
    await notes.locator('.notes-reader').getByText('更新后的内容').waitFor()
    expect(await notes.locator('.notes-reader h1').allTextContents()).toEqual(['调研摘记'])
  } finally {
    await browser.close()
    await server.close()
  }
}, 50_000)
