// @vitest-environment node
import { chromium } from 'playwright'
import { createServer, type ViteDevServer } from 'vite'
import { expect, it } from 'vitest'

// user:“桌面端界面参考”+(对设备列表与详情同屏布局做无字、模糊和灰度检查)。
it('keeps the desktop device list and its selected detail clear', async () => {
  function configureServer(server: ViteDevServer) {
    server.middlewares.use('/remote-desktop-test', async (_req, res, next) => {
    if (_req.url !== '/') return next()
    res.setHeader('Content-Type', 'text/html; charset=utf-8')
    res.end(await server.transformIndexHtml('/remote-desktop-test', `<!doctype html><meta charset="utf-8"><div id="app"></div>
      <script type="module">
        import {createApp} from 'vue';
        import App from '/src/components/RemoteDesktopView.vue';
        import '/src/styles/variables.css';
        import {themeToCSSVars,SUNDAY_DARK_THEME} from '/src/helpers/theme.ts';
        for (const [name, value] of Object.entries(themeToCSSVars(SUNDAY_DARK_THEME))) document.body.style.setProperty(name, value);
        document.body.style.background = 'var(--theme-main-background)';
        createApp(App,{crossDeskStatus:async()=>'bundled'}).mount('#app');
      </script>`))
    })
  }
  const server = await createServer({
    plugins: [{ name: 'remote-desktop-test-page', configureServer }],
    optimizeDeps: { noDiscovery: true, include: ['vue', 'lucide-vue-next', '@tauri-apps/api/core'] },
    server: { host: '127.0.0.1', port: 0 },
  })
  await server.listen()
  const browser = await chromium.launch({ headless: true })
  try {
    const page = await browser.newPage({ viewport: { width: 1120, height: 800 } })
    await page.addInitScript(() => localStorage.setItem('sunday:remote-desktop:devices', JSON.stringify([
      { address: 'c'.repeat(64), name: '书房电脑' }, { address: 'd'.repeat(64), name: '工作电脑' },
    ])))
    await page.goto(`${server.resolvedUrls!.local[0]}remote-desktop-test`)
    const view = page.locator('[data-ui-id="page.remote-desktop"]')
    await view.waitFor()
    const detail = view.locator('[data-remote-desktop-detail]')
    const devices = view.getByRole('complementary', { name: '可控设备' })
    await detail.getByRole('heading', { name: '书房电脑' }).waitFor()
    expect(await view.locator('#remote-desktop-address').isVisible()).toBe(false)
    expect(await devices.locator('#crossdesk-peer-id').isVisible()).toBe(false)
    await devices.getByText('CrossDesk 兼容连接').click()
    await devices.locator('#crossdesk-peer-id').waitFor()
    expect(await view.getByRole('button', { name: '安装 CrossDesk' }).isVisible()).toBe(true)
    const initial = await view.boundingBox()
    const hidden = await page.addStyleTag({ content: '.remote-desktop :not(svg, svg *) { color: transparent !important; } .remote-desktop svg { color: var(--theme-main-text); }' })
    expect(await detail.locator('.remote-desktop__canvas > svg').isVisible()).toBe(true)
    expect(await detail.locator('[data-remote-desktop-saved]').isVisible()).toBe(true)
    expect(await view.boundingBox()).toEqual(initial)
    const withoutText = await view.screenshot()
    await hidden.evaluate(el => { el.textContent += '.remote-desktop h1, .remote-desktop h2 { color: var(--theme-main-text) !important; }' })
    expect((await view.screenshot()).equals(withoutText)).toBe(false)
    await hidden.evaluate(el => el.remove())

    const blur = await page.addStyleTag({ content: '.remote-desktop { filter: blur(6px); }' })
    const groups = await view.locator('aside, [data-remote-desktop-detail]').evaluateAll(elements => elements.map(element => {
      const { x, y, width, height } = element.getBoundingClientRect()
      return { x, y, width, height }
    }))
    expect(groups[1].y - groups[0].y).toBeLessThanOrEqual(32)
    expect(groups[0].x + groups[0].width).toBeLessThan(groups[1].x)
    await view.screenshot()
    await blur.evaluate(el => el.remove())

    await page.addStyleTag({ content: '.remote-desktop { filter: grayscale(1); }' })
    const { ratio, fits } = await view.evaluate(el => {
      const button = el.querySelector('button.primary-button')!
      const ctx = document.createElement('canvas').getContext('2d')!
      const gray = (color: string) => {
        ctx.clearRect(0, 0, 1, 1)
        ctx.fillStyle = color
        ctx.fillRect(0, 0, 1, 1)
        const [r, g, b] = ctx.getImageData(0, 0, 1, 1).data
        const value = (r * .2126 + g * .7152 + b * .0722) / 255
        return value <= .04045 ? value / 12.92 : ((value + .055) / 1.055) ** 2.4
      }
      const style = getComputedStyle(button)
      const values = [gray(style.color), gray(style.backgroundColor)]
      return { ratio: (Math.max(...values) + .05) / (Math.min(...values) + .05), fits: el.scrollWidth <= el.clientWidth }
    })
    expect(ratio).toBeGreaterThan(4.5)
    expect(fits).toBe(true)
    await view.screenshot()

    await devices.getByRole('button', { name: '工作电脑', exact: true }).click()
    await detail.getByRole('heading', { name: '工作电脑' }).waitFor()
    expect(await detail.getByRole('button', { name: '进入桌面' }).isVisible()).toBe(true)
    await page.setViewportSize({ width: 460, height: 700 })
    expect((await devices.boundingBox())!.y).toBeLessThan((await detail.boundingBox())!.y)
    expect(await view.locator('#remote-desktop-address').isVisible()).toBe(false)
  } finally {
    await browser.close()
    await server.close()
  }
}, 40_000)
