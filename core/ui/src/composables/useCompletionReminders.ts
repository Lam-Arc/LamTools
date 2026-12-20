import { computed, onScopeDispose, ref, shallowRef, watch, type Ref } from 'vue'
import type { CoreAppSnapshot } from '@/appServer/protocol.ts'
import { isBusySessionStatus } from '@/sessions/completion'
import type { CoreSessionListItem } from '@/types'

type CompletionRow = Pick<CoreSessionListItem, 'id' | 'status' | 'completionId'>
type DisplayedCompletion = { id: string; identity: string }
type Reminder = { identity: string; state: 'baseline' | 'unread' | 'viewed' | 'pending' }

const storageKey = 'lamtools-core.sidebar.viewed-completions.v1'
const oldPendingKey = 'lamtools-core.sidebar.pending-completions.v1'
const legacyIdentity = 'legacy'
const isCompleted = (status?: string) => ['completed', 'done'].includes(status?.trim().toLowerCase() || '')
const identity = (row: CompletionRow) => row.completionId ? 'turn:' + row.completionId : legacyIdentity

function readStored(key: string): Map<string, Reminder> | null {
  try {
    const raw = JSON.parse(localStorage.getItem(key) || 'null')
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null
    return new Map(Object.entries(raw).filter((entry): entry is [string, Reminder] => {
      const record = entry[1] as Partial<Reminder> | null
      return Boolean(record && typeof record.identity === 'string'
        && ['baseline', 'unread', 'viewed', 'pending'].includes(record.state || ''))
    }))
  } catch { return null }
}

function readOldPending(): Set<string> {
  try {
    const raw = JSON.parse(localStorage.getItem(oldPendingKey) || '[]')
    if (Array.isArray(raw)) return new Set(raw.filter(id => typeof id === 'string'))
  } catch { /* No older local reminders to migrate. */ }
  return new Set()
}

export function loadedCompletion(
  row: CompletionRow | undefined,
  snapshot: CoreAppSnapshot | null | undefined,
  isChatOpen: boolean,
  historyLoading: boolean,
): DisplayedCompletion | null {
  if (!isChatOpen || historyLoading || !row || !isCompleted(row.status) || snapshot?.thread_id !== row.id) return null
  const coreStatus = snapshot.core?.status
  if (!isCompleted(coreStatus && coreStatus !== 'idle' ? coreStatus : snapshot.status)) return null
  if (row.completionId && !isCompleted((snapshot.core?.turns?.[row.completionId] ?? snapshot.turns?.[row.completionId])?.status)) {
    // /sessions can know about a newer completion before its transcript lands.
    return null
  }
  return { id: row.id, identity: identity(row) }
}

// Keep the earlier sidebar reminder's quiet first-load baseline and focus
// guard. Durable completion IDs make reminders recoverable even when Core
// completes a second turn while the app is closed.
export function useCompletionReminders(
  sessions: Readonly<Ref<readonly CompletionRow[]>>,
  sessionsReady: Readonly<Ref<boolean>>,
  reading: Readonly<Ref<DisplayedCompletion | null>>,
  transcriptPainted: () => boolean,
  key = storageKey,
) {
  const entries = shallowRef<ReadonlyMap<string, Reminder> | null>(readStored(key))
  const oldPending = entries.value ? new Set<string>() : readOldPending()
  const foreground = ref(false)
  const isForeground = () => typeof document !== 'undefined' && !document.hidden && document.hasFocus()
  const updateFocus = () => { foreground.value = isForeground() }
  if (typeof window !== 'undefined') {
    updateFocus()
    window.addEventListener('focus', updateFocus)
    window.addEventListener('blur', updateFocus)
    document.addEventListener('visibilitychange', updateFocus)
    onScopeDispose(() => {
      window.removeEventListener('focus', updateFocus)
      window.removeEventListener('blur', updateFocus)
      document.removeEventListener('visibilitychange', updateFocus)
    })
  }

  function save(next: Map<string, Reminder>) {
    entries.value = next
    try { localStorage.setItem(key, JSON.stringify(Object.fromEntries(next))) }
    catch { /* Reminders still work for this window. */ }
  }

  watch([sessions, sessionsReady], ([rows, ready]) => {
    if (!ready) return // An empty pre-authentication list is not a baseline.
    const initial = entries.value === null
    let changed = initial
    const next = new Map(entries.value ?? [])
    for (const row of rows) {
      const previous = next.get(row.id)
      let entry: Reminder | undefined
      if (isCompleted(row.status)) {
        const token = identity(row)
        if (!previous) {
          entry = { identity: token, state: initial && !oldPending.has(row.id) ? 'baseline' : 'unread' }
        } else if (previous.state === 'pending') {
          entry = { identity: token, state: 'unread' }
        } else if (previous.identity !== token && token !== legacyIdentity) {
          // When an old Core row first acquires a token with no observed run,
          // keep its existing state. Metadata changes do not count as a turn.
          entry = { identity: token, state: previous.identity === legacyIdentity ? previous.state : 'unread' }
        }
      } else if (isBusySessionStatus(row.status) || row.status?.toLowerCase() === 'paused') {
        if (!previous || (previous.identity === legacyIdentity && previous.state !== 'pending')) {
          entry = { identity: legacyIdentity, state: 'pending' }
        }
      }
      if (entry) { next.set(row.id, entry); changed = true }
    }
    if (changed) save(next)
  }, { immediate: true, flush: 'sync' })

  watch([reading, foreground, sessionsReady], ([candidate, visible, ready], _, onCleanup) => {
    if (!candidate || !visible || !ready) return
    const known = entries.value?.get(candidate.id)
    if (known?.state === 'viewed' && known.identity === candidate.identity) return
    // The route can change while history is loading or between DOM update and
    // first paint. Leave the badge up unless the same thread survives a frame.
    let frame = requestAnimationFrame(() => {
      frame = requestAnimationFrame(() => {
        const current = reading.value
        if (!isForeground() || !transcriptPainted()
          || current?.id !== candidate.id || current.identity !== candidate.identity) return
        const latest = sessions.value.find(row => row.id === candidate.id)
        if (!latest || !isCompleted(latest.status) || identity(latest) !== candidate.identity) return
        const known = entries.value?.get(candidate.id)
        // Missing wire tokens must not replace a known completed turn.
        if (known && known.identity !== candidate.identity) return
        save(new Map(entries.value ?? []).set(candidate.id, { identity: candidate.identity, state: 'viewed' }))
      })
    })
    onCleanup(() => cancelAnimationFrame(frame))
  }, { immediate: true, flush: 'post' })

  return computed(() => new Set(sessions.value
    .filter(row => isCompleted(row.status) && entries.value?.get(row.id)?.state === 'unread')
    .map(row => row.id)))
}
