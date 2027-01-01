// @vitest-environment node
import { chromium } from 'playwright'
import { createServer } from 'vite'
import { expect, it } from 'vitest'

// user:“优化现有的，但是不加新功能”+(在窄分屏上验证真实标题命中区，平移后只有用户请求适应才重新取景。)
it('fits the graph beside the toolbar on first load and on explicit fit', async () => {
  const server = await createServer({ configFile: 'vite.config.ts', server: { host: '127.0.0.1', port: 0 } })
  let browser
  try {
    await server.listen()
    browser = await chromium.launch({ headless: true, executablePath: process.env.LAMTOOLS_TEST_BROWSER })
    const page = await browser.newPage({ viewport: { width: 1280, height: 900 } })
    await page.goto(server.resolvedUrls!.local[0] + 'design-system.html')
    await page.addStyleTag({ content: '.wf-canvas { width: 388px !important; }' })
    await page.getByLabel('搜索组件').fill('WorkflowCanvas')
    const canvas = page.getByRole('region', { name: '工作流画布' })
    const title = canvas.locator('.wf-decoration-title').first()
    await title.waitFor()
    await canvas.scrollIntoViewIfNeeded()
    const fits = () => canvas.evaluate(root => {
      const right = root.getBoundingClientRect().right
      const left = root.querySelector('.wf-canvas-toolbar')!.getBoundingClientRect().right
      const nodes = root.querySelectorAll('.vue-flow__node')
      return nodes.length === 3 && [...nodes].every(node => {
        const box = node.getBoundingClientRect()
        return box.width > 0 && box.left > left && box.right < right
      })
    })
    await expect.poll(fits).toBe(true)
    await title.click({ position: { x: 3, y: 4 } })
    expect(await title.evaluate(el => el === document.activeElement)).toBe(true)
    const box = (await canvas.boundingBox())!
    const left = async () => (await title.boundingBox())!.x
    const before = await left()
    await page.mouse.move(box.x + 220, box.y + 100)
    const titleWidth = async () => (await title.boundingBox())!.width
    const fitted = await titleWidth()
    await page.mouse.wheel(0, 25)
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))))
    expect(await titleWidth()).toBeLessThanOrEqual(fitted + 0.1)
    await page.mouse.down({ button: 'middle' })
    await page.mouse.move(box.x + 160, box.y + 100, { steps: 6 })
    await page.mouse.up({ button: 'middle' })
    const panned = await left()
    expect(panned).toBeLessThan(before - 30)
    await canvas.locator('[data-workflow-action="toggle-grid"]').click()
    expect(await left()).toBeCloseTo(panned)
    await canvas.locator('[data-workflow-action="fit-view"]').click()
    await expect.poll(fits).toBe(true)
    await title.click({ position: { x: 3, y: 4 } })
    expect(await title.evaluate(el => el === document.activeElement)).toBe(true)
    const refitted = await titleWidth()
    await page.mouse.move(box.x + 220, box.y + 100)
    await page.mouse.wheel(0, -250)
    await expect.poll(titleWidth).toBeGreaterThan(refitted * 1.2)
    await page.mouse.wheel(0, 500)
    await expect.poll(titleWidth).toBeLessThan(refitted * 1.2)
    expect(await titleWidth()).toBeGreaterThan(refitted)
  } finally {
    await browser?.close()
    await server.close()
  }
}, 60000)
