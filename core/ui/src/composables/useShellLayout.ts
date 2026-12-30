/**
 * useShellLayout — manages drawer open/pin state, density, content width,
 * keyboard shortcuts, and CSS variable injection for the workspace shell.
 *
 * Products use this instead of duplicating drawer logic in WorkbenchView.
 */

import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { type ThemeData, themeToCSSVars, type ThemeCSSVars, migrateThemeDefaults } from '@/helpers/theme.ts'
import { DEFAULT_THEME } from '@/helpers/theme.ts'

export type DensityMode = 'compact' | 'standard' | 'loose'
export type { ThemeData, ThemeCSSVars }

/* user:“让左侧栏和主内容区中间的边界可以被拖动”+(会话栏宽度由用户拖定：
   默认档位仍由样式表按窗口宽度给，拖过之后以用户值为准；键盘微调一档 16px)。 */
export const LEFT_DRAWER_WIDTH_MIN = 160
export const LEFT_DRAWER_WIDTH_MAX = 480
export const LEFT_DRAWER_WIDTH_STEP = 16
// Match the existing compact desktop tier in layout.css / workspace-shell.css.
const COMPACT_DESKTOP_WIDTH = 820

/**
 * How long `.drawer-right` takes to retract. Must stay equal to the
 * `--right-drawer-retract` token in variables.css: the raised layer is held for
 * exactly this long so the panel lowers only after it has finished retracting.
 */
export const RIGHT_DRAWER_RETRACT_MS = 180

export interface ShellLayoutOptions {
  /** localStorage key prefix for the consuming member product */
  storageKey: string
  compactChrome?: boolean
  requiresLeftDrawer?: () => boolean
  /** Initial density */
  density?: DensityMode
  /** Initial content width (560–1120) */
  contentWidth?: number
  /** Initial theme (defaults to DEFAULT_THEME) */
  theme?: ThemeData
  /** Whether the right panel is visible at all */
  showRightPanel?: boolean
  /** Runtime platform; phones and compact desktop windows have distinct navigation. */
  platform?: string
  /** Callback when settings button is clicked */
  onSettings?: () => void
}

