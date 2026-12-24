<script setup lang="ts">
import type { RemoteAttemptPhase } from '@/remote-desktop/attempt-diagnostics'
import RemoteConnectionProgress from './RemoteConnectionProgress.vue'
import CoreConfirmDialog from './CoreConfirmDialog.vue'
import { keyboardOverlap, LinkQuality, loadViewerPreferences, predictPointer, saveViewerPreferences, type FrameRate } from '@/remote-desktop/viewer-comfort'
import { ArrowLeft, ChevronDown, Keyboard, Monitor, MousePointer2, PlugZap, Settings2 } from 'lucide-vue-next'
import CoreMessageSurface from './CoreMessageSurface.vue'
import RemoteSessionControls from './RemoteSessionControls.vue'
import RemoteFileTransfer from './RemoteFileTransfer.vue'
import RemoteNetworkStats from './RemoteNetworkStats.vue'
import RemoteToolDock from './RemoteToolDock.vue'
import { copyText } from '@/helpers/clipboard'
import { clipboardChange, eligibleClipboardText, type ClipboardSnapshot } from '@/remote-desktop/clipboard-sync'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, toRaw, watch } from 'vue'
import type { TransportHttpRequest, TransportHttpResponse } from '@/transport/types'
import { playNativeVideo, type MediaHandle, type FrameStageObserver, type NativeMediaPort, type VideoTrace } from '@/remote-desktop/native-video'
import { NativeVideoFreshnessStall } from '@/remote-desktop/native-video-freshness'
import { diagnosticBook, diagnosticLeaseTag, selectDiagnosticRow,
  type OriginalDiagnosticBook, type OriginalDiagnosticRow, type OriginalDiagnosticSender } from '../remote-desktop/crossdesk-diagnostics'
import { crossDeskInput, type CrossDeskOpenDiagnostic, type CrossDeskNativePort, type CrossDeskNativeViewer, type CrossDeskViewport } from '@/remote-desktop/crossdesk-original'
import { RemoteFrameTrace } from '@/remote-desktop/frame-stage'
import { lowerVideoProfile, type VideoPressure } from '@/remote-desktop/video-pressure'
import { deliveryMaySend, DELIVERY_WINDOW_MS, type VideoDeliverySample } from '@/remote-desktop/video-delivery'
import { RemoteVideoDiagnostics, videoTraceCode, type ViewerDiagnosticReason } from '@/remote-desktop/viewer-diagnostics'
import { RemoteSessionTrace, readRemoteTraceBuild, type TraceBatch } from '@/remote-desktop/session-trace'
import { viewerRecoveryState } from '@/remote-desktop/native-media-termination'
import { initialRemoteSafetySettings, type RemoteSafetySettings } from '@/remote-desktop/safety-settings'
import { isPeripheralPage, type PeripheralPage } from '@/remote-desktop/peripherals'
import { remoteFileTransferService, type RemoteFileTransferService } from '@/remote-desktop/file-transfer'
import '@/styles/remote-message-surface.css'

type RemoteDesktopTransport = (request: TransportHttpRequest) => Promise<TransportHttpResponse>
const props = defineProps<{
  paired: boolean
  diagnosticContext?: object
  onStartupDiagnostic?: (phase: RemoteAttemptPhase | 'native-first-submit') => void
  createDetachedDiagnosticSender?: (peer:string, session:string) => OriginalDiagnosticSender | undefined
  requireOriginal?: boolean
  resumeNativeDesktop?: (previousLinkEpoch: number, signal: AbortSignal) => Promise<number | null>
  beginNativeDesktop?: () => boolean
  onNativeLinkBound?: (linkEpoch: number) => boolean
  declineNativeDesktop?: () => void
  send: RemoteDesktopTransport
  nativeMedia?: { peer: string; port: NativeMediaPort }
  fileTransferService?: RemoteFileTransferService
}>()
const emit = defineEmits<{ close: [] }>()
const status = ref<'idle' | 'requesting' | 'pending' | 'active' | 'error'>('idle')
const message = ref('')
type OpenFailure = 'permission' | 'busy' | 'unavailable' | 'viewer' | 'password' | 'control'
const openFailure = ref<OpenFailure>()
const openFailures = {
  control: { title: '控制授权未能确认', hint: '远程画面已连接，但没有及时收到电脑的有效控制授权。请检查网络或 VPN，确认电脑端允许控制后重试。', retry: true },
  // 说明：(已授权的扫码用户不再重复输入口令；首次隐私告知和原生输入校验保留)。
  password: { title: '已配对设备验证失败', hint: '请确认电脑端 Sunday 在线且仍允许远控，然后重试。', retry: true },
  permission: { title: '无法确认远控权限', hint: '请在电脑上确认此设备获准远控。返回不会取消配对。', retry: false },
  busy: { title: '电脑正在被控制', hint: '等另一台设备退出远控后再试。', retry: true },
  unavailable: { title: '电脑端远控不可用', hint: '请确认电脑运行支持原生远控的 Sunday。', retry: false },
  viewer: { title: '此设备的远控组件未就绪', hint: '尚未向电脑发起远控。请更新本机 Sunday 后重试。', retry: false },
} as const
const frameUrl = ref('')
const canvas = ref<HTMLCanvasElement>()
const mediaDrawn = ref(false)
const mediaRecovery = ref<'repair' | 'reconnect' | null>(null)
const mediaRecovering = computed(() => mediaRecovery.value !== null)
const mediaRecoveryLabel = computed(() => mediaRecovery.value === 'repair'
  ? '正在恢复画面，暂不能操作' : '正在重连，暂不能操作')
const clipboardOffered = ref(false)
const clipboardAllowed = ref(false)
const clipboardBusy = ref(false)
const clipboardManual = ref(false)
const clipboardDraft = ref('')
const clipboardHint = ref('')
let clipboardRevision = 0

function clearClipboardAction() {
  clipboardRevision++
  clipboardBusy.value = false
  clipboardManual.value = false
  clipboardDraft.value = ''
  clipboardHint.value = ''
}
function clearClipboardGeneration() {
  clipboardAllowed.value = false
  clearClipboardAction()
}
function readClipboardFlag(reply: { clipboardAllowed?: unknown }) {
  if (typeof reply.clipboardAllowed !== 'boolean') return
  clipboardOffered.value = true
  if (reply.clipboardAllowed) clipboardAllowed.value = true
  else clearClipboardGeneration()
}
const mediaGeneration = ref('')
const videoRoundTrip = ref<number>()
const hasPicture = computed(() => props.nativeMedia ? mediaDrawn.value : Boolean(frameUrl.value))
const startupEpoch = ref(0)
const hasOpenedPicture = ref(false)
// 说明：(阅读说明和输密码不占用首帧等待时间)。
const waitingForPassword = ref(false)
const startupStage = computed(() => {
  if (!props.paired || hasPicture.value || status.value === 'error' || status.value === 'idle') return null
  if (waitingForPassword.value) return 'password'
  if (mediaRecovering.value) return 'reconnecting'
  if (status.value === 'requesting') return 'requesting'
  if (status.value === 'pending') return 'waiting'
  if (hasOpenedPicture.value && displayStatus.value) return null
  return 'receiving'
})
// 说明：(用实际的连接阶段更新提示，保留同一个取消入口)。
const recoveryDetail = ref('')
const startupTitle = computed(() => startupStage.value === 'reconnecting' ? '正在重连'
  : startupStage.value === 'password' ? '确认服务条款'
  : startupStage.value === 'waiting' ? '等待电脑确认' : '正在连接电脑')
const startupDetail = computed(() => displayStatus.value || (
  startupStage.value === 'password' ? '请在本机查看 CrossDesk 隐私政策。'
    : startupStage.value === 'waiting' ? '请在被控电脑上确认这次连接。'
    : startupStage.value === 'receiving' ? '正在接收桌面画面。'
      : startupStage.value === 'reconnecting' ? recoveryDetail.value || '正在恢复桌面画面，暂不能操作。' : '正在打开桌面。'
))

let mediaRun: AbortController | undefined
let terminalMedia: { owner: AbortController; pending: Promise<void> } | undefined
let sessionTransport: typeof props.send | undefined
let sessionMedia: typeof props.nativeMedia
const originalNativeSelected = ref(false)
// 说明：(仅在原会话恢复期间透出原生端的临时画面，取消、失败和切换设备立即遮住)。
const frozen = computed(() => hasOpenedPicture.value && mediaRecovering.value && !hasPicture.value &&
  Boolean(props.nativeMedia?.port.crossDesk) && !waitingForPassword.value && status.value !== 'error')
watch(() => (originalNativeSelected.value && mediaDrawn.value) || frozen.value, visible => {
  // The Surface is behind the existing Android WebView. Do not let the
  // previous workbench paint its opaque root into the video region.
  document.documentElement.classList.toggle('sunday-original-native-compositing', visible)
}, { flush: 'sync' })
let originalNative: CrossDeskNativeViewer | undefined
let originalPort: CrossDeskNativePort | undefined
let originalViewerGeneration = 0

function surface() { return props.nativeMedia ? canvas.value : picture.value }

function retireMedia(keepPicture = false) {
  if (originalNative) {
    void originalNative.close().catch(() => {})
    originalNative = undefined
  }
  closeTraceStream(keepPicture ? videoTraceCode.display : videoTraceCode.aborted)
  traceInput(false, keepPicture ? videoTraceCode.display : videoTraceCode.aborted)
  if (mediaRun && terminalMedia?.owner !== mediaRun) mediaRun.abort()
  mediaRun = undefined
  mediaGeneration.value = ''
  videoRoundTrip.value = undefined
  clearClipboardGeneration()
  clearKeyboardGeneration()
  if (!keepPicture) mediaDrawn.value = false
  mediaRecovery.value = null
  resetFrameInput()
}
const viewportScale = ref(1)
const legacyZoom = ref(false)
const zoomed = computed(() => props.nativeMedia ? viewportScale.value > 1 : legacyZoom.value)
const screen = ref<HTMLElement>()
const backButton = ref<HTMLButtonElement>()
const picture = ref<HTMLImageElement>()
const panel = ref<'operation' | 'display' | 'network' | 'keyboard' | 'peripherals' | 'guide' | 'more' | 'safety' | 'advanced' | 'system' | '' | PeripheralPage>('')
const filesOpen = ref(false)
const fileTransferService = computed(() => props.fileTransferService ?? remoteFileTransferService(props.nativeMedia?.peer ?? ''))
let filesTrigger: HTMLElement | undefined

function openFiles() {
  filesTrigger = document.activeElement instanceof HTMLElement ? document.activeElement : undefined
  filesOpen.value = true
}

function closeFiles() {
  filesOpen.value = false
  void nextTick(() => filesTrigger?.focus({ preventScroll: true }))
}
const viewOnly = ref(false)
const safetySettings = ref(initialRemoteSafetySettings())
const hostActionBusy = ref(false)
const hostActionsDisabled = computed(() => !enhanced.value || status.value !== 'active' || viewOnly.value
  || Boolean(props.nativeMedia && !mediaGeneration.value))
// 说明：(缩放本次会话的相对指针移动，画面上的绝对定位保持准确)。
const prefs = loadViewerPreferences(props.nativeMedia?.peer)
const mouseSensitivity = ref(prefs.sensitivity)
const microphone = ref(false)
const peripheralDevices = ref<Record<PeripheralPage, string[]>>({ mouse: [], 'peripheral-keyboard': [], gamepad: [] })

function detectMouse(event: PointerEvent) {
  if (event.isTrusted && event.pointerType === 'mouse' && !peripheralDevices.value.mouse.length) {
    peripheralDevices.value.mouse = ['鼠标']
  }
}

function detectKeyboard(event: KeyboardEvent) {
  const target = event.target
  if (event.isTrusted && event.code && !event.isComposing && event.keyCode !== 229
      && !(target instanceof HTMLElement && (target.isContentEditable || target.matches('input, textarea')))
      && !peripheralDevices.value['peripheral-keyboard'].length) {
    peripheralDevices.value['peripheral-keyboard'] = ['键盘']
  }
}

function refreshGamepads() {
  try {
    peripheralDevices.value.gamepad = Array.from(navigator.getGamepads?.() ?? [])
      .flatMap(gamepad => gamepad?.connected ? [gamepad.id || `手柄 ${gamepad.index + 1}`] : [])
  } catch {
    peripheralDevices.value.gamepad = []
  }
}
watch(viewOnly, enabled => { if (enabled) clearClipboardAction() }, { flush: 'sync' })
const pointerMode = ref(prefs.mode)
const showMouse = ref(prefs.mouse)
const smartMouse = ref(prefs.smart)
const showStats = ref(prefs.stats)
// 说明：(全屏动作通过侧边胶囊进入，无需唤出上下栏)。
const full = ref(prefs.full)
const confirmExit = ref(false)
function haptic() {
  if (document.hidden) return
  if (originalNative?.haptic) return originalNative.haptic()
  try { navigator.vibrate?.(12) } catch { /* optional device feedback */ }
}
let viewerActivity: (() => void) | undefined
watch(pointerMode, haptic)
const dockOpen = ref(false)
const dockSide = ref(prefs.side)
const adaptive = ref(prefs.adaptive)
const preferredRate = ref(prefs.rate)
const weakLink = ref(false)
const visualInset = ref(0)
function measureKeyboard() {
  const vv = window.visualViewport
  visualInset.value = vv && panel.value === 'keyboard' ? keyboardOverlap(window.innerHeight, vv.height, vv.offsetTop, vv.scale) : 0
  void nextTick(updatePointer)
}
watch(panel, measureKeyboard)
// 说明：(按设备记住操作与显示设置，不保存本次控制权限或任何输入内容)。
watch([dockSide, pointerMode, mouseSensitivity, showStats, showMouse, smartMouse, full, adaptive, preferredRate], () => {
  saveViewerPreferences(props.nativeMedia?.peer, { side:dockSide.value, mode:pointerMode.value, sensitivity:mouseSensitivity.value,
    stats:showStats.value, mouse:showMouse.value, smart:smartMouse.value, full:full.value, adaptive:adaptive.value, rate:preferredRate.value })
})
watch(full, () => { dockOpen.value = false })

function setDockOpen(open: boolean) {
  dockOpen.value = open
  if (!open && panel.value) void openPanel(panel.value)
}
const enhanced = ref(false)
const keyboardEntry = ref<HTMLInputElement>()
const keyboardDraft = ref('')
// 说明：(区分从未发出的草稿和结果未知的文字，只显示数量，避免泄露输入内容)。
const deliveryUncertain = ref(false)
const draftLength = computed(() => Array.from(keyboardDraft.value).length)
watch(keyboardDraft, text => { if (!text) deliveryUncertain.value = false }, { flush: 'sync' })
const keyboardBusy = ref(false)
const composing = ref(false)
const keyboardMode = ref<'ime' | 'shortcuts' | 'computer'>('ime')
const keyboardTabs = [['ime', '本机键盘'], ['shortcuts', '快捷键'], ['computer', '电脑按键']] as const
// 说明：(退格按完整字符删除，组合表情与变音符号不拆开)。
const segments = typeof Intl.Segmenter === 'function' ? new Intl.Segmenter(undefined, {granularity:'grapheme'}) : undefined
function removeLast(text: string) {
  const last = segments?.segment(text).containing(text.length - 1)
  return last ? text.slice(0, last.index) : Array.from(text).slice(0,-1).join('')
}
const sentinel = '\u200b'
let inputQueue = Promise.resolve()
let imeRevision = 0
const commonKeys = [['Backspace', 'backspace'], ['Enter', 'enter']] as const
const extraKeys = [['Esc', ['esc']], ['Tab', ['tab']], ['↑', ['up']], ['↓', ['down']], ['←', ['left']], ['→', ['right']], ['Ctrl+A', ['ctrl','a']], ['Ctrl+C', ['ctrl','c']], ['Ctrl+V', ['ctrl','v']], ['Alt+Tab', ['alt','tab']]] as const
const keyboardAllowed = computed(() => enhanced.value && !viewOnly.value && status.value === 'active' && (!props.nativeMedia || Boolean(mediaGeneration.value)))
// 说明：(同一画面短暂失去控制权时保留本地输入法，发送仍须当前授权)。
const keepLocalIme = computed(() => originalNativeSelected.value && mediaDrawn.value && !mediaRecovering.value
  && !viewOnly.value && status.value === 'active' && panel.value === 'keyboard' && keyboardMode.value === 'ime')
const liveHover = ref(false)
const trackpadMode = computed(() => enhanced.value && pointerMode.value === 'trackpad')
const explicitPointer = computed(() => enhanced.value && pointerMode.value === 'pointer')
const mouseWithKeyboard = computed(() => Boolean(props.nativeMedia) && panel.value === 'keyboard'
  && explicitPointer.value && !viewOnly.value)
function preserveImeFocus(event: PointerEvent) {
  if (mouseWithKeyboard.value && keyboardMode.value === 'ime') event.preventDefault()
}
const feedback = ref('')
const preset = ref('balanced')
let liveVideoRecovery = false
let videoDeliveryFeedback = false
let videoAdjustmentInFlight = false
const videoRate = ref<number>()
const videoRates = ref<number[]>([])
const displayBusy = ref(false)
const displayChange = ref<{ id: number; unconfirmed: boolean; previousDimensions: string }>()
let nextDisplayChange = 0
const displayUnconfirmed = '未能确认显示设置是否已应用。'
const displayStatus = computed(() => displayChange.value
  ? displayChange.value.unconfirmed ? '设置未确认，正在恢复画面' : '正在应用显示设置'
  : '')
// 说明：(仅延迟显示控制暂停提示，实际输入权限仍立即生效)。
const controlNotice = ref('')
let hadControl = false
watch([hasPicture, mediaGeneration, originalNativeSelected, viewOnly, mediaRecovering, displayStatus, status],
  ([picture, generation, original, watching, recovering, display, state], _, cleanup) => {
    controlNotice.value = ''
    if (!picture || !original || state !== 'active') { hadControl = false; return }
    if (generation) { hadControl = true; return }
    if (watching || recovering || display) return
    const delay = setTimeout(() => {
      controlNotice.value = hadControl ? '正在恢复控制' : '正在启用控制'
    }, 500)
    // A picture is never a control grant. End the old view after a bounded
    // wait instead of leaving the input gate and status spinning forever.
    const controlDeadline = setTimeout(() => {
      if (!disposed && !document.hidden && hasPicture.value && originalNativeSelected.value &&
          status.value === 'active' && !mediaGeneration.value && !viewOnly.value &&
          !mediaRecovering.value && !displayStatus.value) disconnect(openFailures.control.hint, 'control')
    }, 15_000)
    cleanup(() => { clearTimeout(delay); clearTimeout(controlDeadline) })
  }, { flush: 'sync' })
const videoBitrateOverride = ref<number | null>()
const videoBitrateTarget = ref<number>()

function readBitrate(reply: Record<string, unknown>) {
  if (!sessionMedia || !('targetBitrateOverrideBps' in reply)) return
  const override = reply.targetBitrateOverrideBps
  videoBitrateOverride.value = typeof override === 'number' && Number.isSafeInteger(override) ? override : null
  const estimate = (reply.captureProfile as { targetBitrateBps?: unknown } | null)?.targetBitrateBps
  videoBitrateTarget.value = typeof estimate === 'number' && Number.isSafeInteger(estimate) ? estimate : undefined
}

