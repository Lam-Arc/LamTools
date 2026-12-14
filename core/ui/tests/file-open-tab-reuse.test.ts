
import { afterEach, describe, expect, it } from 'vitest'
import { ref } from 'vue'
import { openFileInSplit } from '../src/split/openFile'
import { useSplitPreviewPreference } from '../src/split/previewPreference'
import { useWorkspace } from '../src/workspace/useWorkspace'

const IMAGE = 'E:/project/photo.png'
function workspace(projectId = ref<string | null>('p1'), workRoot = ref('E:/project'), canReuseFileTabs = () => true) {
  const controller = useWorkspace(ref('file-reuse-fixture'), workRoot, projectId, { persist: false, canReuseFileTabs })
  controller.setBounds({ x: 0, y: 0, width: 1280, height: 800 })
  return controller
}
afterEach(() => { useSplitPreviewPreference().setEnabled(true) })

describe('file preview open reuses only a tab owned by the current runtime and project', () => {
  it('activates the same canonical file in the auxiliary pane and reveals a hidden split', () => {
    const controller = workspace()
    const a = openFileInSplit(controller, IMAGE)!
    const pane = controller.tabs.value.find(entry => entry.tab.id === a.id)!.pane
    const other = openFileInSplit(controller, 'E:/project/other.png')!
    expect(pane).not.toBe('main')
    expect(controller.state.panes[pane].activeTab).toBe(other.id)
    controller.state.hidden = true

    const reopened = openFileInSplit(controller, 'e:\\project\\photo.png', { force: true })
    expect(reopened?.id).toBe(a.id)
    expect(controller.state.panes[pane].activeTab).toBe(a.id)
    expect(controller.state.hidden).toBe(false)
  })

  it('keeps separate copies when the current project ID changes even at the same root', () => {
    const project = ref<string | null>('p1')
    const controller = workspace(project)
    const a = openFileInSplit(controller, IMAGE)!
    project.value = 'p2'
    const b = openFileInSplit(controller, IMAGE)!
    expect(b.id).not.toBe(a.id)
    expect(b.projectId).toBe('p2')
    project.value = 'p1'
    expect(openFileInSplit(controller, IMAGE)?.id).toBe(a.id)
  })

  it('treats a restored tab on a new peer controller as unowned until opening there', () => {
    const peerA = workspace()
    const a = openFileInSplit(peerA, IMAGE)!
    // The Android host remounts a new controller when switching peers. Recreate
    // a tab with the same resource, project, work root and id as its saved layout.
    const peerB = workspace()
    const area = peerB.split('main', 'right')!
    const restored = peerB.add('preview', IMAGE, a.title, area)!
    expect(restored.id).toBe(a.id)
    const b = openFileInSplit(peerB, IMAGE)!
    expect(b.id).not.toBe(restored.id)
    expect(openFileInSplit(peerB, IMAGE)?.id).toBe(b.id)
    expect(openFileInSplit(peerA, IMAGE)?.id).toBe(a.id)
  })

  it('does not reuse paths from an unverified or hot-switchable runtime in the same controller', () => {
    const controller = useWorkspace(ref('mobile-file-fixture'), ref('E:/project'), ref('p1'), { persist: false })
    controller.setBounds({ x: 0, y: 0, width: 1280, height: 800 })
    const peerA = openFileInSplit(controller, IMAGE)!
    const peerB = openFileInSplit(controller, IMAGE)!
    expect(peerB.id).not.toBe(peerA.id)
  })

  it('does not disable the controller command to make another explicit tab', () => {
    const controller = workspace()
    const a = openFileInSplit(controller, IMAGE)!
    const area = controller.tabs.value.find(entry => entry.tab.id === a.id)!.pane
    const explicit = controller.add('preview', IMAGE, 'Comparison copy', area)!
    expect(explicit.id).not.toBe(a.id)
    expect(openFileInSplit(controller, IMAGE)?.id).toBe(a.id)
  })
})
