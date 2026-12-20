import { ClipboardPaste, Copy, Scissors, TextSelect } from 'lucide-vue-next'
import { copyText } from '@/helpers/clipboard.ts'
import { t } from '@/i18n/index.ts'
import type { ContextMenuEntry } from './types.ts'

/** Only used by an editor with extra app actions. Ordinary fields use the system menu. */
export function textareaEditingItems(field: HTMLTextAreaElement, ownsDraft: () => boolean, onError: (message: string) => void): ContextMenuEntry[] {
  const { value, selectionStart: start, selectionEnd: end, selectionDirection: direction } = field
  const selected = value.slice(start, end)
  const owns = () => field.isConnected && ownsDraft() && field.value === value
  const writable = () => owns() && !field.readOnly && !field.matches(':disabled')
  function focusCurrent() {
    if (!owns()) return false
    field.focus({ preventScroll: true })
    field.setSelectionRange(start, end, direction)
    return true
  }
  function change(text: string, inputType: 'deleteByCut' | 'insertFromPaste') {
    if (!writable() || !focusCurrent()) return
    const input = field.ownerDocument.defaultView?.InputEvent ?? InputEvent
    if (!field.dispatchEvent(new input('beforeinput', {bubbles:true, composed:true, cancelable:true, inputType, data:text || null}))) return
    if (!writable()) return
    // Normal browser editing retains Undo. Fall back to range editing only if
    // that command is unavailable; notify the owning UI in either case.
    if (field.ownerDocument.execCommand?.(text ? 'insertText' : 'delete', false, text)) return
    const available = field.maxLength < 0 ? text.length : Math.max(0, field.maxLength - value.length + end - start)
    field.setRangeText(text.slice(0, available), start, end, 'end')
    field.dispatchEvent(new input('input', {bubbles:true, composed:true, inputType, data:text || null}))
  }
  return [
    { id:'notes-cut', get label() {return t('剪切')}, icon:Scissors, shortcut:'Ctrl+X', disabled:!selected || !writable(), action:async () => {
      if (!selected || !writable()) return
      try { await copyText(selected, writable); change('', 'deleteByCut') }
      catch { if (owns()) onError(t('剪切失败')) }
    } },
    { id:'notes-copy', get label() {return t('复制')}, icon:Copy, shortcut:'Ctrl+C', disabled:!selected, action:async () => {
      if (!selected || !owns()) return
      try { await copyText(selected, owns) }
      catch { if (owns()) onError(t('复制失败')) }
    } },
    { id:'notes-paste', get label() {return t('粘贴')}, icon:ClipboardPaste, shortcut:'Ctrl+V', disabled:!writable(), action:async () => {
      if (!writable()) return
      try {
        const text = await navigator.clipboard.readText()
        if (text) change(text, 'insertFromPaste')
      } catch { if (owns()) onError(t('粘贴失败：当前环境无法读取剪贴板')) }
    } },
    { type:'separator', id:'notes-edit-separator' },
    { id:'notes-select-all', get label() {return t('全选')}, icon:TextSelect, shortcut:'Ctrl+A', disabled:!value, action:() => {
      if (focusCurrent()) field.select()
    } },
  ]
}