function readMediaSettings(reply: { fps?: unknown; fpsOptions?: unknown }) {
  if (!sessionMedia || !Array.isArray(reply.fpsOptions)) return
  videoRates.value = [...new Set(reply.fpsOptions.filter(
    (fps): fps is number => typeof fps === 'number' && [15, 30, 60].includes(fps),
  ))]
  videoRate.value = typeof reply.fps === 'number' && videoRates.value.includes(reply.fps)
    ? reply.fps : undefined
}
const pace = ref(3)
const monitor = ref<number | null>(null)
const displays = ref<{ id: number; width: number; height: number; primary: boolean }[]>([])
const cursor = ref({ x: .5, y: .5 })
type Point = { x: number; y: number }
const cursorPos = ref<Point>()
// 说明：(最多提前显示约六毫秒，鼠标命令始终使用真实位置，停手即归位)。
let lastPointer: { x:number; y:number; time:number } | undefined
let settlePointer: ReturnType<typeof setTimeout> | undefined
function settlePrediction() {
  clearTimeout(settlePointer)
  if (lastPointer) updatePointer()
  lastPointer = undefined
}
function previewMovement(time: number) {
  const actual = cursorPos.value
  const bounds = surface()?.getBoundingClientRect()
  if (!actual || !bounds || !originalNativeSelected.value || zoomed.value) return
  const previous = lastPointer
  lastPointer = { ...actual, time }
  if (!previous) return
  const dt = time - previous.time
  cursorPos.value = {
    x: Math.max(bounds.left, Math.min(bounds.right, predictPointer(actual.x, actual.x - previous.x, dt))),
    y: Math.max(bounds.top, Math.min(bounds.bottom, predictPointer(actual.y, actual.y - previous.y, dt))),
  }
  clearTimeout(settlePointer)
  settlePointer = setTimeout(settlePrediction, 30)
}
const dimensions = ref('')
const frameAspect = ref(16 / 9)
const stats = ref({ fps: 0, kbps: 0, ms: 0, seconds: 0, hostCaptureMs: null as number | null, hostEncodeMs: null as number | null })
const nativeStats = ref<{ fps: number; videoMbps: number }>()
let nativeCounts: { frames: number; bytes: number } | undefined
const NATIVE_WINDOW_MS = 3000
watch(() => props.nativeMedia && !originalNativeSelected.value && (showStats.value || panel.value === 'network') ? mediaGeneration.value : '',
  (generation, _previous, onCleanup) => {
    nativeStats.value = undefined
    if (!generation) return
    const counters = { frames: 0, bytes: 0 }
    nativeCounts = counters
    const history: { start: number; frames: number; bytes: number }[] = []
    let since = performance.now()
    // Only the open performance pane/HUD samples. Frames and packets update
    // plain counters; publish at most one snapshot each second.
    const timer = window.setInterval(() => {
      const now = performance.now()
      if (now <= since) return
      if (now - since > NATIVE_WINDOW_MS) {
        // A throttled/paused tab can't give an honest short-window rate.
        history.length = 0
        nativeStats.value = undefined
      } else {
        history.push({ start: since, ...counters })
        while (history.length && history[0]!.start < now - NATIVE_WINDOW_MS) history.shift()
        const width = now - (history[0]?.start ?? now)
        if (width >= 900) {
          const frames = history.reduce((sum, bucket) => sum + bucket.frames, 0)
          const bytes = history.reduce((sum, bucket) => sum + bucket.bytes, 0)
          nativeStats.value = { fps: frames * 1000 / width, videoMbps: bytes * 8 / (1000 * width) }
        } else nativeStats.value = undefined
      }
      since = now
      counters.frames = 0
      counters.bytes = 0
    }, 1000)
    onCleanup(() => {
      window.clearInterval(timer)
      nativeCounts = undefined
    })
  }, { flush: 'sync' },
)
const toolbarVisible = computed(() => !full.value)
watch(toolbarVisible, () => { void nextTick(updatePointer) })
let sampled: { t: number; bytes: number }[] = []
let connectedAt = 0
let positioningBy: number | undefined
type TouchPair = { distance: number; center: Point; anchor?: Point; scale: number; scrollY: number; mode: 'pending' | 'pinch' | 'scroll' }
let touchPair: TouchPair | undefined
let pairTimer: ReturnType<typeof setTimeout> | undefined
let zoomRevision = 0
const TAP_DISTANCE = 8
const TAP_TIME = 350
const SCROLL_NOTCH = 34
const MOTION_INTERVAL = 50
const touches = new Map<number, { start: Point; last: Point }>()
let gesture: { pointerType: string; startTime: number; fingers: number; moved: boolean; scroll: number } | undefined
// 说明：(长按松手为右键，拖动松手一次提交完整手势，断线不遗留按下状态)。
const dragStart = ref<Point>()
let holdTimer: ReturnType<typeof setTimeout> | undefined
function cancelHold() {
  clearTimeout(holdTimer)
  dragStart.value = undefined
}
let wheelRemainder = 0
let lastWheel = -Infinity
function wheel(event: WheelEvent) {
  if (!canInput() || event.ctrlKey || !event.deltaY || dragStart.value) return
  event.preventDefault()
  viewerActivity?.()
  const now = performance.now()
  if (now - lastWheel > 220 || Math.sign(wheelRemainder) === Math.sign(event.deltaY)) wheelRemainder = 0
  lastWheel = now
  wheelRemainder -= event.deltaY * (event.deltaMode === 1 ? 20 : event.deltaMode === 2 ? 360 : 1)
  const steps = Math.trunc(wheelRemainder / 60)
  if (!steps) return
  wheelRemainder -= steps * 60
  const queued = pendingMotion?.op === 'scroll' ? pendingMotion.delta : 0
  const delta = Math.max(-12, Math.min(12, queued + steps))
  pendingMotion = delta ? { op:'scroll', point:{...cursor.value}, delta } : undefined
  scheduleMotion()
}
type Motion = { op: 'move'; point: Point } | { op: 'scroll'; point: Point; delta: number }
let pendingMotion: Motion | undefined
let motionTimer: ReturnType<typeof setTimeout> | undefined
let motionInFlight: Promise<void> | undefined
let inputEpoch = 0

function clearPendingMotion() {
  clearTimeout(motionTimer)
  motionTimer = undefined
  pendingMotion = undefined
}
function resetFrameInput() {
  cancelHold()
  wheelRemainder = 0
  settlePrediction()
  ++inputEpoch
  positioningBy = undefined
  clearTimeout(pairTimer)
  pairTimer = undefined
  touchPair = undefined
  ++zoomRevision
  touches.clear()
  gesture = undefined
  clearPendingMotion()
}
function canNavigateFrame() {
  return !disposed && !confirmExit.value && status.value === 'active' && hasPicture.value && !mediaRecovering.value
    && (!panel.value || panel.value === 'keyboard')
}
function canInput() {
  return canNavigateFrame() && !viewOnly.value && (!props.nativeMedia || Boolean(mediaGeneration.value))
}
function scheduleMotion() {
  if (!pendingMotion || motionTimer !== undefined || motionInFlight || !canInput()) return
  motionTimer = setTimeout(() => {
    motionTimer = undefined
    const motion = pendingMotion
    pendingMotion = undefined
    if (!motion || !canInput()) return
    const { op, ...data } = motion
    motionInFlight = command(op, data, op === 'move').then(() => {})
    void motionInFlight.then(() => {
      motionInFlight = undefined
      scheduleMotion()
    })
  // 说明：(原生移动每帧合并至最新坐标，保留单个在途请求，避免排队追赶)。
  }, originalNativeSelected.value ? 16 : MOTION_INTERVAL)
}
async function clickAtCursor(button: 'left' | 'right') {
  settlePrediction()
  if (!canInput()) return
  if (button === 'right') haptic()
  const epoch = inputEpoch
  const point = { ...cursor.value }
  if (pendingMotion?.op === 'move') clearPendingMotion()
  // 说明：(点击可能改变电脑的输入目标，与文字和按键同序，悬停不阻塞打字)。
  const motion = motionInFlight
  const click = async () => {
    if (motion) await motion
    if (epoch === inputEpoch && canInput()) await command('mouse', { point, button })
  }
  if (!originalNativeSelected.value) return click()
  inputQueue = inputQueue.then(click)
  return inputQueue
}
function photoPoint(clientX: number, clientY: number) {
  const rect = surface()?.getBoundingClientRect()
  if (!rect?.width || !rect.height) return undefined
  return { x: clamp((clientX - rect.left) / rect.width), y: clamp((clientY - rect.top) / rect.height) }
}
function rightClick(event: MouseEvent) {
  if (!explicitPointer.value || !canInput() || !smartMouse.value || !('pointerType' in event) || event.pointerType !== 'mouse') return
  placePointer(event.clientX, event.clientY)
  void clickAtCursor('right')
}

watch([viewOnly, pointerMode, panel], resetFrameInput, { flush: 'sync' })
function updatePointer() {
  const img = surface()
  const area = screen.value?.getBoundingClientRect()
  if (!img || !area) return
  const rect = img.getBoundingClientRect()
  if (!rect.width || !rect.height) return
  const x = rect.left + cursor.value.x * rect.width
  const y = rect.top + cursor.value.y * rect.height
  cursorPos.value = x >= area.left && x <= area.right && y >= area.top && y <= area.bottom ? { x, y } : undefined
}
function onImageLoad() {
  const img = picture.value
  if (!img?.naturalWidth) return
  dimensions.value = `${img.naturalWidth} × ${img.naturalHeight}`
  frameAspect.value = img.naturalWidth / img.naturalHeight
  updatePointer()
}
function queueHover() {
  if (dragStart.value) return
  if (!liveHover.value || !canInput()) return
  pendingMotion = { op: 'move', point: { ...cursor.value } }
  scheduleMotion()
}
function placePointer(clientX: number, clientY: number) {
  const point = photoPoint(clientX, clientY)
  if (!point) return
  cursor.value = point
  updatePointer()
  queueHover()
}
function onPointerStart(event: PointerEvent) {
  viewerActivity?.()
  settlePrediction()
  if (keepLocalIme.value) event.preventDefault()
  const nativeTouch = Boolean(props.nativeMedia) && event.pointerType === 'touch'
  if (event.button || !(nativeTouch ? canNavigateFrame() : canInput())
      || (event.target instanceof Element && event.target.closest('button'))) return
  // A canvas tap may otherwise take focus and dismiss the Android IME.
  if (panel.value === 'keyboard' && props.nativeMedia) event.preventDefault()
  if (trackpadMode.value || nativeTouch) {
    const start = { x: event.clientX, y: event.clientY }
    // 说明：(鼠标和手指不是两根手指，避免误发右键或滚动)。
    if (gesture && gesture.pointerType !== event.pointerType) return
    if (!gesture) gesture = { pointerType: event.pointerType, startTime: performance.now(), fingers: 1, moved: false, scroll: 0 }
    touches.set(event.pointerId, { start, last: start })
    gesture.fingers = Math.max(gesture.fingers, touches.size)
    if (gesture.fingers > 1) cancelHold()
    else if (originalNativeSelected.value && nativeTouch && canInput() && (!zoomed.value || trackpadMode.value)) {
      const owner = gesture
      holdTimer = setTimeout(() => {
        if (gesture !== owner || owner.moved || owner.fingers !== 1 || !canInput()) return
        if (explicitPointer.value) placePointer(start.x, start.y)
        dragStart.value = {...cursor.value}
        haptic()
      }, 450)
    }
    if (gesture.fingers > 1 && pendingMotion?.op === 'move') clearPendingMotion()
    if (nativeTouch && touches.size === 2 && gesture.fingers === 2) {
      const [a,b] = [...touches.values()].map(contact => contact.last)
      const center = { x:(a.x+b.x)/2, y:(a.y+b.y)/2 }
      touchPair = { distance: Math.max(1, Math.hypot(a.x-b.x,a.y-b.y)), center,
        anchor: photoPoint(center.x, center.y), scale: viewportScale.value, scrollY: center.y, mode: 'pending' }
    }
    ;(event.currentTarget as HTMLElement).setPointerCapture?.(event.pointerId)
    return
  }
  // 说明：(指针模式只定位，点击由单独按键触发)。
  if (explicitPointer.value && event.target === surface() && positioningBy === undefined) {
    placePointer(event.clientX, event.clientY)
    if (!zoomed.value) {
      positioningBy = event.pointerId
      ;(event.currentTarget as HTMLElement).setPointerCapture?.(event.pointerId)
    }
  }
}
function onPointerMove(event: PointerEvent) {
  if (explicitPointer.value && !touches.has(event.pointerId)) {
    if (positioningBy === event.pointerId && !zoomed.value && canInput()) {
      placePointer(event.clientX, event.clientY)
      previewMovement(event.timeStamp)
    }
    return
  }
  const touch = touches.get(event.pointerId)
  const nativeTouch = Boolean(props.nativeMedia) && event.pointerType === 'touch'
  if (!gesture || !touch || !(nativeTouch ? canNavigateFrame() : canInput()) || gesture.fingers > 2) return
  const x = event.clientX
  const y = event.clientY
  const wasMoved = gesture.moved
  if (Math.hypot(x - touch.start.x, y - touch.start.y) > TAP_DISTANCE) gesture.moved = true
  const previous = touch.last
  touch.last = { x, y }
  // 说明：(单指相对移动，双指滚动和右击，与鼠标指针的定位区分)。
  if (gesture.fingers === 2) {
    if (touches.size !== 2) return
    if (touchPair) { updateTouchPair(); return }
    if (!canInput()) return
    gesture.scroll += (y - previous.y) / 2
    const delta = Math.trunc(gesture.scroll / SCROLL_NOTCH)
    if (gesture.moved && delta) {
      gesture.scroll -= delta * SCROLL_NOTCH
      const queued = pendingMotion?.op === 'scroll' ? pendingMotion.delta : 0
      pendingMotion = { op: 'scroll', point: { ...cursor.value }, delta: Math.max(-12, Math.min(12, queued + delta)) }
      if (pendingMotion.delta === 0) clearPendingMotion()
      else scheduleMotion()
    }
    return
  }
  if (nativeTouch && (explicitPointer.value || viewOnly.value)) {
    if (!gesture.moved) return
    if (zoomed.value && screen.value) {
      screen.value.scrollLeft -= x - previous.x
      screen.value.scrollTop -= y - previous.y
      updatePointer()
    } else if (canInput() || keepLocalIme.value) {
      placePointer(x, y)
      previewMovement(event.timeStamp)
    }
    return
  }
  const rect = surface()?.getBoundingClientRect()
  if ((!canInput() && !keepLocalIme.value) || !gesture.moved || !rect?.width || !rect.height) return
  const origin = wasMoved ? previous : touch.start
  const gain = mouseSensitivity.value / 100
  cursor.value = {
    x: clamp(cursor.value.x + (x - origin.x) * gain / rect.width),
    y: clamp(cursor.value.y + (y - origin.y) * gain / rect.height),
  }
  if (zoomed.value && screen.value) {
    const area = screen.value.getBoundingClientRect()
    const cursorX = rect.left + cursor.value.x * rect.width
    const cursorY = rect.top + cursor.value.y * rect.height
    screen.value.scrollLeft += cursorX - Math.max(area.left, Math.min(area.right - 1, cursorX))
    screen.value.scrollTop += cursorY - Math.max(area.top, Math.min(area.bottom - 1, cursorY))
  }
  updatePointer()
  previewMovement(event.timeStamp)
  queueHover()
}
function updateTouchPair(settled = false) {
  const pair = touchPair
  if (!pair || !gesture || touches.size !== 2 || !canNavigateFrame()) return
  const [first, second] = [...touches.values()]
  const a = first.last, b = second.last
  const distance = Math.hypot(a.x-b.x,a.y-b.y)
  const center = { x:(a.x+b.x)/2, y:(a.y+b.y)/2 }
  if (pair.mode === 'pending') {
    const moved = (finger: typeof first) => Math.hypot(finger.last.x-finger.start.x, finger.last.y-finger.start.y) > 4
    // Pointermove for the two contacts arrives separately. Let the second
    // contact settle briefly before mistaking a parallel drag for a pinch.
    if (!settled && (!moved(first) || !moved(second))) {
      if (pairTimer === undefined) pairTimer = setTimeout(() => {
        pairTimer = undefined
        if (touchPair === pair) updateTouchPair(true)
      }, 48)
      return
    }
    clearTimeout(pairTimer)
    pairTimer = undefined
    const radial = Math.abs(distance-pair.distance)
    const travel = Math.hypot(center.x-pair.center.x,center.y-pair.center.y)
    if (radial > 12 && radial > travel) pair.mode = 'pinch'
    else if (travel > 12 && travel > radial) pair.mode = 'scroll'
    else return
  }
  gesture.moved = true
  if (pair.mode === 'pinch') {
    const revision = ++zoomRevision
    viewportScale.value = Math.max(1, Math.min(4, pair.scale * distance/pair.distance))
    void nextTick(() => {
      const rect = surface()?.getBoundingClientRect(), area = screen.value
      if (touchPair !== pair || revision !== zoomRevision || !rect || !area || !pair.anchor || !canNavigateFrame()) return
      area.scrollLeft += rect.left + pair.anchor.x*rect.width - center.x
      area.scrollTop += rect.top + pair.anchor.y*rect.height - center.y
      updatePointer()
    })
    return
  }
  if (zoomed.value && screen.value) {
    screen.value.scrollLeft -= center.x - pair.center.x
    screen.value.scrollTop -= center.y - pair.center.y
    pair.center = center
    return
  }
  const movedY = center.y - pair.scrollY
  pair.scrollY = center.y
  if (!canInput()) return
  gesture.scroll += movedY
  const delta = Math.trunc(gesture.scroll / SCROLL_NOTCH)
  if (delta) {
    gesture.scroll -= delta * SCROLL_NOTCH
    const queued = pendingMotion?.op === 'scroll' ? pendingMotion.delta : 0
    pendingMotion = { op: 'scroll', point: { ...cursor.value }, delta: Math.max(-12, Math.min(12, queued + delta)) }
    if (pendingMotion.delta === 0) clearPendingMotion()
    else scheduleMotion()
  }
}

function onPointerEnd(event: PointerEvent) {
  settlePrediction()
  if (positioningBy === event.pointerId) positioningBy = undefined
  if (!gesture || !touches.delete(event.pointerId) || touches.size) return
  const finished = gesture
  const from = dragStart.value
  cancelHold()
  gesture = undefined
  clearTimeout(pairTimer)
  pairTimer = undefined
  touchPair = undefined
  if (from && canInput()) {
    if (!finished.moved) return void clickAtCursor('right')
    const point = {...cursor.value}, epoch = inputEpoch, previous = motionInFlight
    clearPendingMotion()
    inputQueue = inputQueue.then(async () => {
      await previous
      if (epoch === inputEpoch && canInput() && !await command('drag',{from,point})) feedback.value = '拖动未完成，请重试。'
    })
    return
  }
  if (finished.moved || performance.now() - finished.startTime > TAP_TIME) return
  // 说明：(暂停期间的点击可能表示换输入位置，不把原文自动送到别处)。
  if (!canInput() && keepLocalIme.value) holdForReview()
  if (props.nativeMedia && explicitPointer.value && event.pointerType === 'touch') {
    if (finished.fingers === 1 && canInput()) placePointer(event.clientX, event.clientY)
    return
  }
  if (finished.fingers === 1) void clickAtCursor('left')
  else if (finished.fingers === 2) void clickAtCursor('right')
}
function onPointerCancel(event: PointerEvent) {
  if (touches.has(event.pointerId) || positioningBy === event.pointerId) resetFrameInput()
}
function clamp(value: number) { return Math.max(0, Math.min(1, value)) }
async function command(op: string, data?: Record<string, unknown>, quiet = false) {
  const screenOption = op === 'display' || op === 'displays'
  if (!enhanced.value || status.value !== 'active' || (!screenOption && (viewOnly.value || (props.nativeMedia && !mediaGeneration.value)))) return
  const scope = task, generation = mediaGeneration.value, native = Boolean(props.nativeMedia)
  const isCurrent = () => scope === task && !disposed && (screenOption || !native || generation === mediaGeneration.value)
  if (originalNativeSelected.value) {
    const input = crossDeskInput(op, data)
    const viewer = originalNative
    if (!input) {
      if (!quiet) feedback.value = '\u73b0\u5728\u7684\u539f\u751f\u8fdc\u63a7\u7248\u672c\u8fd8\u6ca1\u63a5\u5165\u8fd9\u9879\u8bbe\u7f6e\u3002'
      return false
    }
    if (!viewer || !generation) return false
    try {
      const accepted = await viewer.command(input)
      return Boolean(accepted && isCurrent() && viewer === originalNative)
    } catch { return false }
  }
  try {
    const response = await call('/click', 'POST', { op, ...data })
    if (!isCurrent() || quiet) return false
    const reply = json(response)
    if (response.status !== 200) {
      feedback.value = typeof reply.detail === 'string' ? reply.detail : '操作没有送达电脑'
      return
    }
    feedback.value = ''
    readMediaSettings(reply)
    readBitrate(reply)
    if (Array.isArray(reply.displays)) {
      displays.value = reply.displays
      monitor.value = reply.monitor ?? null
      preset.value = reply.preset ?? 'balanced'
    }
    return true
  } catch {
    if (isCurrent() && !quiet) feedback.value = '操作未发送，请检查连接后重试'
  }
}
// 说明：(结束锁屏以被控端确认过的会话设置为准)。
async function updateSafety(next: RemoteSafetySettings) {
  const previous = safetySettings.value
  const lockChanged = next.lockOnExit !== previous.lockOnExit
  const audioChanged = next.mute !== previous.mute || next.restoreSound !== previous.restoreSound
  if (next.syncClipboard && !previous.syncClipboard) {
    if (hostActionsDisabled.value || !clipboardAllowed.value) {
      feedback.value = '请先在电脑端允许此设备使用剪贴板'
      return
    }
    if (!navigator.clipboard?.readText || !navigator.clipboard?.writeText) {
      feedback.value = '当前系统未提供剪贴板同步权限'
      return
    }
  }
  if (!lockChanged && !audioChanged) {
    feedback.value = ''
    safetySettings.value = next
    return
  }
  if (hostActionBusy.value || hostActionsDisabled.value) return
  const scope = task
  const audio = { mute: next.mute, restoreSound: next.restoreSound }
  hostActionBusy.value = true
  try {
    if (lockChanged && await command('lock-on-exit', { lockOnExit: next.lockOnExit })) {
      safetySettings.value = { ...safetySettings.value, lockOnExit: next.lockOnExit }
    }
    if (audioChanged && await command('session-audio', audio)) {
      safetySettings.value = { ...safetySettings.value, ...audio }
    }
  } finally {
    if (scope === task) hostActionBusy.value = false
  }
}

