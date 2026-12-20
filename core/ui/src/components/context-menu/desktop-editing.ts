const TEXT_INPUT_TYPES = new Set(['text', 'search', 'email', 'url', 'tel', 'password', 'number'])
const APP_EDITOR_MENU = '[data-app-edit-context-menu]'

/** Choose only genuine text controls, not their surrounding rows, chips or buttons. */
function editingTarget(event: MouseEvent): HTMLElement | undefined {
  const target = event.composedPath().find((node): node is HTMLElement => node instanceof HTMLElement)
  if (target instanceof HTMLTextAreaElement) return target.matches(':disabled') ? undefined : target
  if (target instanceof HTMLInputElement) {
    return !target.matches(':disabled') && TEXT_INPUT_TYPES.has(target.type) ? target : undefined
  }
  if (!target || target.closest('button, [role="button"]')) return
  // A contenteditable=false chip is not an editor, even inside an editable host.
  return target.isContentEditable ? target : undefined
}

/** Register in window capture, before any app or embedded workbench handlers. */
export function handleDesktopContextMenu(event: MouseEvent): void {
  const editor = editingTarget(event)
  if (!editor) {
    // Suppress native background/browser menus without stopping app handlers.
    event.preventDefault()
    return
  }
  if (editor.closest(APP_EDITOR_MENU)) return
  // Leave native Editing untouched, but don't allow a parent row/panel to
  // replace it with unrelated actions such as file rename or project delete.
  event.stopImmediatePropagation()
}
