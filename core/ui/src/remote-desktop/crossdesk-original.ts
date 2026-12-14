import type { OriginalDiagnosticRow } from './crossdesk-diagnostics'

/** A viewport for the existing Sunday UI, not a second video encoder/transport. */
type ViewportRect = Readonly<{ left: number; top: number; width: number; height: number }>
// 说明：(可见窗口与原图归一化裁切分开，原有边界检查不变)。
export type CrossDeskViewport = ViewportRect & Readonly<{ clip?: ViewportRect; crop?: ViewportRect }>
export type CrossDeskNativeState =
  // 说明：(输入密码与接收首帧分开计时)。
  | { kind: 'password-prompt' | 'password-submitted' | 'password-rejected' | 'password-cancelled' }
  | { kind: 'connecting' }
  | { kind: 'frame-submitted'; width: number; height: number }
  | { kind: 'ready-for-native-input' }
  | { kind: 'input-revoked' }
  | { kind: 'original-rate'; rate: number }
  | { kind: 'original-rate-result'; ticket: number; rate: number }
  | { kind: 'original-ending'; linkEpoch: number }
  | { kind: 'original-ended'; linkEpoch: number }
  | { kind: 'transport-ended'; cause: 'transport_timed_out'; linkEpoch: number }
  | { kind: 'ended' }
export type CrossDeskInput =
  | { op: 'drag'; from: { x: number; y: number }; point: { x: number; y: number } }
  | { op: 'move'; point: { x: number; y: number } }
  | { op: 'scroll'; point: { x: number; y: number }; delta: number }
  | { op: 'mouse'; point: { x: number; y: number }; button: 'left' | 'right' }
  | { op: 'keys'; keys: string[] }
  | { op: 'text'; text: string }

export interface CrossDeskNativeViewer {
  readonly linkEpoch?: number
  transportState?(): Promise<'live' | 'ended' | 'observing' | 'pending' | 'ready' | 'unknown'>
  authenticatedControl?(timeoutMs: number): Promise<boolean>
  viewport(rect: CrossDeskViewport): Promise<void>
  subscribe(listener: (state: CrossDeskNativeState) => void): () => void
  command(input: CrossDeskInput): Promise<boolean>
  clipboard?(text?:string):Promise<{text?:string|null;ok?:boolean}>
  haptic?():void
  setOriginalRate?(fps: 30 | 60): Promise<boolean>
  close(): Promise<void>
}

export const crossDeskOpenDiagnostics = [
  'android-link', 'android-signer', 'android-enroll', 'android-trust', 'android-bind',
  'android-signal-tunnel', 'android-view-owner', 'android-open', 'viewport-deferred',
] as const
export type CrossDeskOpenDiagnostic = typeof crossDeskOpenDiagnostics[number]

export interface CrossDeskNativePort {
  open(scope: Readonly<{ peer: string; session: string; managedRegistrationVersion?: 1 }>, viewport: () => CrossDeskViewport | undefined,
    signal: AbortSignal, diagnose?: (stage: CrossDeskOpenDiagnostic) => void,
    diagnostics?: (row: OriginalDiagnosticRow) => void): Promise<CrossDeskNativeViewer>
}

export function crossDeskInput(op: string, data?: Record<string, unknown>): CrossDeskInput | undefined {
  const point = data?.point as { x?: unknown; y?: unknown } | undefined
  const { x, y } = point ?? {}
  const validPoint = typeof x === 'number' && typeof y === 'number' && x >= 0 && x <= 1 && y >= 0 && y <= 1
    ? { x, y } : undefined
  if (op === 'move' && validPoint) return { op, point: validPoint }
  if (op === 'drag' && validPoint) {
    const start = crossDeskInput('move', {point:data?.from})
    if (start?.op === 'move') return {op, from:start.point, point:validPoint}
  }
  if (op === 'mouse' && validPoint && (data?.button === 'left' || data?.button === 'right')) {
    return { op, point: validPoint, button: data.button }
  }
  if (op === 'scroll' && validPoint && typeof data?.delta === 'number'
      && Number.isSafeInteger(data.delta) && Math.abs(data.delta) <= 12) {
    return { op, point: validPoint, delta: data.delta }
  }
  if (op === 'keys' && Array.isArray(data?.keys) && data.keys.length >= 1 && data.keys.length <= 5
      && data.keys.every(k => typeof k === 'string' && /^[a-z0-9-]{1,20}$/.test(k))) {
    return { op, keys: [...data.keys] as string[] }
  }
  if (op === 'text' && typeof data?.text === 'string' && data.text.length > 0 && data.text.length <= 4096) {
    return { op, text: data.text }
  }
  return undefined
}
