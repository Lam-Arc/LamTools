import { isAwaitingApproval, isUsable, type LayeredStatus } from '@/app/remoteReconnect'

const key = 'sunday.android.open-remote-once'
const ttl = 60_000

/** A desktop viewer opened from the local workspace does not select a remote workbench. */
export function createDesktopWorkbenchOwnership() {
  let choosingDesktop = false
  let choseToKeepLocal = false
  return {
    begin() { choosingDesktop = true },
    finish(keepLocal: boolean) {
      choosingDesktop = false
      choseToKeepLocal ||= keepLocal
    },
    blocksAutomaticSwitch() { return choosingDesktop || choseToKeepLocal },
  }
}

// Page runtime only: explicitly switching workbench/reloading starts a fresh policy.
export const desktopWorkbenchOwnership = createDesktopWorkbenchOwnership()

export function canReuseDesktopLink(workbenchPeer: string | undefined, selectedPeer: string): boolean {
  return Boolean(selectedPeer) && (!workbenchPeer || workbenchPeer === selectedPeer)
}

export function hasCurrentDesktopLink(status: LayeredStatus | null, selectedPeer: string): boolean {
  if (!selectedPeer || status?.peer !== selectedPeer || status.connected !== true ||
      status.connecting === true || status.view === 'offline' || status.reason === 'device_rejected' ||
      status.reason === 'transport_down') return false
  // Agent-chat resume and its Core probe are not the remote-desktop route.
  // The exact native device must still be authenticated and actively connected.
  // The existing scoped desktop /request then proves its own Core availability
  // and rechecks control permission; no generic chat failure decides either.
  return status.layers
    ? status.layers.transport === true && status.layers.device === 'authenticated'
    : isUsable(status)
}

export function queueRemoteDesktop(peer: string, diagnosticStream?: string): void {
  try {
    sessionStorage.removeItem('sunday.p2p.switched')
    sessionStorage.setItem(key, JSON.stringify({ peer, expires: Date.now() + ttl,
      ...(/^[a-f0-9]{24}$/.test(diagnosticStream ?? '') ? { diagnosticStream } : {}) }))
  } catch { /* switching still works if temporary storage is unavailable */ }
}

export function takeRemoteDesktopHandoff(): { peer: string; diagnosticStream?: string } | undefined {
  try {
    const value = sessionStorage.getItem(key)
    sessionStorage.removeItem(key)
    if (!value) return
    const request = JSON.parse(value)
    if (typeof request?.peer !== 'string' || !request.peer || !(request.expires > Date.now())) return
    return { peer: request.peer,
      ...(typeof request.diagnosticStream === 'string' && /^[a-f0-9]{24}$/.test(request.diagnosticStream)
        ? { diagnosticStream: request.diagnosticStream } : {}) }
  } catch { return undefined }
}

export function takeRemoteDesktop(): string {
  return takeRemoteDesktopHandoff()?.peer ?? ''
}

export function androidPairingName(): string {
  const model = /Android [^;)]*;\s*([^;)]+?)\s+Build\//i.exec(navigator.userAgent)?.[1]?.trim()
  return (model || (Math.min(window.screen.width, window.screen.height) >= 600 ? 'Android 平板' : 'Android 手机')).slice(0, 64)
}

// Native preparation can stall before its async timeout gets another turn.
// Keep the visible flow independently bounded; this never approves or opens
// a native connection, and late IPC completion cannot reach the view handler.
export function remoteAttemptId(): string {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0')).join('')
}

export async function watchDesktopDial<T>(request: Promise<T>, nativeBudgetMs: number, slow: () => void, signal?: AbortSignal): Promise<T> {
  const warn = setTimeout(slow, 5000)
  let limit: ReturnType<typeof setTimeout> | undefined
  let abort: (() => void) | undefined
  try {
    return await Promise.race([request, new Promise<never>((_, reject) => {
      abort = () => reject(new DOMException('Desktop connection canceled', 'AbortError'))
      signal?.addEventListener('abort', abort, { once: true })
      if (signal?.aborted) abort()
      else limit = setTimeout(() => reject(new Error('Desktop connection timeout')), nativeBudgetMs + 1500)
    })])
  } finally {
    clearTimeout(warn)
    clearTimeout(limit)
    if (abort) signal?.removeEventListener('abort', abort)
  }
}

export function remoteConnectMessage(error: unknown, source: 'dial' | 'camera' = 'dial'): { wait?: true; text: string } {
  const message = String(error ?? '')
  if (isAwaitingApproval(message)) return { wait: true, text: '在电脑的「远程桌面」里确认这台设备。确认后会自动进入桌面。' }
  // Keep native privacy-safe diagnostics rather than collapsing the concrete source.
  if (message.includes('[P2P_DIAG ')) return { text: message }
  if (/拒绝|撤销|撤权|移除授权|pairing_rejected|device_revoked/i.test(message)) {
    return { text: '电脑没有授权这次连接。请在电脑上重新生成配对码，再试一次。' }
  }
  if (/过期|已经用过|已使用|expired|used ticket/i.test(message)) {
    return { text: '配对码已失效。请在电脑上重新生成配对码。' }
  }
  if (/超时|timeout|deadline has elapsed/i.test(message)) {
    return { text: '没连上电脑。确认电脑上的 Sunday 已开启，再重试。' }
  }
  if (/transport_down|network is unreachable|network_unreachable|host_unreachable|os error 10051/i.test(message)) {
    return { text: '到电脑的网络连接已断开。请确认两端联网、电脑 Sunday 已开启，再重试。' }
  }
  if (source === 'camera' || /相机|camera/i.test(message)) {
    return { text: '无法使用相机。可以粘贴电脑上的配对码。' }
  }
  return { text: '连接中断了。请检查电脑 Sunday 的「远程桌面」，然后重试。' }
}
