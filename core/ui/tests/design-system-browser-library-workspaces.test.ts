// @vitest-environment node
import { expect, it } from 'vitest'
import { createServer } from 'vite'
import { chromium } from 'playwright'

it('makes the main reading and editing paths work in Notes, Memory and Plans', async () => {
  const server = await createServer({ configFile: 'vite.config.ts', server: { port: 0 } })
  await server.listen()
  const browser = await chromium.launch()
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
    await page.addInitScript(() => localStorage.setItem('sunday.library.notes-directory', 'C:/示例笔记'))
    await page.goto(server.resolvedUrls!.local[0] + 'design-system.html')
    await page.getByLabel('搜索组件').fill('LibraryHomeView')
    const library = page.locator('[data-ui-id="library.root"]')
    await library.locator('..').evaluate(el => {
      el.setAttribute('style', 'position:fixed;inset:20px auto auto 20px;width:1120px;height:760px;z-index:450')
    })
    await library.getByRole('tab', { name: '知识', exact: true }).click()
    const notes = library.locator('[data-ui-id="library.notes"]')
    const list = notes.getByRole('complementary', { name: '笔记列表' })
    await list.waitFor()
    expect(await list.getByRole('searchbox', { name: '搜索笔记' }).isVisible()).toBe(true)
    await list.getByRole('button', { name: '索引', exact: true }).click()
    await notes.locator('.notes-reader').waitFor()
    expect(await notes.getByRole('heading', { name: '索引', exact: true }).count()).toBe(1)
    const relations = notes.getByRole('complementary', { name: '笔记关联' })
    expect(await relations.count()).toBe(0)
    await notes.getByRole('button', { name: '笔记关联' }).click()
    await relations.getByRole('button', { name: '项目记录', exact: true }).click()
    await notes.locator('[data-note-edit]').click()
    await notes.getByRole('textbox', { name: '编辑 项目记录' }).fill('重做后的笔记')
    await notes.locator('[data-note-save]').click()
    await notes.locator('.notes-reader').getByText('重做后的笔记').waitFor()
    await library.locator('..').evaluate(el => { el.style.width = '620px' })
    expect(await relations.evaluate(el => getComputedStyle(el).position)).toBe('absolute')
    await relations.getByRole('button', { name: '关闭', exact: true }).click()
    expect(await relations.count()).toBe(0)
    await library.locator('..').evaluate(el => { el.style.width = '1120px' })

    await library.getByRole('tab', { name: '记忆', exact: true }).click()
    const memory = library.locator('.memory-view')
    await memory.getByRole('button', { name: '打开全局记忆' }).click()
    await memory.locator('[data-memory-core-card]').waitFor()
    const memoryHeader = memory.locator('.library-workspace-header')
    expect(await memoryHeader.locator('[data-memory-create-file]').isVisible()).toBe(true)
    await memory.locator('[data-memory-entry="示例记忆.md"]').click()
    await memoryHeader.locator('[data-memory-edit]').click()
    await memory.getByRole('textbox', { name: /编辑 示例记忆/ }).fill('重做后的记忆')
    await memoryHeader.locator('[data-memory-editor-save]').click()
    await memory.locator('[data-memory-reader]').getByText('重做后的记忆').waitFor()

    await library.getByRole('tab', { name: '方案', exact: true }).click()
    const plans = library.locator('.plan-library-view')
    await plans.getByRole('button', { name: '打开 示例项目 的方案' }).click()
    await plans.locator('[data-library-entry]').first().click()
    const plan = plans.locator('[data-library-reader]')
    await plan.getByRole('navigation', { name: '文档目录' }).waitFor()
    const article = (await plan.locator('.library-document').boundingBox())!
    const toc = (await plan.getByRole('navigation', { name: '文档目录' }).boundingBox())!
    expect(toc.x).toBeGreaterThan(article.x)
    await plan.getByText('方案操作', { exact: true }).click()
    expect(await plan.locator('[data-plan-export]').isVisible()).toBe(true)
    await plans.locator('.library-workspace-header').getByRole('button', { name: '编辑', exact: true }).click()
    expect(await plans.locator('[data-library-editor-confirm]').textContent()).toContain('保存')
    expect(await plans.getByRole('button', { name: '取消', exact: true }).isVisible()).toBe(true)
    await plans.getByRole('textbox', { name: /编辑 示例方案/ }).fill('# 示例方案\n\n新的实施步骤。')
    await plans.locator('[data-library-editor-confirm]').click()
    await plan.locator('.library-document').getByText('新的实施步骤。').waitFor()
  } finally {
    await browser.close()
    await server.close()
  }
}, 50_000)
