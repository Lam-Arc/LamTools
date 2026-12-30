import { mount } from '@vue/test-utils'
import { computed, defineComponent, h, nextTick, ref } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { CoreAppSnapshot } from '../src/appServer/protocol'
import { loadedCompletion, useCompletionReminders } from '../src/composables/useCompletionReminders'
import SessionSidebar from '../src/components/SessionSidebar.vue'

const key = 'completion-sidebar-test'
type Row = { id: string; status: string; title: string; completionId?: string }
const session = (id: string, status: string, completionId?: string): Row => ({ id, status, completionId, title: id })
function transcript(id: string, completionId?: string): CoreAppSnapshot {
  return {
    thread_id: id, snapshot_seq: 8, status: 'completed',
    ...(completionId ? { turns: { [completionId]: { turn_id: completionId, items: [], status: 'completed' } } } : {}),
  }
}

const harness = (initial: Row[], initiallyReady = true) => {
  const rows = ref(initial)
  const selection = ref('')
  const open = ref(true)
  const loading = ref(false)
  const painted = ref(true)
  const ready = ref(initiallyReady)
  const snapshot = ref<CoreAppSnapshot>()
  const shell = defineComponent({
    setup() {
      const reading = computed(() => loadedCompletion(rows.value.find(row => row.id === selection.value), snapshot.value, open.value, loading.value))
      const unread = useCompletionReminders(rows, ready, reading, () => painted.value, key)
      return () => h(SessionSidebar, {
        projectGroups: [{ id: 'p', name: 'Project', sessions: rows.value }],
        activeSessionId: selection.value,
        unreadCompletionIds: unread.value,
        onSelectSession: (id: string) => { selection.value = id; loading.value = true },
      })
    },
  })
  const wrapper = mount(shell)
  const marker = (id: string, state = 'success') =>
    wrapper.find('[data-session-row="' + id + '"] [data-sunday-state="' + state + '"]').exists()
  const click = (id: string) => wrapper.get('[data-session-select="' + id + '"]').trigger('click')
  const settle = async () => { await nextTick(); await vi.advanceTimersByTimeAsync(60); await nextTick() }
  return { wrapper, rows, selection, open, loading, snapshot, painted, ready, marker, click, settle }
}

describe('desktop session sidebar completed indicator', () => {
  let focused = true
  let hidden = false
  beforeEach(() => {
    localStorage.clear()
    focused = true
    hidden = false
    vi.useFakeTimers({ toFake: ['requestAnimationFrame', 'cancelAnimationFrame'] })
    vi.spyOn(document, 'hasFocus').mockImplementation(() => focused)
    vi.spyOn(document, 'hidden', 'get').mockImplementation(() => hidden)
  })
  afterEach(() => {
    vi.useRealTimers()
    vi.restoreAllMocks()
  })

  it('clears only a viewed completion, restores that choice on reload, and relights a later turn', async () => {
    const original = [session('one', 'completed', 'first'), session('two', 'completed', 'other')]
    const page = harness([session('one', 'running'), session('two', 'running')])
    page.rows.value = original
    await page.settle()
    expect(page.marker('one')).toBe(true)
    await page.click('one')
    await page.settle()
    expect(page.marker('one')).toBe(true)
    page.snapshot.value = transcript('one', 'first')
    page.loading.value = false
    await page.settle()
    expect(page.marker('one')).toBe(false)
    expect(page.marker('two')).toBe(true)
    expect(page.rows.value[0].status).toBe('completed')
    page.wrapper.unmount()

    const restarted = harness(original)
    expect(restarted.marker('one')).toBe(false)
    restarted.rows.value = [{ ...original[0], title: 'No token in rename notification', completionId: undefined }, original[1]]
    await restarted.settle()
    expect(restarted.marker('one')).toBe(false)
    restarted.rows.value = [{ ...original[0], title: 'Renamed', updatedAt: 'now' } as Row, original[1]]
    await restarted.settle()
    expect(restarted.marker('one')).toBe(false)
    // Even if the app missed the intervening running state, the new durable
    // turn identity suffices to distinguish a second completion.
    restarted.rows.value = [session('one', 'completed', 'second'), original[1]]
    await restarted.settle()
    expect(restarted.marker('one')).toBe(true)
    restarted.wrapper.unmount()
  })

  it('does not cancel or consume background, hidden, obsolete or failed-history indicators', async () => {
    const page = harness([session('x', 'running'), session('y', 'running')])
    page.rows.value = [session('x', 'done', 'new'), session('y', 'done', 'y')]
    await page.settle()
    await page.click('x')
    page.loading.value = false  // failed load left no matching transcript
    page.snapshot.value = transcript('y', 'y')
    await page.settle()
    expect(page.marker('x')).toBe(true)
    page.snapshot.value = transcript('x', 'old')  // list said a newer completion
    await page.settle()
    expect(page.marker('x')).toBe(true)

    focused = false
    window.dispatchEvent(new Event('blur'))
    page.snapshot.value = transcript('x', 'new')
    await page.settle()
    expect(page.marker('x')).toBe(true)
    focused = true
    hidden = true
    document.dispatchEvent(new Event('visibilitychange'))
    await page.settle()
    expect(page.marker('x')).toBe(true)

    hidden = false
    page.open.value = false // settings/browser instead of the discussion
    document.dispatchEvent(new Event('visibilitychange'))
    await page.settle()
    expect(page.marker('x')).toBe(true)
    page.open.value = true
    await nextTick()
    await page.click('y') // switch again before the loaded discussion has painted
    await page.settle()
    expect(page.marker('x')).toBe(true)
    expect(page.marker('y')).toBe(true)
    page.wrapper.unmount()
  })

  it('does not light historical completions on the first authoritative list', async () => {
    localStorage.setItem('lamtools-core.sidebar.pending-completions.v1', '["pending"]')
    const first = harness([], false)
    expect(localStorage.getItem(key)).toBeNull()
    first.rows.value = [session('historical', 'completed', 'old'), session('pending', 'completed', 'pending-turn')]
    first.ready.value = true
    await first.settle()
    expect(first.marker('historical')).toBe(false)
    expect(first.marker('pending')).toBe(true)
    first.wrapper.unmount()
    const second = harness([session('historical', 'completed', 'new')])
    expect(second.marker('historical')).toBe(true)
    second.wrapper.unmount()
  })

  it('keeps running, paused and failure markers visible; accepts legacy completion acknowledgments', async () => {
    const otherStates = [session('r', 'running'), session('p', 'paused'), session('e', 'error')]
    const page = harness([session('legacy', 'running'), ...otherStates])
    page.rows.value = [session('legacy', 'completed'), ...otherStates]
    await page.settle()
    expect(page.marker('legacy')).toBe(true)
    await page.click('legacy')
    page.snapshot.value = transcript('legacy')
    page.loading.value = false
    await page.settle()
    expect(page.marker('legacy')).toBe(false)
    expect(page.marker('r', 'loading')).toBe(true)
    expect(page.marker('p', 'paused')).toBe(true)
    expect(page.marker('e', 'error')).toBe(true)
    page.selection.value = ''
    page.rows.value = [session('legacy', 'running')]
    await page.settle()
    expect(page.marker('legacy', 'loading')).toBe(true)
    page.rows.value = [session('legacy', 'completed')]
    await page.settle()
    expect(page.marker('legacy')).toBe(true)
    page.wrapper.unmount()
  })
})
