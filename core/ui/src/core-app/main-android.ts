import { createApp } from 'vue'
import { invoke } from '@tauri-apps/api/core'
import { getVersion } from '@tauri-apps/api/app'
import { listen } from '@tauri-apps/api/event'
import { createLamToolsRuntime } from '@/index.ts'
import { createIpcTransport } from '@/transport/ipcTransport.ts'
import { createRemoteTransport } from '@/transport/remoteTransport.ts'
import { ensureRemote, readKeepAlivePref, readTicket, readResumeTicket, remoteStatus, ticketDeviceId, isRuntimeDeviceChanging } from '../../android/app/remoteSession.ts'
import { isUsable } from '@/app/remoteReconnect.ts'
import { bootScreen, type BootProgressPayload } from './bootScreen.ts'
import LamToolsApp from '@/app/LamToolsApp.vue'
import { desktopWorkbenchOwnership } from './androidRemoteFlow.ts'
import { createAndroidUpdate } from './androidUpdate.ts'
import { synchronizeAndroidSystemBars } from './androidSystemBars.ts'
import '@/styles/android-frame.css'

/**
 * Android entry point.
 *
 * Same components, same projection, same composer as desktop: `LamToolsApp` is the
 * application. The only difference is the pipe underneath, which is Tauri IPC because a
 * listening socket would reachable by every other app on the device.
 *
 * The one thing this file adds over the desktop entry is the boot step: the app has to
 * start its own Linux runtime and wait for the Python core inside it to answer. That is
 * why the sequence is explicit instead of "connect and render".
 *
 * There is deliberately no configuration screen here. Model providers and models are
 * managed in the shared settings surface, exactly as on desktop; a second form that wrote
 * the same files would be a second source of truth for one decision.
 */

// 说明：(宿主状态决定这一层用哪条
// 通道：连着电脑就用隧道，没连就用本机 Core 的 IPC。界面是同一套，不复制)。
const transport = createIpcTransport()

const localCapabilities: import('@/app/runtime.ts').RuntimeCapabilities = {
  // The native picker stages files inside this phone's Core guest. Its paths are
  // valid only when that Core is also the attachment destination.
  filePicker: false,
  notifications: false,
  desktopWindow: false,
  localAppUpdate: createAndroidUpdate(invoke),
  files: {
    async pickPathBatch(options = {}) {
      return invoke<{ files: { name: string; path: string }[]; failed: { name: string; reason: string }[] }>(
        'pick_attachment_selection', { source: options.source ?? 'file', accept: options.accept ?? '' },
      )
    },
    async pickPaths(options: { source?: 'file' | 'photos' | 'camera'; multiple?: boolean; accept?: string } = {}) {
      // `multiple` is part of the shared contract but the Android picker always allows
      // several files, so it is not forwarded: an option that does nothing would be a
      // promise the platform cannot keep.
      const paths = await invoke<string[]>('pick_paths', {
        source: options.source ?? 'file',
        accept: options.accept ?? '',
      })
      return paths.length ? paths : null
    },
  },
}

/** A thrown value as text. `invoke` rejects with a string from the Rust side, and a
 *  non-Error object would otherwise render as "[object Object]" on the boot layer. */
function describeError(error: unknown): string {
  if (typeof error === 'string') return error
  if (error instanceof Error) return error.message
  return String(error)
}

// 说明：(分屏几何存在 localStorage 里，
// 重装 APK 不清应用数据，所以坏状态会一直带下去；启动时直接丢掉它，让分屏回默认)。
function clearStaleSplitState(): void {
  try {
    const doomed: string[] = []
    for (let index = 0; index < localStorage.length; index += 1) {
      const key = localStorage.key(index)
      if (key && key.endsWith(':split-workspace')) doomed.push(key)
    }
    for (const key of doomed) localStorage.removeItem(key)
  } catch {
    // Storage unavailable: there is nothing stale to clear.
  }
}

/**
 * 给数据通道加一道闸。
 *
 * 说明：“我定的要求是 5 秒以内”+(核心启动要几秒，
 * 界面不该干等它：先把界面挂出来，请求在这里排队，等核心能回答的那一刻再发出去)。
 */
function gateTransport<T extends object>(base: T, ready: Promise<unknown>): T {
  return new Proxy(base, {
    get(target, prop, receiver) {
      if (prop === 'request') {
        return async (...args: unknown[]) => {
          await ready.catch(() => undefined)
          const call = Reflect.get(target, prop) as (...a: unknown[]) => Promise<unknown>
          return call.apply(target, args)
        }
      }
      const value = Reflect.get(target, prop, receiver)
      return typeof value === 'function' ? (value as (...a: unknown[]) => unknown).bind(target) : value
    },
  })
}

