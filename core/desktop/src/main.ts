import './frontendConsoleLog'
import { handleDesktopContextMenu } from '@/components/context-menu/desktop-editing'
import { waitForBackendApiBase } from './backendReady'
import { createDesktopFilePicker } from '@/app/desktopFilePicker'
import { convertFileSrc, invoke } from '@tauri-apps/api/core';
import { listen } from '@tauri-apps/api/event'
import { createApp } from 'vue'
import { createDirectTransport } from '@/transport/index.ts'
import { createLamToolsRuntime } from '@/app/runtime.ts'
import LamToolsApp from '@/app/LamToolsApp.vue'
import { setPluginAssetBase } from '@/plugins/assets'
import { installDesktopSubtitleLink } from '@/speech/desktopSubtitleLink'
import { realtimeModeControllerKey } from '@/speech/realtimeModeController'
import { desktopRealtimeController } from './realtimeSession'
import {
  completeStartupSplash,
  showStartupFailure,
  startStartupSplash,
} from '@/motion/startupSplash.ts'

// Keep app menus on ordinary surfaces; editable fields keep the WebView's
// real clipboard commands and undo unless a surface supplies its own editor menu.
window.addEventListener('contextmenu', handleDesktopContextMenu, { capture: true })

startStartupSplash()

// Applying Acrylic in tauri.conf paints a solid gray native surface before
// WebView2 has produced its transparent first frame. Enable it only after the
// centered mark has been composited once, so startup begins transparently.
window.requestAnimationFrame(() => {
  if (typeof (window as any).__TAURI_INTERNALS__ !== 'object') return
  void invoke('enable_startup_glass').catch((error) => {
    console.warn('[Main] startup glass effect unavailable:', error)
  })
})

function isTauriRuntime(): boolean {
  return typeof (window as any).__TAURI_INTERNALS__ === 'object'
}

const startupAbort = new AbortController()
window.addEventListener('pagehide', () => startupAbort.abort(), { once: true })
async function resolveBackendApiBase(): Promise<string | null> {
  if (!isTauriRuntime()) return null
  return waitForBackendApiBase(() => invoke('get_api_base'), { signal: startupAbort.signal })
}

