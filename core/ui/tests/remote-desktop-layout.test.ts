// @vitest-environment node
import { join } from 'node:path'
import { chromium, type Browser } from 'playwright'
import { createServer, type ViteDevServer } from 'vite'
import { expect, it } from 'vitest'

// user:“优化现有的，但是不加新功能”+(在现行设备卡片中验证宽窄布局、选中电脑与返回路径，宿主检查仅由本地夹具响应。)
it('keeps device identities, desktop actions and connection progress clear', async () => {
  function configureServer(server: ViteDevServer) {
    server.middlewares.use('/remote-desktop-test', async (req, res, next) => {
      if (req.url !== '/') return next()
      res.setHeader('Content-Type', 'text/html; charset=utf-8')
      res.end(await server.transformIndexHtml('/remote-desktop-test', `<!doctype html><meta charset="utf-8">
        <style>body { margin: 0; } #app { display: flex; height: 100vh; }</style><div id="app"></div>
        <script type="module">
          import { createApp } from 'vue'
          import App from '/src/components/RemoteDesktopView.vue'
          import '/src/styles/variables.css'
          import { themeToCSSVars, SUNDAY_DARK_THEME, SUNDAY_LIGHT_THEME } from '/src/helpers/theme.ts'
          const theme = location.hash === '#light' ? SUNDAY_LIGHT_THEME : SUNDAY_DARK_THEME
          for (const [name, value] of Object.entries(themeToCSSVars(theme))) document.body.style.setProperty(name, value)
          document.body.style.background = 'var(--theme-main-background)'
          const devices = [{ id: 'fixture-a', name: '书房电脑' }, { id: 'fixture-b', name: '工作电脑' }]
          localStorage.setItem('sunday.p2p.devices', JSON.stringify(devices.map(d => ({ ...d, ticket: 'fixture:' + d.id }))))
          window.__TAURI_INTERNALS__ = {
            async invoke(command) {
              if (command === 'p2p_status') return { running: false, localDeviceName: '本机电脑' }
              if (command === 'p2p_devices') {
                if (sessionStorage.getItem('hold-list')) {
                  await new Promise(resolve => window.addEventListener('fixture-list-ready', resolve, { once: true }))
                }
                return { devices, revoked: [] }
              }
              if (command === 'windows_native_media_enabled') {
                return new Promise(resolve => window.addEventListener('fixture-unavailable', () => resolve(false), { once: true }))
              }
              throw new Error('No native service in this fixture')
            },
          }
          createApp(App).mount('#app')
        </script>`))
    })
  }
  const server = await createServer({
    plugins: [{ name: 'remote-desktop-test-page', configureServer }],
    optimizeDeps: { noDiscovery: true, include: ['vue', 'lucide-vue-next', '@tauri-apps/api/core'] },
    server: { host: '127.0.0.1', port: 0 },
  })
  let browser: Browser | undefined
  try {
    await server.listen()
    browser = await chromium.launch({ headless: true, executablePath: process.env.LAMTOOLS_TEST_BROWSER })
    const url = server.resolvedUrls!.local[0]
    for (const theme of ['dark', 'light']) {
      const page = await browser.newPage({ viewport: { width: 1120, height: 800 }, reducedMotion: 'reduce' })
      await page.route('**/*', route => route.request().url().startsWith(url) ? route.continue() : route.abort())
      await page.goto(url + 'remote-desktop-test#' + theme)
      const view = page.locator('[data-ui-id="page.remote-desktop"]')
      const devices = view.getByRole('region', { name: '其他设备' })
      const action = (name: string) => devices.getByRole('group', { name, exact: true }).getByRole('button', { name: '远程桌面' })
      const capture = (label: string) => {
        const dir = process.env.LAMTOOLS_REMOTE_LAYOUT_CAPTURES
        return view.screenshot({ path: dir ? join(dir, theme + '-' + label + '.png') : undefined, animations: 'disabled' })
      }
      await action('工作电脑').waitFor()
      expect(await devices.locator('[data-device-card] h3').allTextContents()).toEqual(['书房电脑', '工作电脑'])
      expect(await view.locator('#remote-desktop-address, #crossdesk-peer-id, [data-remote-ticket-input]').count()).toBe(0)
      const card = devices.locator('[data-device-card]').first()
      const visual = card.locator('[data-device-visual]')
      const actions = card.getByRole('group', { name: '书房电脑', exact: true })
      const initial = await view.boundingBox()
      await capture('wide')
      const hidden = await page.addStyleTag({ content: '.remote-desktop * { -webkit-text-fill-color: transparent !important; }' })
      expect(await visual.locator('svg').isVisible()).toBe(true)
      expect(await action('书房电脑').locator('svg').isVisible()).toBe(true)
      expect(await view.boundingBox()).toEqual(initial)
      const withoutText = await capture('icons')
      await hidden.evaluate(el => { el.textContent += '.remote-desktop h3 { -webkit-text-fill-color: currentColor !important; }' })
      expect((await capture('headings')).equals(withoutText)).toBe(false)
      await hidden.evaluate(el => el.parentNode?.removeChild(el))

      const blur = await page.addStyleTag({ content: '.remote-desktop { filter: blur(6px); }' })
      const identityBox = (await visual.boundingBox())!
      const actionBox = (await actions.boundingBox())!
      expect(Math.abs(identityBox.y + identityBox.height / 2 - actionBox.y - actionBox.height / 2)).toBeLessThanOrEqual(2)
      expect(identityBox.x + identityBox.width).toBeLessThanOrEqual(actionBox.x)
      await capture('blur')
      await blur.evaluate(el => el.parentNode?.removeChild(el))

      const filter = await page.addStyleTag({ content: '.remote-desktop { filter: grayscale(1); }' })
      const ratio = await view.locator('[data-host-enable]').evaluate(button => {
        const ctx = document.createElement('canvas').getContext('2d')!
        const luminance = (color: string) => {
          ctx.fillStyle = color
          ctx.fillRect(0, 0, 1, 1)
          const [r, g, b] = Array.from(ctx.getImageData(0, 0, 1, 1).data, byte => {
            const value = byte / 255
            return value <= .04045 ? value / 12.92 : ((value + .055) / 1.055) ** 2.4
          })
          return r * .2126 + g * .7152 + b * .0722
        }
        const style = getComputedStyle(button)
        const values = [luminance(style.color), luminance(style.backgroundColor)]
        return (Math.max(...values) + .05) / (Math.min(...values) + .05)
      })
      expect(ratio).toBeGreaterThan(4.5)
      expect(await view.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true)
      await capture('gray')
      await filter.evaluate(el => el.parentNode?.removeChild(el))

      await actions.getByRole('button', { name: /更多操作/ }).click()
      expect(await card.getByRole('button', { name: '撤销配对' }).isVisible()).toBe(true)
      await actions.getByRole('button', { name: /更多操作/ }).click()
      await page.setViewportSize({ width: 460, height: 700 })
      const narrow = (await visual.boundingBox())!
      expect(narrow.y + narrow.height).toBeLessThanOrEqual((await actions.boundingBox())!.y)
      expect(await view.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true)
      await capture('narrow')

      const dialog = view.getByRole('dialog', { name: '连接远程桌面' })
      for (const name of ['书房电脑', '工作电脑']) {
        await action(name).click()
        await dialog.getByText(name, { exact: true }).waitFor()
        expect(await dialog.getByRole('button', { name: '取消连接' }).isVisible()).toBe(true)
        if (name === '书房电脑') await page.keyboard.press('Escape')
        else {
          await page.evaluate(() => window.dispatchEvent(new Event('fixture-unavailable')))
          await dialog.getByRole('alert').waitFor()
          expect(await dialog.getByRole('button', { name: '重试' }).isVisible()).toBe(true)
          await capture('unavailable')
          await dialog.getByRole('button', { name: '返回' }).click()
        }
        await action(name).waitFor()
        expect(await dialog.count()).toBe(0)
        await expect.poll(() => action(name).evaluate(el => el === document.activeElement)).toBe(true)
      }
      // A slow re-mount must respect focus moved elsewhere before the list settles.
      await action('工作电脑').click()
      await dialog.waitFor()
      await page.evaluate(() => sessionStorage.setItem('hold-list', '1'))
      await page.keyboard.press('Escape')
      await action('工作电脑').waitFor()
      expect(await action('工作电脑').isDisabled()).toBe(true)
      const add = devices.getByRole('button', { name: '添加设备' })
      await add.focus()
      await page.evaluate(() => {
        sessionStorage.removeItem('hold-list')
        window.dispatchEvent(new Event('fixture-list-ready'))
      })
      await expect.poll(() => action('工作电脑').isEnabled()).toBe(true)
      expect(await add.evaluate(el => el === document.activeElement)).toBe(true)

      // Removing the selected device cannot focus the action at its old list index.
      await action('书房电脑').click()
      await dialog.waitFor()
      await page.evaluate(() => {
        const key = 'sunday.p2p.devices'
        localStorage.setItem(key, JSON.stringify(JSON.parse(localStorage.getItem(key)!).slice(1)))
      })
      await page.keyboard.press('Escape')
      await expect.poll(() => action('工作电脑').isEnabled()).toBe(true)
      expect(await action('书房电脑').count()).toBe(0)
      expect(await action('工作电脑').evaluate(el => el === document.activeElement)).toBe(false)
      await page.close()
    }
  } finally {
    await browser?.close()
    await server.close()
  }
}, 60_000)