/** 挂载前连通道，允许重试。
 *
 *  说明：(以前只连一次，一次失败整层报「界面启动失败」
 *  退出；事件通道在 Activity 重建后可能还没就绪，等一会儿再连就好了)。 */
async function connectWithRetry(target: { connect(): Promise<void> }, attempts = 5): Promise<void> {
  // 说明：(以前挂载前只连一次，失败就整层报「界面启动
  // 失败」退出；事件通道在 Activity 重建后可能还没就绪，等一会儿再连就好了)。
  let lastError: unknown
  for (let index = 0; index < attempts; index += 1) {
    try {
      await target.connect()
      return
    } catch (error) {
      lastError = error
      await new Promise((resolve) => window.setTimeout(resolve, 300 * (index + 1)))
    }
  }
  throw lastError
}

/** 核心启动也允许重来：宿主对已经在跑的 guest 是直接复用的，所以重入是安全的。 */
function startCoreOnce(attempts = 3): Promise<unknown> {
  let attempt = 0
  const run = async (): Promise<unknown> => {
    attempt += 1
    try {
      return await invoke('core_start')
    } catch (error) {
      if (attempt >= attempts) throw error
      await new Promise((resolve) => window.setTimeout(resolve, 1200 * attempt))
      return run()
    }
  }
  return run()
}

/** The wait before the first paint, reported honestly.
 *
 *  说明：(这里就是「随后接管」：启动层挂在 #app 外面，
 *  Vue 挂载清不掉它，只有首屏真的有内容了才淡出)。 */
/** 隧道真的连上时切过去，一次而已。
 *
 *  说明：(以前只等启动时那一次拨号的 promise：拨号晚于
 *  预算就再也没人切了，于是隧道已经连着，界面还停在本机、空着。这里改成听宿主的连接
 *  事件——只要有配对的票据、还没切过、用户也没主动选本机，就连上即切)。
 */
function switchToRemote(peer: string, alreadyRemote: () => boolean): void {
  if (!peer || isRuntimeDeviceChanging() || desktopWorkbenchOwnership.blocksAutomaticSwitch()) return
  if (alreadyRemote()) return
  if (!readTicket() || ticketDeviceId(readResumeTicket() || readTicket()) !== peer) return
  try {
    if (sessionStorage.getItem('sunday.p2p.switched') === peer) return
    sessionStorage.setItem('sunday.p2p.switched', peer)
  } catch {
    return
  }
  window.location.reload()
}

/** 连不上就过一会儿再试，直到连上或用户自己选回本机。
 *
 *  说明：“第一次连上后面就连不上”+(以前启动时只拨一次，20 秒没拨通
 *  就再也不试了，界面永远停在本机；电脑重启、换网之后手机只能重开应用。这里失败就退避
 *  重试，回到前台也再给一次，读到票据消失（用户主动选本机）才停)。
 */
let remoteLoopRunning = false

async function keepRemoteAlive(alreadyRemote: () => boolean): Promise<void> {
  if (remoteLoopRunning) return
  remoteLoopRunning = true
  let delay = 3_000
  try {
    // 说明：(以前一连上就退出循环，远程期间再断线就没人重连；
    // 只要还记着票据（用户没主动选本机），就一直守着。连着的时候只是隔一会儿确认一次)。
    while (readTicket()) {
      if (!alreadyRemote() && desktopWorkbenchOwnership.blocksAutomaticSwitch()) return
      const peer = await ensureRemote(25_000)
      if (peer) {
        // 说明：(隧道通了但电脑上的 Core 没起来时，
        // 继续留在本机，不能为了「看起来连上了」把界面切过去)。
        const status = await remoteStatus()
        if (isUsable(status)) {
          if (!alreadyRemote()) {
            switchToRemote(peer, alreadyRemote)
            return
          }
          delay = 3_000
          await new Promise((resolve) => window.setTimeout(resolve, 15_000))
          continue
        }
      }
      await new Promise((resolve) => window.setTimeout(resolve, delay))
      delay = Math.min(delay * 2, 30_000)
    }
  } finally {
    remoteLoopRunning = false
  }
}

