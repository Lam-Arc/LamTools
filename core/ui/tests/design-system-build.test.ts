import { describe, expect, it } from 'vitest'
import { build } from 'vite'

describe('standalone gallery build', () => {
  it('bundles Vue and uses relative asset URLs for hosting under any path', async () => {
    const result = await build({ configFile: 'vite.config.design-system.ts', build: { write: false } })
    // user:“优化现有的，但是不加新功能”+(一次性构建必须产生实际输出，不能把监听器当作产物。)
    const outputs = (Array.isArray(result) ? result : [result]).flatMap(item => {
      if (!('output' in item)) throw new Error('Expected a one-shot gallery build, received a watcher')
      return item.output
    })
    expect(outputs.filter(item => item.type === 'asset').map(item => item.fileName)).toContain('design-system.html')
    const html = outputs.find(item => item.type === 'asset' && item.fileName === 'design-system.html')
    const js = outputs.find(item => item.type === 'chunk' && item.isEntry)
    expect(html && html.type === 'asset' ? String(html.source) : '').toMatch(/src="\.\/assets\//)
    expect(js && js.type === 'chunk' ? js.imports : []).not.toContain('vue')
  }, 30000)
})
