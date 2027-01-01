// @vitest-environment node
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

describe('full-area button reuse', () => {
  it('reuses the full-area recipe in scheduling and remote desktop views', () => {
    const base = resolve(import.meta.dirname, '../src')
    // user:“优化现有的，但是不加新功能”+(核对当前仍引入同一按钮配方的两个页面。)
    for (const name of ['RemoteDesktopView.vue', 'CoreArrangeManager.vue']) {
      const source = readFileSync(resolve(base, 'components', name), 'utf8')
      expect(source).toContain('styles/full-area-buttons.css')
      expect(source).not.toContain('.quiet-button.danger:hover:not(:disabled)')
    }
    const styles = readFileSync(resolve(base, 'styles/full-area-buttons.css'), 'utf8')
    expect(styles).toContain('.quiet-button.danger:hover:not(:disabled)')
    expect(styles).toContain('var(--theme-control-text)')
  })
})
