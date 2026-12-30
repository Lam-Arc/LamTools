import type { WorkspaceController } from '@/workspace/types'

export interface NoteAgentLaunch {
  root: string
  path: string
  title: string
  action: 'ask' | 'edit'
  selection?: string
}

export function noteAgentDraft(note: NoteAgentLaunch): string {
  const target = JSON.stringify({ root: note.root, path: note.path })
  return [
    `笔记《${note.title}》。先用 library_files 的 read_note 动作读取 ${target}，有 next_offset 时分段读完再继续。`,
    note.action === 'ask'
      ? '请基于这篇笔记回答，只在会话中回复。'
      : '按下方要求修改。保存用 library_note_save，带上最新 revision 和完整正文。版本冲突时保留现有内容并说明。',
    ...(note.selection ? ['', '我从笔记中选中的段落：', ...note.selection.split('\n').map(line => '> ' + line)] : []),
    '',
    note.action === 'ask' ? '我的问题：' : '我的修改要求：',
  ].join('\n')
}

export function openAgentNotePreview(workspace: WorkspaceController, note: NoteAgentLaunch): boolean {
  const path = note.root.replace(/[/\\]+$/, '') + '/' + note.path
  const rects = workspace.geometry.value.areas
  const main = rects.main?.rect
  const rightPanes = main ? Object.keys(rects).filter(id => id !== 'main' && rects[id].rect.x > main.x) : []
  const existing = workspace.tabs.value.find(entry =>
    rightPanes.includes(entry.pane) && entry.tab.kind === 'preview' && entry.tab.resource === path,
  )
  if (existing) {
    existing.tab.notePath = note.path
    workspace.activate(existing.pane, existing.tab.id)
    workspace.show()
    return true
  }
  // user:“将此笔记在右侧作为分屏”+(优先复用右侧分屏，必要时在会话右侧新增)。
  const pane = rightPanes[0] || workspace.split('main', 'right')
  if (!pane) return false
  const tab = workspace.add('preview', path, note.title, pane, undefined, note.root)
  if (!tab) return false
  tab.notePath = note.path
  workspace.show()
  return true
}
