// 说明：(指针预测只影响本地显示，键盘占用只计算窗口里真正被遮住的部分)。
export function predictPointer(position: number, delta: number, elapsed: number) {
  return elapsed > 0 && elapsed <= 40 && Math.abs(delta) >= 2
    ? position + Math.max(-8, Math.min(8, delta * Math.min(1, 6 / elapsed))) : position
}
export function keyboardOverlap(height: number, visible: number, offset: number, scale: number) {
  if (Math.abs(scale - 1) > .01 || visible <= 0) return 0
  return Math.max(0, Math.round(height - visible - Math.max(0, offset)))
}

export type FrameRate = 30 | 60
type Preferences = {
  side: 'left' | 'right'
  mode: 'trackpad' | 'pointer'
  sensitivity: number
  stats: boolean
  mouse: boolean
  smart: boolean
  full: boolean
  adaptive: boolean
  rate?: FrameRate
}
// 说明：(按电脑保存显示和手势偏好，只读写明确允许的设置，权限和输入内容不参与)。
const key = (peer: string) => 'sunday.remote.viewer.v1.' + peer
export function loadViewerPreferences(peer?: string): Preferences {
  let p: Partial<Preferences> = {}
  try { if (peer) p = JSON.parse(localStorage.getItem(key(peer)) || '{}') ?? {} } catch { /* storage optional */ }
  return {
    side: p.side === 'left' ? 'left' : 'right', mode: p.mode === 'pointer' ? 'pointer' : 'trackpad',
    sensitivity: typeof p.sensitivity === 'number' && p.sensitivity >= 50 && p.sensitivity <= 200 && p.sensitivity % 10 === 0 ? p.sensitivity : 100,
    stats: p.stats === true, mouse: p.mouse === true, smart: p.smart !== false, full: p.full !== false,
    adaptive: p.adaptive !== false, rate: p.rate === 30 || p.rate === 60 ? p.rate : undefined,
  }
}
export function saveViewerPreferences(peer: string | undefined, prefs: Preferences) {
  try { if (peer) localStorage.setItem(key(peer), JSON.stringify(prefs)) } catch { /* optional */ }
}

// 说明：(低帧率也可能只是静止桌面，仅用持续的延迟或丢包判断网络，恢复比降档更保守)。
export class LinkQuality {
  private last = -Infinity
  private slow = 0
  private good = 0
  weak = false
  sample(ms: number, rtt: number | null, loss: number | null) {
    if (rtt == null && loss == null || !Number.isFinite(ms) || ms - this.last < 750) return false
    if (ms - this.last > 6000) {
      this.slow = this.good = 0
      this.weak = false
    }
    this.last = ms
    this.slow = (rtt ?? 0) >= 250 || (loss ?? 0) >= 45000 ? this.slow + 1 : 0
    this.good = (rtt ?? 0) < 150 && (loss ?? 0) < 15000 ? this.good + 1 : 0
    if (this.slow >= 3) this.weak = true
    if (this.good >= 6) this.weak = false
    return true
  }
  get stable() { return this.good >= 10 }
}
