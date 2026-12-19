
/** Tiny screen change detector: do not repeatedly encode an idle desktop. */
export function screenThumbnail(rgba: Uint8ClampedArray): Uint8Array {
  const luma = new Uint8Array(rgba.length / 4)
  for (let i = 0; i < luma.length; i++) {
    const j = i * 4
    luma[i] = (77 * rgba[j] + 150 * rgba[j + 1] + 29 * rgba[j + 2]) >>> 8
  }
  return luma
}
export function screenDifference(before: Uint8Array | undefined, after: Uint8Array) {
  if (!before || before.length !== after.length || !after.length) return { mean: 255, changed: 1 }
  let changed = 0, total = 0
  for (let i = 0; i < after.length; i++) {
    const diff = Math.abs(before[i] - after[i])
    total += diff
    if (diff >= 12) changed++
  }
  return { mean: total / after.length, changed: changed / after.length }
}
export function nextScreenSample(before: Uint8Array | undefined, after: Uint8Array, sinceMs: number, observing: boolean) {
  if (!before) return true
  if (sinceMs < (observing ? 450 : 1000)) return false
  const d = screenDifference(before, after)
  return d.mean >= 3.1 || d.changed >= .038 || (observing && sinceMs >= 2500)
}


/** Main-WebView IPC only. Each request is bound to the monitor selected at mode entry. */
export type ScreenIpc = <T>(command: string, args: Record<string, unknown>) => Promise<T>
export type ScreenPixels = { width: number; height: number; rgba: Uint8ClampedArray<ArrayBuffer> }
export type NativeScreenSource = {
  monitor: [number, number, number, number]
  capture(small: boolean): Promise<ScreenPixels>
  stop(): Promise<void>
}

export async function beginWindowsScreen(id: string, invoke: ScreenIpc): Promise<NativeScreenSource> {
  const monitor = await invoke<NativeScreenSource['monitor']>('realtime_screen_begin', { id })
  if (!Array.isArray(monitor) || monitor.length !== 4 || !monitor.every(Number.isInteger)
      || monitor[2] <= 0 || monitor[3] <= 0) throw Error('无法读取实时共享显示器位置。')
  let stopped = false
  return {
    monitor,
    async capture(small) {
      if (stopped) throw Error('实时屏幕共享已停止。')
      const raw = await invoke<ArrayBuffer>('realtime_screen_capture', { id, small })
      if (stopped || !(raw instanceof ArrayBuffer) || raw.byteLength < 8) {
        throw Error('无法读取实时屏幕画面。')
      }
      const header = new DataView(raw)
      const width = header.getUint32(0, true), height = header.getUint32(4, true)
      const validSize = small ? width === 48 && height === 27
        : width > 0 && height > 0 && Math.max(width, height) <= 896
      if (!validSize || raw.byteLength !== 8 + width * height * 4) {
        throw Error('实时屏幕画面尺寸无效。')
      }
      return { width, height, rgba: new Uint8ClampedArray(raw, 8) }
    },
    async stop() {
      if (stopped) return
      stopped = true
      await invoke('realtime_screen_stop', { id })
    },
  }
}
