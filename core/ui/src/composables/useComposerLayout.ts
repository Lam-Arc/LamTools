import {
  computed,
  nextTick,
  onMounted,
  onUnmounted,
  reactive,
  ref,
  watch,
  type ComputedRef,
  type Ref,
} from 'vue'

export type ComposerPlacement = 'center' | 'bottom'

export interface ComposerLayoutState {
  placement: ComposerPlacement
  keyboardInset: number
  safeAreaBottom: number
  composerHeight: number
  viewportOpen: boolean
  hasEnteredWorkMode: boolean
}

export interface ComposerVisualViewportLike {
  height: number
  offsetTop?: number
  scale?: number
}

export interface ComposerLayoutOptions {
  root: Ref<HTMLElement | null>
  emptySession: Readonly<Ref<boolean>> | ComputedRef<boolean>
  viewportOpen: Readonly<Ref<boolean>> | ComputedRef<boolean>
  sessionKey: Readonly<Ref<string | null>> | ComputedRef<string | null>
  sessionReady: Readonly<Ref<boolean>> | ComputedRef<boolean>
}

/**
 * Calculate the part of the layout viewport covered by a virtual keyboard.
 * The visual viewport is intentionally optional: desktop browsers and older
 * WebViews can expose no VisualViewport API, in which case the inset is zero.
 */
export function calculateKeyboardInset(
  innerHeight: number,
  visualViewport?: ComposerVisualViewportLike | null,
): number {
  if (!visualViewport || !Number.isFinite(innerHeight) || !Number.isFinite(visualViewport.height)) {
    return 0
  }
  return Math.max(0, innerHeight - visualViewport.height - (visualViewport.offsetTop ?? 0))
}

function readSafeAreaBottom(): number {
  if (typeof document === 'undefined' || !document.body) return 0

  const probe = document.createElement('div')
  probe.style.position = 'fixed'
  probe.style.visibility = 'hidden'
  probe.style.pointerEvents = 'none'
  probe.style.height = 'var(--safe-area-bottom, env(safe-area-inset-bottom, 0px))'
  document.body.appendChild(probe)
  try {
    const value = Number.parseFloat(window.getComputedStyle(probe).height)
    return Number.isFinite(value) ? Math.max(0, value) : 0
  } catch {
    return 0
  } finally {
    probe.remove()
  }
}

/**
 * Owns the only composer placement state for WorkspaceShell.
 *
 * Placement is deliberately monotonic for a session: once the user enters
 * the working state it stays docked until the host selects/resets a session.
 * Keyboard and safe-area values are layout inputs, not extra placement modes.
 */