async function runSystemAction(systemAction: 'shutdown' | 'restart' | 'lock') {
  if (hostActionBusy.value || hostActionsDisabled.value) return
  const scope = task
  hostActionBusy.value = true
  try {
    if (await command('system-action', { systemAction })) close()
  } finally {
    if (scope === task) hostActionBusy.value = false
  }
}

async function refreshClipboardFlag() {
  const scope = task, generation = mediaGeneration.value, session = sessionId
  const revision = clipboardRevision
  if (!sessionMedia || !session || !generation) return
  try {
    const response = await call('/state')
    const reply = json(response)
    if (scope === task && session === sessionId && generation === mediaGeneration.value
        && revision === clipboardRevision && response.status === 200 && reply.id === session) readClipboardFlag(reply)
  } catch { /* status only; no clipboard access is attempted */ }
}

// 说明：(仅在已授权的同一查看器内同步剪贴板，旧电脑未提供能力时不读取本机内容)。
async function clipboardRequest(text?: string): Promise<TransportHttpResponse> {
  if (!originalNativeSelected.value) return call('/click','POST',text === undefined
    ? {op:'clipboard-read'} : {op:'clipboard-write',clipboardText:text})
  const viewer = originalNative
  if (!viewer?.clipboard || !clipboardAllowed.value || !mediaGeneration.value || viewOnly.value) throw new Error('Clipboard unavailable')
  const result = await viewer.clipboard(text)
  if (viewer !== originalNative || !mediaGeneration.value || !clipboardAllowed.value || viewOnly.value) throw new Error('Clipboard unavailable')
  return {status:200,headers:{},body:new TextEncoder().encode(JSON.stringify(result))}
}
async function useClipboard(direction: 'send' | 'read' | 'manual') {
  if (!sessionMedia || !clipboardAllowed.value || !mediaGeneration.value || clipboardBusy.value
      || viewOnly.value || status.value !== 'active' || panel.value !== 'safety') return
  const scope = task, generation = mediaGeneration.value, session = sessionId
  const revision = ++clipboardRevision
  const sameAction = () => revision === clipboardRevision && scope === task && session === sessionId
    && generation === mediaGeneration.value
  const current = () => sameAction() && clipboardAllowed.value && status.value === 'active'
    && !viewOnly.value && panel.value === 'safety' && !disposed
  clipboardHint.value = ''
  clipboardBusy.value = true
  try {
    let text: string | undefined
    if (direction === 'send') {
      try {
        text = await navigator.clipboard.readText()
      } catch {
        if (current()) {
          clipboardManual.value = true
          clipboardHint.value = '系统没有允许读取本机剪贴板，可手动粘贴后发送。'
        }
        return
      }
    } else if (direction === 'manual') text = clipboardDraft.value
    if (!current()) return
    if (text !== undefined && !eligibleClipboardText(text)) {
      clipboardHint.value = '仅支持不超过 1.5 KiB 的非空纯文本。'
      return
    }
    const response = await clipboardRequest(text)
    if (!current()) return
    const reply = json(response)
    if (response.status !== 200) {
      if (response.status === 403) clearClipboardGeneration()
      clipboardHint.value = typeof reply.detail === 'string' ? reply.detail : '这次剪贴板操作未完成。'
      return
    }
    if (direction === 'read') {
      if (typeof reply.text !== 'string' || !reply.text) {
        clipboardHint.value = '电脑剪贴板没有可复制的纯文本。'
        return
      }
      await copyText(reply.text, current)
      if (current()) clipboardHint.value = '已复制到本机。'
    } else if (reply.ok === true) {
      clipboardDraft.value = ''
      clipboardManual.value = false
      clipboardHint.value = '已写入电脑剪贴板。'
    }
  } catch {
    if (current()) clipboardHint.value = '这次剪贴板操作未完成。'
  } finally {
    if (sameAction()) clipboardBusy.value = false
  }
}

watch(
  () => safetySettings.value.syncClipboard && !hostActionsDisabled.value && clipboardAllowed.value
    ? mediaGeneration.value : '',
  (generation, _previous, onCleanup) => {
    if (!generation) return
    let stopped = false
    let pending = false
    let snapshot: ClipboardSnapshot | undefined
    const current = () => !stopped && mediaGeneration.value === generation && clipboardAllowed.value
      && !hostActionsDisabled.value && safetySettings.value.syncClipboard
    const foreground = () => current() && document.visibilityState === 'visible' && document.hasFocus()
    const stopSync = (message: string) => {
      safetySettings.value = { ...safetySettings.value, syncClipboard: false }
      clipboardHint.value = message
    }

    async function tick() {
      if (!foreground() || pending || clipboardBusy.value) return
      pending = true
      try {
        const local = await navigator.clipboard.readText()
        if (!foreground() || clipboardBusy.value) return
        const response = await clipboardRequest()
        if (!foreground() || clipboardBusy.value) return
        if (response.status === 403) {
          clearClipboardGeneration()
          stopSync('电脑端已取消剪贴板授权')
          return
        }
        if (response.status !== 200) return
        const remoteText: unknown = json(response).text
        const remote = typeof remoteText === 'string' ? remoteText : ''
        const change = clipboardChange(snapshot, { local, remote })
        if (!change) {
          snapshot = { local, remote }
          return
        }
        if (change.target === 'remote') {
          const written = await clipboardRequest(change.text)
          if (written.status !== 200 || !current()) return
        } else {
          if (await navigator.clipboard.readText() !== local || !foreground() || clipboardBusy.value) return
          await navigator.clipboard.writeText(change.text)
        }
        snapshot = { local: change.text, remote: change.text }
      } catch (error) {
        if (foreground() && error instanceof DOMException && ['NotAllowedError', 'SecurityError'].includes(error.name)) {
          stopSync('系统未允许自动访问本机剪贴板，仍可手动收发')
        }
      } finally {
        pending = false
      }
    }

    const timer = window.setInterval(() => void tick(), 1200)
    onCleanup(() => { stopped = true; window.clearInterval(timer) })
    void tick()
  },
)