export function useShellLayout(options: ShellLayoutOptions) {
  const mobilePlatform = options.platform === 'mobile'
  // --- state ---
  // user:“窄屏的时候UI异常，左侧栏应收起”+(窄桌面使用独立的临时开合；宽窗的手动选择仍保留)。
  const dockedLeftOpen = ref(true)
  const overlayLeftOpen = ref(false)
  const rightOpen = ref(false)
  const leftPinned = ref(true)
  const rightPinned = ref(false)
  // 整界面切走：宿主进入整版分区（资料库/定时任务/…）或插件整面时，
  // 会话栏整列退场，只剩最左竖栏；退出后回到原状态。
  const sidebarCollapsed = ref(false)
  const isNarrowViewport = ref(false)
  const density = ref<DensityMode>(options.density ?? 'standard')
  const contentWidth = ref(options.contentWidth ?? 780)
  /* 用户拖定的会话栏宽度（px）；null 表示继续跟随样式表按窗口给出的默认档位。 */
  const leftWidth = ref<number | null>(null)
  const viewportWidth = ref(typeof window === 'undefined' ? 0 : window.innerWidth)
  const desktopLeftOverlay = computed(() => !mobilePlatform && Boolean(options.compactChrome)
    && viewportWidth.value > 0 && viewportWidth.value <= COMPACT_DESKTOP_WIDTH)
  // user:“窄屏下也不显示分屏”+(桌面小窗跟右上远程入口使用同一断点；不影响手机和中等宽度临时侧栏。)
  const desktopSingleColumn = computed(() => desktopLeftOverlay.value && viewportWidth.value <= 640)
  const leftOpen = computed({
    get: () => desktopLeftOverlay.value ? overlayLeftOpen.value : dockedLeftOpen.value,
    set: (open: boolean) => {
      // user:「窄屏状态下的侧栏」+(页面暂时隐藏侧栏时，不改写桌面侧栏开合状态)。
      if (!mobilePlatform && sidebarCollapsed.value) return
      if (desktopLeftOverlay.value) overlayLeftOpen.value = open
      else dockedLeftOpen.value = open
    },
  })
  watch(desktopLeftOverlay, () => { overlayLeftOpen.value = false }, { flush: 'sync' })
  // user:“找出 3 个及以上优化”+(桌面侧栏只在显示时按窗口收窄，放大后恢复原宽度)。
  const maxLeftWidth = computed(() => viewportWidth.value > 0
    ? Math.min(LEFT_DRAWER_WIDTH_MAX, Math.max(LEFT_DRAWER_WIDTH_MIN, viewportWidth.value - 360))
    : LEFT_DRAWER_WIDTH_MAX)
  const effectiveLeftWidth = computed(() => leftWidth.value === null ? null : Math.min(leftWidth.value, maxLeftWidth.value))
  const theme = ref<ThemeData>(options.theme ?? { ...DEFAULT_THEME })

  // --- shell class ---
  // user:“左竖栏按需出现，正常情况隐藏”+(设置等把导航放在会话侧栏的页面需要保留该栏)。
  const leftDrawerShown = computed(() => !sidebarCollapsed.value
    && (leftOpen.value || (!desktopLeftOverlay.value && Boolean(options.requiresLeftDrawer?.()))))
  const shellClass = computed(() => ({
    'left-open': leftDrawerShown.value && !desktopLeftOverlay.value,
    'workspace-shell--left-overlay': desktopLeftOverlay.value,
    'right-open': rightOpen.value,
    'right-pinned': rightPinned.value,
    [`density-${density.value}`]: true,
  }))

  const rightDrawerModal = computed(() => rightOpen.value && isNarrowViewport.value)

  /** True whenever the right rail occupies the workspace. */
  const rightDrawerShown = computed(() => rightOpen.value)

  // --- shell CSS variables ---
  const shellStyle = computed(() => {
    const cssVars = themeToCSSVars(theme.value)
    // Extract the first gradient stop color for the Edge title bar.
    const stops = [...(theme.value.backdropStops || [])].sort(
      (a, b) => (a.position ?? 0) - (b.position ?? 0),
    )
    const titlebarBg = stops.length > 0 ? (stops[0].color || '#111111') : '#111111'
    return {
      '--content-width': `${Math.min(1120, Math.max(560, contentWidth.value))}px`,
      // 用户拖定的宽度只用于占据布局的桌面栏，不改变浮层宽度。
      ...(effectiveLeftWidth.value !== null && !isNarrowViewport.value && !desktopLeftOverlay.value
        ? { '--sidebar-width': `${effectiveLeftWidth.value}px` }
        : {}),
      '--theme-titlebar-bg': titlebarBg,
      ...cssVars,
    } as Record<string, string>
  })

  // Sync all theme CSS variables to :root — title bar & meta tag for the Edge
  // app window, and everything teleported to body (modals/onboarding) inherits
  // the theme instead of falling back to hardcoded dark values.
  let appliedThemeKeys: string[] = []
  watch(
    () => shellStyle.value,
    (style) => {
      if (typeof document === 'undefined') return
      // Remove previously-applied keys first so unmounting / hot-swapping a
      // shell never leaves stale theme vars on :root (audit 19 S3).
      for (const key of appliedThemeKeys) document.documentElement.style.removeProperty(key)
      appliedThemeKeys = []
      for (const [key, value] of Object.entries(style)) {
        if (key.startsWith('--theme-')) {
          document.documentElement.style.setProperty(key, value)
          appliedThemeKeys.push(key)
        }
      }
      const meta = document.querySelector('meta[name="theme-color"]')
      if (meta && style['--theme-titlebar-bg']) meta.setAttribute('content', style['--theme-titlebar-bg'])
    },
    { immediate: true },
  )

  /* 拖出来的宽度按视口收口：给聊天区至少留 360px，窄窗口也不会把主区挤没。 */
  function clampLeftWidth(value: number): number {
    const upper = maxLeftWidth.value
    return Math.round(Math.min(Math.max(value, LEFT_DRAWER_WIDTH_MIN), upper))
  }

  function syncViewportWidth() {
    viewportWidth.value = window.innerWidth
  }

  function setLeftWidth(value: number | null): void {
    leftWidth.value = value === null ? null : clampLeftWidth(value)
  }

  /** 双击分界线：回到样式表给的默认档位。 */
  function resetLeftWidth(): void {
    leftWidth.value = null
  }

  // --- drawer controls ---
  function setSidebarCollapsed(collapsed: boolean) {
    sidebarCollapsed.value = collapsed
    if (collapsed) overlayLeftOpen.value = false
  }

  function toggleLeftPinned() {
    if (desktopLeftOverlay.value) return
    leftPinned.value = !leftPinned.value
    if (leftPinned.value) leftOpen.value = true
  }

  function toggleRightPinned() {
    rightPinned.value = !rightPinned.value
    if (rightPinned.value) rightOpen.value = true
  }

  function onLeftDrawerLeave() {
    if (!options.compactChrome && !leftPinned.value) leftOpen.value = false
  }

  function onRightDrawerLeave() {
    if (!rightPinned.value) rightOpen.value = false
  }

  function openLeftDrawer() {
    if (isNarrowViewport.value) rightOpen.value = false
    leftOpen.value = true
  }

  function openRightDrawer() {
    if (isNarrowViewport.value) leftOpen.value = false
    rightOpen.value = true
  }

  function toggleLeftDrawer() {
    if (leftOpen.value) leftOpen.value = false
    else openLeftDrawer()
  }

  function toggleRightDrawer() {
    if (rightOpen.value) rightOpen.value = false
    else openRightDrawer()
  }

  function closeDrawers() {
    leftOpen.value = false
    rightOpen.value = false
  }

  // The right rail retracts first and only then drops back to the background
  // layer. Lowering the layer up front hid the whole exit behind the opaque
  // main card, so the panel appeared to vanish rather than retract.
  const rightRetracting = ref(false)
  let rightRetractTimer: ReturnType<typeof setTimeout> | undefined

  function clearRightRetract(): void {
    if (rightRetractTimer === undefined) return
    clearTimeout(rightRetractTimer)
    rightRetractTimer = undefined
  }

  watch(rightDrawerShown, (shown) => {
    clearRightRetract()
    // A pinned rail sits beside the main card instead of above it, so it has
    // no raised layer to hold; phones keep drawers raised from the stylesheet.
    rightRetracting.value = !shown && !rightPinned.value
    if (!rightRetracting.value) return
    rightRetractTimer = setTimeout(() => {
      rightRetractTimer = undefined
      rightRetracting.value = false
    }, RIGHT_DRAWER_RETRACT_MS)
  })

  function onPointerDown(event: PointerEvent) {
    const target = event.target as HTMLElement | null
    if (!target) return
    // Close drawers when clicking outside (composer menus are closed by the
    // menu components themselves — reaching into .composer-menu from here
    // bypassed their open state and coupled this composable to their DOM,
    // audit 19 S3).
    if (
      !options.compactChrome &&
      !leftPinned.value &&
      leftOpen.value &&
      !target.closest('.drawer-left') &&
      !target.closest('.workspace-left-rail') &&
      // 拖分界线不算“点在抽屉外”，否则会话栏会在拖动开始的一瞬间收起。
      !target.closest('.sidebar-resize-handle')
    ) {
      leftOpen.value = false
    }
    if (
      !rightPinned.value &&
      rightOpen.value &&
      !target.closest('.drawer-right') &&
      !target.closest('.edge-right') &&
      // 悬停卡与其搭桥层浮在抽屉之外，点它们上面的控件同样不算“点在抽屉外”。
      !target.closest('[data-right-sidebar-card],[data-right-sidebar-bridge]')
    ) {
      rightOpen.value = false
    }
  }

  // --- keyboard shortcuts ---
  const EDITABLE_SELECTOR = 'input, textarea, select, [contenteditable]'
  function isTypingTarget(target: EventTarget | null): boolean {
    return target instanceof HTMLElement && Boolean(target.closest(EDITABLE_SELECTOR))
  }

  function onKeydown(event: KeyboardEvent) {
    // A desktop overlay can be dismissed even while a sidebar field has focus.
    if (desktopLeftOverlay.value && leftDrawerShown.value && event.key === 'Escape'
        && !event.isComposing && !event.defaultPrevented && !event.repeat) {
      leftOpen.value = false
      return
    }
    // Never hijack keys while the user is typing (IME composition, input
    // fields) or when a repeat is held (audit 19 S3).
    if (event.repeat || isTypingTarget(event.target)) return
    // Ctrl+Tab → toggle left drawer
    if (!options.compactChrome && event.ctrlKey && event.key.toLowerCase() === 'tab') {
      event.preventDefault()
      if (leftPinned.value) {
        leftPinned.value = false
        leftOpen.value = false
      } else {
        leftOpen.value = !leftOpen.value
      }
      return
    }
    // Ctrl+E → toggle right drawer
    if (event.ctrlKey && event.key.toLowerCase() === 'e') {
      event.preventDefault()
      rightOpen.value = !rightOpen.value
      return
    }
    // Escape → close drawers
    if (event.key === 'Escape') {
      if (isNarrowViewport.value) closeDrawers()
      else {
        if (!options.compactChrome && !leftPinned.value) leftOpen.value = false
        if (!rightPinned.value) rightOpen.value = false
      }
      return
    }
  }

  let narrowMediaQuery: MediaQueryList | undefined
  // Keep the old phone gestures/breakpoint on mobile only. The desktop overlay
  // is separately controlled by the existing project sidebar button.
  function syncViewportMode(event: MediaQueryList | MediaQueryListEvent) {
    if (!mobilePlatform) return
    const wasNarrow = isNarrowViewport.value
    isNarrowViewport.value = mobilePlatform && event.matches
    if (event.matches === wasNarrow) return
    if (!event.matches) {
      leftPinned.value = true
      leftOpen.value = true
      return
    }
    leftPinned.value = false
    rightPinned.value = false
    closeDrawers()
  }

  // --- auto-save with debounce ---
  let saveTimer: ReturnType<typeof setTimeout> | undefined
  watch([density, contentWidth, theme, leftWidth], () => {
    clearTimeout(saveTimer)
    saveTimer = setTimeout(saveSettings, 500)
  })

  onMounted(() => {
    document.addEventListener('pointerdown', onPointerDown)
    document.addEventListener('keydown', onKeydown)
    syncViewportWidth()
    if (!mobilePlatform) window.addEventListener('resize', syncViewportWidth)
    narrowMediaQuery = window.matchMedia?.('(max-width: 640px)')
    if (narrowMediaQuery) {
      syncViewportMode(narrowMediaQuery)
      // Old Safari/WebViews only implement the deprecated addListener API.
      if (typeof narrowMediaQuery.addEventListener === 'function') {
        narrowMediaQuery.addEventListener('change', syncViewportMode)
      } else {
        narrowMediaQuery.addListener(syncViewportMode)
      }
    }
    loadSettings()
  })

  onUnmounted(() => {
    document.removeEventListener('pointerdown', onPointerDown)
    document.removeEventListener('keydown', onKeydown)
    if (!mobilePlatform) window.removeEventListener('resize', syncViewportWidth)
    if (narrowMediaQuery) {
      if (typeof narrowMediaQuery.removeEventListener === 'function') {
        narrowMediaQuery.removeEventListener('change', syncViewportMode)
      } else {
        narrowMediaQuery.removeListener(syncViewportMode)
      }
    }
    // Restore :root theme vars we wrote (audit 19 S3).
    if (typeof document !== 'undefined') {
      for (const key of appliedThemeKeys) document.documentElement.style.removeProperty(key)
      appliedThemeKeys = []
    }
    clearTimeout(saveTimer)
    clearRightRetract()
  })

  // --- persistence ---
  function loadSettings() {
    try {
      const raw = localStorage.getItem(options.storageKey)
      if (!raw) return
      const saved = JSON.parse(raw)
      if (saved.density) density.value = saved.density
      if (saved.contentWidth) contentWidth.value = saved.contentWidth
      if (typeof saved.leftWidth === 'number' && Number.isFinite(saved.leftWidth)) {
        leftWidth.value = mobilePlatform
          ? clampLeftWidth(saved.leftWidth)
          : Math.round(Math.min(LEFT_DRAWER_WIDTH_MAX, Math.max(LEFT_DRAWER_WIDTH_MIN, saved.leftWidth)))
      }
      if (saved.theme) theme.value = migrateThemeDefaults({ ...DEFAULT_THEME, ...saved.theme })
    } catch {
      /* ignore */
    }
  }

  function saveSettings() {
    try {
      localStorage.setItem(
        options.storageKey,
        JSON.stringify({
          density: density.value,
          contentWidth: contentWidth.value,
          leftWidth: leftWidth.value,
          theme: theme.value,
        }),
      )
    } catch {
      /* storage unavailable (private mode / quota) — persistence is best-effort */
    }
  }

  return {
    // state
    leftOpen,
    leftDrawerShown,
    rightOpen,
    leftPinned,
    rightPinned,
    rightRetracting,
    isNarrowViewport,
    desktopLeftOverlay,
    desktopSingleColumn,
    density,
    contentWidth,
    leftWidth,
    effectiveLeftWidth,
    maxLeftWidth,
    theme,
    // computed
    shellClass,
    shellStyle,
    rightDrawerModal,
    rightDrawerShown,
    sidebarCollapsed,
    // actions
    setSidebarCollapsed,
    setLeftWidth,
    resetLeftWidth,
    toggleLeftPinned,
    toggleRightPinned,
    onLeftDrawerLeave,
    onRightDrawerLeave,
    openLeftDrawer,
    openRightDrawer,
    toggleLeftDrawer,
    toggleRightDrawer,
    closeDrawers,
    goSettings: options.onSettings ?? (() => {}),
    // persistence
    loadSettings,
    saveSettings,
  }
}
