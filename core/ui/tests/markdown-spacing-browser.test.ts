// @vitest-environment node
import { mkdir } from 'node:fs/promises'
import { join } from 'node:path'
import { chromium } from 'playwright'
import { createServer } from 'vite'
import { expect, it } from 'vitest'

// user:“感觉markdown间距过大，不方便我阅读了”+(在实际聊天样式中测量标题、松散列表和显式换行)。
it('keeps chat Markdown compact before and after a reply finishes streaming', async () => {
  const markdown = [
    '### 附件预览清单', '', '点链接打开预览。  ', '右键可打开文件夹。', '',
    '- 图片：[预览图片](https://example.com/image.png)', '',
    '- 文档：[预览文档](https://example.com/document.pdf)', '',
    '- 表格：[预览表格](https://example.com/table.xlsx)', '',
    '```text', '第一行', '  第二行', '```', '', '预览结束。',
  ].join('\n')
  const fixture = `
    import { createApp, h } from 'vue';
    import MarkdownRenderer from '/src/components/MarkdownRenderer.vue';
    createApp({ render: () => h('main', { class: 'thread' }, [h(MarkdownRenderer, {
      class: 'part-text-content', content: ${JSON.stringify(markdown)}, streaming: location.search === '?streaming',
    })]) }).mount('#app');
  `
  const server = await createServer({
    configFile: 'vite.config.ts', server: { host: '127.0.0.1', port: 0 },
    plugins: [{
      name: 'markdown-spacing-fixture',
      resolveId: id => id === '/markdown-spacing-entry.js' ? '\0markdown-spacing-entry' : undefined,
      load: id => id === '\0markdown-spacing-entry' ? fixture : undefined,
      configureServer(server) {
        server.middlewares.use('/markdown-spacing-test', (_request, response) => {
          response.setHeader('Content-Type', 'text/html')
          response.end('<!doctype html><meta charset="utf-8"><link rel="stylesheet" href="/src/styles/variables.css?direct"><link rel="stylesheet" href="/src/styles/base.css?direct"><link rel="stylesheet" href="/src/styles/layout.css?direct"><link rel="stylesheet" href="/src/styles/message-stream.css?direct"><div id="app" class="workspace-shell"></div><script type="module" src="/markdown-spacing-entry.js"></script>')
        })
      },
    }],
  })
  await server.listen()
  try {
    const browser = await chromium.launch({ executablePath: process.env.LAMTOOLS_TEST_BROWSER })
    try {
      const page = await browser.newPage({ viewport: { width: 720, height: 600 }, reducedMotion: 'reduce' })
      page.setDefaultTimeout(5000)
      for (const mode of ['', '?streaming']) {
        await page.goto(server.resolvedUrls!.local[0] + 'markdown-spacing-test' + mode)
        const article = page.locator('.markdown-body')
        await article.getByText('预览结束。', { exact: true }).waitFor()
        const spacing = await article.evaluate(element => {
          const title = element.querySelector('h3')!.getBoundingClientRect()
          const intro = element.querySelector(':scope > p')!
          const introRect = intro.getBoundingClientRect()
          const list = element.querySelector('ul')!
          const listRect = list.getBoundingClientRect()
          const items = Array.from(element.querySelectorAll(':scope > ul > li'), item => item.getBoundingClientRect())
          const code = element.querySelector('pre code')!
          return {
            titleGap: introRect.top - title.bottom,
            listGap: listRect.top - introRect.bottom,
            itemGap: items[1].top - items[0].bottom,
            lineHeight: parseFloat(getComputedStyle(intro).lineHeight),
            introHeight: introRect.height,
            explicitBreaks: intro.querySelectorAll('br').length,
            code: code.textContent,
          }
        })
        expect(spacing.titleGap).toBeLessThanOrEqual(8)
        expect(spacing.listGap).toBeLessThanOrEqual(8)
        expect(spacing.itemGap).toBeLessThanOrEqual(3)
        expect(spacing.introHeight).toBeCloseTo(2 * spacing.lineHeight)
        expect(spacing.explicitBreaks).toBe(1)
        expect(spacing.code).toContain('第一行\n  第二行')

        const captures = process.env.LAMTOOLS_MARKDOWN_LAYOUT_CAPTURES
        if (!mode && captures) {
          await mkdir(captures, { recursive: true })
          for (const [name, css] of [
            ['01-no-text', '.markdown-body { color: transparent !important; } .markdown-body :is(a,code) { color: transparent !important; }'],
            ['02-title', '.markdown-body :is(p,li,pre,a,code) { color: transparent !important; }'],
            ['03-blur', '.markdown-body { filter: blur(4px); }'],
            ['04-grayscale', '.markdown-body { filter: grayscale(1); }'],
            ['05-original', ''],
          ]) {
            const style = css ? await page.addStyleTag({ content: css }) : null
            await article.screenshot({ path: join(captures, `${name}.png`) })
            await style?.evaluate(element => element.parentNode?.removeChild(element))
          }
        }
      }
    } finally { await browser.close() }
  } finally { await server.close() }
}, 60_000)