async function init() {
  const apiBase = await resolveBackendApiBase()
  // user:“那你重启吧”+(重启后所有插件资源连接 Rust 选择的实际后台端口)。
  setPluginAssetBase(apiBase)
  if (apiBase) {
    // In Tauri, wait for Rust to publish the dynamically chosen backend port
    // before constructing the direct transport. Packaged windows never rely
    // on a relative Core URL.
  } else {
    console.log('[Main] Not running in Tauri, using default API base');
  }

  // Packaged app version (from tauri.conf.json). The settings "关于与更新"
  // section reads this instead of hardcoding a string; it stays undefined in
  // plain-browser dev so the UI falls back to its own placeholder.
  try {
    const info = await invoke<{ name: string; version: string }>('get_app_info');
    (window as any).__LAMTOOLS_APP_VERSION__ = info.version;
  } catch {
    console.log('[Main] get_app_info unavailable, version stays undefined');
  }

  // Local file URL resolver (asset protocol): artifact previews read files
  // straight from disk (.lam/artifacts/...) instead of round-tripping HTTP.
  // Falls back to undefined in plain browsers (dev via vite).
  (window as any).__LAMTOOLS_FILE_SRC__ = (absolutePath: string): string => {
    try {
      return convertFileSrc(absolutePath);
    } catch (e) {
      console.error('[Main] convertFileSrc failed:', e);
      return '';
    }
  };

  // Window controls: invoke custom Rust commands
  (window as any).__LAMTOOLS_MINIMIZE = () => invoke('minimize_window');
  (window as any).__LAMTOOLS_TOGGLE_MAXIMIZE = () => invoke('toggle_maximize_window');
  (window as any).__LAMTOOLS_CLOSE = () => invoke('close_window');

  await Promise.all([
    listen<boolean>('lamtools://window/maximize-hover', ({ payload }) => {
      window.dispatchEvent(new CustomEvent('lamtools:maximize-hover', { detail: payload }))
    }),
    listen<boolean>('lamtools://window/maximize-press', ({ payload }) => {
      window.dispatchEvent(new CustomEvent('lamtools:maximize-press', { detail: payload }))
    }),
    listen('lamtools://window/maximize-click', () => invoke('toggle_maximize_window')),
  ])

  // user:“若此附件真实存在于计算机则添加绝对路径”+(原生拖入保留路径，不转成临时字节附件)。
  await listen<{ paths: string[] }>('tauri://drag-drop', ({ payload }) => {
    window.dispatchEvent(new CustomEvent('lamtools:drop-files', { detail: payload.paths }))
  })

  // Native directory picker: returns selected path or null (cancelled)
  ;(window as any).__LAMTOOLS_PICK_DIRECTORY = async (): Promise<string | null> => {
    return await invoke<string | null>('pick_directory')
  }

  // Open an external URL in the OS default browser. Returns true on success.
  // Frontend link handlers call this instead of letting the webview
  // navigate, which would turn the app window into a browser.
  ;(window as any).__LAMTOOLS_OPEN_URL__ = async (url: string): Promise<boolean> => {
    try {
      await invoke('open_external_url', { url })
      return true
    } catch (e) {
      console.error('[Main] open_external_url failed:', e)
      return false
    }
  }

  // Shut the app down for real (the tray close request only hides the window).
  // The install hand-off needs this: the installer is already running and
  // cannot replace this app's files while it is up.
  ;(window as any).__LAMTOOLS_QUIT__ = async (): Promise<void> => {
    await invoke('quit_app')
  }

  // Diagnostic: verify custom commands are registered
  try {
    const pong = await invoke<string>('ping');
    console.log('[Main] ping:', pong);
  } catch (e) {
    console.error('[Main] ping failed:', e);
  }

  if (!apiBase) throw new Error('Sunday backend API unavailable')
  // user:“全部处理并继续寻找”+(Core 换端口时，重新绑定所有使用旧地址的本机界面服务)。
  const reload = () => {
    if (startupAbort.signal.aborted) return
    startupAbort.abort()
    window.location.reload()
  }
  const unlisten = await listen('backend-address-changed', reload)
  if (startupAbort.signal.aborted) {
    unlisten()
    return
  }
  startupAbort.signal.addEventListener('abort', unlisten, { once: true })
  // user:“优化现有的，但是不加新功能”+(注册监听时可能恰逢重启，同端口恢复也要继续启动。)
  const currentBase = await resolveBackendApiBase()
  if (startupAbort.signal.aborted) return
  if (!currentBase) throw new Error('Sunday backend API unavailable')
  if (currentBase !== apiBase) {
    reload()
    return
  }
  const transport = createDirectTransport({ apiBase: `${apiBase}/api/core` })
  const runtime = createLamToolsRuntime({
    transport,
    platform: 'desktop',
    capabilities: {
      filePicker: true,
      // user:“修”+(聊天附件保留原件路径选择，同时恢复资料库上传需要的文件字节选择)。
      files: createDesktopFilePicker(() => invoke<string[] | null>('pick_files')),
      notifications: true,
      desktopWindow: true,
      sessionExports: {
        saveFullArchive: (sessionId, suggestedFilename) => invoke<string | null>(
          'export_session_archive',
          { sessionId, suggestedFilename },
        ),
      },
    },
  })
  const disconnectSubtitleLink = installDesktopSubtitleLink(apiBase)
  window.addEventListener('pagehide', disconnectSubtitleLink, { once: true })
  const application = createApp(LamToolsApp, { runtime })
  application.provide(realtimeModeControllerKey, desktopRealtimeController(apiBase))
  application.mount('#app')
  completeStartupSplash()

  // user:“启动、退出、隐藏、恢复、休眠/暂停及异常重启路径完整”+
  // (上次开着桌宠就恢复：由 Rust 侧读配置决定，没配角色的人不会被凭空开窗。)
  void invoke<boolean>('pet_autostart')
    .then((opened) => {
      if (opened) console.log('[Main] desktop pet overlay restored')
    })
    .catch((error) => {
      console.warn('[Main] desktop pet autostart failed:', error)
    })
}

// user:“dev 界面一直卡在加载中”+(启动流程任何一步抛错都要给出可见原因，
// 不能因为一个未捕获异常就让启动画面无限转圈)。
void init().catch((error) => {
  if (startupAbort.signal.aborted) return
  startupAbort.abort()
  showStartupFailure(error)
});