async function openPanel(next: typeof panel.value) {
  const leaveKeyboard = panel.value === 'keyboard'
  if (panel.value === 'safety') clearClipboardAction()
  panel.value = panel.value === next ? '' : next
  if (leaveKeyboard) { keyboardEntry.value?.blur(); keyboardMode.value = 'ime'; composing.value = false; imeRevision++ }
  if (panel.value === 'keyboard') focusKeyboard()
  // 原生页仅显示独立的帧率设置。请求不可用的显示器列表会把错误带到键盘。
  if (panel.value === 'display' && !originalNativeSelected.value) await command('displays')
  if (panel.value === 'gamepad') refreshGamepads()
  if (panel.value === 'safety' && sessionMedia) await refreshClipboardFlag()
}
function focusKeyboard() {
  const entry = keyboardEntry.value
  if (!entry || !keyboardAllowed.value || panel.value !== 'keyboard' || keyboardMode.value !== 'ime') return
  if (document.activeElement === entry) {
    if (composing.value || parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--native-keyboard-inset')) > 0) return
    entry.blur()
  }
  // The single editor is always laid out outside the hidden keyboard panel.
  // Focus it in this gesture, without waiting for Vue or toggling layout.
  entry.removeAttribute('aria-hidden')
  entry.value = sentinel
  entry.focus({ preventScroll: true })
  entry.setSelectionRange(1, 1)
}
function setKeyboardMode(mode: typeof keyboardMode.value) {
  if (mode !== keyboardMode.value) imeRevision++
  keyboardMode.value = mode
  if (mode === 'ime') focusKeyboard()
  else { keyboardEntry.value?.blur(); composing.value = false }
}
let keyboardEpoch = 0
// 说明：(只在同一输入框短暂等待授权时合并尚未发出的文字，不重试送达状态不明的请求)。
let pendingText = ''
type ResumeTarget = { deadline: number; focus: number }
let focusRevision = 0
const unsentText = new Set<{ text: string; target?: ResumeTarget }>()
let pendingDeadline = 0
let pendingTimer: ReturnType<typeof setTimeout> | undefined
function takePendingText() {
  clearTimeout(pendingTimer)
  pendingTimer = undefined
  const text = pendingText
  pendingText = ''
  return text
}
function holdForReview() {
  focusRevision++
  if (pendingText) keyboardDraft.value += takePendingText()
}
function canResumeTyping(target: ResumeTarget) {
  return target.focus === focusRevision && keepLocalIme.value && document.activeElement === keyboardEntry.value &&
    !document.hidden && performance.now() < target.deadline && !keyboardDraft.value
}
function bufferText(text: string, target?: ResumeTarget) {
  if (keyboardDraft.value) { keyboardDraft.value += text; return }
  if (target && !canResumeTyping(target)) {
    holdForReview()
    keyboardDraft.value += text
    return
  }
  if (!pendingText || (target && target.deadline < pendingDeadline)) {
    clearTimeout(pendingTimer)
    pendingDeadline = target?.deadline ?? performance.now() + 2000
    pendingTimer = setTimeout(holdForReview, pendingDeadline - performance.now())
  }
  pendingText += text
}
function resumeTyping() {
  if (!pendingText) return
  const target = { focus: focusRevision, deadline: pendingDeadline }
  if (!canResumeTyping(target)) return holdForReview()
  queueKeyboard('text', { text: takePendingText() }, target)
}
watch(keepLocalIme, keep => { if (!keep) holdForReview() }, { flush: 'sync' })
function clearKeyboardGeneration(keepIme = false, sameFrame = false) {
  keyboardEpoch++
  keyboardBusy.value = false
  // 说明：(先接回排队中尚未调用原生接口的文字，再接收中断期间的新字)。
  if (sameFrame) for (const item of unsentText) bufferText(item.text, item.target)
  unsentText.clear()
  if (keepIme) return
  if (sameFrame) holdForReview()
  else {
    inputQueue = Promise.resolve()
    takePendingText()
    keyboardDraft.value = ''
  }
  composing.value = false
  imeRevision++
  if (keyboardEntry.value) keyboardEntry.value.value = sentinel
}
function keyboardScope() {
  const scope = task, generation = mediaGeneration.value, native = Boolean(props.nativeMedia), epoch = keyboardEpoch
  return () => scope === task && !disposed && epoch === keyboardEpoch && (!native || generation === mediaGeneration.value)
}
function queueKeyboard(op: 'text' | 'keys', data: Record<string, unknown>, target?: ResumeTarget) {
  viewerActivity?.()
  const current = keyboardScope()
  const owner = originalNative
  const item = op === 'text' && owner ? { text: String(data.text ?? ''), target } : undefined
  if (item) unsentText.add(item)
  inputQueue = inputQueue.then(async () => {
    if (item && !unsentText.delete(item)) return
    // 说明：(排队也计入两秒，真正发送前复核焦点和期限)。
    if (item?.target && !canResumeTyping(item.target)) {
      keyboardDraft.value += item.text
      return
    }
    if (!current() || !keyboardAllowed.value) return
    // 说明：(本机有待确认文字时，退格只修改本机草稿，回车不能越过它提交)。
    if (keyboardDraft.value) {
      if (op === 'text') keyboardDraft.value += String(data.text ?? '')
      else if (Array.isArray(data.keys) && data.keys.length === 1 && data.keys[0] === 'backspace' && !keyboardBusy.value)
        keyboardDraft.value = removeLast(keyboardDraft.value)
      return
    }
    if (!(await command(op, data)) && op === 'text' && (current() || (owner && owner === originalNative && keepLocalIme.value))) {
      deliveryUncertain.value = true
      keyboardDraft.value = String(data.text ?? '') + keyboardDraft.value + takePendingText()
    }
  })
}
function consumeIme(event?: InputEvent) {
  const entry = keyboardEntry.value
  if (!entry || composing.value || event?.isComposing || keyboardMode.value !== 'ime' || panel.value !== 'keyboard') return
  const text = entry.value.replaceAll(sentinel, '')
  const deletion = !entry.value && event?.inputType === 'deleteContentBackward'
  if (!text && !deletion) return
  entry.value = sentinel
  entry.setSelectionRange(1, 1)
  if (!keyboardAllowed.value) {
    if (keepLocalIme.value && text) bufferText(text)
    else if (deletion && pendingText) pendingText = removeLast(pendingText)
    else if (deletion && keyboardDraft.value && !keyboardBusy.value) keyboardDraft.value = removeLast(keyboardDraft.value)
    return
  }
  if (text) queueKeyboard('text', { text })
  else queueKeyboard('keys', { keys: ['backspace'] })
}
function finishComposition(event: CompositionEvent) {
  composing.value = false
  const revision = imeRevision
  const entry = keyboardEntry.value
  const before = entry?.value
  // Some WebViews dispatch the final input after compositionend; consume once, whichever lands first.
  // 说明：(部分输入法先给出候选字，输入框还留着拼音，最终 input 已消费时不重复提交)。
  setTimeout(() => {
    if (revision !== imeRevision || composing.value || !entry || keyboardEntry.value !== entry || entry.value !== before) return
    if (event.data && entry.value !== sentinel) entry.value = event.data
    consumeIme()
  }, 0)
}
function sendKeyboardDraft() {
  if (!keyboardAllowed.value || keyboardBusy.value || composing.value || !keyboardDraft.value) return
  const draft = Array.from(keyboardDraft.value).slice(0, 1024).join('')
  const current = keyboardScope()
  keyboardBusy.value = true
  // 说明：(手动发送排在定位点击之后，等待时失去控制就留在本地)。
  inputQueue = inputQueue.then(async () => {
    try {
      if (!current() || !keyboardAllowed.value || !keyboardDraft.value.startsWith(draft)) return
      deliveryUncertain.value = true
      const sent = await command('text', { text: draft })
      if (sent && current() && keyboardDraft.value.startsWith(draft)) keyboardDraft.value = keyboardDraft.value.slice(draft.length)
    } finally { if (current()) keyboardBusy.value = false }
  })
}
function pressRemoteKey(keys: readonly string[]) {
  if (keyboardAllowed.value && !composing.value && !keyboardBusy.value) queueKeyboard('keys', { keys })
}
function keyboardKeydown(event: KeyboardEvent) {
  if (event.isComposing || event.keyCode === 229 || composing.value) return
  if (event.key === 'Escape') { event.preventDefault(); void openPanel('keyboard') }
  else if (event.key === 'Enter') { event.preventDefault(); consumeIme(); pressRemoteKey(['enter']) }
}
async function applyDisplay(newMonitor: number | null, newPreset: string, fps?: number, bitrate?: number | null) {
  if (originalNativeSelected.value) {
    const viewer = originalNative
    if (!viewer?.setOriginalRate || (fps !== 30 && fps !== 60) || !videoRates.value.includes(fps) ||
        newMonitor !== monitor.value || newPreset !== preset.value || bitrate !== undefined) {
      feedback.value = '本次原生远控未提供这项设置。'; return
    }
    if (displayBusy.value || viewOnly.value || status.value !== 'active' || !mediaGeneration.value) return
    const currentTask = task
    displayBusy.value = true
    feedback.value = '正在等待电脑确认目标帧率。'
    try {
      const accepted = await viewer.setOriginalRate(fps)
      if (viewer !== originalNative || task !== currentTask || disposed) return
      if (accepted) { preferredRate.value = fps; adaptive.value = false }
      feedback.value = accepted ? '电脑已确认目标帧率：' + fps + ' FPS。' : '电脑未确认更改，未显示为已应用。'
    } catch {
      if (viewer === originalNative && task === currentTask && !disposed) feedback.value = '电脑未确认更改。'
    } finally {
      if (viewer === originalNative && task === currentTask && !disposed) displayBusy.value = false
    }
    return
  }
  if (displayBusy.value) return
  const before = task
  const selected = sessionMedia
  if (selected && fps !== undefined
      && (!videoRates.value.includes(fps) || (fps === videoRate.value && newMonitor === monitor.value && newPreset === preset.value && bitrate === undefined))) return
  if (selected && liveVideoRecovery && newMonitor === monitor.value && newPreset === preset.value
      && (fps !== undefined || bitrate !== undefined)) {
    if (!mediaGeneration.value || mediaRecovering.value) return
    const proof = mediaGeneration.value
    await applyVideoRate(fps, bitrate, () => before === task && proof === mediaGeneration.value && !disposed, true)
    return
  }
  displayBusy.value = true
  const change = selected ? ++nextDisplayChange : undefined
  if (change !== undefined) {
    displayChange.value = { id: change, unconfirmed: false, previousDimensions: displayChange.value?.previousDimensions ?? dimensions.value }
    feedback.value = ''
    traceNotice(videoTraceCode.display)
    retireMedia(true)
  } else resetFrameInput()
  let acknowledged = false
  try {
    acknowledged = await command('display', { monitor: newMonitor, preset: newPreset, ...(fps === undefined ? {} : { fps }),
      ...(bitrate === undefined ? {} : { targetBitrateBps: bitrate }) }) === true
  } finally {
    if (before === task && !disposed) {
      displayBusy.value = false
      if (selected && displayChange.value?.id === change) {
        if (!acknowledged && displayChange.value) {
          displayChange.value.unconfirmed = true
          traceNotice(videoTraceCode.rejected)
          feedback.value = ''
        }
        void startMedia(before, selected, change)
      }
    }
  }
}
function screenKey(event: KeyboardEvent) {
  viewerActivity?.()
  if (!enhanced.value || viewOnly.value || panel.value || status.value !== 'active' || (props.nativeMedia && !mediaGeneration.value)) return
  if (event.target instanceof HTMLButtonElement) return
  const key = ({ ArrowUp: 'up', ArrowDown: 'down', ArrowLeft: 'left', ArrowRight: 'right', ' ': 'space' } as Record<string,string>)[event.key] ?? event.key.toLowerCase()
  if (event.metaKey || !/^(?:[a-z0-9]|f(?:[1-9]|1[0-2])|enter|tab|backspace|delete|space|up|down|left|right|home|end|pageup|pagedown)$/.test(key)) return
  if (key === 'tab' && !event.altKey && !event.ctrlKey) return
  event.preventDefault()
  const keys = [...(event.ctrlKey ? ['ctrl'] : []), ...(event.altKey ? ['alt'] : []), ...(event.shiftKey ? ['shift'] : []), key]
  // 说明：(外接键盘与触屏点击按相同顺序发送，回车不能抢在定位之前)。
  if (originalNativeSelected.value) queueKeyboard('keys', { keys })
  else void command('keys', { keys })
}

async function toggleZoom() {
  if (props.nativeMedia) {
    ++zoomRevision
    viewportScale.value = zoomed.value ? 1 : 2
  } else legacyZoom.value = !legacyZoom.value
  await nextTick()
  const el = screen.value
  if (!el) return
  el.scrollLeft = zoomed.value ? (el.scrollWidth - el.clientWidth) / 2 : 0
  el.scrollTop = zoomed.value ? (el.scrollHeight - el.clientHeight) / 2 : 0
  updatePointer()
}
let task = 0
let timer: ReturnType<typeof setTimeout>
let sessionId = ""
let stopPending: Promise<TransportHttpResponse | undefined> | undefined
type OriginalReplacement = { session: string; peer: string; transport: RemoteDesktopTransport;
  closed: Promise<boolean>; strictStop: boolean }
let originalRecoveryStopV1 = false
let originalRecoveryUsed = false
let originalStableSince = 0
let disposed = false
let clicking = false
let viewerDiagnostics: RemoteVideoDiagnostics | undefined
let diagnosticsTimer: ReturnType<typeof setInterval> | undefined
let nextVideoAdjustment = 0
let viewerTrace: RemoteSessionTrace | undefined
let viewerFrameTrace: RemoteFrameTrace | undefined
type NativeFrameReader = { collector: RemoteFrameTrace; port: NativeMediaPort; handle: MediaHandle; stream: number; busy: boolean }
let nativeFrameReader: NativeFrameReader | undefined
function frameClockUs() { return Math.round(performance.now() * 1000) }
function drainNativeFrameReader(reader: NativeFrameReader | undefined) {
  if (!reader || reader.busy || !reader.port.traceDrain) return
  reader.busy = true
  const t0 = frameClockUs()
  void reader.port.traceDrain(reader.handle).then(result => {
    reader.collector.ingestNative(reader.stream, result, t0, frameClockUs())
  }).catch(() => { /* Unavailable or late native tail stays unknown. */ })
    .finally(() => { reader.busy = false })
}
let traceStream = 0
let openTraceStream = 0
let traceGateState: boolean | undefined
let traceGateAt = 0
let traceNoticeCode: number | undefined

function traceInput(open: boolean, code: number) {
  if (!viewerTrace || traceGateState === open) return
  const now = performance.now()
  viewerTrace.note('input-gate', { stream: traceStream, code, value: open ? 1 : 0,
    ms: traceGateState === undefined ? undefined : now - traceGateAt })
  traceGateState = open
  traceGateAt = now
}
function traceNotice(code: number) {
  if (!viewerTrace || traceNoticeCode === code) return
  traceNoticeCode = code
  // Retaining an old picture makes the toolbar/badge notice visible. This only
  // records the UI state, never the text rendered or anything on the screen.
  viewerTrace.note('notice', { stream: traceStream, code, value: hasPicture.value ? 1 : 0 })
}
function closeTraceStream(code: number) {
  if (!viewerTrace || !openTraceStream) return
  viewerTrace.note('stream-close', { stream: openTraceStream, code })
  openTraceStream = 0
}

async function sendTrace(batch: TraceBatch, session: string, proof: string,
  transport: typeof props.send, timeoutMs?: number): Promise<number | null> {
  if (!proof) return null
  try {
    const result = await call('/click', 'POST', { op: 'viewer-diagnostics', diagnostics: { windows: [], trace: batch } },
      session, proof, transport, timeoutMs)
    const ack = result.status === 200 ? json(result).traceAck : undefined
    return Number.isSafeInteger(ack) ? ack : null
  } catch { return null }
}

function startViewerDiagnostics(peerScope: string, traceSupported: boolean, framesSupported: boolean, requestMs: number, pendingGrant: boolean) {
  const transport = sessionTransport
  const session = sessionId
  const trace = traceSupported && transport ? new RemoteSessionTrace({ peerScope }) : undefined
  const frames = trace && framesSupported ? new RemoteFrameTrace(trace) : undefined
  viewerFrameTrace = frames
  let clockSeq = 0
  let clockBusy = false
  let nextClockProbeAt = 0
  let nextWindowAt = 0
  const diagnostics = new RemoteVideoDiagnostics(trace ? (window, stream) => trace.note('metrics', { stream, window }) : undefined)
  viewerDiagnostics = diagnostics
  if (trace && transport) {
    viewerTrace = trace
    traceStream = openTraceStream = 0
    traceGateState = traceNoticeCode = undefined
    trace.note('session-open', { code: pendingGrant ? videoTraceCode.pending : videoTraceCode.ready, ms: requestMs })
    traceInput(false, videoTraceCode.pending)
    traceNotice(videoTraceCode.pending)
    void readRemoteTraceBuild().then(build => { if (viewerTrace === trace && build) trace.setBuild(build) }).catch(() => {})
    trace.setSender(batch => viewerTrace === trace && sessionId === session && status.value === 'active'
      ? sendTrace(batch, session, mediaGeneration.value, transport) : Promise.resolve(null))
  }
  let pending = false
  let lastSequence = 0
  diagnosticsTimer = setInterval(async () => {
    if (viewerDiagnostics !== diagnostics || !sessionId) return
    if (viewerTrace) {
      const moment = performance.now()
      if (!frames || moment >= nextWindowAt) {
        diagnostics.report(undefined, videoRoundTrip.value)
        nextWindowAt = moment + 5000
      }
      if (frames && viewerFrameTrace === frames) {
        frames.flushReady()
        drainNativeFrameReader(nativeFrameReader)
        if (!clockBusy && moment >= nextClockProbeAt && mediaGeneration.value && trace === viewerTrace && clockSeq < 1_000_000) {
          clockBusy = true
          nextClockProbeAt = moment + 10_000
          const probe = ++clockSeq
          const proof = mediaGeneration.value
          const t0 = frameClockUs()
          void call('/click', 'POST', { op: 'viewer-clock-probe', clockSeq: probe }, session, proof, transport, 3500)
            .then(reply => {
              const t3 = frameClockUs()
              if (reply.status !== 200 || viewerFrameTrace !== frames || sessionId !== session) return
              const data = json(reply)
              if (data.ok === true && data.clockSeq === probe) frames.clock(t0, data.t1Us, data.t2Us, t3)
            }).catch(() => { /* Missing calibration stays missing. */ })
            .finally(() => { clockBusy = false })
        }
      }
      // Persist while input is not authorized, but its sender must not call the network.
      void viewerTrace.flush()
      return
    }
    if (pending || !mediaGeneration.value) return
    const report = diagnostics.report(undefined, videoRoundTrip.value)
    const sequence = report.windows.at(-1)?.sequence ?? 0
    if (sequence === lastSequence) return
    pending = true
    try {
      // Old hosts still receive exactly their original window-only checkpoint.
      const response = await call('/click', 'POST', { op: 'viewer-diagnostics', diagnostics: report })
      if (response.status === 200) lastSequence = sequence
    } catch { /* The next checkpoint can resend the recent windows. */ }
    finally { pending = false }
  }, frames ? 1000 : 5000)
}

const prefix = '/native-remote-desktop'
const remoteRpcMs = 8000
const originalDiagnosticsRpcMs = 1200
type OwnedOriginalStage = 'request-start' | 'request-response' | 'request-failed' |
  'native-open-start' | 'native-open-return' | 'native-open-failed' | 'native-first-submit' | 'native-ended' |
  'stop-wait-start' | 'stop-wait-replied' | 'stop-wait-deadline' | 'stop-wait-failed' |
  'replacement-rejected-context' | 'replacement-rejected-native-close' | 'replacement-rejected-receipt' |
  'first-frame-timeout' | 'state-rpc-failed' | 'state-rpc-recovered' | CrossDeskOpenDiagnostic
type OriginalFieldAttempt = {
  peer:string
  book:OriginalDiagnosticBook
  owner:object
  prelude?:OriginalDiagnosticRow[]
  leaseTag?:string
}
let originalField:OriginalFieldAttempt|undefined
function beginOriginalField(peer:string, transport:RemoteDesktopTransport) {
  originalField={peer,book:diagnosticBook(props.diagnosticContext ?? transport, peer), owner:{}, prelude:[]}
}
function noteOriginalField(field:OriginalFieldAttempt|undefined, raw:OriginalDiagnosticRow) {
  if (!field) return
  if (field.leaseTag) field.book.note(raw,field.leaseTag)
  else if (field.prelude && field.prelude.length<32) {
    const row=selectDiagnosticRow(raw)
    if (row) field.prelude.push(row)
  }
}
function grantOriginalField(version:unknown, rawTag:unknown, session:string, peer:string, transport:RemoteDesktopTransport) {
  const field=originalField
  if (!field) return
  const tag = version===1 ? diagnosticLeaseTag(rawTag) : undefined
  const prelude=field.prelude
  field.prelude=undefined
  field.leaseTag=tag
  if (tag && prelude) for (const row of prelude) field.book.note(row,tag)
  field.book.bind(field.owner,version,tag,async payload=>{
    if (!props.paired || props.nativeMedia?.peer!==peer || props.send!==transport) return null
    const response=await call('/stop','POST',payload,session,'',transport,originalDiagnosticsRpcMs)
    return response.status===200 ? json(response) : null
  })
}
let ownedOriginalSamples = 0
let originalTraceStart = 0
let originalTrace: { stage: OwnedOriginalStage; ms: number }[] = []
function ownedOriginalStamp(stage: OwnedOriginalStage, replacement = false, target=originalField, started?:number) {
  if (!replacement && target === originalField) {
    switch (stage) {
      case 'request-start': case 'request-response': case 'request-failed':
      case 'native-open-start': case 'native-open-return': case 'native-open-failed':
      case 'native-first-submit': case 'first-frame-timeout': case 'native-ended':
        props.onStartupDiagnostic?.(stage)
    }
  }
  // 说明：(记录启动阶段和耗时，随现有结束请求交给电脑)。
  if (stage === 'request-start') {
    if (!replacement || !originalTrace.length) {
      originalTraceStart = performance.now()
      originalTrace = []
    } else {
      // Keep the retiring view's last milestones on the same clock. Reserve
      // most of the existing 32 entries for the new view; no new report path.
      originalTrace = originalTrace.slice(-12)
    }
    ownedOriginalSamples = originalTrace.length
  }
  noteOriginalField(target,{kind:'phase',stage,ms:Math.max(0,Math.min(86_400_000,Math.round(performance.now()-(started ?? originalTraceStart))))})
  if (originalField && target !== originalField) return // Never append an old stop reply to another owner's summary.
  if (ownedOriginalSamples++ >= 32) return
  originalTrace.push({ stage, ms: Math.min(86_400_000, Math.round(performance.now() - originalTraceStart)) })
  try {
    console.info('SUNDAY_OWNED_REMOTE_UI v1 ' + stage + ' ' + Number(replacement) + ' ' +
      Math.round(performance.now()))
  } catch { /* Local diagnostics must not alter the old-session guard. */ }
}
async function call(path: string, method = 'GET', data?: object, generation = sessionId, controlProof = mediaGeneration.value,
  transport = sessionTransport || props.send, timeoutMs = remoteRpcMs) {
  if (originalNativeSelected.value && path === '/click') throw new Error('Original native session owns input')
  const headers: Record<string, string> = {}
  if (generation && path !== '/request') headers['X-Sunday-Remote-Session'] = generation
  if (path === '/click' && controlProof) headers['X-Sunday-Video-Generation'] = controlProof
  if (data) headers['Content-Type'] = 'application/json'
  const response = await transport({
    kind: 'http', method, path: prefix + path, timeoutMs, cache: 'no-store', headers,
    ...(data ? { body: new TextEncoder().encode(JSON.stringify(data)) } : {}),
  })
  return response
}
function rpcFailureCode(sent: number) {
  // The existing transport exposes no typed error status, so do not inspect or
  // log its exception. Only the elapsed local deadline distinguishes timeout.
  return performance.now() - sent >= remoteRpcMs ? videoTraceCode.timeout : videoTraceCode.transport
}
function json(response: TransportHttpResponse) {
  try { return JSON.parse(new TextDecoder().decode(response.body)) ?? {} }
  catch { return {} }
}
// Overall stage deadlines remain independent of native/transport ACKs. A previously
// opened and still displayed session has no startup timer, even on a static desktop.
const stageLimit = {
  password: [120_000, '隐私政策确认超时，请重新连接。'],
  requesting: [20_000, '电脑连接超时，请重试。'],
  waiting: [125_000, '电脑未在规定时间内确认，请重试。'],
  receiving: [50_000, '未收到远控画面，请重试。'],
  reconnecting: [60_000, '远控未能恢复，请重试。'],
} as const
watch(hasPicture, shown => { if (shown) hasOpenedPicture.value = true })
watch([startupStage, startupEpoch], ([stage], _, onCleanup) => {
  if (!stage) return
  const attempt = task
  const epoch = startupEpoch.value
  const [ms, hint] = stageLimit[stage]
  const deadline = setTimeout(() => {
    if (!disposed && attempt === task && epoch === startupEpoch.value && startupStage.value === stage) disconnect(hint)
  }, ms)
  onCleanup(() => clearTimeout(deadline))
})
function disconnect(reason = '', failure?: OpenFailure, diagnosticReason: ViewerDiagnosticReason = reason ? 'failed' : 'closed',
  ownedRecoveryStop?: Promise<TransportHttpResponse | undefined>) {
  confirmExit.value = false
  ++task
  clearTimeout(timer)
  clearInterval(diagnosticsTimer)
  viewerFrameTrace?.flushReady(true)
  viewerFrameTrace = undefined
  nativeFrameReader = undefined
  const report = originalNativeSelected.value && originalTrace.length
    ? { crossDeskStartup: { stages: [...originalTrace] } }
    : viewerDiagnostics?.report(diagnosticReason, videoRoundTrip.value)
  const trace = viewerTrace
  const transport = sessionTransport
  const previous = sessionId
  const proof = mediaGeneration.value
  const field=originalField
  originalField=undefined
  if(field) field.prelude=undefined // Never assign an unverified failed request to a later lease.
  const retiringMedia = mediaRun
  const isRemoteEnd = diagnosticReason === 'remote_ended'
  const traceReason = isRemoteEnd ? videoTraceCode.remoteEnded
    : diagnosticReason === 'closed' ? videoTraceCode.closed
      : diagnosticReason === 'frame_lag' ? videoTraceCode.stale : videoTraceCode.unknown
  if (trace) {
    closeTraceStream(traceReason)
    traceInput(false, traceReason)
    traceNotice(videoTraceCode.hidden)
    trace.note('session-close', { stream: traceStream, code: traceReason })
    viewerTrace = undefined
  }
  viewerDiagnostics = undefined
  nextVideoAdjustment = 0
  liveVideoRecovery = false
  videoDeliveryFeedback = false
  sessionId = ''
  if (originalNativeSelected.value) document.documentElement.classList.remove('sunday-original-native-compositing')
  originalNativeSelected.value = false
  waitingForPassword.value = false
  recoveryDetail.value = ''
  originalPort = undefined
  originalRecoveryStopV1 = false
  props.onStartupDiagnostic?.('viewer-closed')
  if (field?.leaseTag && previous) {
    noteOriginalField(field,{kind:"phase",stage:"viewer-closed",ms:Math.max(0,Math.min(86_400_000,Math.round(performance.now()-originalTraceStart)))})
    field.book.detach(field.owner, props.createDetachedDiagnosticSender?.(field.peer, previous))
  }
  if (previous && !isRemoteEnd) {
    const stop = () => call('/stop', 'POST', report, previous, '', transport).catch(() => undefined)
    if (ownedRecoveryStop) {
      // This old native generation already submitted its stricter /stop.
      trace?.setSender(null)
      trace?.close()
      stopPending = ownedRecoveryStop
    } else if (trace && transport && proof) {
      // UI input is disabled immediately. Keep only this old grant's proof for
      // one best-effort terminal upload. If it stalls, do not hold up /stop.
      let grace = true
      trace.setSender(batch => grace && !batch.resume
        ? sendTrace(batch, previous, proof, transport, 150) : Promise.resolve(null))
      trace.close() // Seal before sending so the final wire batch is marked final.
      let timer: ReturnType<typeof setTimeout> | undefined
      const pending = Promise.race([trace.flush().catch(() => {}), new Promise<void>(resolve => {
        timer = setTimeout(resolve, 150)
      })]).finally(() => {
        grace = false
        clearTimeout(timer)
        trace.setSender(null)
        if (terminalMedia?.owner === retiringMedia) terminalMedia = undefined
        retiringMedia?.abort()
      })
      if (retiringMedia) terminalMedia = { owner: retiringMedia, pending }
      stopPending = pending.then(stop)
    } else {
      trace?.setSender(null)
      trace?.close()
      stopPending = stop()
    }
  } else {
    trace?.setSender(null)
    trace?.close()
  }
  if (field && (!previous || !field.leaseTag)) field.book.unbind(field.owner)
  retireMedia()
  sessionTransport = undefined
  sessionMedia = undefined
  clipboardOffered.value = false
  safetySettings.value = initialRemoteSafetySettings()
  hostActionBusy.value = false
  displayBusy.value = false
  displayChange.value = undefined
  videoRate.value = undefined
  videoRates.value = []
  weakLink.value = false
  nativeStats.value = undefined
  videoBitrateOverride.value = undefined
  videoBitrateTarget.value = undefined
  if (frameUrl.value) URL.revokeObjectURL(frameUrl.value)
  frameUrl.value = ''
  viewportScale.value = 1
  legacyZoom.value = false
  enhanced.value = false
  liveHover.value = false
  sampled = []
  dimensions.value = ''
  panel.value = ''
  dockOpen.value = false
  status.value = reason ? 'error' : 'idle'
  message.value = reason
  openFailure.value = failure
  // Release an abandoned remote-view reservation, not the temporary handoff to a replacement.
  if (reason && !ownedRecoveryStop) props.declineNativeDesktop?.()
}
function close() {
  disconnect()
  emit('close')
}
function requestExit() {
  if (!hasPicture.value) return close()
  resetFrameInput()
  confirmExit.value = true
}
function onBack(event: Event) {
  event.preventDefault()
  if (confirmExit.value) confirmExit.value = false
  else if (filesOpen.value) closeFiles()
  else if (isPeripheralPage(panel.value)) void openPanel('peripherals')
  else if (panel.value) void openPanel(panel.value)
  else if (dockOpen.value) setDockOpen(false)
  else requestExit()
}
function later(current: number, ms: number) {
  if (current === task && !disposed) timer = setTimeout(() => void poll(current), ms)
}
function retry() {
  originalRecoveryUsed = false
  originalStableSince = 0
  void start()
}
async function start(replace?: OriginalReplacement) {
  if (!props.paired || status.value === 'requesting') return
  const current = ++task
  ++startupEpoch.value
  if (!replace) hasOpenedPicture.value = false
  status.value = 'requesting'
  message.value = ''
  openFailure.value = undefined
  if (replace) {
    mediaRecovery.value = 'reconnect'
    recoveryDetail.value = '正在结束上一次连接。'
  }
  const originalCandidate = Boolean(replace || props.requireOriginal || props.nativeMedia?.port.crossDesk)
  if (originalCandidate && !props.nativeMedia?.port.crossDesk) {
    props.onStartupDiagnostic?.('native-bridge-unavailable')
    return disconnect(openFailures.viewer.hint, 'viewer')
  }
  if (originalCandidate && !replace && props.beginNativeDesktop?.() === false) {
    props.onStartupDiagnostic?.('device-link-unavailable')
    return disconnect('\u5f53\u524d\u65e0\u6cd5\u56fa\u5b9a\u539f\u6709\u8fde\u63a5\uff0c\u8bf7\u7a0d\u540e\u91cd\u8bd5\u3002', undefined, 'remote_ended')
  }
  let requestUnresolved = false
  try {
    const [stopped, nativeClosed] = await Promise.all([stopPending, replace?.closed])
    if (current !== task || disposed) return
    const stopReceipt = stopped && json(stopped)
    if (replace) {
      const rejected = !props.paired || props.nativeMedia?.peer !== replace.peer ||
        props.send !== replace.transport || document.hidden ? 'replacement-rejected-context'
        : !nativeClosed ? 'replacement-rejected-native-close'
        : stopped?.status !== 200 || stopReceipt?.state !== 'ended' ||
          (replace.strictStop && (stopReceipt.id !== replace.session || stopReceipt.crossDeskRecoveryStopVersion !== 1))
          ? 'replacement-rejected-receipt' : undefined
      if (rejected) {
        ownedOriginalStamp(rejected, true)
        return disconnect('\u8fdc\u63a7\u672a\u80fd\u6062\u590d\uff0c\u8bf7\u91cd\u8bd5\u3002')
      }
    }
    sessionTransport = props.send
    const selected = props.nativeMedia
    sessionMedia = selected
    if (originalCandidate && selected) beginOriginalField(selected.peer,sessionTransport)
    const requested = performance.now()
    if (replace) recoveryDetail.value = '正在重新连接电脑。'
    requestUnresolved = true
    if (originalCandidate) ownedOriginalStamp('request-start', Boolean(replace))
    const response = await call('/request', 'POST')
    requestUnresolved = false
    if (originalCandidate && current === task && !disposed) ownedOriginalStamp('request-response', Boolean(replace))
    const reply = json(response)
    // A late response to an abandoned start must not terminate the user's
    // current connection. The server expires unattended sessions itself.
    if (current !== task || disposed) return
    // 说明：(只接收已有 P2P 能直接建立的会话，不回退到第二套凭据或应用)。
    if (reply.engine !== undefined && reply.engine !== 'sunday-native' && reply.engine !== 'crossdesk') {
      return disconnect('电脑返回了当前 Sunday 未启用的远控引擎。')
    }
    if (response.status !== 200 || (reply.state !== 'pending' && reply.state !== 'active')) {
      if (originalCandidate) ownedOriginalStamp('request-failed', Boolean(replace))
      // Only the initial request on the pinned native route has these meanings.
      // Its 403 may reject bridge identity or the device grant; don't guess which.
      if (selected && typeof reply.detail === 'string') {
        const failure = response.status === 403 ? 'permission'
          : response.status === 409 ? 'busy' : response.status === 503 ? 'unavailable' : undefined
        if (failure) return disconnect(openFailures[failure].hint, failure)
      }
      const hint = !selected && [403, 409, 503].includes(response.status) && typeof reply.detail === 'string'
        ? reply.detail : '未能打开远控，请检查连接和双方 Sunday 版本后重试。'
      return disconnect(hint)
    }
    if (originalCandidate && reply.engine !== 'crossdesk') {
      // Ignore every original-incompatible reply, even a valid old media offer.
      // Do not adopt its lease or reach the legacy native/HTTP video calls.
      return disconnect(openFailures.unavailable.hint, 'unavailable')
    }
    if (replace && (reply.engine !== 'crossdesk' || reply.id === replace.session)) {
      // Do not re-use a spent original Join or close what could be a newer
      // request owned by another viewer.
      return disconnect('\u8fdc\u63a7\u672a\u80fd\u6062\u590d\uff0c\u8bf7\u91cd\u8bd5\u3002')
    }
    if (reply.engine === 'crossdesk') {
      if (typeof reply.id !== 'string' || !/^[A-Za-z0-9_-]{22}$/.test(reply.id) || reply.crossDeskParityVersion !== 1) {
        return disconnect('\u7535\u8111\u7aef\u7684\u8fdc\u63a7\u7248\u672c\u4e0d\u5339\u914d\u3002')
      }
      sessionId = reply.id
      const availablePort = selected?.port.crossDesk
      if (!selected || !availablePort) {
        return disconnect('\u8fd9\u53f0\u8bbe\u5907\u8fd8\u4e0d\u652f\u6301\u8fd9\u4e2a\u8fdc\u63a7\u7248\u672c\u3002')
      }
      grantOriginalField(reply.crossDeskDiagnosticsVersion,reply.crossDeskDiagnosticLeaseTag,sessionId,selected.peer,sessionTransport)
      originalPort = availablePort
      readClipboardFlag(reply)
      originalRecoveryStopV1 = reply.crossDeskRecoveryStopVersion === 1
      originalNativeSelected.value = true
      if (replace) recoveryDetail.value = '正在接收桌面画面。'
      enhanced.value = true
      liveHover.value = true
      connectedAt = performance.now()
      status.value = 'active'
      return await startOriginalCrossDesk(current, selected.peer, availablePort, Boolean(replace),
        reply.crossDeskManagedRegistrationVersion === 1 ? 1 : undefined)
    }
    if (selected && reply.mediaMode !== 'h264-v2') {
      return disconnect('这台电脑没有启用本次配对的 Sunday 视频。')
    }
    if (typeof reply.id !== 'string' || !reply.id || Number(reply.controlsVersion) < 4) {
      return disconnect('电脑端不支持当前远控会话版本，请更新后重连。')
    }
    sessionId = reply.id
    liveVideoRecovery = Boolean(selected && reply.liveVideoRecovery === true)
    videoDeliveryFeedback = liveVideoRecovery && reply.videoDeliveryFeedbackVersion === 1
    if (selected && reply.viewerDiagnostics === true) {
      startViewerDiagnostics(selected.peer, reply.viewerTraceVersion === 1, reply.viewerFrameTraceVersion === 1, performance.now() - requested, reply.state === 'pending')
    }
    readMediaSettings(reply)
    readClipboardFlag(reply)
    enhanced.value = Number(reply.controlsVersion) >= 2
    liveHover.value = Number(reply.controlsVersion) >= 3
    connectedAt = performance.now()
    status.value = reply.state
    later(current, 0)
  } catch {
    if (requestUnresolved && originalCandidate && current === task && !disposed) {
      ownedOriginalStamp('request-failed', Boolean(replace))
    }
    if (current === task) disconnect('电脑目前未响应，请检查设备连接后重试。')
  }
}
async function startOriginalCrossDesk(current: number, peer: string, port: CrossDeskNativePort, replacement: boolean,
  managedRegistrationVersion?: 1) {
  const session = sessionId
  const strictStop = originalRecoveryStopV1
  // 说明：(持续波动时只切换电脑明确支持的帧率，稳定后回到先前档位，手动设置优先)。
  let quality = new LinkQuality()
  let nativeClockOffset: number | undefined
  let restoreRate: FrameRate | undefined
  let preferenceChecked = false
  let lastChange = -Infinity
  let lastSample = -Infinity
  let statsExpiry: ReturnType<typeof setTimeout> | undefined
  const tune = async (rate: FrameRate) => {
    const owner = viewer
    if (!owner?.setOriginalRate || !stillCurrent() || !mediaGeneration.value || displayBusy.value || viewOnly.value ||
        !videoRates.value.includes(rate) || !frame || !input || document.hidden || mediaRecovering.value) return false
    displayBusy.value = true
    try {
      return await owner.setOriginalRate(rate) && stillCurrent() && owner === viewer && frame && input
    } catch { return false }
    finally { if (stillCurrent() && owner === viewer) displayBusy.value = false }
  }
  function applyPreference() {
    if (preferenceChecked || !frame || !input || !videoRates.value.length || viewOnly.value || !viewer?.setOriginalRate) return
    preferenceChecked = true
    const rate = preferredRate.value
    if (rate && rate !== videoRate.value) void tune(rate)
  }
  // 说明：(只对持续静止且没有操作的桌面节电，网络正常时在输入或画面活动恢复后提档)。
  let idleSince: number | undefined
  let lastMediaMs = -Infinity
  let idleReduced = false
  let loweringIdle = false
  let activityVersion = 0
  const wakeViewer = () => {
    activityVersion++
    idleSince = undefined
    if (!idleReduced || !adaptive.value || displayBusy.value || !stillCurrent()) return
    idleReduced = false
    if (quality.weak) { restoreRate = 60; return }
    if (videoRate.value === 30) void tune(60)
  }
  viewerActivity = wakeViewer
  function observeActivity(ms:number, fps:number|null, bps:number|null) {
    if (ms <= lastMediaMs) return
    if (ms - lastMediaMs > 4500) idleSince = undefined
    lastMediaMs = ms
    if (fps == null || bps == null) return
    if (fps > 3 || bps > 120000 || touches.size || composing.value) return wakeViewer()
    if (!adaptive.value || !input || viewOnly.value || quality.weak || document.hidden) {
      idleSince = undefined
      return
    }
    idleSince ??= ms
    if (ms - idleSince < 30000 || loweringIdle || displayBusy.value || videoRate.value !== 60) return
    idleSince = ms
    const version = activityVersion
    loweringIdle = true
    void tune(30).then(ok => {
      loweringIdle = false
      if (!ok) return
      idleReduced = true
      if (version !== activityVersion) wakeViewer()
    })
  }
  function networkSample(ms: number, rtt: number | null, loss: number | null) {
    if (!stillCurrent() || !frame || !input || document.hidden || !quality.sample(ms,rtt,loss)) return
    weakLink.value = quality.weak
    clearTimeout(statsExpiry)
    statsExpiry = setTimeout(() => {
      weakLink.value = false
      videoRoundTrip.value = undefined
      nativeStats.value = undefined
    }, 12000)
    if (!adaptive.value || displayBusy.value || viewOnly.value || ms - lastChange < 10000) return
    if (quality.weak && videoRate.value === 60) {
      lastChange = ms
      void tune(30).then(ok => { if (ok) restoreRate = 60 })
    } else if (quality.stable && restoreRate && videoRate.value === 30) {
      lastChange = ms
      void tune(restoreRate).then(ok => { if (ok) restoreRate = undefined })
    }
  }
  const abort = new AbortController()
  mediaRun = abort
  const stillCurrent = () => current === task && session === sessionId && mediaRun === abort && !abort.signal.aborted && !disposed
  const bounds = (): CrossDeskViewport | undefined => {
    const rect = canvas.value?.getBoundingClientRect()
    const area = screen.value?.getBoundingClientRect()
    if (!rect || !area || rect.width <= 0 || rect.height <= 0) return undefined
    const left = Math.max(area.left, rect.left, 0)
    const top = Math.max(area.top, rect.top, 0)
    const width = Math.min(area.right, rect.right, window.innerWidth) - left
    const height = Math.min(area.bottom, rect.bottom, window.innerHeight) - top
    if (width <= 0 || height <= 0) return undefined
    if (zoomed.value) {
      return {left,top,width,height,crop:{left:(left-rect.left)/rect.width,top:(top-rect.top)/rect.height,
        width:width/rect.width,height:height/rect.height}}
    }
    return { left: rect.left, top: rect.top, width: rect.width, height: rect.height,
      clip: { left, top, width, height } }
  }
  await nextTick()
  if (!stillCurrent()) return
  let viewer: CrossDeskNativeViewer | undefined
  let observer: ResizeObserver | undefined
  let unsubscribe: (() => void) | undefined
  let leaseTimer: ReturnType<typeof setTimeout> | undefined
  let firstFrameTimer: ReturnType<typeof setTimeout> | undefined
  let firstViewportRetry: ReturnType<typeof setInterval> | undefined
  let leaseReadFailed = false
  let frameReq = 0
  let frame = false
  let everSubmitted = false
  let recoveringOriginal = false
  let resolvingOriginalLink = false
  let observingOldOriginal = false
  let deferredTypedTimeout: number | undefined
  let nativeCloseObserved = false
  let settleOriginalClose: ((done: boolean) => void) | undefined
  let input = false
  let closed = false
  const scopeToken = 'native:' + (++originalViewerGeneration)
  // 说明：(同一查看器恢复画面和控制后，才接回中断前正在使用的输入框)。
  let restoreEditor = false
  const updateInput = () => {
    // UI accessibility/gesture gate only. The native owner makes the actual
    // statement that this same paired generation grants control.
    const next = frame && input ? scopeToken : ''
    if (next !== mediaGeneration.value) {
      // 说明：(保留单指在本地的连续移动，取消未送达的点击、滚动和悬停)。
      cancelHold()
      if (frame && keepLocalIme.value && gesture?.fingers === 1 && touches.size === 1) {
        ++inputEpoch
        gesture.moved = true
        clearPendingMotion()
      } else resetFrameInput()
      clearKeyboardGeneration(frame && keepLocalIme.value, frame)
      mediaGeneration.value = next
      if (next) resumeTyping()
      if (next) applyPreference()
      if (next && restoreEditor) {
        restoreEditor = false
        void nextTick(() => {
          if (stillCurrent() && keepLocalIme.value && keyboardAllowed.value && !document.hidden &&
              document.activeElement === document.body) focusKeyboard()
        })
      }
    }
  }
  const updateViewport = () => {
    if (frameReq || !viewer || !stillCurrent()) return
    frameReq = window.requestAnimationFrame(() => {
      frameReq = 0
      updatePointer()
      const target = bounds()
      if (target && viewer && stillCurrent()) void viewer.viewport(target).catch(() => {})
    })
  }
  // 说明：(横竖屏切换时取消未结束的手势，用原来的归一化指针位置定位放大区域)。
  const orient = () => {
    resetFrameInput()
    void nextTick(() => {
      if (!stillCurrent()) return
      const area = screen.value
      if (area && zoomed.value) {
        area.scrollLeft = area.scrollWidth * cursor.value.x - area.clientWidth / 2
        area.scrollTop = area.scrollHeight * cursor.value.y - area.clientHeight / 2
      }
      updateViewport()
    })
  }
  const cleanup = () => {
    if (closed) return
    closed = true
    settleOriginalClose?.(false)
    unsubscribe?.()
    observer?.disconnect()
    clearTimeout(statsExpiry)
    if (viewerActivity === wakeViewer) viewerActivity = undefined
    window.removeEventListener('orientationchange', orient)
    clearTimeout(leaseTimer)
    clearTimeout(firstFrameTimer)
    clearInterval(firstViewportRetry)
    if (frameReq) window.cancelAnimationFrame(frameReq)
    window.removeEventListener('resize', updateViewport)
    window.visualViewport?.removeEventListener('resize', updateViewport)
    screen.value?.removeEventListener('scroll', updateViewport)
  }
  abort.signal.addEventListener('abort', cleanup, { once: true })
  const isActiveLease = (response: TransportHttpResponse) => {
    const state = json(response)
    return response.status === 200 && state.id === session && state.state === 'active' &&
      state.crossDeskParityVersion === 1
  }
  function pauseOriginalInput() {
    frame = input = false
    mediaDrawn.value = false
    mediaRecovery.value = 'reconnect'
    recoveryDetail.value = '正在检查电脑连接。'
    updateInput()
  }
  // 说明：(仅复查临时失败的只读请求，取消或更换设备后不能继续恢复)。
  function waitForRecheck() {
    return new Promise<void>(resolve => {
      const finish = () => {
        clearTimeout(delay)
        abort.signal.removeEventListener('abort', finish)
        resolve()
      }
      const delay = setTimeout(finish, 400)
      abort.signal.addEventListener('abort', finish, { once: true })
    })
  }
  function exactOldNativeClosed() {
    nativeCloseObserved = true
    settleOriginalClose?.(true)
  }
  function awaitOldNativeClose(until: number): Promise<boolean> {
    if (nativeCloseObserved) return Promise.resolve(true)
    if (!stillCurrent() || document.hidden || until <= performance.now()) return Promise.resolve(false)
    return new Promise<boolean>(resolve => {
      let timer: ReturnType<typeof setTimeout> | undefined
      const finish = (closed: boolean) => {
        clearTimeout(timer)
        if (settleOriginalClose === finish) settleOriginalClose = undefined
        resolve(closed && stillCurrent() && !document.hidden)
      }
      settleOriginalClose = finish
      timer = setTimeout(() => finish(false), Math.ceil(until - performance.now()))
    })
  }
  async function recoverOriginal(hardLinkEpoch?: number, originEpoch?: number) {
    if (!stillCurrent() || recoveringOriginal) return
    const transport = sessionTransport
    const basis = viewer
    const resumeNativeDesktop = props.resumeNativeDesktop
    if (hardLinkEpoch !== undefined && ((!strictStop && managedRegistrationVersion !== 1) || !basis || basis.linkEpoch !== hardLinkEpoch ||
        !Number.isSafeInteger(hardLinkEpoch) || hardLinkEpoch <= 0 || !resumeNativeDesktop)) {
      return disconnect('\u8fdc\u63a7\u672a\u80fd\u6062\u590d\uff0c\u8bf7\u91cd\u8bd5\u3002', undefined, 'remote_ended')
    }
    if (!everSubmitted || !transport || transport !== props.send || !props.paired ||
        props.nativeMedia?.peer !== peer || document.hidden ||
        (originalRecoveryUsed && !(originalStableSince > 0 && performance.now() - originalStableSince >= 30_000))) {
      return disconnect('\u539f\u751f\u8fdc\u63a7\u4f1a\u8bdd\u5df2\u7ed3\u675f\u3002')
    }
    recoveringOriginal = originalRecoveryUsed = true
    resolvingOriginalLink = false
    observingOldOriginal = Boolean(strictStop && originEpoch && basis?.linkEpoch === originEpoch)
    originalStableSince = 0
    clearTimeout(leaseTimer)
    pauseOriginalInput()
    const currentViewer = viewer
    try {
      // 说明：(换网后先恢复绑定到同一台电脑的通道，再检查旧会话。离线时等待系统恢复网络)。
      if (hardLinkEpoch !== undefined) {
        if (navigator.onLine === false) {
          recoveryDetail.value = '网络已断开，正在等待网络恢复。'
          await new Promise<void>(resolve => {
            const finish = () => {
              clearTimeout(timeout)
              window.removeEventListener('online',finish)
              abort.signal.removeEventListener('abort',finish)
              resolve()
            }
            const timeout = setTimeout(finish, 6000)
            abort.signal.addEventListener('abort',finish,{once:true})
            window.addEventListener('online',finish,{once:true})
          })
        }
        if (!stillCurrent()) return
        recoveryDetail.value = '正在通过当前网络重新连接电脑。'
        if (!await redialOnce(hardLinkEpoch)) {
          if (stillCurrent()) disconnect('远控未能恢复，请重试。', undefined, 'remote_ended')
          return
        }
      }
      // An SDK terminal callback is not permission. A current Core can check
      // and stop the exact old grant in the same request; old Core still needs
      // the active lease check before its legacy stop.
      if (!strictStop) {
        const readLease = () => call('/state', 'GET', undefined, session, '', transport, 2500).catch(() => undefined)
        let state = await readLease()
        if (!stillCurrent()) return
        if (!state || state.status >= 500) {
          await waitForRecheck()
          if (!stillCurrent()) return
          if (document.hidden || !props.paired || props.nativeMedia?.peer !== peer || props.send !== transport)
            return disconnect('远控连接已中断。')
          state = await readLease()
          if (!stillCurrent()) return
          if (!state || state.status >= 500) return disconnect('电脑暂时没有响应，请检查网络后重试。')
        }
        if (!isActiveLease(state)) {
          return disconnect('\u8fdc\u63a7\u6743\u9650\u5df2\u7ed3\u675f\u3002', undefined, 'remote_ended')
        }
      }
      if (!currentViewer || !props.paired || props.nativeMedia?.peer !== peer || props.send !== transport || document.hidden) {
        return disconnect('\u8fdc\u63a7\u8fde\u63a5\u5df2\u4e2d\u65ad\u3002')
      }
      const closed = hardLinkEpoch === undefined && !observingOldOriginal
        ? currentViewer.close().then(() => true, () => false) : Promise.resolve(true)
      async function redialOnce(previous: number) {
        // Never treat generic app 'connected' as a fresh authenticated desktop Client.
        // The ready native proof already represents the exact old close. Do not cancel it with viewer.close before consuming.
        // The adapter gives the exact native cause; the existing same-peer dial validates it again.
        if (!stillCurrent() || document.hidden || !resumeNativeDesktop) return false
        const nextEpoch = await resumeNativeDesktop(previous, abort.signal)
        return stillCurrent() && nextEpoch !== null && Number.isSafeInteger(nextEpoch) && nextEpoch > previous &&
          props.paired && props.nativeMedia?.peer === peer && props.send === transport && !document.hidden
      }
      const recoveryFailure = () => {
        if (stillCurrent()) disconnect('\u8fdc\u63a7\u672a\u80fd\u6062\u590d\uff0c\u8bf7\u91cd\u8bd5\u3002', undefined, 'remote_ended')
      }
      // This write also has to cross a freshly recovered control connection.
      // Use the normal stop RPC budget, not the legacy read-only state budget.
      // Neither the old input grant nor a missing or stale proof authorizes start.
      let pending: Promise<TransportHttpResponse | undefined> | undefined
      if (strictStop) {
        const stop = (timeLimitMs = remoteRpcMs) => {
          const stopSent = performance.now(), owner=originalField, traceClock=originalTraceStart
          ownedOriginalStamp('stop-wait-start', true, owner, traceClock)
          return call('/stop', 'POST', { crossDeskRecoveryStopVersion: 1 }, session, '', transport, timeLimitMs)
            .then(response => {
              ownedOriginalStamp('stop-wait-replied', true, owner, traceClock)
              return response
            }, () => {
              // No error-string authority. Time bounds only limit observation.
              ownedOriginalStamp(performance.now() - stopSent >= timeLimitMs ? 'stop-wait-deadline' : 'stop-wait-failed', true, owner, traceClock)
              return undefined
            })
        }
        if (observingOldOriginal && currentViewer.linkEpoch) {
          const oldEpoch = currentViewer.linkEpoch
          const observeUntil = performance.now() + 12_000
          // Withdraw through Core immediately, independently of the asynchronous exact native destroy.
          let result = await stop()
          if (!stillCurrent() || document.hidden) return
          if (result !== undefined && result.status !== 200) return recoveryFailure()
          if (!(await awaitOldNativeClose(observeUntil))) return recoveryFailure()
          // If the original returned an actual refusal, never retry it or reinterpret it.
          if (result === undefined) {
            const nativeState = await currentViewer.transportState?.().catch(() => 'unknown')
            if (!stillCurrent() || document.hidden) return
            const hasHardProof = deferredTypedTimeout === oldEpoch || nativeState === 'ready'
            const left = () => Math.floor(observeUntil - performance.now())
            if (hasHardProof && left() >= 1000) {
              if (!await redialOnce(oldEpoch)) return recoveryFailure()
            } else {
              if (nativeState !== 'observing' || left() < 1000 || !currentViewer.authenticatedControl) return recoveryFailure()
              const answered = await currentViewer.authenticatedControl(left())
              if (!stillCurrent() || document.hidden) return
              if (!answered) return recoveryFailure()
            }
            // One exact retry after authenticated control responded (or fresh authorized native dial).
            if (left() < 1000) return recoveryFailure()
            result = await stop(Math.min(remoteRpcMs, left()))
            if (!stillCurrent() || document.hidden) return
          }
          pending = Promise.resolve(result)
        } else {
          pending = stop()
        }
      }
      disconnect('', undefined, 'closed', pending)
      void start({ peer, session, transport, closed, strictStop })
    } catch {
      if (stillCurrent()) disconnect('\u8fdc\u63a7\u8fde\u63a5\u5df2\u4e2d\u65ad\u3002')
    }
  }
  async function maintainLease() {
    if (!stillCurrent() || recoveringOriginal) return
    const sent = performance.now()
    try {
      const response = await call('/state')
      if (!stillCurrent() || recoveringOriginal) return
      if (!isActiveLease(response)) {
        if (response.status >= 500) throw new Error('Remote state unavailable')
        return disconnect('\u8fdc\u63a7\u6743\u9650\u5df2\u7ed3\u675f\u3002', undefined, 'remote_ended')
      }
      readClipboardFlag(json(response))
      // 说明：(没有视频统计时复用现有状态请求估算响应时间，不额外轮询)。
      const now = performance.now()
      if (now - lastSample > 6000) {
        if (nativeClockOffset !== undefined) {
          nativeClockOffset = undefined
          quality = new LinkQuality()
        }
        videoRoundTrip.value = Math.round(now - sent)
        networkSample(now, videoRoundTrip.value, null)
      }
      if (leaseReadFailed) {
        leaseReadFailed = false
        ownedOriginalStamp('state-rpc-recovered', replacement)
      }
    } catch {
      if (!stillCurrent() || recoveringOriginal) return
      if (!leaseReadFailed) ownedOriginalStamp('state-rpc-failed', replacement)
      leaseReadFailed = true
      const basis = viewer
      if (basis?.linkEpoch && basis.transportState) {
        const cause = await basis.transportState().catch(() => 'unknown')
        if (!stillCurrent() || recoveringOriginal || viewer !== basis) return
        if (cause === 'ended') return disconnect('原生远控会话已结束。', undefined, 'remote_ended')
        if (cause === 'ready') return void recoverOriginal(basis.linkEpoch)
        if (cause === 'pending') {
          // Native has positively detected a dead transport. Allow its exact
          // close event to start recovery, while keeping the wait bounded.
          resolvingOriginalLink = true
          pauseOriginalInput()
          leaseTimer = setTimeout(() => {
            if (stillCurrent() && !recoveringOriginal && viewer === basis) {
              disconnect('远控未能恢复，请重试。', undefined, 'remote_ended')
            }
          }, 2500)
          return
        }
      }
      // 说明：(一次状态读取失败时等待下一次结果或明确的断开事件)。
    }
    if (stillCurrent() && !recoveringOriginal) leaseTimer = setTimeout(() => void maintainLease(), 3500)
  }
  try {
    // Keep the same existing Core session alive while the original WSS and
    // native SDL/Surface handshake is in progress.
    leaseTimer = setTimeout(() => void maintainLease(), 3500)
    const armFirstFrame = () => setTimeout(() => {
      if (!stillCurrent() || everSubmitted) return
      ownedOriginalStamp('first-frame-timeout', replacement)
      disconnect('未收到远控画面，请重试。')
    }, 45_000)
    firstFrameTimer = armFirstFrame()
    ownedOriginalStamp('native-open-start', replacement)
    const capturedField=originalField
    const diagnose=(stage:CrossDeskOpenDiagnostic)=>{ if(stillCurrent()) ownedOriginalStamp(stage,replacement) }
    const originalScope = {peer,session,managedRegistrationVersion}
    viewer = await port.open(originalScope,bounds,abort.signal,diagnose,row => {
      if (capturedField?.leaseTag) noteOriginalField(capturedField,row)
      if (row.kind !== 'media' || !stillCurrent() || !frame || recoveringOriginal) return
      const rtt = row.rttMs ?? row.reportRttMs
      if (rtt != null) videoRoundTrip.value = Math.round(rtt)
      if (row.fps != null && row.videoBps != null) nativeStats.value = { fps:row.fps, videoMbps:row.videoBps / 1e6 }
      const loss = row.lossPpm ?? row.totalLossPpm
      if (rtt != null || loss != null) {
        lastSample = performance.now()
        // 说明：(原生计时从连接开始，状态请求使用页面时钟，切换来源时对齐时间)。
        if (nativeClockOffset === undefined) {
          nativeClockOffset = lastSample - row.ms
          quality = new LinkQuality()
        }
        networkSample(row.ms + nativeClockOffset, rtt, loss)
      }
      observeActivity(row.ms,row.fps,row.videoBps)
    })
    if (!stillCurrent()) {
      void viewer.close().catch(() => {})
      return cleanup()
    }
    ownedOriginalStamp('native-open-return', replacement)
    if (viewer.linkEpoch && props.onNativeLinkBound && !props.onNativeLinkBound(viewer.linkEpoch)) {
      void viewer.close().catch(() => {})
      return disconnect('\u8fdc\u63a7\u672a\u80fd\u6062\u590d\uff0c\u8bf7\u91cd\u8bd5\u3002', undefined, 'remote_ended')
    }
    originalNative = viewer
    firstViewportRetry = setInterval(updateViewport, 750)
    const off = viewer.subscribe(event => {
      if (!stillCurrent()) return
      if (recoveringOriginal) {
        if (observingOldOriginal && event.kind === 'ended') {
          settleOriginalClose?.(false)
          return disconnect('\u8fdc\u63a7\u672a\u80fd\u6062\u590d\uff0c\u8bf7\u91cd\u8bd5\u3002', undefined, 'remote_ended')
        }
        if (observingOldOriginal && (event.kind === 'original-ended' || event.kind === 'transport-ended') &&
            event.linkEpoch === viewer?.linkEpoch) {
          if (event.kind === 'transport-ended') deferredTypedTimeout = event.linkEpoch
          exactOldNativeClosed()
        }
        return
      }
      if (resolvingOriginalLink && event.kind !== 'original-ending' && event.kind !== 'original-ended' && event.kind !== 'transport-ended') return
      if (event.kind === 'password-prompt' && !everSubmitted) {
        clearTimeout(firstFrameTimer)
        waitingForPassword.value = true
      } else if (event.kind === 'password-submitted' && waitingForPassword.value) {
        waitingForPassword.value = false
        firstFrameTimer = armFirstFrame()
      } else if (event.kind === 'password-cancelled' && !everSubmitted) {
        close()
      } else if (event.kind === 'password-rejected' && !everSubmitted) {
        disconnect(openFailures.password.hint, 'password')
      } else if (event.kind === 'connecting') {
        if (frame) restoreEditor = keepLocalIme.value && document.activeElement === keyboardEntry.value
        videoRate.value = undefined; videoRates.value = []; displayBusy.value = false
        input = false
        frame = false
        mediaDrawn.value = false
        originalStableSince = 0
        if (everSubmitted) {
          mediaRecovery.value = 'reconnect'
          recoveryDetail.value = '正在等待电脑恢复画面。'
        }
        updateInput()
      } else if (event.kind === 'original-rate') {
        if (event.rate === 0) { videoRate.value = undefined; videoRates.value = [] }
        else if (event.rate === 30 || event.rate === 60 || event.rate === 120 || event.rate === 144) {
          videoRate.value = event.rate; videoRates.value = [30, 60]
          applyPreference()
        }
      } else if (event.kind === 'frame-submitted') {
        if (!Number.isSafeInteger(event.width) || event.width < 1 || event.width > 16384 ||
            !Number.isSafeInteger(event.height) || event.height < 1 || event.height > 16384) return
        frameAspect.value = event.width / event.height
        dimensions.value = event.width + ' \u00d7 ' + event.height
        if (!frame) originalStableSince = performance.now()
        if (!everSubmitted) {
          waitingForPassword.value = false
          clearTimeout(firstFrameTimer)
          clearInterval(firstViewportRetry)
          ownedOriginalStamp('native-first-submit', replacement)
        }
        frame = everSubmitted = true
        mediaDrawn.value = true
        mediaRecovery.value = null
        recoveryDetail.value = ''
        updateInput()
        void nextTick(updateViewport)
      } else if (event.kind === 'ready-for-native-input') {
        input = true
        updateInput()
      } else if (event.kind === 'input-revoked') {
        input = false
        updateInput()
      } else if (event.kind === 'original-ending' || event.kind === 'original-ended') {
        if (event.kind === 'original-ended') exactOldNativeClosed()
        ownedOriginalStamp('native-ended', replacement)
        void recoverOriginal(undefined, event.linkEpoch)
      } else if (event.kind === 'transport-ended') {
        ownedOriginalStamp('native-ended', replacement)
        void recoverOriginal(event.linkEpoch)
      } else if (event.kind === 'ended') {
        ownedOriginalStamp('native-ended', replacement)
        void recoverOriginal()
      }
    })
    if (closed) return off()
    unsubscribe = off
    observer = new ResizeObserver(updateViewport)
    if (screen.value) observer.observe(screen.value)
    if (canvas.value) observer.observe(canvas.value)
    window.addEventListener('resize', updateViewport)
    window.addEventListener('orientationchange', orient)
    window.visualViewport?.addEventListener('resize', updateViewport)
    screen.value?.addEventListener('scroll', updateViewport, { passive: true })
    updateViewport()
  } catch {
    if (stillCurrent()) {
      ownedOriginalStamp('native-open-failed', replacement)
      disconnect('\u65e0\u6cd5\u6253\u5f00\u539f\u751f\u8fdc\u63a7\u3002')
    } else cleanup()
  }
}

async function lowerRemoteVideoLoad(pressure: VideoPressure, stillCurrent: () => boolean, addedReceiveLagMs: number) {
  const now = performance.now()
  if (!stillCurrent() || displayBusy.value || mediaRecovering.value || videoAdjustmentInFlight || now < nextVideoAdjustment) return
  nextVideoAdjustment = now + 3000
  // Some established hosts report the active bitrate on the display query.
  if (pressure === 'receive' && videoBitrateTarget.value === undefined) await command('displays')
  if (!stillCurrent() || displayBusy.value || mediaRecovering.value || videoAdjustmentInFlight) return
  const profile = lowerVideoProfile(pressure, videoRate.value, videoRates.value, videoBitrateTarget.value,
    liveVideoRecovery ? addedReceiveLagMs : 0)
  if (!profile) return
  if (!liveVideoRecovery) {
    const trace = viewerTrace
    const stream = traceStream
    const sent = performance.now()
    trace?.note('adapt-request', { stream, code: videoTraceCode.fallback, value: profile.fps, aux: profile.bitrate ?? 0 })
    await applyDisplay(monitor.value, preset.value, profile.fps, profile.bitrate)
    if (trace && trace === viewerTrace) trace.note('adapt-result', { stream, code: videoTraceCode.fallback, ms: performance.now() - sent })
    return
  }
  await applyVideoRate(profile.fps, profile.bitrate, stillCurrent)
}

async function applyVideoRate(fps: number | undefined, bitrate: number | null | undefined,
  stillCurrent: () => boolean, userRequested = false) {
  if (videoAdjustmentInFlight) {
    if (userRequested) feedback.value = '正在调整视频设置，请稍后再试。'
    return
  }
  // A rate change does not change geometry or authorization. Keep the stream
  // and its input proof; no display-change indicator or teardown.
  videoAdjustmentInFlight = true
  const trace = viewerTrace
  const stream = traceStream
  const sent = performance.now()
  trace?.note('adapt-request', { stream, code: userRequested ? videoTraceCode.manual : videoTraceCode.start,
    value: fps, aux: bitrate ?? 0 })
  try {
    const response = await call('/click', 'POST', { op: 'video-adapt', fps,
      ...(bitrate === undefined ? {} : { targetBitrateBps: bitrate }) })
    const reply = json(response)
    if (trace && trace === viewerTrace) trace.note('adapt-result', { stream,
      code: response.status === 200 && reply.ok === true ? videoTraceCode.ok : videoTraceCode.rejected,
      ms: performance.now() - sent, value: response.status,
      aux: stillCurrent() && !displayBusy.value && !mediaRecovering.value ? 1 : 0 })
    if (!stillCurrent() || displayBusy.value || mediaRecovering.value) return
    if (response.status !== 200 || reply.ok !== true) {
      if (userRequested) feedback.value = typeof reply.detail === 'string' ? reply.detail : '未能调整视频设置。'
      return
    }
    if (userRequested) feedback.value = ''
    if (typeof reply.fps === 'number' && videoRates.value.includes(reply.fps)) videoRate.value = reply.fps
    const confirmedBitrate = reply.targetBitrateOverrideBps
    if (confirmedBitrate === null || (typeof confirmedBitrate === 'number' && Number.isSafeInteger(confirmedBitrate))) {
      videoBitrateOverride.value = confirmedBitrate
      // On an automatic reset, the next pressure event may query the host's
      // effective target; the display setting itself is already confirmed.
      videoBitrateTarget.value = confirmedBitrate ?? undefined
    }
  } catch {
    if (trace && trace === viewerTrace) trace.note('adapt-result', { stream,
      code: rpcFailureCode(sent), ms: performance.now() - sent })
    if (userRequested && stillCurrent()) feedback.value = '未能调整视频设置。'
  } finally {
    videoAdjustmentInFlight = false
  }
}
async function startMedia(current: number, media: NonNullable<typeof props.nativeMedia>, displayId?: number) {
  const session = sessionId
  const local = new AbortController()
  const ownsDisplayChange = () => displayId !== undefined && displayChange.value?.id === displayId
  retireMedia(ownsDisplayChange())
  mediaRun = local
  const stillCurrent = () => current === task && sessionId === session
    && mediaRun === local && !local.signal.aborted && !disposed
  let onceReady = false
  let freshnessRecoveryUsed = false
  let ordinal = 0
  const delays = [350, 800, 1600, 3000]
  function pause(ms: number) {
    return new Promise<void>(resolve => {
      let wait: ReturnType<typeof setTimeout>
      const done = () => {
        clearTimeout(wait)
        local.signal.removeEventListener('abort', done)
        resolve()
      }
      wait = setTimeout(done, ms)
      local.signal.addEventListener('abort', done, { once: true })
      if (local.signal.aborted) done()
    })
  }
  await nextTick()
  let retry = 0
  let inPlaceFallbackUsed = false
  let skipNextRetryPause = false
  while (stillCurrent()) {
    if (retry > 0) {
      viewerTrace?.note('recovery-wait', { stream: traceStream, ms: skipNextRetryPause ? 0 : delays[retry - 1],
        code: skipNextRetryPause ? videoTraceCode.fallback : videoTraceCode.reconnect, value: retry })
      if (!skipNextRetryPause) await pause(delays[retry - 1])
      skipNextRetryPause = false
      if (!stillCurrent()) return
      // 说明：(只凭主机明确返回的会话结束状态离开)。
      const stateStarted = performance.now()
      try {
        const response = await call('/state')
        if (!stillCurrent()) return
        if (response.status !== 200) {
          viewerTrace?.note('recovery-state', { stream: traceStream, code: videoTraceCode.rejected,
            value: response.status, ms: performance.now() - stateStarted })
          viewerRecoveryState(response.status)
          retry = Math.min(retry + 1, delays.length)
          continue
        }
        const state = json(response)
        viewerTrace?.note('recovery-state', { stream: traceStream, value: response.status,
          code: state.state === 'ended' ? videoTraceCode.remoteEnded : state.id !== session ? videoTraceCode.stateMismatch
            : state.state !== 'active' ? videoTraceCode.statePending : state.mediaMode !== 'h264-v2'
              ? videoTraceCode.stateMediaMismatch : videoTraceCode.ok, ms: performance.now() - stateStarted })
        viewerRecoveryState(200, state, session)
        if (state.state === 'ended' || (typeof state.id === 'string' && state.id !== session)) {
          return disconnect('本次远控授权已结束，请重新连接。', undefined, 'remote_ended')
        }
        if (state.state !== 'active' || state.id !== session || state.mediaMode !== 'h264-v2') {
          retry = Math.min(retry + 1, delays.length)
          continue
        }
      } catch {
        if (!stillCurrent()) return
        viewerTrace?.note('recovery-state', { stream: traceStream, code: rpcFailureCode(stateStarted),
          ms: performance.now() - stateStarted })
        viewerRecoveryState(undefined)
        retry = Math.min(retry + 1, delays.length)
        continue
      }
    }
    const attempt = ++ordinal
    const trace = viewerTrace
    const stream = trace ? ++traceStream : 0
    if (trace) {
      openTraceStream = stream
      viewerDiagnostics?.beginStream(stream)
    }
    const observeTrace: VideoTrace | undefined = trace && ((kind, detail) => {
      if (trace !== viewerTrace || openTraceStream !== stream) return
      trace.note(kind, { stream, ...detail })
      if (kind === 'stream-close' || (kind === 'stream-open' && detail?.code !== videoTraceCode.start
          && detail?.code !== videoTraceCode.ok)) openTraceStream = 0
    })
    const collector = viewerFrameTrace
    const frameStages: FrameStageObserver | undefined = collector && {
      frame(generation, stage, seq, at, bytes, flags) { collector.frame(generation, stream, stage, seq, at, bytes, flags) },
      handleOpened(port, handle) {
        if (!port.traceConfigure || !port.traceDrain) return
        const reader: NativeFrameReader = { collector, port, handle, stream, busy: false }
        nativeFrameReader = reader
        void port.traceConfigure(handle, true).catch(() => {
          if (nativeFrameReader === reader) nativeFrameReader = undefined
        })
      },
      handleClosing(_port, handle) {
        const reader = nativeFrameReader
        if (reader?.handle === handle) {
          drainNativeFrameReader(reader)
          if (nativeFrameReader === reader) nativeFrameReader = undefined
        }
        collector.endStream(stream)
      },
    }
    let paintWidth = 0, paintHeight = 0
    let healthySince = 0
    let freshnessInterrupted = false
    const sameAttempt = () => ordinal === attempt && stillCurrent()
    // Per physical stream, not per component or reconnect session. Do not
    // hold more than the latest unsent sample or reuse it across a new open.
    let sampleToSend: VideoDeliverySample | undefined
    let deliveryInFlight = false
    let deliverySentAt = -Infinity
    let deliveryProofPtsUs: number | undefined
    function sendLatestDelivery() {
      const sample = sampleToSend
      if (!sample || !sameAttempt() || !videoDeliveryFeedback || status.value !== 'active'
          || mediaRecovering.value || !mediaGeneration.value || deliveryInFlight) return
      const now = performance.now()
      if (!deliveryMaySend(sample, now, deliveryProofPtsUs)) {
        sampleToSend = undefined
        return
      }
      if (now - deliverySentAt < DELIVERY_WINDOW_MS) return
      sampleToSend = undefined
      deliveryInFlight = true
      deliverySentAt = now
      const proof = mediaGeneration.value
      // Existing generation-protected media RPC. Feedback-only never updates
      // UI quality settings or waits in the user control path.
      void call('/click', 'POST', { op: 'video-adapt', delivery: sample.feedback }, session, proof)
        .catch(() => {}).finally(() => {
          deliveryInFlight = false
          sendLatestDelivery()
        })
    }
    try {
      await playNativeVideo(toRaw(media.port), { peer: media.peer, session }, local.signal, frame => {
        if (!sameAttempt() || !canvas.value) return false
        const target = canvas.value
        const width = frame.displayWidth
        const height = frame.displayHeight
        if (!width || !height) return false
        if (target.width !== width || target.height !== height) {
          target.width = width
          target.height = height
          frameAspect.value = width / height
          dimensions.value = width + ' × ' + height
        }
        const ctx = target.getContext('2d', { alpha: false })
        if (!ctx) return false
        ctx.drawImage(frame, 0, 0, width, height)
        if (collector && trace && (width !== paintWidth || height !== paintHeight)) {
          paintWidth = width; paintHeight = height
          trace.note('render-size', { stream, value: width, aux: height })
        }
        if (nativeCounts) nativeCounts.frames++
        if (!mediaDrawn.value) void nextTick(updatePointer)
        mediaDrawn.value = true
        return true
      }, (controlProof, proofPtsUs) => {
        if (sameAttempt()) {
          deliveryProofPtsUs = proofPtsUs
          healthySince = performance.now()
          const firstReady = !onceReady
          onceReady = true
          mediaGeneration.value = controlProof
          if (firstReady) {
            const deviceType = /Android|iPhone|iPad|Mobile/i.test(navigator.userAgent) ? 'phone' : 'computer'
            void call('/click', 'POST', { op: 'control-source', deviceType }).catch(() => {})
          }
          // An RPC reply or a stale decoder callback is not confirmation of a new visible view.
          if (ownsDisplayChange()) {
            if (displayChange.value?.unconfirmed) feedback.value = displayUnconfirmed
            displayChange.value = undefined
          }
          if (panel.value === 'safety') void refreshClipboardFlag()
          mediaRecovery.value = null
          traceInput(true, videoTraceCode.proof)
          traceNotice(videoTraceCode.ready)
          // Register the trace promptly even for a short session. This is one
          // proven visible frame, not a polling or per-frame upload.
          if (firstReady && trace === viewerTrace) void trace?.flush()
          sendLatestDelivery()
          void nextTick(updatePointer)
        }
      }, bytes => {
        if (nativeCounts && sameAttempt()) nativeCounts.bytes += bytes
      }, viewerDiagnostics?.observe, elapsed => {
        if (sameAttempt()) videoRoundTrip.value = elapsed
      }, () => {
        // Give the queue one chance to clear. If frames remain usable but late,
        // keep showing them instead of repeatedly freezing an active session.
        if (freshnessRecoveryUsed) return false
        freshnessRecoveryUsed = true
        return true
      }, (pressure, addedReceiveLagMs) => {
        void lowerRemoteVideoLoad(pressure, sameAttempt, addedReceiveLagMs)
      }, liveVideoRecovery ? async () => {
        if (!sameAttempt() || !mediaGeneration.value || mediaRecovering.value) return false
        // Retain the old proof only in the refresh request. All UI input
        // paths stay locked, and delayed input with the old proof is rejected
        // by the host even after the refreshed picture is acknowledged.
        const oldProof = mediaGeneration.value
        mediaGeneration.value = ''
        deliveryProofPtsUs = undefined
        mediaRecovery.value = 'repair'
        traceInput(false, videoTraceCode.repair)
        traceNotice(videoTraceCode.repair)
        clearClipboardGeneration()
        clearKeyboardGeneration()
        resetFrameInput()
        const sent = performance.now()
        trace?.note('refresh-request', { stream, code: videoTraceCode.start })
        try {
          const reply = await call('/click', 'POST', { op: 'video-refresh' }, session, oldProof)
          const accepted = reply.status === 200 && json(reply).ok === true
          if (trace && trace === viewerTrace) trace.note('refresh-result', { stream,
            code: accepted ? videoTraceCode.ok : videoTraceCode.rejected, value: reply.status, ms: performance.now() - sent,
            aux: sameAttempt() ? 1 : 0 })
          if (!sameAttempt()) return false
          if (reply.status === 401 || reply.status === 403) return 'revoked'
          if (reply.status === 409 || reply.status === 422) return false
          if (reply.status !== 200) throw new Error('Refresh transport did not confirm the request')
          return accepted
        } catch (cause) {
          if (trace && trace === viewerTrace) trace.note('refresh-result', { stream, code: rpcFailureCode(sent),
            ms: performance.now() - sent })
          throw cause
        }
      } : undefined, observeTrace, () => terminalMedia?.owner === local ? terminalMedia.pending : undefined, frameStages,
      videoDeliveryFeedback ? sample => {
        if (!sameAttempt()) return
        sampleToSend = sample
        sendLatestDelivery()
      } : undefined)
    } catch (error) {
      if (!stillCurrent()) return
      freshnessInterrupted = error instanceof NativeVideoFreshnessStall
      if (error instanceof NativeVideoFreshnessStall && error.waitedForInPlace && !inPlaceFallbackUsed) {
        // A failed, bounded in-place attempt already consumed the first
        // recovery wait. Query the active grant but don't wait twice for it.
        inPlaceFallbackUsed = true
        skipNextRetryPause = true
      }
    }
    ++ordinal
    if (!stillCurrent()) return
    if (!freshnessInterrupted && healthySince > 0 && performance.now() - healthySince >= 3000) retry = 0
    retry = Math.min(retry + 1, delays.length)
    // Retrying never creates a new grant or changes the paired device. The
    // keyboard remains disconnected until a fresh paint is confirmed.
    mediaGeneration.value = ''
    videoRoundTrip.value = undefined
    clearClipboardGeneration()
    clearKeyboardGeneration()
    if (!onceReady && !ownsDisplayChange()) mediaDrawn.value = false
    // Keep the existing canvas while the same grant reconnects. No input may
    // target that frozen picture; availability follows the new paint receipt.
    mediaRecovery.value = 'reconnect'
    traceInput(false, freshnessInterrupted ? videoTraceCode.stale : videoTraceCode.reconnect)
    traceNotice(videoTraceCode.reconnect)
    resetFrameInput()
  }
}

async function poll(current: number) {
  try {
    if (status.value === 'pending') {
      const response = await call('/state')
      const result = json(response)
      if (current !== task || disposed) return
      if (sessionMedia && (response.status !== 200 || result.id !== sessionId)) {
        return disconnect('本次远控授权已结束，请重新连接。')
      }
      if (result.state === 'active') status.value = 'active'
      else if (result.state !== 'pending') return disconnect('请求未获确认或已过期。')
      if (status.value === 'pending') return later(current, 950)
    }
    if (sessionMedia) return await startMedia(current, sessionMedia)
    const sentAt = performance.now()
    const frame = await call('/frame')
    if (current !== task || disposed) return
    if (frame.status === 429) return later(current, 400)
    if (frame.status !== 200) return disconnect('远控已结束，或电脑桌面不可用。')
    const old = frameUrl.value
    frameUrl.value = URL.createObjectURL(new Blob([new Uint8Array(frame.body).buffer], { type: 'image/jpeg' }))
    if (old) URL.revokeObjectURL(old)
    const t = performance.now()
    sampled.push({ t, bytes: frame.body.byteLength })
    sampled = sampled.filter((item) => t - item.t <= 3000)
    const period = Math.max(1, t - (sampled[0]?.t ?? t))
    const rawServerTiming = Object.entries(frame.headers).find(([name]) => name.toLowerCase() === 'server-timing')?.[1]
    const serverTiming = typeof rawServerTiming === 'string' ? rawServerTiming : ''
    const captureMs = /(?:^|,\s*)capture;dur=(\d+(?:\.\d+)?)(?=,|$)/.exec(serverTiming)?.[1]
    const encodeMs = /(?:^|,\s*)encode;dur=(\d+(?:\.\d+)?)(?=,|$)/.exec(serverTiming)?.[1]
    stats.value = {
      fps: sampled.length > 1 ? (sampled.length - 1) * 1000 / period : 0,
      kbps: sampled.length > 1 ? sampled.slice(1).reduce((bytes, item) => bytes + item.bytes, 0) * 8 / period : 0,
      ms: Math.round(t - sentAt), seconds: Math.floor((t - connectedAt) / 1000),
      hostCaptureMs: captureMs === undefined ? null : Math.round(Number(captureMs)),
      hostEncodeMs: encodeMs === undefined ? null : Math.round(Number(encodeMs)),
    }
    later(current, Math.max(0, Math.round(1000 / pace.value - (t - sentAt))))
  } catch {
    if (current === task) disconnect('与电脑的连接断开了，请重试。')
  }
}
async function point(event: MouseEvent) {
  if (!canInput() || clicking || enhanced.value) return
  const image = event.currentTarget as HTMLImageElement
  const target = photoPoint(event.clientX, event.clientY)
  if (!image.complete || !target) return
  const { x, y } = target
  cursor.value = { x, y }
  clicking = true
  try {
    const response = await call('/click', 'POST', { x, y })
    if (response.status !== 200 && status.value === 'active') disconnect('本次远控已中断。')
  } catch {
    if (status.value === 'active') disconnect('和电脑的连接断开了。')
  } finally { clicking = false }
}
watch(() => props.nativeMedia?.peer, (next, previous) => {
  if (next !== previous && (sessionId || sessionTransport)) disconnect('设备已切换，请重新连接。')
  const settings = loadViewerPreferences(next)
  pointerMode.value = settings.mode
  mouseSensitivity.value = settings.sensitivity
  dockSide.value = settings.side
  smartMouse.value = settings.smart
  showMouse.value = settings.mouse
  showStats.value = settings.stats
  full.value = settings.full
  preferredRate.value = settings.rate
  adaptive.value = settings.adaptive
}, { flush: 'sync' })

function persistTraceOnPageHide(event: PageTransitionEvent) {
  if (!event.persisted && originalField?.leaseTag && sessionId) disconnect()
  const trace = viewerTrace
  if (!trace) return
  viewerDiagnostics?.report(undefined, videoRoundTrip.value)
  if (event.persisted) {
    trace.saveLocal() // The same page and grant may return; do not end or send.
    return
  }
  clearInterval(diagnosticsTimer)
  closeTraceStream(videoTraceCode.closed)
  traceInput(false, videoTraceCode.closed)
  traceNotice(videoTraceCode.hidden)
  trace.note('session-close', { stream: traceStream, code: videoTraceCode.closed })
  viewerTrace = undefined
  trace.setSender(null)
  trace.close()
}

onMounted(() => {
  window.visualViewport?.addEventListener('resize', measureKeyboard)
  window.visualViewport?.addEventListener('scroll', measureKeyboard)
  window.addEventListener('pagehide', persistTraceOnPageHide)
  window.addEventListener('sunday:back', onBack)
  window.addEventListener('gamepadconnected', refreshGamepads)
  window.addEventListener('gamepaddisconnected', refreshGamepads)
  backButton.value?.focus({ preventScroll: true })
  void start()
})
onBeforeUnmount(() => {
  cancelHold()
  settlePrediction()
  window.visualViewport?.removeEventListener('resize', measureKeyboard)
  window.visualViewport?.removeEventListener('scroll', measureKeyboard)
  disposed = true
  disconnect()
  window.removeEventListener('pagehide', persistTraceOnPageHide)
  window.removeEventListener('sunday:back', onBack)
  window.removeEventListener('gamepadconnected', refreshGamepads)
  window.removeEventListener('gamepaddisconnected', refreshGamepads)
})
</script>

<template>
  <Teleport to="body" :disabled="!originalNativeSelected">
  <!-- 说明：(画面优先，控制固定在安全区内，缩放和平移不遮盖桌面)。 -->
  <section class="sunday-remote-desktop" :style="{ '--viewer-visual-inset': visualInset + 'px' }" :class="{ 'remote-with-keyboard': panel === 'keyboard', 'remote-bars-visible': toolbarVisible, 'remote-immersive': full, 'remote-original-native': originalNativeSelected, 'remote-original-frame': originalNativeSelected && hasPicture, 'remote-frozen': frozen }" role="dialog" aria-modal="true" aria-label="远程桌面" :inert="filesOpen || confirmExit || undefined"
    @pointerdown.capture="detectMouse" @keydown.capture="detectKeyboard" @keydown.esc="onBack" @keydown="screenKey">
    <header v-if="toolbarVisible || !hasPicture" class="remote-toolbar">
      <button ref="backButton" class="remote-action remote-back" type="button" aria-label="退出远程桌面" @click="requestExit">
        <ArrowLeft :size="20" aria-hidden="true" />
      </button>
      <h2>远程桌面</h2>
      <span v-if="hasPicture && displayStatus" class="remote-enabling" role="status">{{ displayStatus }}</span>
      <span v-else-if="hasPicture && (!nativeMedia || mediaGeneration) && !mediaRecovering" class="remote-live"><i aria-hidden="true" />已连接</span>
      <span v-else-if="nativeMedia && hasPicture && !mediaRecovering && (!originalNativeSelected || controlNotice)" class="remote-enabling" role="status">{{ controlNotice || '正在启用控制' }}</span>
      <span v-else-if="hasPicture && mediaRecovering" class="remote-toolbar__recovery remote-video-recovering" role="status">{{ mediaRecoveryLabel }}</span>
    </header>
    <div v-if="hasPicture || (nativeMedia && status === 'active')" v-show="hasPicture || originalNativeSelected" ref="screen" class="remote-screen" :inert="frozen || undefined" :aria-busy="mediaRecovering || Boolean(displayStatus)" :style="{ '--frame-aspect': frameAspect, '--frame-zoom': viewportScale }"
      :class="{ 'remote-screen--zoomed': zoomed, 'remote-screen--native': nativeMedia, 'remote-screen--positioning': nativeMedia || ((trackpadMode || (explicitPointer && !zoomed)) && !viewOnly) }"
      @wheel="wheel" @scroll.passive="updatePointer" @pointerdown="onPointerStart" @pointermove="onPointerMove"
      @pointerup="onPointerEnd" @pointercancel="onPointerCancel" @lostpointercapture="onPointerCancel">
      <canvas v-if="nativeMedia" ref="canvas" aria-label="电脑桌面画面" data-remote-desktop-video tabindex="0" @contextmenu.prevent="rightClick" />
      <img v-else ref="picture" :src="frameUrl" alt="电脑桌面画面" data-remote-desktop-frame :draggable="false" tabindex="0" @load="onImageLoad" @click="point" @contextmenu.prevent="rightClick">
      <MousePointer2 v-if="enhanced && !viewOnly && cursorPos" class="remote-pointer" :class="{ 'remote-dragging': dragStart }" :size="20" aria-hidden="true" :style="{ left: cursorPos.x + 'px', top: cursorPos.y + 'px' }" />
      <CoreMessageSurface v-if="showStats" shape="capsule" class="remote-stats-shell remote-message-glass">
        <output class="remote-stats" :class="{ 'remote-stats--native': nativeMedia }" aria-label="连接性能" :aria-live="nativeMedia ? 'off' : undefined">
          <RemoteNetworkStats :fps="nativeMedia ? nativeStats?.fps : stats.fps"
            :latency-ms="nativeMedia ? videoRoundTrip : stats.ms" :mbps="nativeMedia ? nativeStats?.videoMbps : stats.kbps / 1000"
            :latency-label="originalNativeSelected ? '连接往返延迟' : nativeMedia ? undefined : '整帧请求耗时'" />
        </output>
      </CoreMessageSurface>
    </div>
    <p v-if="!toolbarVisible && hasPicture && (displayStatus || mediaRecovering || controlNotice)" role="status" class="remote-recovery-badge"
      :class="{ 'remote-video-recovering': !displayStatus }">{{ displayStatus || (mediaRecovering ? mediaRecoveryLabel : controlNotice) }}</p>
    <p v-if="hasPicture && weakLink && !controlNotice && !displayStatus && !mediaRecovering && !panel"
      class="remote-recovery-badge remote-weak-link" role="status">网络波动</p>
    <div v-if="!hasPicture" class="remote-info">
      <template v-if="!paired">
        <div class="remote-info__icon"><PlugZap :size="27" :stroke-width="1.6" aria-hidden="true" /></div>
        <h3>先连接电脑</h3><p role="status">从「设备连接」选择已配对的电脑，再打开远程桌面。</p>
        <button class="remote-action remote-retry" type="button" @click="close">返回聊天</button>
      </template>
      <RemoteConnectionProgress v-else
        :title="status === 'error' ? (openFailure ? openFailures[openFailure].title : hasOpenedPicture ? '未能恢复连接' : '未能连接电脑') : startupTitle"
        :cancel-label="startupStage === 'reconnecting' ? '取消重连' : undefined"
        :class="{ 'remote-resuming': startupStage === 'reconnecting' }"
        :detail="status === 'error' ? message : startupDetail"
        :failed="status === 'error'" :retry="!openFailure || openFailures[openFailure].retry"
        @cancel="close" @retry="retry"
      />
    </div>
    <RemoteSessionControls v-if="(hasPicture || (nativeMedia && status === 'active' && !mediaRecovering)) && panel && panel !== 'keyboard'"
      v-model:panel="panel" v-model:view-only="viewOnly" v-model:pointer-mode="pointerMode" :safety="safetySettings" @update:safety="updateSafety"
      :host-actions-disabled="hostActionsDisabled || hostActionBusy" @system-action="runSystemAction"
      v-model:show-mouse="showMouse" v-model:smart-mouse="smartMouse" v-model:show-stats="showStats"
      v-model:full="full" v-model:pace="pace" v-model:adaptive="adaptive"
      :dock-side="full ? dockSide : undefined"
      v-model:mouse-sensitivity="mouseSensitivity" v-model:microphone="microphone" :peripheral-devices="peripheralDevices"
      :enhanced="enhanced" :zoomed="zoomed" :feedback="feedback" :preset="preset" :monitor="monitor" :displays="displays"
      :native-media="Boolean(nativeMedia) || originalNativeSelected" :original-native="originalNativeSelected" :video-rate="videoRate" :video-rates="videoRates" :display-busy="displayBusy || (originalNativeSelected && (viewOnly || !mediaGeneration))"
      :video-bitrate-override="videoBitrateOverride" :video-bitrate-target="videoBitrateTarget"
      v-model:clipboard-draft="clipboardDraft"
      :clipboard-offered="clipboardOffered" :clipboard-ready="clipboardAllowed && Boolean(mediaGeneration) && !viewOnly"
      :clipboard-busy="clipboardBusy" :clipboard-manual="clipboardManual" :clipboard-hint="clipboardHint"
      :dimensions="displayChange?.previousDimensions ?? dimensions" :stats="stats"
      :native-stats="nativeStats" :video-round-trip="videoRoundTrip" @clipboard="useClipboard"
      @zoom="toggleZoom" @close="requestExit" @display="applyDisplay" @command="command" @navigate="openPanel" @files="openFiles" />
    <p v-if="hasPicture && feedback && !panel" class="remote-feedback" role="alert">{{ feedback }}</p>
    <div v-if="hasPicture" class="remote-input-chrome" :class="{ 'remote-input-chrome--keyboard': mouseWithKeyboard }">
      <input ref="keyboardEntry" id="remote-keyboard-text" class="remote-keyboard__ime" tabindex="-1" :aria-hidden="panel !== 'keyboard' || keyboardMode !== 'ime' ? 'true' : undefined" aria-label="输入到电脑" enterkeyhint="enter" maxlength="1024" :disabled="!keyboardAllowed && !keepLocalIme"
        @compositionstart="composing = true" @compositionend="finishComposition" @blur="composing = false; holdForReview()" @input="consumeIme($event as InputEvent)" @keydown.stop="keyboardKeydown">
      <!-- 说明：(同一外壳、选中态和触控尺度。输入节点不随面板或鼠标显隐重建)。 -->
      <CoreMessageSurface :hidden="panel !== 'keyboard'" shape="capsule" class="remote-keyboard remote-message-glass remote-control-rail" role="region" aria-label="远程键盘">
        <div class="remote-keyboard__tabs" aria-label="键盘类型">
          <button v-for="[mode, label] in keyboardTabs" :key="mode" type="button" :aria-pressed="keyboardMode === mode"
            :aria-label="mode === 'ime' ? '打开本机键盘，输入到电脑' : label"
            :aria-controls="mode === 'ime' ? 'remote-keyboard-text' : undefined"
            @pointerdown.prevent @click="setKeyboardMode(mode)">
            <span v-if="mode === 'shortcuts'">{{ label }}</span>
            <span v-else>{{ label.slice(0, 2) }}<span class="remote-keyboard__suffix">{{ label.slice(2) }}</span></span>
          </button>
          <button type="button" aria-label="收起键盘" @click="openPanel('keyboard')"><ChevronDown :size="17" aria-hidden="true" /></button>
        </div>
        <p v-if="feedback" role="alert">{{ feedback }}</p>
        <form v-if="keyboardDraft" class="remote-keyboard__form" @submit.prevent="sendKeyboardDraft">
          <span role="status">{{ keyboardBusy ? '正在发送' : deliveryUncertain ? '送达待确认' : '文字未送达' }} · {{ draftLength }} 字</span>
          <button type="submit" :disabled="!keyboardAllowed || keyboardBusy || composing" @pointerdown.prevent>{{ keyboardBusy ? '发送中' : draftLength > 1024 ? '发送前 1024 字' : deliveryUncertain ? '重发' : '发送' }}</button>
          <button type="button" :disabled="keyboardBusy" @pointerdown.prevent @click="keyboardDraft = ''">丢弃</button>
        </form>
        <div v-if="keyboardMode === 'shortcuts'" class="remote-keyboard__extras" aria-label="组合键">
          <button v-for="[label, keys] in extraKeys.filter(([, keys]) => keys.length > 1)" :key="label" type="button" :disabled="!keyboardAllowed" @click="pressRemoteKey(keys)">{{ label }}</button>
        </div>
        <div v-if="keyboardMode === 'computer'" class="remote-keyboard__extras" aria-label="电脑按键">
          <button v-for="[label, key] in commonKeys" :key="key" type="button" :disabled="!keyboardAllowed" @click="pressRemoteKey([key])">{{ label === 'Backspace' ? '退格' : '回车' }}</button>
          <button v-for="[label, keys] in extraKeys.filter(([, keys]) => keys.length === 1)" :key="label" type="button" :disabled="!keyboardAllowed" @click="pressRemoteKey(keys)">{{ label }}</button>
        </div>
      </CoreMessageSurface>
      <CoreMessageSurface v-if="mouseWithKeyboard || (enhanced && !viewOnly && (showMouse || explicitPointer) && (toolbarVisible || dockOpen) && !panel)"
        shape="capsule" class="remote-mouse remote-message-glass remote-control-rail" role="group" aria-label="鼠标按键">
        <button class="remote-action" type="button" :disabled="!canInput()" @pointerdown="preserveImeFocus" @click="clickAtCursor('left')">左键</button>
        <button class="remote-action" type="button" :disabled="!canInput()" @pointerdown="preserveImeFocus" @click="clickAtCursor('right')">右键</button>
      </CoreMessageSurface>
      <footer v-if="toolbarVisible && panel !== 'keyboard'" class="remote-controls">
        <button type="button" :disabled="!keyboardAllowed" @pointerdown.prevent @click="openPanel('keyboard')"><Keyboard :size="20" aria-hidden="true" />键盘</button>
        <button type="button" :aria-pressed="Boolean(panel)" @click="openPanel(panel ? '' : 'operation')"><Settings2 :size="19" aria-hidden="true" />操作</button>
      </footer>
    </div>
    <RemoteToolDock v-if="full && hasPicture" v-model:side="dockSide" :open="dockOpen"
      :keyboard-active="panel === 'keyboard'" :operation-active="Boolean(panel && panel !== 'keyboard')" :keyboard-disabled="!keyboardAllowed"
      @update:open="setDockOpen" @keyboard="openPanel('keyboard')" @operation="openPanel(panel && panel !== 'keyboard' ? panel : 'operation')" />

  </section>
  </Teleport>
  <Teleport to="body">
    <!-- 说明：(退出确认沿用组件的取消按钮，不添加重复的第三项)。 -->
    <CoreConfirmDialog :open="confirmExit" title="结束远控？" confirm-label="结束远控" @confirm="close" @cancel="confirmExit = false" />
    <RemoteFileTransfer v-if="filesOpen" :service="fileTransferService" @close="closeFiles" />
  </Teleport>
</template>

<style scoped>
.remote-recovery-badge {
  position: absolute;
  z-index: 4;
  top: calc(12px + var(--remote-safe-top));
  inset-inline: 0;
  margin: 0 auto;
  width: max-content;
  max-width: calc(100% - 24px);
  padding: 6px 11px;
  border-radius: 999px;
  color: #fff;
  background: #101217dd;
  font-size: .8rem;
  pointer-events: none;
}
.remote-video-recovering::before {
  content: '';
  display: inline-block;
  width: .8em;
  height: .8em;
  margin-inline-end: .5em;
  border: .13em solid currentColor;
  border-inline-end-color: transparent;
  border-radius: 50%;
  vertical-align: -.04em;
  animation: sunday-video-recovery-spin .85s linear infinite;
}
@keyframes sunday-video-recovery-spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) {
  .remote-video-recovering::before { animation: none; }
}