export function useComposerLayout(options: ComposerLayoutOptions) {
  const enteredWorkModeSessions = reactive(new Set<string>())
  const unkeyedHasEnteredWorkMode = ref(false)
  const keyboardInset = ref(0)
  const safeAreaBottom = ref(0)
  // A useful first-frame fallback before ResizeObserver can measure the card.
  const composerHeight = ref(120)
  const queueHeight = ref(0)
  const personalHeaderHeight = ref(0)

  const viewportOpen = computed(() => options.viewportOpen.value)
  const sessionKey = computed(() => options.sessionKey.value)
  const sessionReady = computed(() => options.sessionReady.value)
  const hasEnteredWorkMode = computed(() => (
    sessionKey.value
      ? enteredWorkModeSessions.has(sessionKey.value)
      : unkeyedHasEnteredWorkMode.value
  ))
  const placement = ref<ComposerPlacement>('bottom')

  function syncPlacementForSession(): void {
    // History loading already occupies the message viewport. Dock immediately
    // so a centered composer never overlays that skeleton while sessions are
    // switching; settle empty/populated placement once the snapshot is ready.
    if (!sessionReady.value) {
      placement.value = 'bottom'
      return
    }

    if (viewportOpen.value || !options.emptySession.value) {
      placement.value = 'bottom'
      if (sessionKey.value) enteredWorkModeSessions.add(sessionKey.value)
      else unkeyedHasEnteredWorkMode.value = true
      return
    }

    placement.value = hasEnteredWorkMode.value ? 'bottom' : 'center'
  }

  syncPlacementForSession()

  const state = computed<ComposerLayoutState>(() => ({
    placement: placement.value,
    keyboardInset: keyboardInset.value,
    safeAreaBottom: safeAreaBottom.value,
    composerHeight: composerHeight.value,
    viewportOpen: viewportOpen.value,
    hasEnteredWorkMode: hasEnteredWorkMode.value,
  }))
  const style = computed<Record<string, string>>(() => ({
    '--keyboard-inset': `${keyboardInset.value}px`,
    // user:“pad 的 sunday M 是不是 UI 不正常，该修修该适配适配”+(继承根上的安全区，
    // 不用 WebView 中常为零的 env() 覆盖宿主的真实手势栏高度)。
    // `--native-keyboard-inset` is published by a host whose window does not
    // shrink with the keyboard (the Android shell runs edge-to-edge), where the
    // viewport measurement above cannot see it. Keep this expression in step
    // with the stylesheet default in workspace-shell.css.
    '--composer-bottom-offset': 'calc(max(var(--keyboard-inset), var(--native-keyboard-inset, 0px), var(--safe-area-bottom)) + var(--shell-bottom-inset, 6px))',
    '--composer-height': `${composerHeight.value}px`,
    '--mobile-personal-header-height': `${personalHeaderHeight.value}px`,
    // user:“哨兵是否永远高于小栏不会被小栏遮挡？”+(滚动区给小栏的实际高度及向上伸出的折叠按钮让位)。
    '--composer-queue-clearance': queueHeight.value
      ? `calc(${queueHeight.value}px + var(--composer-rest-bottom, 16px) + var(--space-4, 16px))`
      : '0px',
  }))
  const shellClass = computed(() => `workspace-shell--composer-${placement.value}`)
  const rootClass = computed(() => `composer-root--composer-${placement.value}`)

  function enterBottom(): void {
    placement.value = 'bottom'
    if (sessionKey.value) enteredWorkModeSessions.add(sessionKey.value)
    else unkeyedHasEnteredWorkMode.value = true
  }

  function resetForSession(): void {
    syncPlacementForSession()
  }

  function syncKeyboardInset(): void {
    if (typeof window === 'undefined') return
    const activeElement = document.activeElement
    const isTextEntryFocused = activeElement instanceof HTMLElement
      && Boolean(activeElement.closest('input, textarea, select, [contenteditable]:not([contenteditable="false"])'))
    const nextInset = calculateKeyboardInset(window.innerHeight, window.visualViewport)
    keyboardInset.value = isTextEntryFocused ? nextInset : 0
    safeAreaBottom.value = readSafeAreaBottom()
  }

  let keyboardSyncFrame: number | undefined

  function scheduleKeyboardSync(): void {
    if (keyboardSyncFrame !== undefined || typeof window === 'undefined') return
    const callback = () => {
      keyboardSyncFrame = undefined
      syncKeyboardInset()
    }
    if (typeof window.requestAnimationFrame === 'function') {
      keyboardSyncFrame = window.requestAnimationFrame(callback)
    } else {
      keyboardSyncFrame = Number(window.setTimeout(callback, 0))
    }
  }

  let observedComposer: HTMLElement | null = null
  let observedQueue: HTMLElement | null = null
  let observedPersonalHeader: HTMLElement | null = null
  let resizeObserver: ResizeObserver | null = null
  let mutationObserver: MutationObserver | null = null
  let measureFrame: number | undefined

  function measureComposer(): void {
    const height = observedComposer?.getBoundingClientRect().height ?? 0
    if (!observedComposer) composerHeight.value = 0
    if (height > 0 && Number.isFinite(height)) composerHeight.value = Math.ceil(height)
    queueHeight.value = Math.ceil(observedQueue?.getBoundingClientRect().height ?? 0)
    personalHeaderHeight.value = observedPersonalHeader?.getBoundingClientRect().height ?? 0
  }

  function scheduleMeasure(): void {
    if (measureFrame !== undefined) return
    const callback = () => {
      measureFrame = undefined
      observeComposer()
      measureComposer()
    }
    if (typeof window !== 'undefined' && typeof window.requestAnimationFrame === 'function') {
      measureFrame = window.requestAnimationFrame(callback)
    } else {
      measureFrame = Number(window.setTimeout(callback, 0))
    }
  }

  function observeComposer(): void {
    const root = options.root.value
    const composer = root?.querySelector<HTMLElement>(':scope > .composer-root > .floating-composer')
      ?? root?.querySelector<HTMLElement>('.floating-composer') ?? null
    const queue = composer?.parentElement?.querySelector<HTMLElement>(':scope > .composer-queue-panel-host') ?? null
    const personalHeader = root?.querySelector<HTMLElement>('.workspace-main > .mobile-chat-header--personal') ?? null
    if (composer === observedComposer && queue === observedQueue && personalHeader === observedPersonalHeader) return

    resizeObserver?.disconnect()
    resizeObserver = null
    observedComposer = composer
    observedQueue = queue
    observedPersonalHeader = personalHeader
    if ((!composer && !personalHeader) || typeof ResizeObserver === 'undefined') return

    // user:“尾部消息被遮挡”+(下一帧同步输入框的高度，避免在尺寸通知里同步改变消息区布局)。
    resizeObserver = new ResizeObserver(scheduleMeasure)
    if (composer) resizeObserver.observe(composer)
    if (queue) resizeObserver.observe(queue)
    if (personalHeader) resizeObserver.observe(personalHeader, { box: 'border-box' })
  }

  function onViewportChange(): void {
    syncKeyboardInset()
    scheduleMeasure()
  }

  function attachObservers(): void {
    const root = options.root.value
    if (!root) return

    mutationObserver?.disconnect()
    mutationObserver = typeof MutationObserver === 'undefined' ? null : new MutationObserver(() => {
      scheduleMeasure()
    })
    mutationObserver?.observe(root, { childList: true, subtree: true })
    observeComposer()
    measureComposer()
  }

  watch([
    options.sessionKey,
    options.sessionReady,
    options.emptySession,
    options.viewportOpen,
  ], syncPlacementForSession)
  watch(options.sessionKey, () => {
    // Session changes normally blur the composer. Clear the transient keyboard
    // compensation immediately; a still-open keyboard will be measured again
    // by the next viewport event or the focus sync path.
    keyboardInset.value = 0
    safeAreaBottom.value = readSafeAreaBottom()
  })
  watch(options.root, () => {
    void nextTick(() => {
      attachObservers()
      scheduleMeasure()
    })
  })

  onMounted(() => {
    syncKeyboardInset()
    window.addEventListener('resize', onViewportChange, { passive: true })
    window.addEventListener('orientationchange', onViewportChange, { passive: true })
    window.visualViewport?.addEventListener('resize', onViewportChange, { passive: true })
    window.visualViewport?.addEventListener('scroll', onViewportChange, { passive: true })
    void nextTick(() => {
      attachObservers()
      scheduleMeasure()
    })
  })

  onUnmounted(() => {
    window.removeEventListener('resize', onViewportChange)
    window.removeEventListener('orientationchange', onViewportChange)
    window.visualViewport?.removeEventListener('resize', onViewportChange)
    window.visualViewport?.removeEventListener('scroll', onViewportChange)
    resizeObserver?.disconnect()
    mutationObserver?.disconnect()
    resizeObserver = null
    mutationObserver = null
    if (measureFrame !== undefined) {
      if (typeof window.cancelAnimationFrame === 'function') window.cancelAnimationFrame(measureFrame)
      else window.clearTimeout(measureFrame)
      measureFrame = undefined
    }
    if (keyboardSyncFrame !== undefined) {
      if (typeof window.cancelAnimationFrame === 'function') window.cancelAnimationFrame(keyboardSyncFrame)
      else window.clearTimeout(keyboardSyncFrame)
      keyboardSyncFrame = undefined
    }
  })

  return {
    placement,
    state,
    style,
    shellClass,
    rootClass,
    enterBottom,
    syncKeyboardInset,
    scheduleKeyboardSync,
    resetForSession,
  }
}
