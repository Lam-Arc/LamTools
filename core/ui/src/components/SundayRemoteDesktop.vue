<script setup lang="ts">
import { remoteDiagnosticError, remoteExpected } from '@/helpers/remoteConnectionFeedback'
import RemoteConnectionProgress from './RemoteConnectionProgress.vue'
import { ArrowLeft, Keyboard, Monitor, MousePointer2, PlugZap, Settings2, X } from 'lucide-vue-next'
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
  connectionDiagnostic?: string
  diagnosticContext?: object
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
const connectionFeedback = ref('')
let feedbackStartedAt = 0
let feedbackRequestStarted = false
let feedbackRequestReceipt = ''
let feedbackRequestError = ''
type OpenFailure = 'permission' | 'busy' | 'unavailable' | 'viewer' | 'reauthorize'
const openFailure = ref<OpenFailure>()
const openFailures = {
  reauthorize: { title: '需要重新授权远控', hint: '请在电脑的「设备连接」中重新允许这台设备远控，再连接。', retry: false },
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
// A frozen canvas is not a recovered picture. Only a new paint sets this
// marker; the current attempt's control proof still owns permission.
const recoveryFramePainted = ref(false)
const pictureRestoredOnly = computed(() => props.nativeMedia && hasPicture.value &&
  recoveryFramePainted.value && !mediaGeneration.value && !viewOnly.value && status.value === 'active')
const pictureRestoredNotice = '画面已恢复，正在恢复操作'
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
const startupStage = computed(() => {
  if (!props.paired || hasPicture.value || status.value === 'error' || status.value === 'idle') return null
  if (status.value === 'pending') return 'waiting'
  if (mediaRecovering.value) return 'reconnecting'
  if (status.value === 'requesting') return 'requesting'
  if (hasOpenedPicture.value && displayStatus.value) return null
  return 'receiving'
})
const startupTitle = computed(() => startupStage.value === 'reconnecting' ? '正在重连'
  : startupStage.value === 'waiting' ? '等待电脑确认' : '正在连接电脑')
const startupDetail = computed(() => displayStatus.value || (
  startupStage.value === 'waiting' ? '请在被控电脑上确认这次连接。'
    : startupStage.value === 'receiving' ? '正在接收桌面画面。'
      : startupStage.value === 'reconnecting' ? '正在恢复桌面画面，暂不能操作。' : '正在打开桌面。'
))

let mediaRun: AbortController | undefined
let terminalMedia: { owner: AbortController; pending: Promise<void> } | undefined
let sessionTransport: typeof props.send | undefined
let sessionMedia: typeof props.nativeMedia
const originalNativeSelected = ref(false)
watch(() => originalNativeSelected.value && mediaDrawn.value, visible => {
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
  recoveryFramePainted.value = false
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
// user:“鼠标可设置传递灵敏度”+(缩放本次会话的相对指针移动，画面上的绝对定位保持准确)。
const mouseSensitivity = ref(100)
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
const pointerMode = ref<'trackpad' | 'pointer'>('trackpad')
const showMouse = ref(false)
const smartMouse = ref(true)
const showStats = ref(false)
// user:“悬浮圆钮点击或纵向拉长为竖胶囊”+(全屏动作通过侧边胶囊进入，无需唤出上下栏)。
const full = ref(true)
const dockOpen = ref(false)
const dockSide = ref<'left' | 'right'>('right')
watch(full, () => { dockOpen.value = false })

function setDockOpen(open: boolean) {
  dockOpen.value = open
  if (!open && panel.value) void openPanel(panel.value)
}
const enhanced = ref(false)
const keyboardEntry = ref<HTMLInputElement>()
const keyboardDraft = ref('')
const keyboardBusy = ref(false)
const composing = ref(false)
const keyboardMode = ref<'ime' | 'shortcuts' | 'computer'>('ime')
const keyboardTabs = [['ime', '本机键盘'], ['shortcuts', '快捷键'], ['computer', '电脑按键']] as const
const sentinel = '\u200b'
let keyboardQueue = Promise.resolve()
let imeRevision = 0
const commonKeys = [['Backspace', 'backspace'], ['Enter', 'enter']] as const
const extraKeys = [['Esc', ['esc']], ['Tab', ['tab']], ['↑', ['up']], ['↓', ['down']], ['←', ['left']], ['→', ['right']], ['Ctrl+A', ['ctrl','a']], ['Ctrl+C', ['ctrl','c']], ['Ctrl+V', ['ctrl','v']], ['Alt+Tab', ['alt','tab']]] as const
const keyboardAllowed = computed(() => enhanced.value && !viewOnly.value && status.value === 'active' && (!props.nativeMedia || Boolean(mediaGeneration.value)))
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
const dimensions = ref('')
const frameAspect = ref(16 / 9)
const stats = ref({ fps: 0, kbps: 0, ms: 0, seconds: 0, hostCaptureMs: null as number | null, hostEncodeMs: null as number | null })
const nativeStats = ref<{ fps: number; videoMbps: number }>()
let nativeCounts: { frames: number; bytes: number } | undefined
const NATIVE_WINDOW_MS = 3000
watch(() => props.nativeMedia && (showStats.value || panel.value === 'network') ? mediaGeneration.value : '',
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
let gesture: { startTime: number; fingers: number; moved: boolean; scroll: number } | undefined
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
  return !disposed && status.value === 'active' && hasPicture.value && !mediaRecovering.value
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
  }, MOTION_INTERVAL)
}
async function clickAtCursor(button: 'left' | 'right') {
  if (!canInput()) return
  const epoch = inputEpoch
  const point = { ...cursor.value }
  if (pendingMotion?.op === 'move') clearPendingMotion()
  if (motionInFlight) await motionInFlight
  if (epoch === inputEpoch && canInput()) await command('mouse', { point, button })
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
  if (!liveHover.value) return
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
  const nativeTouch = Boolean(props.nativeMedia) && event.pointerType === 'touch'
  if (event.button || !(nativeTouch ? canNavigateFrame() : canInput())
      || (event.target instanceof Element && event.target.closest('button'))) return
  // A canvas tap may otherwise take focus and dismiss the Android IME.
  if (panel.value === 'keyboard' && props.nativeMedia) event.preventDefault()
  if (trackpadMode.value || nativeTouch) {
    const start = { x: event.clientX, y: event.clientY }
    if (!gesture) gesture = { startTime: performance.now(), fingers: 1, moved: false, scroll: 0 }
    touches.set(event.pointerId, { start, last: start })
    gesture.fingers = Math.max(gesture.fingers, touches.size)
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
  // user:“输入方式分为屏幕触控和鼠标指针模式”+(指针模式只定位，点击由单独按键触发)。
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
    if (positioningBy === event.pointerId && !zoomed.value && canInput()) placePointer(event.clientX, event.clientY)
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
  // user:“把屏幕触控改一下”+(单指相对移动，双指滚动和右击，与鼠标指针的定位区分)。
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
    } else if (canInput()) placePointer(x, y)
    return
  }
  const rect = surface()?.getBoundingClientRect()
  if (!canInput() || !gesture.moved || !rect?.width || !rect.height) return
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
    // An unimplemented native crop must not zoom the DOM, move the remote cursor or become a scroll.
    if (originalNativeSelected.value) return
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
  if (positioningBy === event.pointerId) positioningBy = undefined
  if (!gesture || !touches.delete(event.pointerId) || touches.size) return
  const finished = gesture
  gesture = undefined
  clearTimeout(pairTimer)
  pairTimer = undefined
  touchPair = undefined
  if (finished.moved || performance.now() - finished.startTime > TAP_TIME) return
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
// user:“把缺失的功能都去补齐”+(结束锁屏以被控端确认过的会话设置为准)。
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
    const response = await call('/click', 'POST', direction === 'read'
      ? { op:'clipboard-read' } : { op:'clipboard-write', clipboardText:text })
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
        const response = await call('/click', 'POST', { op: 'clipboard-read' })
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
          const written = await call('/click', 'POST', { op: 'clipboard-write', clipboardText: change.text })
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
  if (panel.value === 'display') await command('displays')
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
function clearKeyboardGeneration() {
  keyboardQueue = Promise.resolve()
  keyboardBusy.value = false
  composing.value = false
  imeRevision++
  if (keyboardEntry.value) keyboardEntry.value.value = sentinel
}
function keyboardScope() {
  const scope = task, generation = mediaGeneration.value, native = Boolean(props.nativeMedia)
  return () => scope === task && !disposed && (!native || generation === mediaGeneration.value)
}
function queueKeyboard(op: 'text' | 'keys', data: Record<string, unknown>) {
  const current = keyboardScope()
  keyboardQueue = keyboardQueue.then(async () => {
    if (!current() || !keyboardAllowed.value) return
    if (op === 'text' && keyboardDraft.value) {
      keyboardDraft.value += String(data.text ?? '')
      return
    }
    if (!(await command(op, data)) && op === 'text' && current()) {
      keyboardDraft.value += String(data.text ?? '')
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
  if (text) queueKeyboard('text', { text })
  else queueKeyboard('keys', { keys: ['backspace'] })
}
function finishComposition() {
  composing.value = false
  const revision = imeRevision
  // Some WebViews dispatch the final input after compositionend; consume once, whichever lands first.
  setTimeout(() => { if (revision === imeRevision) consumeIme() }, 0)
}
async function sendKeyboardDraft() {
  if (!keyboardAllowed.value || keyboardBusy.value || composing.value || !keyboardDraft.value) return
  const draft = keyboardDraft.value
  const current = keyboardScope()
  keyboardBusy.value = true
  try {
    if (await command('text', { text: draft }) && current() && keyboardDraft.value === draft) keyboardDraft.value = ''
  } finally { if (current()) keyboardBusy.value = false }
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
  if (!enhanced.value || viewOnly.value || panel.value || status.value !== 'active' || (props.nativeMedia && !mediaGeneration.value)) return
  if (event.target instanceof HTMLButtonElement) return
  const key = ({ ArrowUp: 'up', ArrowDown: 'down', ArrowLeft: 'left', ArrowRight: 'right', ' ': 'space' } as Record<string,string>)[event.key] ?? event.key.toLowerCase()
  if (event.metaKey || !/^(?:[a-z0-9]|f(?:[1-9]|1[0-2])|enter|tab|backspace|delete|space|up|down|left|right|home|end|pageup|pagedown)$/.test(key)) return
  if (key === 'tab' && !event.altKey && !event.ctrlKey) return
  event.preventDefault()
  const keys = [...(event.ctrlKey ? ['ctrl'] : []), ...(event.altKey ? ['alt'] : []), ...(event.shiftKey ? ['shift'] : []), key]
  void command('keys', { keys })
}

async function toggleZoom() {
  if (originalNativeSelected.value) { feedback.value = '此版本尚不支持原生画面缩放。'; return }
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
  // user:“全部检修，同时丰富日益记录”+(记录启动阶段和耗时，随现有结束请求交给电脑)。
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
  if (reason) {
    const stages = feedbackRequestStarted ? originalTrace.map(row => '+' + row.ms + 'ms ' + row.stage).join('\n') : ''
    connectionFeedback.value = [
      props.connectionDiagnostic,
      'Viewer failure: ' + (failure ?? diagnosticReason),
      'Viewer stage: ' + (startupStage.value ?? status.value),
      'Elapsed: ' + Math.max(0, Math.round(performance.now() - feedbackStartedAt)) + 'ms',
      'Native viewer available: ' + Boolean(props.nativeMedia?.port.crossDesk),
      feedbackRequestReceipt,
      feedbackRequestError,
      stages,
    ].filter(Boolean).join('\n')
  }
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
  originalPort = undefined
  originalRecoveryStopV1 = false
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
function onBack(event: Event) {
  event.preventDefault()
  if (filesOpen.value) closeFiles()
  else if (isPeripheralPage(panel.value)) void openPanel('peripherals')
  else if (panel.value) void openPanel(panel.value)
  else if (dockOpen.value) setDockOpen(false)
  else close()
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
  feedbackStartedAt = performance.now()
  feedbackRequestStarted = false
  feedbackRequestReceipt = feedbackRequestError = connectionFeedback.value = ''
  if (!replace) hasOpenedPicture.value = false
  status.value = 'requesting'
  message.value = ''
  openFailure.value = undefined
  if (replace) mediaRecovery.value = 'reconnect'
  const originalCandidate = Boolean(replace || props.requireOriginal || props.nativeMedia?.port.crossDesk)
  if (originalCandidate && !props.nativeMedia?.port.crossDesk) {
    return disconnect(openFailures.viewer.hint, 'viewer')
  }
  if (originalCandidate && !replace && props.beginNativeDesktop?.() === false) {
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
        const reason = rejected === 'replacement-rejected-context' ? '设备或连接已切换，请重新打开远控。'
          : rejected === 'replacement-rejected-native-close' ? '上一次远控未关闭，请稍后重新连接。'
            : '未能确认上一次远控已结束，请稍后重新连接。'
        return disconnect(reason)
      }
    }
    sessionTransport = props.send
    const selected = props.nativeMedia
    sessionMedia = selected
    if (originalCandidate && selected) beginOriginalField(selected.peer,sessionTransport)
    const requested = performance.now()
    requestUnresolved = true
    feedbackRequestStarted = originalCandidate
    if (originalCandidate) ownedOriginalStamp('request-start', Boolean(replace))
    const response = await call('/request', 'POST')
    requestUnresolved = false
    if (originalCandidate && current === task && !disposed) ownedOriginalStamp('request-response', Boolean(replace))
    const reply = json(response)
    // A late response to an abandoned start must not terminate the user's
    // current connection. The server expires unattended sessions itself.
    if (current !== task || disposed) return
    feedbackRequestReceipt = 'Desktop request HTTP ' + response.status +
      '; state=' + (['pending','active','ended'].includes(reply.state) ? reply.state : 'unrecognized') +
      '; engine=' + (['sunday-native','crossdesk'].includes(reply.engine) ? reply.engine : 'unrecognized')
    // user:“用户不应该感觉自己在两个应用来回切换”+(只接收已有 P2P 能直接建立的会话，不回退到第二套凭据或应用)。
    if (reply.engine !== undefined && reply.engine !== 'sunday-native' && reply.engine !== 'crossdesk') {
      return disconnect('电脑返回了当前 Sunday 未启用的远控引擎。')
    }
    if (response.status !== 200 || (reply.state !== 'pending' && reply.state !== 'active')) {
      // Only the initial request on the pinned native route has these meanings.
      // Its 403 may reject bridge identity or the device grant; don't guess which.
      if (selected && typeof reply.detail === 'string') {
        // The pinned host's explicit rejection is not a generic bridge 403.
        if (replace && response.status === 403 && reply.detail === '这台已配对设备未获远控权限') {
          return disconnect(openFailures.reauthorize.hint, 'reauthorize', 'remote_ended')
        }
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
      originalRecoveryStopV1 = reply.crossDeskRecoveryStopVersion === 1
      originalNativeSelected.value = true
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
  } catch (error) {
    if (current === task && !disposed) feedbackRequestError = 'Desktop request error: ' + remoteDiagnosticError(error)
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
  const updateInput = () => {
    // UI accessibility/gesture gate only. The native owner makes the actual
    // statement that this same paired generation grants control.
    const next = frame && input ? scopeToken : ''
    if (next) recoveryFramePainted.value = false
    if (next !== mediaGeneration.value) {
      resetFrameInput()
      clearKeyboardGeneration()
      mediaGeneration.value = next
    }
  }
  const updateViewport = () => {
    if (frameReq || !viewer || !stillCurrent()) return
    frameReq = window.requestAnimationFrame(() => {
      frameReq = 0
      const target = bounds()
      if (target && viewer && stillCurrent()) void viewer.viewport(target).catch(() => {})
    })
  }
  const cleanup = () => {
    if (closed) return
    closed = true
    settleOriginalClose?.(false)
    unsubscribe?.()
    observer?.disconnect()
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
    recoveryFramePainted.value = false
    mediaDrawn.value = false
    mediaRecovery.value = 'reconnect'
    updateInput()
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
    if (hardLinkEpoch !== undefined && (!strictStop || !basis || basis.linkEpoch !== hardLinkEpoch ||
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
      // An SDK terminal callback is not permission. A current Core can check
      // and stop the exact old grant in the same request; old Core still needs
      // the active lease check before its legacy stop.
      if (!strictStop) {
        const state = await call('/state', 'GET', undefined, session, '', transport, 2500)
        if (!stillCurrent()) return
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
      if (hardLinkEpoch !== undefined && !await redialOnce(hardLinkEpoch)) return recoveryFailure()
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
    try {
      const response = await call('/state')
      if (!stillCurrent() || recoveringOriginal) return
      if (!isActiveLease(response)) {
        if (response.status >= 500) throw new Error('Remote state unavailable')
        return disconnect('\u8fdc\u63a7\u6743\u9650\u5df2\u7ed3\u675f\u3002', undefined, 'remote_ended')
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
      // user:“可以卡，但是连接没断就不能断连”+(一次状态读取失败时等待下一次结果或明确的断开事件)。
    }
    if (stillCurrent() && !recoveringOriginal) leaseTimer = setTimeout(() => void maintainLease(), 3500)
  }
  try {
    // Keep the same existing Core session alive while the original WSS and
    // native SDL/Surface handshake is in progress.
    leaseTimer = setTimeout(() => void maintainLease(), 3500)
    firstFrameTimer = setTimeout(() => {
      if (!stillCurrent() || everSubmitted) return
      ownedOriginalStamp('first-frame-timeout', replacement)
      disconnect('未收到远控画面，请重试。')
    }, 45_000)
    ownedOriginalStamp('native-open-start', replacement)
    const capturedField=originalField
    const diagnose=(stage:CrossDeskOpenDiagnostic)=>{ if(stillCurrent()) ownedOriginalStamp(stage,replacement) }
    const originalScope = {peer,session,managedRegistrationVersion}
    viewer = capturedField?.leaseTag
      ? await port.open(originalScope,bounds,abort.signal,diagnose,row=>noteOriginalField(capturedField,row))
      : await port.open(originalScope,bounds,abort.signal,diagnose)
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
      if (event.kind === 'connecting') {
        videoRate.value = undefined; videoRates.value = []; displayBusy.value = false
        input = false
        frame = false
        recoveryFramePainted.value = false
        mediaDrawn.value = false
        originalStableSince = 0
        if (everSubmitted) mediaRecovery.value = 'reconnect'
        updateInput()
      } else if (event.kind === 'original-rate') {
        if (event.rate === 0) { videoRate.value = undefined; videoRates.value = [] }
        else if (event.rate === 30 || event.rate === 60 || event.rate === 120 || event.rate === 144) {
          videoRate.value = event.rate; videoRates.value = [30, 60]
        }
      } else if (event.kind === 'frame-submitted') {
        if (!Number.isSafeInteger(event.width) || event.width < 1 || event.width > 16384 ||
            !Number.isSafeInteger(event.height) || event.height < 1 || event.height > 16384) return
        frameAspect.value = event.width / event.height
        dimensions.value = event.width + ' \u00d7 ' + event.height
        if (!frame) originalStableSince = performance.now()
        if (!everSubmitted) {
          clearTimeout(firstFrameTimer)
          clearInterval(firstViewportRetry)
          ownedOriginalStamp('native-first-submit', replacement)
        }
        if (mediaRecovering.value) recoveryFramePainted.value = true
        frame = everSubmitted = true
        mediaDrawn.value = true
        mediaRecovery.value = null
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
      // user:“可以卡，但是连接没断就不能断连”+(只凭主机明确返回的会话结束状态离开)。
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
        if (mediaRecovering.value) recoveryFramePainted.value = true
        mediaDrawn.value = true
        return true
      }, (controlProof, proofPtsUs) => {
        if (sameAttempt()) {
          deliveryProofPtsUs = proofPtsUs
          healthySince = performance.now()
          const firstReady = !onceReady
          onceReady = true
          mediaGeneration.value = controlProof
          if (controlProof) recoveryFramePainted.value = false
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
    recoveryFramePainted.value = false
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
  window.addEventListener('pagehide', persistTraceOnPageHide)
  window.addEventListener('sunday:back', onBack)
  window.addEventListener('gamepadconnected', refreshGamepads)
  window.addEventListener('gamepaddisconnected', refreshGamepads)
  backButton.value?.focus({ preventScroll: true })
  void start()
})
onBeforeUnmount(() => {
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
  <!-- user:“现在做UI，可用/易用/美观”+(画面优先，控制固定在安全区内，缩放和平移不遮盖桌面)。 -->
  <section class="sunday-remote-desktop" :class="{ 'remote-with-keyboard': panel === 'keyboard', 'remote-bars-visible': toolbarVisible, 'remote-immersive': full, 'remote-original-native': originalNativeSelected, 'remote-original-frame': originalNativeSelected && hasPicture }" role="dialog" aria-modal="true" aria-label="远程桌面" :inert="filesOpen"
    @pointerdown.capture="detectMouse" @keydown.capture="detectKeyboard" @keydown.esc="onBack" @keydown="screenKey">
    <header v-if="toolbarVisible || !hasPicture" class="remote-toolbar">
      <button ref="backButton" class="remote-action remote-back" type="button" aria-label="退出远程桌面" @click="close">
        <ArrowLeft :size="20" aria-hidden="true" />
      </button>
      <h2>远程桌面</h2>
      <span v-if="hasPicture && displayStatus" class="remote-enabling" role="status">{{ displayStatus }}</span>
      <span v-else-if="pictureRestoredOnly" class="remote-enabling" role="status">{{ pictureRestoredNotice }}</span>
      <span v-else-if="hasPicture && (!nativeMedia || mediaGeneration) && !mediaRecovering" class="remote-live"><i aria-hidden="true" />已连接</span>
      <span v-else-if="nativeMedia && hasPicture && !mediaRecovering" class="remote-enabling" role="status">正在启用控制</span>
      <span v-else-if="hasPicture && mediaRecovering" class="remote-toolbar__recovery remote-video-recovering" role="status">{{ mediaRecoveryLabel }}</span>
    </header>
    <div v-if="hasPicture || (nativeMedia && status === 'active')" v-show="hasPicture || originalNativeSelected" ref="screen" class="remote-screen" :aria-busy="mediaRecovering || Boolean(displayStatus)" :style="{ '--frame-aspect': frameAspect, '--frame-zoom': viewportScale }"
      :class="{ 'remote-screen--zoomed': zoomed, 'remote-screen--native': nativeMedia, 'remote-screen--positioning': nativeMedia || ((trackpadMode || (explicitPointer && !zoomed)) && !viewOnly) }"
      @scroll.passive="updatePointer" @pointerdown="onPointerStart" @pointermove="onPointerMove"
      @pointerup="onPointerEnd" @pointercancel="onPointerCancel" @lostpointercapture="onPointerCancel">
      <canvas v-if="nativeMedia" ref="canvas" aria-label="电脑桌面画面" data-remote-desktop-video tabindex="0" @contextmenu.prevent="rightClick" />
      <img v-else ref="picture" :src="frameUrl" alt="电脑桌面画面" data-remote-desktop-frame :draggable="false" tabindex="0" @load="onImageLoad" @click="point" @contextmenu.prevent="rightClick">
      <MousePointer2 v-if="enhanced && !viewOnly && cursorPos" class="remote-pointer" :size="20" aria-hidden="true" :style="{ left: cursorPos.x + 'px', top: cursorPos.y + 'px' }" />
      <CoreMessageSurface v-if="showStats" shape="capsule" class="remote-stats-shell remote-message-glass">
        <output class="remote-stats" :class="{ 'remote-stats--native': nativeMedia }" aria-label="连接性能" :aria-live="nativeMedia ? 'off' : undefined">
          <RemoteNetworkStats :fps="nativeMedia ? nativeStats?.fps : stats.fps"
            :latency-ms="nativeMedia ? videoRoundTrip : stats.ms" :mbps="nativeMedia ? nativeStats?.videoMbps : stats.kbps / 1000"
            :latency-label="nativeMedia ? undefined : '整帧请求耗时'" />
        </output>
      </CoreMessageSurface>
    </div>
    <p v-if="!toolbarVisible && hasPicture && (displayStatus || pictureRestoredOnly || mediaRecovering)" role="status" class="remote-recovery-badge"
      :class="{ 'remote-video-recovering': !displayStatus }">{{ displayStatus || (pictureRestoredOnly ? pictureRestoredNotice : mediaRecoveryLabel) }}</p>
    <div v-if="!hasPicture" class="remote-info">
      <template v-if="!paired">
        <div class="remote-info__icon"><PlugZap :size="27" :stroke-width="1.6" aria-hidden="true" /></div>
        <h3>先连接电脑</h3><p role="status">从「设备连接」选择已配对的电脑，再打开远程桌面。</p>
        <button class="remote-action remote-retry" type="button" @click="close">返回聊天</button>
      </template>
      <RemoteConnectionProgress v-else
        :title="status === 'error' ? (openFailure ? openFailures[openFailure].title : '未能连接电脑') : startupTitle"
        :detail="status === 'error' ? message : startupDetail"
        :failed="status === 'error'" :retry="!openFailure || openFailures[openFailure].retry" :diagnostics="connectionFeedback" steps="Remote Desktop > open selected paired computer > request and display desktop" :expected="remoteExpected"
        @cancel="close" @retry="retry"
      />
    </div>
    <RemoteSessionControls v-if="(hasPicture || (nativeMedia && status === 'active')) && panel && panel !== 'keyboard'"
      v-model:panel="panel" v-model:view-only="viewOnly" v-model:pointer-mode="pointerMode" :safety="safetySettings" @update:safety="updateSafety"
      :host-actions-disabled="hostActionsDisabled || hostActionBusy" @system-action="runSystemAction"
      v-model:show-mouse="showMouse" v-model:smart-mouse="smartMouse" v-model:show-stats="showStats"
      v-model:full="full" v-model:pace="pace"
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
      @zoom="toggleZoom" @close="close" @display="applyDisplay" @command="command" @navigate="openPanel" @files="openFiles" />
    <p v-if="hasPicture && feedback && !panel" class="remote-feedback" role="alert">{{ feedback }}</p>
    <div v-if="hasPicture" class="remote-input-chrome" :class="{ 'remote-input-chrome--keyboard': mouseWithKeyboard }">
      <input ref="keyboardEntry" id="remote-keyboard-text" class="remote-keyboard__ime" tabindex="-1" :aria-hidden="panel !== 'keyboard' || keyboardMode !== 'ime' ? 'true' : undefined" aria-label="输入到电脑" enterkeyhint="enter" maxlength="1024" :disabled="!keyboardAllowed"
        @compositionstart="composing = true" @compositionend="finishComposition" @blur="composing = false" @input="consumeIme($event as InputEvent)" @keydown.stop="keyboardKeydown">
      <CoreMessageSurface :hidden="panel !== 'keyboard'" class="remote-keyboard remote-message-glass" role="region" aria-label="远程键盘">
        <div class="remote-keyboard__tabs" aria-label="键盘类型">
          <button v-for="[mode, label] in keyboardTabs" :key="mode" type="button" :aria-pressed="keyboardMode === mode"
            :aria-label="mode === 'ime' ? '打开本机键盘，输入到电脑' : undefined"
            :aria-controls="mode === 'ime' ? 'remote-keyboard-text' : undefined"
            @pointerdown.prevent @click="setKeyboardMode(mode)">{{ label }}</button>
          <button type="button" aria-label="收起键盘" @click="openPanel('keyboard')"><X :size="18" aria-hidden="true" /></button>
        </div>
        <p v-if="feedback" role="alert">{{ feedback }}</p>
        <form v-if="keyboardDraft" class="remote-keyboard__form" @submit.prevent="sendKeyboardDraft">
          <span>文字未送达</span><button type="submit" :disabled="!keyboardAllowed || keyboardBusy" @pointerdown.prevent>重发</button>
          <button type="button" @pointerdown.prevent @click="keyboardDraft = ''">丢弃</button>
        </form>
        <div v-if="keyboardMode === 'shortcuts'" class="remote-keyboard__extras" aria-label="组合键">
          <button v-for="[label, keys] in extraKeys.filter(([, keys]) => keys.length > 1)" :key="label" type="button" :disabled="!keyboardAllowed" @click="pressRemoteKey(keys)">{{ label }}</button>
        </div>
        <div v-if="keyboardMode === 'computer'" class="remote-keyboard__extras" aria-label="电脑按键">
          <button v-for="[label, key] in commonKeys" :key="key" type="button" :disabled="!keyboardAllowed" @click="pressRemoteKey([key])">{{ label === 'Backspace' ? '退格' : '回车' }}</button>
          <button v-for="[label, keys] in extraKeys.filter(([, keys]) => keys.length === 1)" :key="label" type="button" :disabled="!keyboardAllowed" @click="pressRemoteKey(keys)">{{ label }}</button>
        </div>
      </CoreMessageSurface>
      <div v-if="mouseWithKeyboard || (enhanced && !viewOnly && (showMouse || explicitPointer) && (toolbarVisible || dockOpen) && !panel)"
        class="remote-mouse" role="group" aria-label="鼠标按键">
        <button class="remote-action" type="button" :disabled="!canInput()" @pointerdown="preserveImeFocus" @click="clickAtCursor('left')">左键</button>
        <button class="remote-action" type="button" :disabled="!canInput()" @pointerdown="preserveImeFocus" @click="clickAtCursor('right')">右键</button>
      </div>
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
    <RemoteFileTransfer v-if="filesOpen" :service="fileTransferService" @close="closeFiles" />
  </Teleport>
</template>

<style scoped>
.remote-recovery-badge {
  position: absolute;
  z-index: 4;
  top: calc(12px + var(--mobile-header-offset, env(safe-area-inset-top, 0px)));
  inset-inline: 0;
  margin: 0 auto;
  width: max-content;
  max-width: calc(100% - 24px);
  padding: 6px 11px;
  border-radius: 999px;
  corner-shape: var(--sunday-g2-corner, superellipse(2));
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
  corner-shape: round;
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
  --remote-dock-width: 64px;
  --remote-dock-center: calc((100% + var(--mobile-header-offset, env(safe-area-inset-top, 0px)) - var(--native-safe-area-bottom, env(safe-area-inset-bottom, 0px))) / 2);
  position: fixed;
  inset: 0;
  z-index: var(--z-modal, 700);
  display: flex;
  flex-direction: column;
  padding-top: var(--mobile-header-offset, env(safe-area-inset-top, 0px));
  padding-bottom: var(--native-safe-area-bottom, env(safe-area-inset-bottom, 0px));
  color: var(--viewer-text);
  background: var(--theme-main-background, var(--viewer-bg));
}
:global(html.sunday-original-native-compositing), :global(html.sunday-original-native-compositing body) {
  background: transparent !important;
}
:global(html.sunday-original-native-compositing body > #app) { visibility: hidden; }
.remote-original-native .remote-screen canvas { background: transparent; opacity: 0; aspect-ratio: var(--frame-aspect); }
.sunday-remote-desktop.remote-original-frame, .remote-original-frame .remote-screen { background: transparent; }
.remote-original-native .remote-info { position: absolute; inset: max(64px, var(--mobile-header-offset, 0px)) 0 0; z-index: 1; }
.remote-with-keyboard { --remote-dock-center: max(80px, calc((100% - var(--native-keyboard-inset, 0px)) / 2)); padding-bottom: max(var(--native-keyboard-inset, 0px), var(--native-safe-area-bottom, 0px)); }
.remote-keyboard { position:relative; z-index:3; min-height:0; flex:none; margin-inline:var(--space-2, 8px); }
.remote-keyboard :deep(.message-surface__body) { display:grid; gap:4px; padding:5px 8px; }
.remote-keyboard__form, .remote-keyboard__tabs, .remote-keyboard__extras { display:flex; gap:4px; width:min(100%, 760px); margin-inline:auto; }
.remote-keyboard[hidden] { display:none; }
.remote-keyboard__tabs > :not(:last-child), .remote-keyboard__extras > * { flex:1; }
.remote-input-chrome { display: contents; }
/* The existing buttons join the IME's first row; they never resize the
   remote surface or float over the keyboard. Native safe inset stays on the viewer. */
.remote-input-chrome--keyboard {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: start;
  column-gap: 4px;
  flex: none;
  padding-block: 5px;
  padding-inline: max(8px, env(safe-area-inset-left), calc((100% - 760px) / 2))
    max(8px, env(safe-area-inset-right), calc((100% - 760px) / 2));
}
.remote-input-chrome--keyboard .remote-keyboard { min-width: 0; padding: 0; border: 0; }
.remote-input-chrome--keyboard .remote-keyboard__tabs > button {
  min-width: 0; padding-inline: 3px; white-space: nowrap;
}
.remote-input-chrome--keyboard .remote-mouse { position: static; gap: 4px; z-index: 3; }
.remote-input-chrome--keyboard .remote-mouse > button { min-width: 44px; padding-inline: 6px; }
.remote-input-chrome--keyboard .remote-keyboard__tabs > button:last-child { min-width: 44px; }
@media (max-width: 345px) {
  .remote-input-chrome--keyboard .remote-keyboard__tabs > button:not(:last-child) { padding-inline: 1px; }
}
.remote-keyboard__tabs > :last-child { display:grid; place-items:center; min-width:44px; }
.remote-keyboard__tabs button[aria-pressed=true] { background:#355480; }
.remote-keyboard__form { align-items:center; justify-content:center; }
.remote-keyboard__ime { position:absolute; left:50%; bottom:4px; opacity:0; width:1px; height:1px; min-height:0!important; padding:0!important; margin:0; pointer-events:none; }
.remote-keyboard__extras { flex-wrap:wrap; max-height:88px; overflow:auto; }
.remote-keyboard__extras > * { min-width:46px; }
.remote-keyboard input, .remote-keyboard button { border:1px solid #52627a; border-radius:6px; background:#222c3c; color:#f3f6fc; min-height:44px; font:inherit; }
.remote-keyboard input { flex:1; min-width:0; padding:0 10px; font-size:16px; }
.remote-keyboard button { font-size:12px; padding:0 9px; }
.remote-keyboard button:disabled { opacity:.48; }
.remote-keyboard p { margin:0; padding-inline:8px; color:#ffc5c5; font-size:12px; }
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
.remote-controls button { flex: 0 1 180px; display: inline-flex; align-items: center; justify-content: center; gap: 8px; min-width: 0; min-height: 44px; border: 0; border-radius: 8px; corner-shape: var(--sunday-g2-corner, superellipse(2)); color: var(--viewer-text); background: transparent; font: inherit; font-size: 13px; cursor: pointer; }
.remote-controls button:hover, .remote-controls button[aria-pressed=true] { color: #b6d0fb; background: #263248; }
.remote-controls button:disabled { opacity: .45; cursor: default; }
.remote-screen--positioning, .remote-screen--positioning img, .remote-screen--positioning canvas { touch-action: none; }
.remote-pointer { position: fixed; z-index: 1; user-select: none; pointer-events: none; color: #fff; fill: #202a3a; filter: drop-shadow(0 1px 2px #000a); transform: translate(-3px, -3px); }
.remote-stats-shell.message-surface { position: absolute; top: calc(var(--mobile-header-offset, env(safe-area-inset-top, 0px)) + 10px); inset-inline-start: max(10px, env(safe-area-inset-left)); pointer-events: none; z-index: 1; }
.remote-bars-visible .remote-stats-shell { top: calc(var(--mobile-header-offset, env(safe-area-inset-top, 0px)) + 67px); }
.remote-stats { display: flex; padding: 5px 9px; line-height: 1.4; }
.remote-stats--native { max-width: calc(100% - 20px); }
.remote-mouse { display: flex; gap: 7px; z-index: 1; position: absolute; right: 14px; bottom: calc(var(--native-safe-area-bottom, 0px) + 78px); }
.remote-feedback { position: absolute; bottom: calc(var(--native-safe-area-bottom, 0px) + 75px); left: 12px; margin: 0; z-index: 1; color: #ffc5c5; background: #1a212d; padding: 8px; border-radius: 6px; corner-shape: var(--sunday-g2-corner, superellipse(2)); }

.remote-toolbar h2 { margin: 0; flex: 1; min-width: 0; font-size: 16px; font-weight: 650; }
.remote-live { display: inline-flex; align-items: center; gap: 6px; white-space: nowrap; font-size: 12px; color: #9fe3c2; padding: 5px 9px; border-radius: 999px; corner-shape: var(--sunday-g2-corner, superellipse(2)); background: #234036; }
.remote-enabling, .remote-toolbar__recovery { font-size: 12px; color: var(--viewer-muted); }
.remote-toolbar__recovery { text-align: end; }
.remote-live i { width: 6px; height: 6px; border-radius: 50%; corner-shape: round; background: currentColor; }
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
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  color: var(--viewer-text);
  background: #252b35;
  font-family: inherit;
  line-height: 1.25;
  font-size: 13px;
  font-weight: 600;
  white-space: nowrap;
  cursor: pointer;
}
.remote-action:hover { background: #303947; }
.remote-action:active { background: #394555; }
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
  --connection-line: var(--viewer-line);
  --connection-alert: #ff9ca6;
  background: var(--viewer-bg); flex: 1; min-height: 0; overflow: auto; display: grid; justify-items: center; align-content: safe center; gap: 10px; padding: 24px 18px; text-align: center; }
.remote-info__icon { display: grid; place-items: center; width: 54px; height: 54px; border: 1px solid var(--viewer-line); border-radius: 12px; corner-shape: var(--sunday-g2-corner, superellipse(2)); color: #a9c6fa; background: #222a38; }
.remote-info h3 { margin: 4px 0 0; font-size: 17px; color: var(--viewer-text); }
.remote-info p { margin: 0; color: var(--viewer-muted); line-height: 1.55; font-size: 14px; max-width: 26em; text-wrap: pretty; }
.remote-retry { margin-top: 6px; }
@media (max-width: 330px) { .remote-hint { visibility: hidden; } }
</style>
