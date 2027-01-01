// @vitest-environment node
import { join } from 'node:path'
import { chromium, type Locator, type Page } from 'playwright'
import { createServer } from 'vite'
import { expect, it } from 'vitest'

// user:“每一页都要按照这种方式处理一下”“把这整张图模糊之后”+(每个阶段保存三种文字状态和整屏模糊图。)
async function captureVisualStates(page: Page, scope: Locator, stage: string) {
  const destination = process.env.LAMTOOLS_ONBOARDING_VISUAL_DIR
  if (!destination) return
  await page.mouse.move(1, 1)
  await page.screenshot({ path: join(destination, stage + '-full.png') })
  for (const variant of ['no-text', 'headlines'] as const) {
    await scope.evaluate((element, onlyHeadlines) => {
      const walker = document.createTreeWalker(element, NodeFilter.SHOW_TEXT)
      const nodes: Text[] = []
      while (walker.nextNode()) {
        const node = walker.currentNode as Text
        if (node.data.trim() && !(onlyHeadlines && node.parentElement?.closest('h1,h2'))) nodes.push(node)
      }
      for (const node of nodes) {
        const mask = document.createElement('span')
        mask.dataset.visualMask = ''
        mask.style.color = 'transparent'
        node.replaceWith(mask)
        mask.append(node)
      }
      element.setAttribute('data-visual-mask-fields', '')
    }, variant === 'headlines')
    const fieldMask = await page.addStyleTag({
      content: '[data-visual-mask-fields] :is(input, textarea) { color: transparent !important; } [data-visual-mask-fields] :is(input, textarea)::placeholder { color: transparent !important; }',
    })
    await page.screenshot({ path: join(destination, stage + '-' + variant + '.png') })
    await fieldMask.evaluate(node => node.parentNode?.removeChild(node))
    await scope.evaluate(element => {
      element.removeAttribute('data-visual-mask-fields')
      element.querySelectorAll('[data-visual-mask]').forEach(node => node.replaceWith(...node.childNodes))
    })
  }
  const blur = await page.addStyleTag({
    content: 'body::after { content: ""; position: fixed; inset: 0; z-index: 99999; pointer-events: none; backdrop-filter: blur(20px); }',
  })
  await page.screenshot({ path: join(destination, stage + '-blur.png') })
  await blur.evaluate(node => node.parentNode?.removeChild(node))
  const grayscale = await page.addStyleTag({ content: 'html { filter: grayscale(1); }' })
  await page.screenshot({ path: join(destination, stage + '-gray.png') })
  await grayscale.evaluate(node => node.parentNode?.removeChild(node))
}

