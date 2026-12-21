import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const source = (name: string) => readFileSync(resolve(import.meta.dirname, '../src', name), 'utf8')

// user:“桌面端的通用 UI 也公式化过一遍，粒度细到每个页面都要看，并处理可能存在的 UI 问题”+(保护逐页审查修正的入口和操作层级)。
describe('desktop page audit', () => {
  it('gives the empty start page a single available action and omits empty sidebar decoration', () => {
    const page = source('components/CoreStartPage.vue')
    expect(page).not.toContain('core-start-page-backdrop')
    expect(page).toMatch(/v-if="hasProject"\s+class="core-start-page-action secondary"/)
    expect(source('app/LamToolsApp.vue')).not.toContain('sidebar-empty-backdrop')
  })

  it('starts desktop project creation with the required fields visible', () => {
    const app = source('app/LamToolsApp.vue')
    expect(app).toMatch(/<CoreProjectCreate\b[^>]*\scompact\s/)
  })

  it('gives the remote page a single title and QR a distinct icon and bounded width', () => {
    expect(source('components/AccountShell.vue')).toContain(':hide-title="props.bandActions"')
    const panel = source('components/RemoteConnectionPanel.vue')
    expect(panel).toMatch(/data-p2p-generate[\s\S]*?<QrCode /)
    expect(panel).not.toContain('is-primary is-wide')
  })

  it('preserves the remote primary button contrast on hover', () => {
    const panel = source('components/RemoteConnectionPanel.vue')
    expect(panel).toMatch(/\.device-page__button:not\(\.is-primary\):hover:not\(:disabled\)/)
    expect(panel).toMatch(/\.device-page__button\.is-primary:hover:not\(:disabled\) \{\s*filter:/)
  })

  it('keeps desktop create-task submission by its form', () => {
    expect(source('components/CoreArrangeManager.vue')).toMatch(/class="arrange-create-actions"[^>]*>[\s\S]*?@click="submitForm"/)
  })

  it('uses main-surface colors for unselected approval presets', () => {
    const css = source('styles/core-settings-permissions.css')
    expect(css).toMatch(/\.permission-choice \{[^}]*color: var\(--permission-main-text\);/)
    expect(css).toMatch(/\.permission-choice\.is-selected \{[^}]*color: var\(--permission-control-text\);/)
  })

  it('keeps the Wiki retry next to its single error message', () => {
    const page = source('components/WikiView.vue')
    expect(page.match(/t\('文档列表读取失败'\)/g)).toHaveLength(1)
    expect(page).toMatch(/v-else-if="navError"[\s\S]*?data-wiki-retry/)
  })

  it('keeps the native notes folder picker in the rail even with no groups', () => {
    const notes = source('components/LibraryNotesView.vue')
    expect(notes).toMatch(/class="wiki-rail-head notes-rail-head"[^>]*>[\s\S]*?type="search"[\s\S]*?@click="chooseRoot"/)
    expect(notes).toContain('await pickDirectory()')
  })

  it('reserves a notes relation column only with a document open', () => {
    const notes = source('components/LibraryNotesView.vue')
    expect(notes).toContain("'wiki-view--with-toc': inspectorVisible")
    expect(notes).toMatch(/const inspectorVisible = computed\(\(\) => outlineVisible\.value \|\| Boolean\(active\.value .*relationsOpen\.value/)
  })
})
