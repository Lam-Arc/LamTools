/**
 * 样式运行时 —— 资料库 › 样式的样本要「所见即所得」。
 *
 * 样本是按真实选择器还原出来的标签，只有当这份样式表也被真正加载时才能渲染成界面。
 * 这些样式表本来就在应用里（多数由各自组件引入），这里统一收一次，保证任何时候打开样式区
 * 看到的都是全项目的样式，而不是「只加载过的那部分」。
 */
// user:“优化现有的，但是不加新功能”+(组件私有样式只作用于资料样本，打开资料库不能改变其他页面的同名表单。)
import.meta.glob([
  '../styles/*.css',
  '!../styles/core-model-catalog.css',
  '!../styles/core-settings-*.css',
  '!../styles/plugin-editor-*.css',
], { eager: true })
import.meta.glob(['../pet/ui/*.css', '../study/*.css'], { eager: true })

const specimens = import.meta.glob<string>([
  '../styles/core-model-catalog.css',
  '../styles/core-settings-*.css',
  '../styles/plugin-editor-*.css',
], { eager: true, query: '?raw', import: 'default' })

if (typeof document !== 'undefined') {
  // Only bundled component CSS is used here. Vue's :deep() has no meaning in
  // the specimen markup, which uses the same classes without data-v attributes.
  const rules = Object.values(specimens).join('\n').replace(/:deep\(([\w. :_-]+)\)/g, '$1')
  const roots = '.style-specimen-item, .spec-live'
  const scope = 'CSSScopeRule' in globalThis ? '@scope (' + roots + ')' : ':where(' + roots + ')'
  const css = scope + '{\n' + rules + '\n}'
  // Desktop CSP may require a nonce for inline styles. Reuse the constructed
  // stylesheet approach used for Markdown, and release it on hot replacement.
  if ('adoptedStyleSheets' in document && typeof CSSStyleSheet.prototype.replaceSync === 'function') {
    const sheet = new CSSStyleSheet()
    sheet.replaceSync(css)
    document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet]
    import.meta.hot?.dispose(() => {
      document.adoptedStyleSheets = document.adoptedStyleSheets.filter(item => item !== sheet)
    })
  } else {
    const style = document.createElement('style')
    style.nonce = document.querySelector<HTMLStyleElement>('style[nonce]')?.nonce ?? ''
    style.textContent = css
    document.head.appendChild(style)
    import.meta.hot?.dispose(() => style.remove())
  }
}
