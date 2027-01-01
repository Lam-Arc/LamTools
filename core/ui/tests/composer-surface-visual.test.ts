// @vitest-environment node
import { mkdir } from 'node:fs/promises'
import { join } from 'node:path'
import { chromium } from 'playwright'
import { createServer } from 'vite'
import { expect, it } from 'vitest'

// user:“同时，改为1.75px宽”+(完整、胶囊和小栏都使用 1.75px 描边，接缝只画一条边)。
it('draws an even 1.75px rounded edge and balances the send button', async () => {
  const server = await createServer({ configFile: 'vite.config.ts', server: { host: '127.0.0.1', port: 0 } })
  await server.listen()
  try {
    const browser = await chromium.launch({ executablePath: process.env.LAMTOOLS_TEST_BROWSER })
    try {
      const page = await browser.newPage({ viewport: { width: 1440, height: 1000 }, deviceScaleFactor: 2 })
      await page.goto(server.resolvedUrls!.local[0] + 'design-system.html')
      await page.getByLabel('搜索组件').fill('InlineFileComposer')
      const example = page.locator('.composer-example').first()
      const form = example.locator('form')
      const tray = example.locator('.core-queued-input-tray')
      await form.waitFor()
      expect(await tray.count()).toBe(1)

      const edge = (selector: string) => page.locator(selector).first().evaluate(element => {
        const style = getComputedStyle(element, '::before')
        return {
          background: style.backgroundImage, width: style.paddingTop, bottom: style.paddingBottom,
          mask: style.maskComposite, color: style.backgroundColor, pointerEvents: style.pointerEvents,
          radius: style.borderTopLeftRadius, hostRadius: getComputedStyle(element).borderTopLeftRadius,
        }
      })
      const formEdge = await edge('.composer-example form')
      expect(formEdge.background).toBe('none')
      expect(formEdge.width).toBe('1.75px')
      expect(formEdge.mask).toContain('exclude')
      expect(formEdge.bottom).toBe(formEdge.width)
      expect(formEdge.radius).toBe(formEdge.hostRadius)
      expect(formEdge.pointerEvents).toBe('none')
      expect(await edge('.core-queued-input-tray')).toEqual({ ...formEdge, bottom: '0px' })
      const compactEdge = await edge('[data-gallery-composer-compact] form')
      expect(compactEdge).toEqual({ ...formEdge, radius: compactEdge.hostRadius, hostRadius: compactEdge.hostRadius })

      // user:“让光影效果更弱 上面的小栏 磨砂玻璃化”+(在默认主题下验证较淡的高光和独立的磨砂底板)。
      const material = await example.evaluate(element => {
        const form = getComputedStyle(element.querySelector('form')!)
        const tray = getComputedStyle(element.querySelector('.core-queued-input-tray')!)
        const context = document.createElement('canvas').getContext('2d')!
        context.fillStyle = tray.backgroundColor
        context.fillRect(0, 0, 1, 1)
        return {
          formHighlight: form.backgroundImage,
          formFilter: form.backdropFilter,
          trayFilter: tray.backdropFilter,
          trayAlpha: context.getImageData(0, 0, 1, 1).data[3] / 255,
        }
      })
      expect(material.formHighlight).toContain('rgba(255, 255, 255, 0.03)')
      expect(material.trayFilter).toMatch(/^blur\(/)
      expect(material.trayFilter).not.toBe(material.formFilter)
      expect(material.trayAlpha).toBeGreaterThan(0.5)
      expect(material.trayAlpha).toBeLessThan(0.8)

      const geometry = await example.evaluate(element => {
        const form = element.querySelector('form')!
        const tray = element.querySelector('.core-queued-input-tray')!
        const formRect = form.getBoundingClientRect()
        const trayRect = tray.getBoundingClientRect()
        return {
          formTop: formRect.top, trayBottom: trayRect.bottom,
          leftInset: trayRect.left - formRect.left, rightInset: formRect.right - trayRect.right,
          formRadius: parseFloat(getComputedStyle(form).borderTopLeftRadius),
          trayRadius: parseFloat(getComputedStyle(tray).borderTopLeftRadius),
          trayBottomRadius: getComputedStyle(tray).borderBottomLeftRadius,
        }
      })
      expect(geometry.trayBottom).toBeCloseTo(geometry.formTop)
      expect(geometry.leftInset).toBeCloseTo(geometry.formRadius)
      expect(geometry.rightInset).toBeCloseTo(geometry.formRadius)
      expect(geometry.trayRadius).toBe(geometry.formRadius)
      expect(geometry.trayBottomRadius).toBe('0px')

      const editor = example.getByRole('textbox', { name: '消息输入框' })
      const send = example.getByRole('button', { name: '发送', exact: true })
      // user:“把输入框组件光学对齐一下”+(发送键与工具居中对齐，右侧和底部的可见留白相近)。
      const alignment = await send.evaluate(button => {
        const key = button.getBoundingClientRect()
        const frame = button.closest('form')!.getBoundingClientRect()
        const model = button.closest('form')!.querySelector('.core-model-thinking-menu__trigger')!.getBoundingClientRect()
        return {
          gapDifference: Math.abs(frame.right - key.right - (frame.bottom - key.bottom)),
          centerDifference: Math.abs(key.top + key.height / 2 - model.top - model.height / 2),
        }
      })
      expect(alignment.gapDifference).toBeLessThan(1)
      expect(alignment.centerDifference).toBeLessThan(0.5)
      expect(await example.getByText('DeepSeek V4.1 Flash', { exact: true }).isVisible()).toBe(true)
      expect(await send.isDisabled()).toBe(true)
      await editor.fill('测试发送')
      expect(await send.isEnabled()).toBe(true)

      const captures = process.env.LAMTOOLS_COMPOSER_TEST_CAPTURES
      if (captures) {
        await mkdir(captures, { recursive: true })
        await editor.fill('')
        await editor.blur()
        for (const [name, css] of [
          ['01-no-text', '.composer-example :is(.cm-placeholder, .core-queued-goal-objective, .core-queued-goal-status, .core-queued-goal-cancel, .core-runtime-menu__trigger span, .core-model-thinking-menu__trigger span:not([aria-hidden])) { color: transparent !important; }'],
          ['02-large-text', '.composer-example :is(.core-queued-goal-status, .core-queued-goal-cancel, .core-runtime-menu__trigger span, .core-model-thinking-menu__thinking-label) { color: transparent !important; }'],
          ['03-blur', '.composer-example { filter: blur(5px); }'],
          ['04-grayscale', '.composer-example { filter: grayscale(1); }'],
          ['05-original', ''],
        ]) {
          const style = css ? await page.addStyleTag({ content: css }) : null
          await example.screenshot({ path: join(captures, `${name}.png`), animations: 'disabled' })
          await style?.evaluate(element => element.parentNode?.removeChild(element))
        }
        await editor.fill('测试发送')
      }

      await send.click()
      expect(await example.locator('[data-gallery-composer-sent]').textContent()).toContain('测试发送')
      await tray.getByRole('button', { name: '取消' }).click()
      expect(await tray.count()).toBe(0)
    } finally {
      await browser.close()
    }
  } finally {
    await server.close()
  }
}, 60_000)

// user:“哨兵是否永远高于小栏不会被小栏遮挡？”、“点击后将小栏折叠到一行高”+(验证实际桌面布局中的滚动终点和折叠动作)。
it('keeps the followed tail above the tray in regular and split layouts while the tray changes height', async () => {
  const server = await createServer({
    configFile: 'vite.config.ts', server: { host: '127.0.0.1', port: 0 },
    plugins: [{
      name: 'composer-tray-fixture',
      configureServer(server) {
        server.middlewares.use('/composer-tray-test', (_request, response) => {
          response.setHeader('Content-Type', 'text/html')
          response.end('<!doctype html><meta charset="utf-8"><div id="app"></div><script type="module" src="/tests/fixtures/composer-tray-page.ts"></script>')
        })
      },
    }],
  })
  await server.listen()
  try {
    const browser = await chromium.launch({ executablePath: process.env.LAMTOOLS_TEST_BROWSER })
    try {
      const page = await browser.newPage({ viewport: { width: 1280, height: 800 }, reducedMotion: 'reduce' })
      page.setDefaultTimeout(3000)
      // Cold Vite transforms may take longer than the interaction budget.
      page.setDefaultNavigationTimeout(20_000)
      const captures = process.env.LAMTOOLS_COMPOSER_TEST_CAPTURES
      for (const layout of ['', '?split', '?narrow']) {
        await page.setViewportSize({ width: layout === '?narrow' ? 620 : 1280, height: 800 })
        await page.goto(server.resolvedUrls!.local[0] + 'composer-tray-test' + layout)
        const triggerFixture = (name: string) => page.getByRole('button', { name }).evaluate(button => (button as HTMLButtonElement).click())
        await triggerFixture('跟随到底')
        expect(await page.locator('.workspace-shell--split').count()).toBe(layout === '?split' ? 1 : 0)
        await expect.poll(() => page.locator('.thread-bottom-sentinel').evaluate(sentinel => {
          const marker = sentinel.getBoundingClientRect()
          const viewport = sentinel.parentElement!.getBoundingClientRect()
          return marker.top >= viewport.top && marker.bottom <= viewport.bottom + 1
        })).toBe(true)
        await triggerFixture('显示目标与排队')
        const tray = page.locator('.core-queued-input-tray')
        const toggle = tray.getByRole('button', { name: '折叠', exact: true })
        const clearance = () => page.locator('.thread-bottom-sentinel').evaluate(sentinel => {
          const marker = sentinel.getBoundingClientRect()
          const viewport = sentinel.parentElement!.getBoundingClientRect()
          const handle = document.querySelector('.core-queued-input-fold')!.getBoundingClientRect()
          const main = sentinel.closest('.workspace-main')!
          return {
            visible: marker.top >= viewport.top && marker.bottom <= viewport.bottom + 1,
            gap: handle.top - marker.bottom,
            padding: getComputedStyle(main).paddingBottom,
            clearance: getComputedStyle(main).getPropertyValue('--composer-queue-clearance'),
            markerBottom: marker.bottom, viewportBottom: viewport.bottom, handleTop: handle.top,
            mainBottom: main.getBoundingClientRect().bottom, mainTop: main.getBoundingClientRect().top,
            following: sentinel.parentElement!.dataset.follow,
            scrollTop: sentinel.parentElement!.scrollTop,
            maxScrollTop: sentinel.parentElement!.scrollHeight - sentinel.parentElement!.clientHeight,
          }
        })
        await expect.poll(async () => {
          const marker = await clearance()
          return marker.visible && marker.gap >= 0 ? 'clear' : JSON.stringify(marker)
        }, { message: `tail clearance (${layout || 'regular'})` }).toBe('clear')
        expect(await tray.locator('.core-queued-input-row:visible').count()).toBe(2)
        expect(await toggle.getAttribute('aria-expanded')).toBe('true')
        // user:“用渐隐而不是强制截断”“缩小‘v’的胶囊大小”+(桌面消息在底部淡出，折叠键保留原点击范围)。
        const thread = page.locator('.thread:has(> .thread-bottom-sentinel)')
        expect(await thread.evaluate(element => getComputedStyle(element).maskImage)).toMatch(/rgb\(0, 0, 0\) calc\(100% - 24px\), rgba\(0, 0, 0, 0\) 100%/)
        expect(await toggle.evaluate(button => {
          const capsule = getComputedStyle(button, '::before')
          const area = button.getBoundingClientRect()
          return { inset: capsule.inset, width: area.width, height: area.height }
        })).toEqual({ inset: '4px', width: 32, height: 24 })

        const capture = async (name: string) => {
          if (!captures || layout !== '?split') return
          const host = await page.locator('.composer-queue-panel-host').boundingBox()
          const composer = await page.locator('form.floating-composer').boundingBox()
          if (!host || !composer) throw new Error('Composer stack is missing')
          await page.screenshot({ path: join(captures, name), clip: {
            x: composer.x - 8, y: host.y - 20, width: composer.width + 16,
            height: composer.y + composer.height - host.y + 28,
          } })
        }
        await capture('06-queue-expanded.png')
        const expandedHeight = (await tray.boundingBox())!.height
        await toggle.click()
        const expand = tray.getByRole('button', { name: '展开', exact: true })
        expect(await expand.getAttribute('aria-expanded')).toBe('false')
        expect(await expand.locator('svg').evaluate(icon => getComputedStyle(icon).transform)).toBe('matrix(-1, 0, 0, -1, 0, 0)')
        expect((await tray.boundingBox())!.height).toBeLessThan(expandedHeight)
        expect(await tray.locator('.core-queued-input-row:visible').count()).toBe(0)
        expect(await tray.getByText('整理项目资料并列出下一步').isVisible()).toBe(true)
        const checkClearance = (state: string) => expect.poll(async () => {
          const marker = await clearance()
          return marker.visible && marker.gap >= 0 ? 'clear' : JSON.stringify(marker)
        }, { message: `tail clearance (${layout || 'regular'}, ${state})` }).toBe('clear')
        await checkClearance('collapsed')
        await capture('07-queue-collapsed.png')
        await tray.getByRole('button', { name: '取消' }).click()
        expect(await tray.locator('.core-queued-input-row:visible').allTextContents()).toEqual([expect.stringContaining('先整理现有资料')])
        await expand.click()
        expect(await tray.locator('.core-queued-input-row:visible').count()).toBe(2)
        await checkClearance('reopened')
        await thread.hover()
        await page.mouse.wheel(0, -2000)
        await expect.poll(() => thread.getAttribute('data-follow')).toBe('false')
        await expect.poll(() => thread.evaluate(element => element.scrollTop)).toBe(0)
        await triggerFixture('清空小栏')
        await expect.poll(() => tray.count()).toBe(0)
        await expect.poll(() => thread.evaluate(element => element.scrollTop)).toBe(0)
      }
    } finally {
      await browser.close()
    }
  } finally {
    await server.close()
  }
}, 60_000)


it('keeps mobile G2 composer single-line until real text wraps, then shrinks again', async () => {
  const server = await createServer({
    configFile: 'vite.config.ts', server: { host: '127.0.0.1', port: 0 },
    plugins: [{ name: 'mobile-composer-fixture', configureServer(server) {
      server.middlewares.use('/mobile-composer-test', (_request, response) => {
        response.setHeader('Content-Type', 'text/html')
        response.end('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><div id="app"></div><script type="module" src="/tests/fixtures/composer-tray-page.ts"></script>')
      })
    } }],
  })
  await server.listen()
  try {
    const browser = await chromium.launch({ executablePath: process.env.LAMTOOLS_TEST_BROWSER })
    try {
      const page = await browser.newPage({ viewport: { width: 412, height: 892 }, reducedMotion: 'reduce' })
      for (const [width, height] of [[320, 640], [412, 892], [892, 412]]) {
        await page.setViewportSize({ width, height })
        await page.goto(server.resolvedUrls!.local[0] + 'mobile-composer-test?mobile')
        const composer = page.locator('.composer-bar--floating')
        await composer.waitFor()
        const geometry = await composer.evaluate(form => {
          const style = getComputedStyle(form)
          const bounds = form.getBoundingClientRect()
          return { radius: style.borderTopLeftRadius, edgeRadius: getComputedStyle(form,'::before').borderTopLeftRadius,
            left: bounds.left, right: bounds.right, viewport: window.innerWidth }
        })
        expect(geometry.radius).toBe('26px')
        expect(geometry.edgeRadius).toBe(geometry.radius)
        expect(geometry.left).toBeGreaterThanOrEqual(0)
        expect(geometry.right).toBeLessThanOrEqual(geometry.viewport + 1)
        const card = composer.locator('.composer-mobile-card')
        const editor = composer.locator('.cm-content')
        const plus = composer.locator('.composer-attachment-button')
        const send = composer.locator('.core-send-stop-button')
        const secondary = composer.locator('.composer-mobile-secondary')
        await expect.poll(() => card.evaluate(e => e.classList.contains('is-expanded'))).toBe(false)
        expect(await secondary.isVisible()).toBe(false)
        expect(await plus.isVisible()).toBe(true)
        expect(await send.isVisible()).toBe(true)
        const emptyHeight = (await composer.boundingBox())!.height
        expect(emptyHeight).toBeLessThanOrEqual(60)
        await editor.fill('你好 Sunday')
        await expect.poll(() => card.evaluate(e => e.classList.contains('is-expanded'))).toBe(false)
        expect((await composer.boundingBox())!.height).toBeCloseTo(emptyHeight, 0)
        expect(await send.isEnabled()).toBe(true)
        const compactTextWidth = (await editor.boundingBox())!.width
        const glyph = await send.evaluate(button => {
          const style = getComputedStyle(button, '::before')
          return { width: style.width, height: style.height, button: button.getBoundingClientRect().width }
        })
        expect(glyph).toEqual({ width: '20px', height: '20px', button: 36 })
        await plus.click()
        expect(await composer.locator('.attachment-source__menu').isVisible()).toBe(true)
        await editor.click()
        await page.getByRole('button', { name: 'Input options' }).click()
        expect(await secondary.isVisible()).toBe(true)
        await page.getByRole('button', { name: 'Input options' }).click()
        expect(await secondary.isVisible()).toBe(false)
        await editor.fill('这是一段需要自然换行的中文内容。'.repeat(3))
        await expect.poll(() => card.evaluate(e => e.classList.contains('is-expanded'))).toBe(true)
        expect(await secondary.isVisible()).toBe(true)
        expect((await editor.boundingBox())!.width).toBeGreaterThan(compactTextWidth + 40)
        const plusBox = (await plus.boundingBox())!
        const sendBox = (await send.boundingBox())!
        expect(Math.abs((plusBox.y + plusBox.height / 2) - (sendBox.y + sendBox.height / 2))).toBeLessThan(1)
        expect((await editor.boundingBox())!.y + (await editor.boundingBox())!.height).toBeLessThanOrEqual(plusBox.y)
        expect(await composer.evaluate(form => getComputedStyle(form).borderTopLeftRadius)).toBe('24px')
        expect((await composer.boundingBox())!.height).toBeGreaterThan(emptyHeight + 20)
        const captures = process.env.LAMTOOLS_COMPOSER_TEST_CAPTURES
        if (captures && width === 412) {
          await mkdir(captures, { recursive: true })
          await composer.screenshot({ path: join(captures, 'mobile-composer-expanded.png') })
        }
        const threshold = 'W'.repeat(Math.ceil(compactTextWidth / 13) + 2)
        await editor.fill(threshold)
        await expect.poll(() => card.evaluate(e => e.classList.contains('is-expanded'))).toBe(true)
        await page.waitForTimeout(150)
        expect(await card.evaluate(e => e.classList.contains('is-expanded'))).toBe(true)
        await editor.fill('短句')
        await expect.poll(() => card.evaluate(e => e.classList.contains('is-expanded'))).toBe(false)
        expect(await secondary.isVisible()).toBe(false)
        expect((await composer.boundingBox())!.height).toBeCloseTo(emptyHeight, 0)

        if (captures && width === 412) {
          await mkdir(captures, { recursive: true })
          await composer.screenshot({ path: join(captures,'mobile-composer-radius.png') })
        }
      }
      await page.setViewportSize({width: 412, height: 892})
      await page.goto(server.resolvedUrls!.local[0] + 'mobile-composer-test?mobile-compact')
      const compact = page.locator('.composer-bar--compact')
      await compact.waitFor()
      expect(await compact.evaluate(form => getComputedStyle(form).borderTopLeftRadius)).toBe('9999px')
      const touch = await browser.newPage({ viewport: { width: 412, height: 892 }, isMobile: true, hasTouch: true, reducedMotion: 'reduce' })
      await touch.goto(server.resolvedUrls!.local[0] + 'mobile-composer-test?mobile')
      const touchEditor = touch.locator('.composer-mobile-card .cm-content')
      await touchEditor.fill('你好 Sunday')
      const touchSend = touch.locator('.composer-mobile-card .core-send-stop-button')
      expect(await touchSend.evaluate(button => ({ coarse: matchMedia('(pointer: coarse)').matches,
        glyph: getComputedStyle(button, '::before').width, button: button.getBoundingClientRect().width })))
        .toEqual({ coarse: true, glyph: '20px', button: 36 })
      if (process.env.LAMTOOLS_COMPOSER_TEST_CAPTURES) {
        await touch.locator('.composer-bar--floating').screenshot({ path: join(process.env.LAMTOOLS_COMPOSER_TEST_CAPTURES, 'mobile-send-glyph.png') })
      }
      await touch.close()
      const motion = await browser.newPage({ viewport: { width: 412, height: 892 }, isMobile: true, hasTouch: true, reducedMotion: 'no-preference' })
      await motion.addInitScript(() => {
        const original = Element.prototype.animate
        const events: Array<{ selector: string, frames: unknown, finished: boolean }> = []
        Object.assign(window, { composerMorphEvents: events })
        Element.prototype.animate = function(frames, options) {
          const animation = original.call(this, frames, options)
          if (this.matches('.composer-bar--floating, .composer-mobile-card')) {
            const event = { selector: this.className, frames, finished: false }
            events.push(event)
            void animation.finished.then(() => { event.finished = true }).catch(() => {})
          }
          return animation
        }
      })
      await motion.goto(server.resolvedUrls!.local[0] + 'mobile-composer-test?mobile')
      const motionEditor = motion.locator('.composer-mobile-card .cm-content')
      const motionCard = motion.locator('.composer-mobile-card')
      const motionForm = motion.locator('.composer-bar--floating')
      await motionEditor.fill('Short')
      await expect.poll(() => motionCard.evaluate(e => e.classList.contains('is-expanded'))).toBe(false)
      await motion.waitForTimeout(80)
      const initialHeight = (await motionForm.boundingBox())!.height
      await motionEditor.fill('A long draft that wraps naturally across the mobile composer width. '.repeat(3))
      await expect.poll(() => motionCard.evaluate(e => e.classList.contains('is-expanded'))).toBe(true)
      await expect.poll(() => motion.evaluate(() => (window as any).composerMorphEvents.filter((event: any) => event.finished).length)).toBe(2)
      const expandedHeight = (await motionForm.boundingBox())!.height
      expect(expandedHeight).toBeGreaterThan(initialHeight + 20)
      await motionEditor.fill('Short')
      await expect.poll(() => motionCard.evaluate(e => e.classList.contains('is-expanded'))).toBe(false)
      await expect.poll(() => motion.evaluate(() => (window as any).composerMorphEvents.filter((event: any) => event.finished).length)).toBe(4)
      expect((await motionForm.boundingBox())!.height).toBeCloseTo(initialHeight, 0)
      expect(await motionEditor.evaluate(e => document.activeElement === e)).toBe(true)
      await motion.close()

    } finally { await browser.close() }
  } finally { await server.close() }
}, 60_000)
