/** Keep menu traversal separate from submenu actions and ARIA semantics. */
export function focusMenuItems(event: KeyboardEvent, host: HTMLElement | null | undefined, selector: string): void {
  if (!host || !['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return
  const items = [...host.querySelectorAll<HTMLElement>(selector)].filter(item => !item.matches(':disabled, [aria-disabled="true"]'))
  if (!items.length) return
  event.preventDefault()
  const current = items.indexOf(host.ownerDocument.activeElement as HTMLElement)
  const last = items.length - 1
  const index = event.key === 'Home' ? 0 : event.key === 'End' ? last
    : event.key === 'ArrowDown' ? (current + 1) % items.length
    : current < 1 ? last : current - 1
  items[index]?.focus({ preventScroll: true })
}
