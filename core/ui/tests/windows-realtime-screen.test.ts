import { describe, expect, it, vi } from 'vitest'
import { beginWindowsScreen, type ScreenIpc } from '../../desktop/src/realtimeScreen'

function pixels(width: number, height: number) {
  const buffer = new ArrayBuffer(8 + width * height * 4)
  const header = new DataView(buffer)
  header.setUint32(0, width, true)
  header.setUint32(4, height, true)
  return buffer
}

describe('entire screen as the Windows realtime source', () => {
  it('opens a native monitor lease directly, requests only small samples until a frame is needed, and closes', async () => {
    const invoke = vi.fn(async (command: string, args: Record<string, unknown>): Promise<unknown> => {
      if (command === 'realtime_screen_begin') return [0, 0, 2560, 1440]
      if (command === 'realtime_screen_capture') {
        return args.small ? pixels(48, 27) : pixels(896, 504)
      }
      return null
    })
    const source = await beginWindowsScreen('abcd', invoke as ScreenIpc)
    expect(invoke.mock.calls).toEqual([['realtime_screen_begin', { id: 'abcd' }]])
    expect(source.monitor).toEqual([0, 0, 2560, 1440])
    expect((await source.capture(true)).rgba).toHaveLength(48 * 27 * 4)
    expect((await source.capture(false)).width).toBe(896)
    await source.stop()
    await expect(source.capture(true)).rejects.toThrow()
    await source.stop()
    expect(invoke.mock.calls.slice(1)).toEqual([
      ['realtime_screen_capture', { id: 'abcd', small: true }],
      ['realtime_screen_capture', { id: 'abcd', small: false }],
      ['realtime_screen_stop', { id: 'abcd' }],
    ])
  })

  it('rejects a malformed frame without displaying or forwarding it', async () => {
    const invoke = vi.fn(async (command: string): Promise<unknown> =>
      command === 'realtime_screen_begin' ? [0, 0, 2560, 1440]
        : command === 'realtime_screen_capture' ? new ArrayBuffer(8) : null,
    )
    const source = await beginWindowsScreen('abcd', invoke as ScreenIpc)
    await expect(source.capture(true)).rejects.toThrow()
    await source.stop()
  })
})
