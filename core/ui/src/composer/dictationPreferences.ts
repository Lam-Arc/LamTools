// user:“stt 加上快捷键”+(快捷键只在 Sunday 聊天窗口生效，并与设置页、输入框共用同一份偏好。)
import { isReservedAccelerator } from '@/pet/ui/hotkeyAccelerator'

export type DictationPack = 'zh' | 'mixed'
export const DICTATION_PACKS: readonly DictationPack[] = ['zh', 'mixed']
export const DICTATION_PACK_KEY = 'sunday.dictation.pack'
const SHORTCUT_KEY = 'sunday.dictation.shortcut'
export const DEFAULT_DICTATION_SHORTCUT = 'Ctrl+Shift+Space'

// Built-in browser, desktop, composer, sidebar and overlay shortcuts.
const occupied = new Set([
  'Ctrl+Alt+Space', 'Ctrl+Alt+A', 'Ctrl+Shift+B', 'Ctrl+Shift+D',
  'Ctrl+Shift+F', 'Ctrl+Shift+I', 'Ctrl+Shift+M', 'Ctrl+Shift+N',
  'Ctrl+Shift+P', 'Ctrl+Shift+R', 'Ctrl+Shift+T', 'Ctrl+Shift+W',
  'Ctrl+Shift+Delete', 'Ctrl+Shift+Tab',
])

function stored(key: string): string | null {
  try { return localStorage.getItem(key) } catch { return null }
}
function remember(key: string, value: string) {
  try {
    localStorage.setItem(key, value)
    return true
  } catch { return false }
}
export function preferredDictationPack(): DictationPack {
  return stored(DICTATION_PACK_KEY) === 'mixed' ? 'mixed' : 'zh'
}
export function setPreferredDictationPack(pack: DictationPack) {
  return remember(DICTATION_PACK_KEY, pack)
}
export function preferredInstalledDictationPack(available: readonly DictationPack[]): DictationPack | undefined {
  const pick = preferredDictationPack()
  return available.includes(pick) ? pick : available[0]
}

// The workbench's Ctrl+K/N/O/B and drawer's Ctrl+E handlers also consume
// modified variants; a displayed label alone does not indicate exact modifiers.
const occupiedWorkspaceKeys = new Set(['B', 'E', 'K', 'N', 'O'])

function valid(shortcut: string): boolean {
  const key = shortcut.slice(shortcut.lastIndexOf('+') + 1)
  return /^(Ctrl\+Shift(?:\+Alt)?|Ctrl\+Alt)\+(Space|[A-Z])$/.test(shortcut)
    && !occupiedWorkspaceKeys.has(key)
    && !occupied.has(shortcut) && !isReservedAccelerator(shortcut)
}
export function readDictationShortcut() {
  const saved = stored(SHORTCUT_KEY)
  return saved === '' || (saved !== null && valid(saved)) ? saved : DEFAULT_DICTATION_SHORTCUT
}
export function writeDictationShortcut(shortcut: string) {
  return (shortcut === '' || valid(shortcut)) && remember(SHORTCUT_KEY, shortcut)
}

export type ShortcutCapture = { value: string } | { issue: 'modifiers' | 'key' | 'occupied' }

export function captureDictationShortcut(event: KeyboardEvent): ShortcutCapture {
  if (event.isComposing || event.keyCode === 229 || event.metaKey || event.getModifierState?.('AltGraph')
    || !event.ctrlKey || (!event.shiftKey && !event.altKey)) return { issue: 'modifiers' }
  const letter = /^Key([A-Z])$/.exec(event.code)?.[1]
  const key = event.key === ' ' || event.code === 'Space' ? 'Space' : (letter
    || (/^[A-Za-z]$/.test(event.key) ? event.key.toUpperCase() : ''))
  if (!key) return { issue: 'key' }
  const value = ['Ctrl', ...(event.shiftKey ? ['Shift'] : []), ...(event.altKey ? ['Alt'] : []), key].join('+')
  return valid(value) ? { value } : { issue: 'occupied' }
}

export function matchesDictationShortcut(event: KeyboardEvent): boolean {
  const shortcut = readDictationShortcut()
  if (!shortcut) return false
  const result = captureDictationShortcut(event)
  return 'value' in result && result.value === shortcut
}