async function boot(): Promise<void> {
  clearStaleSplitState()
  const screen = bootScreen()
  // The first line is set before anything can fail, so the layer never shows a stale
  // default while the host is already working.
  screen.phase('staging', '正在准备启动环境…')

  // Registered before `core_start` on purpose: the first progress event is emitted
  // inside that command (staging, then the unpack), and a listener attached afterwards
  // would miss exactly the part this screen exists to report.
  try {
    await listen<BootProgressPayload>('runtime-progress', (event) => {
      screen.apply(event.payload)
    })
  } catch (error) {
    // A missing event bridge must not stop the app from starting; the phase text simply
    // stays where it is.
    console.warn('[sunday] boot: cannot listen for runtime-progress', describeError(error))
  }

  // 先挂上「连上就切」的监听，再开始拨号：启动期间就拨通的那次也不能漏。
  let usingRemote = false
  try {
    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState !== 'visible') return
      if (!readTicket()) return
      void keepRemoteAlive(() => usingRemote)
    })
    await listen<{ phase?: string; ownedDesktopDial?: boolean }>('p2p-progress', (event) => {
      // An explicit remote desktop screen owns its own result. Never treat its
      // late progress as a startup/automatic workbench switch after it closes.
      if (event.payload?.phase !== 'connected' || event.payload.ownedDesktopDial === true) return
      void remoteStatus().then((status) => {
        if (!isUsable(status)) return
        switchToRemote(status?.peer ?? '', () => usingRemote)
      })
    })
  } catch (error) {
    console.warn('[sunday] boot: cannot listen for p2p-progress', describeError(error))
  }

  // 拨号和启动核心同时进行：连电脑要花的时间藏在核心启动里，不额外占用首屏。
  // 说明：(所以这两件事不能排队)。
  // 后台拨号不占界面时间，预算给足；连上了再重开一次切过去。
  const remoteAttempt = ensureRemote(20_000)
  // 启动核心不再挡在挂载前面：核心慢几秒，界面就先出来，数据等它。
  const coreReady = startCoreOnce()
  coreReady.catch(() => undefined)


  try {
    screen.phase('ready', '正在加载界面…')

    // 已经连着电脑就整条走隧道；连着的时候上面那次拨号已经成功；连不上就从这里拿到
    // null，界面用本机 Core，不再等第二次。
    // 说明：(界面永远不等拨号：宿主要是已经连着电脑就整条走隧道，
    // 否则先用本机把界面挂出来，拨号在后台继续，连上了再重开一次切过去)。
    const knownRemote = await remoteStatus()
    // 说明：(有配对票据且
    // 用户没关掉时，把连接放进前台服务，系统不会在后台把它随手冻结；没有票据就
    // 不展示一条无意义通知)。
    try {
      await invoke('connection_service_set', { enabled: Boolean(readTicket()) && readKeepAlivePref() })
    } catch {
      // 老宿主没有这个命令：连接照常可用，只是没有后台保活。
    }
    // 说明：(宿主给的四层结论是唯一依据；隧道在、
    // Core 没起来或会话没恢复，都先用本机，不能拿着一半的连接去读数据)。
    const peer = isUsable(knownRemote) && knownRemote?.peer && ticketDeviceId(readResumeTicket() || readTicket()) === knownRemote.peer ? knownRemote.peer : null
    usingRemote = peer !== null
    // 说明：(设备页以前拿隧道状态猜界面用的是哪一端：
    //  隧道连着就显示「当前：电脑」，可界面可能是启动时选的本机，两个说法互相矛盾。
    //  这里把界面的实际选择记下来，设备页照它显示)。
    try {
      localStorage.setItem('sunday.p2p.active', usingRemote ? (peer ?? 'local') : 'local')
    } catch {
      // 存储不可用只是少了这条提示，不影响连接。
    }
    // 拨号结果回来得晚也照样切；同时常驻重连循环，远程期间断线也能自己恢复。
    void remoteAttempt.then(async (late) => {
      if (!late || usingRemote) return
      const status = await remoteStatus()
      if (isUsable(status)) switchToRemote(late, () => usingRemote)
    })
    void keepRemoteAlive(() => usingRemote)
    const activeTransport = peer === null ? gateTransport(transport, coreReady) : createRemoteTransport(peer)
    // The PC cannot read this phone's guest path. Wry handles the shared DOM
    // picker with Android's system chooser and returns actual File objects.
    const capabilities = peer === null ? localCapabilities : {
      ...localCapabilities,
      filePicker: true,
      files: undefined,
      remote: { peer },
    }
    try { window.__LAMTOOLS_APP_VERSION__ = await getVersion() } catch { /* Update checks can still read PackageManager. */ }
    const runtime = createLamToolsRuntime({
      transport: activeTransport,
      platform: 'mobile',
      capabilities,
    })
    await connectWithRetry(activeTransport)
    // The window is edge to edge, so nothing resizes when the keyboard opens and nothing
    // reserves the status bar. The host publishes both heights; the shared layout already
    // reads these two variables, so there is no second layout engine here.
    // 说明：(状态栏那一截由宿主
    // 报上来，界面自己留位，不再压到系统栏下面)。
    const applyInsets = (payload: { keyboard?: unknown; top?: unknown; bottom?: unknown } | undefined) => {
      const root = document.documentElement
      const height = Number(payload?.keyboard ?? 0)
      const top = Number(payload?.top ?? 0)
      const bottom = Number(payload?.bottom ?? 0)
      if (!Number.isFinite(height) || height <= 0) root.style.removeProperty('--native-keyboard-inset')
      else root.style.setProperty('--native-keyboard-inset', `${height}px`)
      if (!Number.isFinite(top) || top <= 0) root.style.removeProperty('--native-safe-area-top')
      else root.style.setProperty('--native-safe-area-top', `${top}px`)
      // 说明：(底部安全区也由宿主报上来；
      //  WebView 里的 env(safe-area-inset-bottom) 在这里恒为 0，不能只靠它)。
      if (!Number.isFinite(bottom) || bottom <= 0) root.style.removeProperty('--native-safe-area-bottom')
      else root.style.setProperty('--native-safe-area-bottom', `${bottom}px`)
    }
    await listen<{ keyboard?: unknown; top?: unknown }>('insets', (event) => {
      applyInsets(event.payload)
    })
    // The first publish happens in `MainActivity.onCreate`, before this listener exists.
    // Without this read the interface starts with an empty safe-area variable and lays
    // its top controls under the status bar or the notch.
    try {
      applyInsets(await invoke<{ keyboard?: unknown; top?: unknown; bottom?: unknown }>('window_insets'))
    } catch (error) {
      console.warn('[sunday] insets: cannot read the first values', describeError(error))
    }

    // 说明：(系统返回键先问界面：界面能关掉
    // 当前整版视图就关，关不了才让宿主把任务放到后台。判断只有界面做得出来。
    await listen('back-request', () => {
      const handled = !window.dispatchEvent(new CustomEvent('sunday:back', { cancelable: true }))
      if (!handled) void invoke('app_background')
    })
    // 说明：(文件和工作区使用普通壳，只有带播放器的包才提供远程桌面入口)。
    // The wrapper owns both desktop actions and the one-shot desktop handoff.
    // A build without media must not expose any of them, even with a paired peer.
    const app = import.meta.env.VITE_SUNDAY_ANDROID_MEDIA
      ? createApp((await import('./AndroidApp.vue')).default, { runtime })
      : createApp(LamToolsApp, { runtime })
    const reportPaintError = (message: string) => {
      if (!document.getElementById('app')?.textContent?.trim()) {
        screen.fail(`界面加载失败。

${message}`)
      }
    }
    // Registered before mount: an async render error after a successful mount would
    // otherwise only reach the console, and the boot layer would fade onto a blank page.
    window.addEventListener('error', (event) => reportPaintError(event.message))
    window.addEventListener('unhandledrejection', (event) => {
      const reason = event.reason
      reportPaintError(reason instanceof Error ? reason.message : String(reason))
    })
    app.config.errorHandler = (error) => {
      reportPaintError(error instanceof Error ? error.message : String(error))
    }
    app.mount('#app')
    synchronizeAndroidSystemBars(lightSurface => invoke('window_system_bars', { lightSurface }))

    // 核心要是启动失败，启动层还在就当场说明；已经淡出就在控制台留下原因，
    // 界面上的请求会各自报出自己拿到的那条错误。
    coreReady.catch((error) => {
      const message = `核心启动失败。

${describeError(error)}`
      if (screen.visible) screen.fail(message)
      else console.error('[sunday] boot:', message)
    })


    // Not awaited: the boot layer leaves when the interface has painted, and nothing
    // after this point should wait for a fade.
    void screen.reveal()
  } catch (error) {
    screen.fail(`界面启动失败。\n\n${describeError(error)}`)
  }
}

void boot()
