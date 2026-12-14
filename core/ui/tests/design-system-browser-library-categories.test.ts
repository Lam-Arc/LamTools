// @vitest-environment node
import { expect, it } from 'vitest'
import { createServer } from 'vite'
import { chromium } from 'playwright'

it('groups Library by task, remembers each group, and keeps project files reachable', async () => {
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
      el.setAttribute('style', 'position:fixed;inset:20px auto auto 20px;width:1040px;height:760px;z-index:450')
    })
    const primary = library.getByRole('tablist', { name: '资料库分类' })
    await primary.waitFor()
    expect(await primary.getByRole('tab').allTextContents()).toEqual(['文件', '知识', '方案'])
    const fileTabs = library.getByRole('tablist', { name: '文件', exact: true })
    expect(await fileTabs.getByRole('tab').allTextContents()).toEqual(['本机文件', '项目资料'])
    await fileTabs.getByRole('tab', { name: '本机文件' }).click()
    const project = library.getByRole('button', { name: '当前项目', exact: true })
    await project.click()
    await library.locator('[data-path$="预算.csv"]').waitFor()
    expect(await project.getAttribute('aria-current')).toBe('location')
    const files = primary.getByRole('tab', { name: '文件' })
    const knowledge = primary.getByRole('tab', { name: '知识' })
    await files.press('ArrowRight')
    expect(await knowledge.evaluate(el => el === document.activeElement)).toBe(true)
    expect(await files.getAttribute('aria-selected')).toBe('true')
    await knowledge.press('Enter')
    const knowledgeTabs = library.getByRole('tablist', { name: '知识', exact: true })
    expect(await knowledgeTabs.getByRole('tab').allTextContents()).toEqual(['笔记', '记忆', 'Wiki'])
    await knowledgeTabs.getByRole('tab', { name: 'Wiki' }).click()
    await files.click()
    expect(await fileTabs.getByRole('tab', { name: '本机文件' }).getAttribute('aria-selected')).toBe('true')
    await knowledge.click()
    expect(await knowledgeTabs.getByRole('tab', { name: 'Wiki' }).getAttribute('aria-selected')).toBe('true')
    await primary.getByRole('tab', { name: '方案' }).click()
    expect(await library.getByRole('tablist').count()).toBe(1)
  } finally {
    await browser.close()
    await server.close()
  }
}, 40_000)