.sunday-remote-desktop {
  --viewer-bg: #101217;
  --viewer-panel: #191d24;
  --viewer-text: #f1f4fa;
  --viewer-muted: #adb6c6;
  --viewer-line: #343d4b;
  --remote-dock-inset: var(--space-3, 12px);
  --remote-dock-width: 60px;
  --remote-key-height: 48px;
  --remote-safe-side: max(8px, env(safe-area-inset-left, 0px), env(safe-area-inset-right, 0px));
  --remote-safe-top: max(var(--mobile-header-offset, 0px), var(--native-safe-area-top, 0px), env(safe-area-inset-top, 0px));
  --remote-safe-bottom: max(var(--native-safe-area-bottom, 0px), env(safe-area-inset-bottom, 0px));
  /* Paint only system-bar strips when the native picture must show through the WebView. */
  --remote-video-bar-background: linear-gradient(to bottom,
    var(--remote-system-bars-background, transparent) 0 var(--remote-safe-top),
    transparent var(--remote-safe-top) calc(100% - var(--remote-safe-bottom)),
    var(--remote-system-bars-background, transparent) calc(100% - var(--remote-safe-bottom)) 100%);
  --remote-dock-center: calc((100% + var(--remote-safe-top) - var(--remote-safe-bottom)) / 2);
  position: fixed;
  inset: 0;
  z-index: var(--z-modal, 700);
  display: flex;
  flex-direction: column;
  padding-top: var(--remote-safe-top);
  padding-bottom: var(--remote-safe-bottom);
  font-family: var(--font-sans, system-ui);
  color: var(--viewer-text);
  background: var(--remote-surface-background, var(--theme-main-background, var(--viewer-bg)));
}
:global(html.sunday-original-native-compositing), :global(html.sunday-original-native-compositing body) {
  background: transparent !important;
}
:global(html.sunday-original-native-compositing body > #app) { visibility: hidden; }
.remote-original-native .remote-screen canvas { background: transparent; opacity: 0; aspect-ratio: var(--frame-aspect); }
.sunday-remote-desktop.remote-original-frame { background: var(--remote-video-bar-background); }
.remote-original-frame .remote-screen { background: transparent; }
.remote-original-native .remote-info { position: absolute; inset: calc(64px + var(--remote-safe-top)) 0 var(--remote-safe-bottom) 0; z-index: 1; }
/* 说明：(只用遮挡较大的键盘测量值，避免重复留白。重连时原画面只作背景)。 */
.remote-with-keyboard {
  --viewer-ime: max(var(--viewer-visual-inset, 0px), var(--native-keyboard-inset, 0px));
  --remote-dock-center: calc((100% - var(--viewer-ime) - var(--remote-key-height) + var(--remote-safe-top)) / 2);
  padding-bottom: max(var(--viewer-ime), var(--remote-safe-bottom));
  container: remote-input / size;
}
.sunday-remote-desktop.remote-frozen { background: var(--remote-video-bar-background); }
.remote-frozen .remote-screen { background: transparent; }
.remote-frozen .remote-info { background: rgb(10 15 24 / 56%); }
.remote-frozen .remote-pointer, .remote-frozen .remote-stats-shell { visibility: hidden; }
.remote-weak-link { color: #ffdfa5; }
.remote-bars-visible .remote-weak-link { top: calc(var(--remote-safe-top) + 68px); }
@media (prefers-reduced-motion: no-preference) {
  .remote-info > .remote-connection-progress, .remote-recovery-badge { animation: remote-notice-in .16s ease-out; }
  .remote-original-frame::after { content:''; position:absolute; inset:0; background:#101217; pointer-events:none; animation:remote-reveal .18s ease-out forwards; }
  @keyframes remote-notice-in { from { opacity: .4; transform: translateY(3px); } }
  @keyframes remote-reveal { from { opacity: .38; } to { opacity: 0; } }
}
/* 说明：(并排时以两组的整体居中，不挤压触控区，不留键盘空隙)。 */
.remote-input-chrome { display: contents; }
.remote-keyboard {
  z-index: 3;
  min-height: 0;
  flex: none;
  align-self: center;
  width: min(296px, calc(100% - 2 * var(--remote-safe-side)));
  margin-bottom: 4px;
}
.remote-keyboard[hidden] { display: none; }
.remote-keyboard :deep(.message-surface__body) { display: grid; gap: 4px; padding-inline: 4px; }
.remote-keyboard:has(.remote-keyboard__extras, .remote-keyboard__form, p) {
  --message-surface-radius: 24px;
  width: min(520px, calc(100% - 2 * var(--remote-safe-side)));
}
.remote-keyboard:has(.remote-keyboard__extras, .remote-keyboard__form, p) :deep(.message-surface__body) { padding-bottom: 8px; }
.remote-keyboard__tabs {
  display: grid;
  grid-template-columns: minmax(44px, 1fr) minmax(44px, .82fr) minmax(44px, 1fr) 44px;
  gap: 2px;
  align-items: center;
  min-width: 0;
  container-type: inline-size;
  height: var(--remote-key-height);
}
.remote-keyboard__form, .remote-keyboard__extras {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 4px;
  margin-inline: 4px;
  min-width: 0;
}
.remote-keyboard__form { align-items: center; font-size: 12px; font-variant-numeric: tabular-nums; }
.remote-keyboard__form > span { color: #ffe1a6; padding-inline: 4px; }
.remote-keyboard .remote-keyboard__form button[type=submit] { background: var(--remote-selected); color: var(--remote-selected-ink); }
.remote-mouse.message-surface {
  position: absolute;
  z-index: 1;
  right: max(14px, var(--remote-safe-side));
  bottom: calc(var(--remote-safe-bottom) + 78px);
  width: 112px;
}
.remote-mouse :deep(.message-surface__body) {
  display: grid;
  grid-template-columns: repeat(2, minmax(44px, 1fr));
  height: var(--remote-key-height);
  align-items: center;
  padding-inline: 4px;
}
.remote-mouse .remote-action {
  position: relative;
  min-width: 44px;
  min-height: 44px;
  padding: 0;
  font-size: 13px;
  font-weight: 500;
  color: inherit;
  border: 0;
  border-radius: 999px;
  background: transparent;
}
.remote-mouse .remote-action + .remote-action::after {
  content: "";
  position: absolute;
  inset-inline-start: 0;
  top: calc(50% - 7px);
  width: 1px;
  height: 14px;
  background: var(--remote-hairline);
}
.remote-input-chrome--keyboard {
  display: grid;
  grid-template-columns: minmax(0, 1fr) clamp(96px, 26vw, 112px);
  align-items: start;
  gap: 8px;
  flex: none;
  align-self: center;
  width: min(416px, calc(100% - 2 * var(--remote-safe-side)));
}
.remote-input-chrome--keyboard .remote-keyboard { min-width: 0; width: 100%; align-self: start; }
.remote-input-chrome--keyboard .remote-mouse { position: static; width: 100%; z-index: 3; }
/* 说明：(键盘高度上报前就让焦点处于可见区，防止 WebView 为露出底部光标再上移一遍)。 */
.remote-keyboard__ime {
  position:absolute; left:50%; top:calc(var(--remote-safe-top) + 16px);
  opacity:0; width:1px; height:1px; min-height:0!important; padding:0!important; margin:0; pointer-events:none;
}
.remote-keyboard__extras {
  display: grid;
  grid-template-columns: repeat(4, minmax(44px,1fr));
  max-height: 92px;
  margin-inline: 0;
  overflow: auto;
  overscroll-behavior: contain;
  container-type: inline-size;
}
.remote-keyboard .remote-keyboard__extras > button { white-space: nowrap; padding-inline: 1px; }
@container (max-width: 224px) {
  .remote-keyboard .remote-keyboard__extras > button { font-size: 11px; }
}
.remote-keyboard button {
  border: 0;
  border-radius: 14px;
  background: var(--remote-control-rest);
  color: inherit;
  min-height: 44px;
  min-width: 44px;
  font: inherit;
  font-size: 13px;
  padding-inline: 8px;
  cursor: pointer;
}
.remote-keyboard .remote-keyboard__tabs > button {
  display: grid;
  place-items: center;
  white-space: nowrap;
  min-width: 0;
  padding: 0;
  font-weight: 500;
}
.remote-keyboard button:disabled { opacity: .48; }
.remote-keyboard p { margin: 0; padding-inline: 10px; color: #ffc5c5; font-size: 12px; }
@container (max-width: 249px) {
  .remote-keyboard__suffix { display: none; }
  .remote-keyboard .remote-keyboard__tabs > button { font-size: 12px; }
}
@media (max-width: 319px) {
  .remote-input-chrome--keyboard { grid-template-columns: 1fr; justify-items: center; gap: 0; }
  .remote-input-chrome--keyboard .remote-mouse { width: 104px; grid-row: 1; margin-bottom: 4px; }
}
.remote-toolbar, .remote-controls {
  display: flex;
  flex: none;
  align-items: center;
  gap: 10px;
  padding: 8px max(12px, env(safe-area-inset-right)) 8px max(12px, env(safe-area-inset-left));
  background: var(--viewer-panel);
}
.remote-toolbar { border-bottom: 1px solid var(--viewer-line); }
.remote-controls { z-index: 3; min-height: 55px; justify-content: center; padding: 5px max(8px, env(safe-area-inset-right)) 5px max(8px, env(safe-area-inset-left)); border-top: 1px solid var(--viewer-line); gap: 5px; }
.remote-controls button { flex: 0 1 180px; display: inline-flex; align-items: center; justify-content: center; gap: 8px; min-width: 0; min-height: 44px; border: 0; border-radius: 8px; color: var(--viewer-text); background: transparent; font: inherit; font-size: 13px; cursor: pointer; }
.remote-controls button:hover, .remote-controls button[aria-pressed=true] { color: #b6d0fb; background: #263248; }
.remote-controls button:disabled { opacity: .45; cursor: default; }
.remote-screen--positioning, .remote-screen--positioning img, .remote-screen--positioning canvas { touch-action: none; }
.remote-pointer.remote-dragging { fill: #3781ec; filter: drop-shadow(0 0 5px #7acbff); }
.remote-pointer { position: fixed; z-index: 1; user-select: none; pointer-events: none; color: #fff; fill: #202a3a; filter: drop-shadow(0 1px 2px #000a); transform: translate(-3px, -3px); }
.remote-stats-shell.message-surface { position: absolute; top: calc(var(--remote-safe-top) + 10px); inset-inline-start: max(10px, env(safe-area-inset-left)); pointer-events: none; z-index: 1; }
.remote-bars-visible .remote-stats-shell { top: calc(var(--remote-safe-top) + 67px); }
.remote-stats { display: flex; padding: 5px 9px; line-height: 1.4; }
.remote-stats--native { max-width: calc(100% - 20px); }
.remote-feedback { position: absolute; bottom: calc(var(--remote-safe-bottom) + 75px); left: 12px; margin: 0; z-index: 1; color: #ffc5c5; background: #1a212d; padding: 8px; border-radius: 6px; }

.remote-toolbar h2 { margin: 0; flex: 1; min-width: 0; font-size: 16px; font-weight: 650; }
.remote-live { display: inline-flex; align-items: center; gap: 6px; white-space: nowrap; font-size: 12px; color: #9fe3c2; padding: 5px 9px; border-radius: 999px; background: #234036; }
.remote-enabling, .remote-toolbar__recovery { font-size: 12px; color: var(--viewer-muted); }
.remote-toolbar__recovery { text-align: end; }
.remote-live i { width: 6px; height: 6px; border-radius: 50%; background: currentColor; }
.remote-action {
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  min-width: 44px;
  min-height: 44px;
  padding: 0 11px;
  border: 1px solid var(--viewer-line);
  border-radius: 8px;
  color: var(--viewer-text);
  background: #252b35;
  font-family: inherit;
  line-height: 1.25;
  font-size: 13px;
  font-weight: 600;
  white-space: nowrap;
  cursor: pointer;
}
@media (hover: hover) {
  :is(.remote-back, .remote-retry):hover { background: #303947; }
}
:is(.remote-back, .remote-retry):active { background: #394555; }
.remote-action:disabled { opacity: .45; cursor: default; }
.remote-controls button:focus-visible, .remote-keyboard button:focus-visible {
  outline: 2px solid #93b8f8; outline-offset: -3px;
}
.remote-action:focus-visible { outline: 2px solid #93b8f8; outline-offset: 2px; }
.remote-back { border-color: transparent; background: transparent; padding: 0; }
.remote-disconnect { color: #ffc5c5; }
.remote-hint { flex: 1; min-width: 0; text-align: center; font-size: 11px; color: var(--viewer-muted); }
.remote-screen {
  display: flex;
  flex: 1;
  min-height: 0;
  container-type: size;
  align-items: center;
  justify-content: center;
  overflow: hidden;
  background: #0c0e12;
}
.remote-screen--zoomed { overflow: auto; align-items: safe center; justify-content: flex-start; overscroll-behavior: contain; }
.remote-screen img, .remote-screen canvas { display: block; width: min(100cqw, calc(100cqh * var(--frame-aspect, 1.7778))); height: auto; max-width: 100%; max-height: 100%; flex: none; touch-action: manipulation; user-select: none; }
.remote-screen--zoomed img, .remote-screen--zoomed canvas { width: 200%; max-width: none; max-height: none; }
.remote-screen--native.remote-screen--zoomed canvas {
  width: calc(min(100cqw, calc(100cqh * var(--frame-aspect, 1.7778))) * var(--frame-zoom, 1));
}
.remote-info {
  --connection-surface: var(--viewer-panel);
  --connection-ink: var(--viewer-text);
  background: var(--viewer-bg); flex: 1; min-height: 0; overflow: auto; display: grid; justify-items: center; align-content: safe center; gap: 10px; padding: 24px 18px; text-align: center; }
/* 说明：(重连阶段保持按钮位置稳定，横屏空间不足时改为紧凑排列)。 */
.remote-info .remote-resuming {
  inline-size: min(100%, 304px);
  background: var(--viewer-panel);
  gap: 16px;
}
.remote-resuming :deep(.remote-connection-progress__message p) { min-block-size: 1.55em; }
.remote-resuming :deep(.remote-connection-progress__actions button) { min-inline-size: 112px; }
@media (max-height: 340px) and (min-width: 460px) {
  .remote-info:has(.remote-resuming) { padding-block: 8px; }
  .remote-info .remote-resuming {
    inline-size: min(100%, 480px);
    grid-template-columns: auto minmax(0, 1fr) auto;
    align-items: center;
    padding: 14px;
    text-align: start;
  }
}
.remote-info__icon { display: grid; place-items: center; width: 54px; height: 54px; border: 1px solid var(--viewer-line); border-radius: 12px; color: #a9c6fa; background: #222a38; }
.remote-info h3 { margin: 4px 0 0; font-size: 17px; color: var(--viewer-text); }
.remote-info p { margin: 0; color: var(--viewer-muted); line-height: 1.55; font-size: 14px; max-width: 26em; text-wrap: pretty; }
.remote-retry { margin-top: 6px; }
@media (max-width: 330px) { .remote-hint { visibility: hidden; } }
</style>