// user:“假设完全没有文字/仅大字/少量小字的情况下，能不能大概猜到要干什么”+(检查三种文字密度下的同一版式及分步反馈。)
it('keeps the two paths visually distinct at three text densities', async () => {
  const entry = 'virtual:onboarding-first-screen'
  const server = await createServer({
    configFile: 'vite.config.ts',
    server: { port: 0 },
    optimizeDeps: { noDiscovery: true, include: ['vue', 'lucide-vue-next'] },
    plugins: [{
      name: 'onboarding-screen-test',
      resolveId(id) { if (id === entry) return '\0' + entry },
      load(id) {
        if (id !== '\0' + entry) return
        return `
          import { createApp, h, ref } from 'vue'
          import CoreStartPage from '@/components/CoreStartPage.vue'
          import OnboardingWizard from '@/components/OnboardingWizard.vue'
          import { SUNDAY_LIGHT_THEME, SUNDAY_DARK_THEME, themeToCSSVars } from '@/helpers/theme.ts'
          import '@/styles/variables.css'
          import '@/styles/base.css'
          import '@/styles/sunday-button.css'
          import '@/styles/ui-select.css'
          const stage = ref('setup')
          createApp({ render: () => {
            if (stage.value === 'setup') return h(OnboardingWizard, {
              firstRun: true, theme: SUNDAY_LIGHT_THEME, save: async payload => {
                if (payload.api_key === 'rejected-demo-key') throw new Error('服务商拒绝了 API Key')
              },
              onFinish: () => { stage.value = 'project' },
            })
            const surface = { ...themeToCSSVars(SUNDAY_DARK_THEME), width: '100%', height: '100vh' }
            if (stage.value === 'project') return h('div', { style: surface }, [
              h(CoreStartPage, { onNewProject: () => { stage.value = 'conversation' } }),
            ])
            return h('main', { class: 'review-conversation', style: {
              ...surface, display: 'grid', placeItems: 'end center',
              background: 'var(--theme-main-background)', color: 'var(--theme-main-text)',
            } }, [
              h('div', { style: { width: 'min(640px, 90%)', paddingBlock: '24px' } }, [
                h('textarea', { placeholder: '给 Sunday 发送任务…', rows: 3, style: {
                  width: '100%', marginTop: '8px', background: 'var(--theme-composer-background)',
                  color: 'var(--theme-composer-text)', padding: '12px', borderRadius: '12px',
                } }),
              ]),
            ])
          } }).mount('#app')
        `
      },
    }],
  })
  await server.listen()
  try {
    const browser = await chromium.launch({ headless: true })
    try {
      const page = await browser.newPage({ viewport: { width: 1280, height: 800 }, reducedMotion: 'reduce' })
      const url = server.resolvedUrls!.local[0] + 'onboarding-first-screen.html'
      await page.route(url, route => route.fulfill({ contentType: 'text/html', body: `<!doctype html><meta charset="utf-8"><div id="app"></div><script type="module" src="/@id/${entry}"></script>` }))
      await page.goto(url)
      const dialog = page.getByRole('dialog', { name: '新人引导' })
      const left = dialog.locator('.onboarding-direct')
      const right = dialog.locator('.onboarding-setup')
      const background = await dialog.evaluate(element => {
        const left = element.querySelector('.onboarding-direct')!
        const right = element.querySelector('.onboarding-setup')!
        return {
          left: getComputedStyle(left).backgroundColor,
          right: getComputedStyle(right).backgroundColor,
          adjacent: left.getBoundingClientRect().right === right.getBoundingClientRect().left,
        }
      })
      expect(background).toEqual({ left: 'rgb(255, 255, 255)', right: 'rgb(16, 16, 16)', adjacent: true })
      expect(await right.locator('.ui-select-trigger').evaluate(element => getComputedStyle(element).backgroundColor)).toBe('rgb(255, 255, 255)')

      expect(await left.locator('.onboarding-entry-icon svg').isVisible()).toBe(true)
      expect(await right.locator('li[aria-current="step"] svg').isVisible()).toBe(true)
      expect(await left.locator('[data-onboarding-direct] svg').isVisible()).toBe(true)
      // user:“右下按钮铺满整行…语言配置应该在真·首屏，而且标题中英双语，语言选项使用对应语言”。
      expect(await left.locator('h1 [lang="zh-Hans"]').textContent()).toBe('直接开始')
      expect(await left.locator('h1 [lang="en"]').textContent()).toBe('Start now')
      expect(await right.locator('h2 [lang="en"]').textContent()).toBe('Connect your first model')
      const language = left.getByRole('button', { name: 'Language / 语言' })
      await language.click()
      const menu = page.locator('.ui-select-menu')
      expect(await menu.getByRole('button').allTextContents()).toEqual(['简体中文', '繁體中文', '日本語', 'English'])
      await menu.getByRole('button', { name: '简体中文' }).click()
      await menu.waitFor({ state: 'detached' })

      const buttonFillsRow = async () => right.locator('.onboarding-actions').evaluate(actions => {
        const row = actions.getBoundingClientRect()
        const button = actions.querySelector('button')!.getBoundingClientRect()
        return Math.abs(row.left - button.left) < 1 && Math.abs(row.right - button.right) < 1
      })
      expect(await buttonFillsRow()).toBe(true)
      const panel = (await left.boundingBox())!
      const entryIcon = (await left.locator('.onboarding-entry-icon').boundingBox())!
      expect(Math.abs(panel.x + panel.width / 2 - entryIcon.x - entryIcon.width / 2)).toBeLessThan(12)
      const stepTop = async () => (await right.locator('.onboarding-steps').boundingBox())!.y
      await captureVisualStates(page, dialog, '01-model')

      // user:“你自行优化吧”+(自定义一键展开，宽屏两列，小桌面窗口能回到单列。)
      const service = right.getByRole('button', { name: '模型服务' })
      const customAction = right.getByRole('button', { name: '自定义服务' })
      expect(await customAction.isVisible()).toBe(true)
      await service.click()
      expect(await menu.getByRole('button', { name: /自定义/ }).count()).toBe(0)
      await page.keyboard.press('Escape')
      await menu.waitFor({ state: 'detached' })
      await customAction.click()
      // user:“仅真首屏白屏部分大屏，后续白屏缩小为一个‘快速开始’圆形按钮”。
      const quickStart = dialog.getByRole('button', { name: '快速开始' })
      const circle = (await quickStart.boundingBox())!
      expect(Math.abs(circle.width - circle.height)).toBeLessThan(1)
      expect(await left.locator('.onboarding-direct-content').count()).toBe(0)
      expect(await language.count()).toBe(0)
      expect((await right.boundingBox())!.width).toBe(1280)
      const configuration = (await right.locator('.onboarding-setup-content').boundingBox())!
      expect(configuration.width).toBeGreaterThan(440)
      expect(Math.abs(configuration.x + configuration.width / 2 - 640)).toBeLessThan(2)
      const compactStepTop = await stepTop()
      const name = right.getByLabel('服务名称')
      const modelId = right.getByLabel('模型 ID')
      const firstField = (await name.boundingBox())!
      const secondField = (await modelId.boundingBox())!
      expect(Math.abs(firstField.y - secondField.y)).toBeLessThan(1)
      expect(firstField.x + firstField.width).toBeLessThan(secondField.x)
      expect(await buttonFillsRow()).toBe(true)
      await expect.poll(() => right.evaluate(element => element.scrollHeight === element.clientHeight)).toBe(true)
      await name.fill('Example')
      await right.getByLabel('服务地址').fill('https://example.com/v1')
      await modelId.fill('chat')
      await captureVisualStates(page, dialog, '02-custom-fields')
      await page.setViewportSize({ width: 380, height: 740 })
      await expect.poll(async () => ((await modelId.boundingBox())?.y ?? 0) - ((await name.boundingBox())?.y ?? 0)).toBeGreaterThan(20)
      await page.setViewportSize({ width: 1280, height: 800 })
      const secret = right.getByLabel('API Key')
      await secret.fill('rejected-demo-key')
      await right.getByRole('button', { name: '验证并继续' }).click()
      expect(await right.getByRole('alert').innerText()).toBe('服务商拒绝了 API Key')
      expect(await secret.getAttribute('type')).toBe('password')
      expect(await secret.inputValue()).toBe('rejected-demo-key')
      expect(await right.getByLabel('模型 ID').inputValue()).toBe('chat')

      await right.getByRole('button', { name: '选择预设' }).click()
      const deepSeek = menu.locator('button[data-option-id="deepseek"]')
      expect(await deepSeek.getByText('DeepSeek', { exact: true }).isVisible()).toBe(true)
      await deepSeek.click()
      await page.locator('.ui-select-menu').waitFor({ state: 'detached' })
      expect(await right.getByRole('alert').count()).toBe(0)
      expect(await secret.inputValue()).toBe('')
      expect(await right.getByLabel('服务地址').count()).toBe(0)
      await right.getByLabel('API Key').fill('example-key')
      await right.evaluate(element => { element.scrollTop = 0 })
      expect(Math.abs(await stepTop() - compactStepTop)).toBeLessThan(2)
      await captureVisualStates(page, dialog, '02-model-fields')
      await right.getByRole('button', { name: '验证并继续' }).click()
      await right.getByRole('heading', { name: /代理偏好/ }).waitFor()
      expect(Math.abs(await stepTop() - compactStepTop)).toBeLessThan(2)
      expect(await right.locator('h2 [lang="en"]').textContent()).toBe('Agent preferences')
      expect(await quickStart.isVisible()).toBe(true)
      expect(await buttonFillsRow()).toBe(true)
      expect(await right.getByRole('button', { name: '默认审批' }).isVisible()).toBe(true)
      expect(await right.getByRole('textbox', { name: '全局约束' }).isVisible()).toBe(true)
      expect(await right.getByRole('switch', { name: '主动记忆' }).isChecked()).toBe(true)
      await captureVisualStates(page, dialog, '03-parameters')

      await right.getByRole('button', { name: '完成配置' }).click()
      const project = page.locator('[data-core-start-page]')
       expect(await project.locator('[data-start-new-project]').isVisible()).toBe(true)
      await captureVisualStates(page, project, '04-project')
      await project.getByRole('button', { name: '新建项目' }).click()
      const conversation = page.locator('.review-conversation')
       expect(await conversation.locator('textarea').isVisible()).toBe(true)
      await captureVisualStates(page, conversation, '05-message')

      // user:“优化现有的，但是不加新功能”+(桌面版还显示本地模型入口，验证按钮也要在常用窗口高度内完整可见。)
      await page.addInitScript(() => {
        Object.assign(window, { __TAURI_INTERNALS__: { invoke: async () => null } })
      })
      await page.reload()
      await customAction.click()
      const local = right.locator('[data-local-models]')
      expect(await local.isVisible()).toBe(true)
      const submit = right.locator('[data-onboarding-submit]')
      for (const [width, height] of [[1280, 800], [1366, 768], [1280, 720]]) {
        await page.setViewportSize({ width, height })
        await expect.poll(() => right.evaluate(el => el.scrollHeight - el.clientHeight)).toBe(0)
        const action = (await submit.boundingBox())!
        expect(action.y + action.height).toBeLessThanOrEqual(height)
        expect(action.height).toBeGreaterThanOrEqual(42)
        expect((await quickStart.boundingBox())!.x + circle.width).toBeLessThan((await right.locator('.onboarding-steps').boundingBox())!.x)
      }
      await captureVisualStates(page, dialog, '06-custom-desktop')
      await page.setViewportSize({ width: 380, height: 740 })
      expect(await stepTop()).toBeGreaterThan(circle.y + circle.height)
      await submit.scrollIntoViewIfNeeded()
      expect(await right.evaluate(el => el.scrollTop)).toBeGreaterThan(0)
      expect(await submit.evaluate(el => el.getBoundingClientRect().bottom <= innerHeight)).toBe(true)
      const narrowQuick = (await quickStart.boundingBox())!
      expect((await right.boundingBox())!.y).toBeGreaterThanOrEqual(narrowQuick.y + narrowQuick.height)
      await captureVisualStates(page, dialog, '07-custom-narrow')
    } finally {
      await browser.close()
    }
  } finally {
    await server.close()
  }
}, 45_000)
