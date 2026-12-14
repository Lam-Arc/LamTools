// @vitest-environment node
import { expect, it } from 'vitest'
import { build, preview } from 'vite'
import { chromium } from 'playwright'
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

const configFile = 'vite.config.design-system.ts'

it('supports note creation and live editing, connected memories, and plan progress', async () => {
  const outDir = await mkdtemp(join(tmpdir(), 'library-feature-test-'))
  let server: Awaited<ReturnType<typeof preview>> | undefined
  let browser: Awaited<ReturnType<typeof chromium.launch>> | undefined
  try {
    await build({ configFile, logLevel: 'error', build: { outDir } })
    server = await preview({ configFile, logLevel: 'error', build: { outDir }, preview: { host: '127.0.0.1', port: 0 } })
    browser = await chromium.launch()
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
    await page.addInitScript(() => localStorage.setItem('sunday.library.notes-directory', 'C:/示例笔记'))
    await page.goto(server.resolvedUrls!.local[0] + 'design-system.html')
    await page.getByLabel('搜索组件').fill('LibraryHomeView')
    const library = page.locator('[data-ui-id="library.root"]')
    await library.locator('..').evaluate(el => {
      el.setAttribute('style', 'position:fixed;inset:20px auto auto 20px;width:1260px;height:760px;z-index:450;contain:layout paint')
    })
    await library.getByRole('tab', { name: '知识' }).click()
    const notes = library.locator('[data-ui-id="library.notes"]')
    const group = notes.locator('[data-notes-folder="项目/调研"]')
    await group.getByRole('button', { name: '项目/调研', exact: true }).click()
    expect(await group.locator('[data-library-note]').count()).toBe(0)
    await group.getByRole('button', { name: '项目/调研', exact: true }).click()
    await group.getByRole('button', { name: '调研摘记', exact: true }).click()
    const listToggle = notes.getByRole('button', { name: '笔记列表', exact: true })
    const outlineToggle = notes.getByRole('button', { name: '文档目录', exact: true })
    const list = notes.getByRole('complementary', { name: '笔记列表' })
    const outline = notes.getByRole('complementary', { name: '文档目录' })
    await outlineToggle.click()
    await outline.getByRole('button', { name: '验证' }).waitFor()
    await library.locator('..').evaluate(el => (el as HTMLElement).style.width = '620px')
    const documentBox = (await notes.locator('.notes-document').boundingBox())!
    const outlineBox = (await outline.boundingBox())!
    expect(documentBox.x + documentBox.width).toBeLessThanOrEqual(outlineBox.x + 1)
    const addBox = (await notes.getByRole('button', { name: '新建笔记', exact: true }).boundingBox())!
    expect(addBox.x + addBox.width).toBeLessThan(documentBox.x)
    await library.locator('..').evaluate(el => (el as HTMLElement).style.width = '1260px')
    await listToggle.click()
    await list.waitFor({ state: 'hidden' })
    expect(await outline.isVisible()).toBe(true)
    await notes.getByRole('button', { name: '全屏', exact: true }).click()
    await outline.waitFor({ state: 'hidden' })
    expect(await notes.evaluate(el => getComputedStyle(el).position)).toBe('fixed')
    expect((await notes.boundingBox())?.width).toBe(1440)
    await page.keyboard.press('Escape')
    await outline.waitFor()
    expect(await list.isVisible()).toBe(false)
    await outlineToggle.click()
    await outline.waitFor({ state: 'hidden' })
    await listToggle.click()
    await list.waitFor()
    await notes.locator('[data-note-edit]').click()
    const source = notes.locator('[data-library-note-input]')
    expect(await notes.locator('[data-note-save]').isDisabled()).toBe(true)
    await source.fill('## 实时编辑\n\n选择一个可验证的实验。')
    const notePreview = notes.locator('[data-library-note-preview]')
    await notePreview.getByRole('heading', { name: '实时编辑' }).waitFor()
    expect(await source.isVisible()).toBe(true)
    await notes.getByRole('button', { name: '全屏', exact: true }).click()
    expect(await source.inputValue()).toContain('选择一个可验证的实验。')
    await source.press('Escape')
    await notes.getByRole('button', { name: '全屏', exact: true }).waitFor()
    expect(await source.inputValue()).toContain('选择一个可验证的实验。')
    await notes.locator('[data-note-save]').click()
    await notes.getByRole('button', { name: '新建笔记', exact: true }).click()
    const menu = page.locator('.ui-select-menu:not([inert])')
    await notes.getByRole('button', { name: '所属文件夹' }).click()
    await menu.getByRole('button', { name: '项目/调研' }).click()
    await notes.getByRole('button', { name: '笔记模板' }).click()
    await menu.getByRole('button', { name: '灵感卡' }).click()
    await notes.getByRole('textbox', { name: '文件名' }).fill('调研摘记')
    await notes.getByRole('button', { name: '创建', exact: true }).click()
    await notes.getByRole('alert').getByText('示例笔记已存在').waitFor()
    await notes.getByRole('textbox', { name: '文件名' }).fill('新想法')
    await notes.getByRole('button', { name: '创建', exact: true }).click()
    await group.locator('[data-library-note="项目/调研/新想法.md"]').waitFor()
    expect(await source.inputValue()).toContain('下一步')

    await library.getByRole('tab', { name: '记忆' }).click()
    await library.locator('[data-memory-global]').click()
    await library.locator('[data-memory-entry="示例记忆.md"]').click()
    const memory = library.locator('[data-memory-reader]')
    await memory.locator('[data-memory-reading-summary]').waitFor()
    await memory.getByRole('button', { name: '关联记忆' }).click()
    await memory.locator('[data-memory-link="示例目录/调研记录.md"]').click()
    await memory.getByRole('heading', { name: '调研记录.md' }).waitFor()
    await memory.locator('[data-memory-backlink="示例记忆.md"]').waitFor()

    await library.getByRole('tab', { name: '方案' }).click()
    await library.locator('[data-plan-project="sample"]').click()
    const progress = library.locator('[data-plan-overview-progress]')
    await progress.locator('[data-plan-phase="doing"]').click()
    expect(await library.locator('[data-library-entry]').count()).toBe(1)
    await library.locator('[data-library-entry="实施联调.md"]').click()
    const checklist = library.getByRole('progressbar', { name: '方案清单进度' })
    await checklist.waitFor()
    expect(await checklist.evaluate((el: HTMLProgressElement) => [el.value, el.max])).toEqual([1, 2])
  } finally {
    await browser?.close()
    const httpServer = server?.httpServer
    if (httpServer) await new Promise<void>((resolve, reject) => httpServer.close(err => err ? reject(err) : resolve()))
    await rm(outDir, { recursive: true, force: true })
  }
}, 50_000)
