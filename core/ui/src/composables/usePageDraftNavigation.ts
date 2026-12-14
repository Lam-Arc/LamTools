import { ref, shallowRef } from 'vue'

export interface PageDraft {
  hasUnsavedChanges?: () => boolean
  savePendingChanges?: () => Promise<boolean>
  discardPendingChanges?: () => void
}

/** One confirmation for tab, panel and section changes, bound to the initiating editor. */
export function usePageDraftNavigation(current: () => PageDraft | null) {
  const pending = shallowRef<{ editor: PageDraft; proceed: () => void } | null>(null)
  const saving = ref(false)
  const error = ref('')
  function request(proceed: () => void) {
    if (pending.value || saving.value) return
    const editor = current()
    if (!editor?.hasUnsavedChanges?.()) { proceed(); return }
    pending.value = { editor, proceed }
    error.value = ''
  }
  function finish(action: NonNullable<typeof pending.value>) {
    if (pending.value !== action) return
    pending.value = null
    if (current() === action.editor) action.proceed()
  }
  async function save() {
    const action = pending.value
    if (!action || saving.value) return
    saving.value = true
    error.value = ''
    try {
      if (await action.editor.savePendingChanges?.()) finish(action)
      else error.value = '未能保存，请检查界面中的提示后重试'
    } catch (cause) {
      error.value = cause instanceof Error ? cause.message : String(cause)
    } finally { saving.value = false }
  }
  function discard() {
    const action = pending.value
    if (!action || saving.value) return
    if (current() === action.editor) action.editor.discardPendingChanges?.()
    finish(action)
  }
  function cancel() { if (!saving.value) pending.value = null }
  return { pending, saving, error, request, save, discard, cancel }
}
