import { describe, expect, it, vi } from 'vitest'
import { defaultConfig, parseConfigText } from '@/pet/config.ts'
import { createPingRuntime } from '@/pet/ping/usePingRuntime.ts'
import { patchPingConfig, readPingConfig } from '@/pet/pingConfigRepository.ts'
import * as bridge from '@/pet/bridge.ts'
import { invoke } from '@tauri-apps/api/core'

vi.mock('@/pet/bridge.ts', () => ({ setPingHotkey: vi.fn(async () => undefined) }))
vi.mock('@tauri-apps/api/core', () => ({ invoke: vi.fn() }))
vi.mock('@tauri-apps/api/event', () => ({ emit: vi.fn(async () => undefined) }))

function runtime(config = defaultConfig()) {
  return createPingRuntime({
    config,
    overlay: { x: 0, y: 0, width: 1000, height: 1000, scale: 1 },
    monitors: () => [],
    cursor: { x: 500, y: 500 },
    getHost: () => null,
    getClient: () => null,
    save: vi.fn(),
    report: vi.fn(),
    notify: vi.fn(),
    openSessionPicker: vi.fn(),
    customActions: {},
  })
}

describe('Ping workbench settings are honored by the runtime', () => {
  it('the workbench repository persists independent switches and reloads them from the shared config', async () => {
    // Replace only the native file boundary; no actual config or OS shortcut is touched.
    let stored = JSON.stringify(defaultConfig())
    vi.stubGlobal('__TAURI_INTERNALS__', {})
    vi.mocked(invoke).mockImplementation(async <T>(command: string, args?: Parameters<typeof invoke>[1]) => {
      if (command === 'pet_config_read') return stored as T
      if (command === 'pet_config_patch') {
        const current = JSON.parse(stored)
        const patch = JSON.parse(String((args as Record<string, unknown> | undefined)?.patch))
        stored = JSON.stringify({ ...current, ...patch, ping: { ...current.ping, ...patch.ping } })
        return stored as T
      }
      throw new Error(`Unexpected native command: ${command}`)
    })
    try {
      await patchPingConfig({ enabled: false, autoPlaceSwitch: false })
      await patchPingConfig({ hotkey: 'Ctrl+Alt+P' })
      expect(await readPingConfig()).toMatchObject({ enabled: false, autoPlaceSwitch: false, hotkey: 'Ctrl+Alt+P' })
      const restored = parseConfigText(stored).config
      expect(restored.enabled).toBe(true)
      await runtime(restored).applyHotkey()
      expect(bridge.setPingHotkey).toHaveBeenLastCalledWith(null)
    } finally {
      vi.unstubAllGlobals()
      vi.mocked(invoke).mockReset()
    }
  })

  it('legacy configs retain the previously enabled behavior independent of desktop pets', async () => {
    const { config } = parseConfigText(JSON.stringify({ enabled: false, ping: { hotkey: 'Ctrl+Alt+Space' } }))
    expect(config.ping.enabled).toBe(true)
    expect(config.ping.autoPlaceSwitch).toBe(true)
    const ping = runtime(config)
    await ping.applyHotkey()
    expect(bridge.setPingHotkey).toHaveBeenLastCalledWith('Ctrl+Alt+Space')
    ping.openRing(500, 500)
    expect(ping.ring.visible).toBe(true)
  })

  it('disabled Ping stays disabled after config reload or restart and re-enables the saved hotkey', async () => {
    const config = defaultConfig()
    const ping = runtime(config)
    ping.openRing(500, 500)
    config.ping.enabled = false
    await ping.applyHotkey()
    expect(bridge.setPingHotkey).toHaveBeenLastCalledWith(null)
    expect(ping.ring.visible).toBe(false)
    const restored = parseConfigText(JSON.stringify(config)).config
    expect(restored.ping.enabled).toBe(false)
    const restarted = runtime(restored)
    await restarted.applyHotkey()
    expect(bridge.setPingHotkey).toHaveBeenLastCalledWith(null)
    restarted.openRing(500, 500)
    expect(restarted.ring.visible).toBe(false)
    restarted.config.ping.hotkey = 'Ctrl+Alt+P'
    await restarted.applyHotkey()
    expect(bridge.setPingHotkey).toHaveBeenLastCalledWith(null)
    restarted.config.ping.enabled = true
    await restarted.applyHotkey()
    expect(bridge.setPingHotkey).toHaveBeenLastCalledWith('Ctrl+Alt+P')
    expect(restored.enabled).toBe(true)
  })

  it('disabled auto-placement preserves menu tree order after restart', () => {
    const config = defaultConfig()
    const order = config.ping.sectors.map(item => item.id)
    const ping = runtime(config)
    ping.openRing(500, 500)
    expect(ping.ring.sectors.map(item => item.id)).not.toEqual(order)
    config.ping.autoPlaceSwitch = false
    const restored = parseConfigText(JSON.stringify(config)).config
    const restarted = runtime(restored)
    restarted.openRing(500, 500)
    expect(restarted.ring.sectors.map(item => item.id)).toEqual(order)
    expect(restored.ping.sectors.map(item => item.id)).toEqual(order)
  })
})
