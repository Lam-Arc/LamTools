import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { lightAndroidBarSurface, synchronizeAndroidSystemBars } from '../src/core-app/androidSystemBars'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const read = (relative: string) => readFileSync(resolve(__dirname, '..', relative), 'utf8')
const tick = () => new Promise<void>(resolve => setTimeout(resolve, 0))
function append(className: string, id?: string) {
  const node = document.createElement('section')
  node.className = className
  if (id) node.id = id
  document.body.append(node)
  return node
}

describe('Android native system bar surface contrast', () => {
  beforeEach(() => {
    document.body.innerHTML = ''
    document.documentElement.style.setProperty('--theme-main-solid', '#fdfbf7')
  })
  afterEach(() => {
    document.body.innerHTML = ''
    document.documentElement.style.removeProperty('--theme-main-solid')
  })

  it('uses dark icons for themes with light main surfaces but never on dark remote video or boot', () => {
    expect(lightAndroidBarSurface(document)).toBe(true)
    const boot = append('', 'boot-screen')
    expect(lightAndroidBarSurface(document)).toBe(false)
    boot.remove()
    const viewer = append('sunday-remote-desktop remote-original-frame')
    expect(lightAndroidBarSurface(document)).toBe(false)
    const files = append('remote-files')
    expect(lightAndroidBarSurface(document)).toBe(true)
    files.remove()
    expect(lightAndroidBarSurface(document)).toBe(false)
    viewer.remove()
    document.documentElement.style.setProperty('--theme-main-solid', '#101217')
    expect(lightAndroidBarSurface(document)).toBe(false)
  })

  it('synchronizes open, error, file browser, close, and a live theme change', async () => {
    const send = vi.fn(async (_light: boolean) => undefined)
    const stop = synchronizeAndroidSystemBars(send)
    try {
      await tick()
      const viewer = append('sunday-remote-desktop')
      await tick()
      viewer.classList.add('remote-original-frame')
      await tick()
      const files = append('remote-files')
      await tick()
      files.remove()
      await tick()
      viewer.remove()
      await tick()
      document.documentElement.style.setProperty('--theme-main-solid', '#101217')
      await tick()
      expect(send.mock.calls.map(args => args[0])).toEqual([true,false,true,false,true,false])
    } finally { stop() }
  })

  it('serializes a delayed native reply so a closed viewer restores the current theme', async () => {
    let release: (() => void) | undefined
    const send = vi.fn((light: boolean) =>
      light ? Promise.resolve() : new Promise<void>(resolve => { release = resolve }))
    const stop = synchronizeAndroidSystemBars(send)
    try {
      await tick()
      const viewer = append('sunday-remote-desktop')
      await tick()
      viewer.remove()
      await tick()
      expect(send.mock.calls.map(args => args[0])).toEqual([true,false])
      release!()
      await tick()
      expect(send.mock.calls.map(args => args[0])).toEqual([true,false,true])
    } finally { stop() }
  })

  it('retries a failed command on focus without blocking the workbench', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
    const send = vi.fn<(light: boolean) => Promise<unknown>>()
      .mockRejectedValueOnce(new Error('host not ready')).mockResolvedValue(undefined)
    const stop = synchronizeAndroidSystemBars(send)
    try {
      await tick()
      window.dispatchEvent(new Event('focus'))
      await tick()
      expect(send.mock.calls.map(args => args[0])).toEqual([true,true])
    } finally { stop(); warn.mockRestore() }
  })

  it('wires native bar appearance to the Android host and reapplies without hiding system bars', () => {
    const main = read('../android-host/android-src/com/lamtools/sunday/core/MainActivity.kt')
    expect(main).toContain('bars.isAppearanceLightStatusBars = lightSystemBarSurface')
    expect(main).toContain('bars.isAppearanceLightNavigationBars = lightSystemBarSurface')
    expect(main).toMatch(/override fun onResume\(\)\s*\{\s*super.onResume\(\)\s*applySystemBarAppearance\(\)/)
    expect(main).toMatch(/override fun onWindowFocusChanged[\s\S]*?if \(hasFocus\) applySystemBarAppearance\(\)/)
    expect(main).not.toContain('hide(WindowInsetsCompat.Type.systemBars()')
    const host = read('../android-host/src-tauri/src/lib.rs')
    expect(host).toContain('window_system_bars,')
    expect(host).toMatch(/if light_surface \{ "systemBarsOnLightSurface" \} else \{ "systemBarsOnDarkSurface" \}/)
    expect(read('src/core-app/main-android.ts')).toContain("invoke('window_system_bars', { lightSurface })")
  })

  it('reserves actual native insets and keeps native video transparent between the dark bar strips', () => {
    const viewer = read('src/components/SundayRemoteDesktop.vue')
    expect(viewer).toContain('--remote-safe-top: max(var(--mobile-header-offset, 0px), var(--native-safe-area-top, 0px), env(safe-area-inset-top, 0px));')
    expect(viewer).toContain('--remote-safe-bottom: max(var(--native-safe-area-bottom, 0px), env(safe-area-inset-bottom, 0px));')
    expect(viewer).toMatch(/padding-top: var\(--remote-safe-top\)/)
    expect(viewer).toMatch(/padding-bottom: var\(--remote-safe-bottom\)/)
    expect(viewer).toContain('transparent var(--remote-safe-top) calc(100% - var(--remote-safe-bottom))')
    expect(viewer).toContain('.remote-original-frame .remote-screen { background: transparent; }')
    expect(read('src/styles/android-frame.css')).toContain('--remote-system-bars-background: var(--viewer-bg)')
  })
})