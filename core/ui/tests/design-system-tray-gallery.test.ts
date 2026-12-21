// @vitest-environment node
import { expect, it } from 'vitest'
import { createServer } from 'vite'
import { chromium } from 'playwright'

it('previews real tray interactions without controlling the desktop', async () => {
  const server = await createServer({ configFile: 'vite.config.ts', server: { port: 0 } })
  await server.listen()
  const browser = await chromium.launch({ headless: true, executablePath: process.env.SUNDAY_TRAY_TEST_CHROMIUM })
  try {
    const page = await browser.newPage(); page.setDefaultTimeout(30000)
    await page.goto(server.resolvedUrls!.local[0] + 'design-system.html')
    await page.getByLabel('搜索组件').fill('TrayPanel')
    const panel = page.getByRole('region', { name: '托盘菜单' })
    const realtime = panel.getByRole('button', { name: /实时模式/ })
    await realtime.click()
    await realtime.and(page.getByRole('button',{pressed:true})).waitFor()
    await panel.getByRole('button',{name:/代理/}).click()
    const proxy = page.locator('#tray-submenu')
    await proxy.getByRole('button',{name:/新加坡/}).click()
    await proxy.getByRole('button',{name:/新加坡/, pressed:true}).waitFor()
    await panel.getByRole('button',{name:/下载/}).click()
    await page.getByRole('button',{name:'暂停 语音识别模块'}).click()
    await page.getByRole('button',{name:'继续 语音识别模块'}).waitFor()
    await page.getByRole('button',{name:'继续 语音识别模块'}).click()
    await page.getByRole('button',{name:'暂停 语音识别模块'}).waitFor()
    await panel.getByRole('button', { name: '退出' }).click()
    expect(await page.getByText('示例操作：退出').isVisible()).toBe(true)
  } finally { await browser.close(); await server.close() }
}, 120000)
