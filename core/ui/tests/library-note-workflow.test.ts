import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it } from 'vitest'
import { ref } from 'vue'
import { noteAgentDraft, openAgentNotePreview } from '@/app/noteAgentLaunch'
import CoreSplitPreview from '@/components/CoreSplitPreview.vue'
import LibraryNotesView from '@/components/LibraryNotesView.vue'
import { createLibraryPreviewData } from '@/design-system/libraryPreviewData'
import { useWorkspace } from '@/workspace/useWorkspace'

afterEach(() => localStorage.removeItem('sunday.library.notes-directory'))

it('follows a backlink, returns, marks source text and hands its note to Agent', async () => {
  const { notesRpc } = createLibraryPreviewData()
  const wrapper = mount(LibraryNotesView, {
    attachTo: document.body,
    props: { requestRpc: notesRpc, initialRoot: 'C:/示例笔记', noteAgentAvailable: true },
  })
  try {
    await flushPromises()
    await wrapper.get('[data-library-note="项目记录.md"]').trigger('click')
    await flushPromises()
    await wrapper.get('button[aria-label="笔记关联"]').trigger('click')
    await wrapper.get('[data-note-backlink="索引.md"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('.notes-reader h1').text()).toBe('索引')
    await wrapper.get('[data-note-back]').trigger('click')
    await flushPromises()
    expect(wrapper.get('.notes-reader h1').text()).toBe('项目记录')
    await wrapper.get('[data-note-agent="ask"]').trigger('click')
    expect(wrapper.emitted('note-agent')?.at(-1)?.[0]).toMatchObject({ root: 'C:/示例笔记', path: '项目记录.md', action: 'ask' })
    await wrapper.get('[data-note-edit]').trigger('click')
    const textarea = wrapper.get<HTMLTextAreaElement>('textarea')
    await textarea.setValue('正文')
    textarea.element.setSelectionRange(0, 2)
    await textarea.trigger('select')
    await wrapper.get('[data-doc-editor-action="highlight"]').trigger('click')
    expect(textarea.element.value).toBe('<mark>正文</mark>')
    expect(wrapper.get('[data-doc-editor-action="heading"]').attributes('aria-label')).toBe('分区标题')
    // user:“不要改别人要实现的功能”+(保留对两个编辑入口存在性的断言。)
    expect(wrapper.find('[data-doc-editor-action="quote"]').exists()).toBe(true)
    expect(wrapper.find('[data-doc-editor-action="wikilink"]').exists()).toBe(true)
  } finally {
    wrapper.unmount()
  }
})

it('reuses a right-hand note preview and reloads it from the Library after an Agent turn', async () => {
  const workspace = useWorkspace(ref('note-handoff'), undefined, undefined, { persist: false })
  workspace.setBounds({ x: 0, y: 0, width: 1200, height: 780 })
  workspace.setLayout('agent')
  const note = { root: 'E:/笔记', path: '项目/计划.md', title: '计划', action: 'edit' } as const
  expect(openAgentNotePreview(workspace, note)).toBe(true)
  expect(openAgentNotePreview(workspace, note)).toBe(true)
  const previews = workspace.tabs.value.filter(entry => entry.tab.notePath === note.path)
  expect(previews).toHaveLength(1)
  const { tab, pane } = previews[0]
  const geometry = workspace.geometry.value.areas
  expect(geometry[pane].rect.x).toBeGreaterThan(geometry.main.rect.x)
  expect(noteAgentDraft(note)).toContain('library_note_save')
  expect(noteAgentDraft({ ...note, action: 'ask' })).toContain('只在会话中回复')
  let content = '# 旧版'
  const wrapper = mount(CoreSplitPreview, {
    props: { tab, root: note.root, readNote: async (root, path) => {
      expect([root, path]).toEqual([note.root, note.path])
      return { content }
    }, refreshSignal: 0 },
  })
  try {
    await flushPromises()
    expect(wrapper.get('.split-preview-markdown').text()).toContain('旧版')
    content = '# 已更新'
    await wrapper.setProps({ refreshSignal: 1 })
    await flushPromises()
    expect(wrapper.get('.split-preview-markdown').text()).toContain('已更新')
  } finally {
    wrapper.unmount()
  }
})
