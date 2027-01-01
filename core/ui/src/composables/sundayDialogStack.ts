// Native modal opening order is independent of Teleport mount order.
const opened: HTMLDialogElement[] = []
export function forgetSundayDialog(dialog: HTMLDialogElement) {
  const index = opened.indexOf(dialog)
  if (index >= 0) opened.splice(index, 1)
}
export function rememberSundayDialog(dialog: HTMLDialogElement) {
  forgetSundayDialog(dialog)
  opened.push(dialog)
}
export function topSundayDialog(): HTMLDialogElement | undefined {
  const focused = document.activeElement?.closest<HTMLDialogElement>('dialog[open]')
  if (focused && !focused.hasAttribute('data-sunday-app-dialog')) return undefined
  return opened.filter(dialog => dialog.open && dialog.isConnected).at(-1)
}
