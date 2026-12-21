import { describe, expect, it } from 'vitest'
import type { TransportHttpRequest } from '@lamtools/ui/transport'
import { MobileDiagnosticsSync } from '../src/diagnostics/MobileDiagnosticsSync'

function setupStorage() {
  const values = new Map<string, string>()
  return {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => { values.set(key, value) },
    removeItem: (key: string) => { values.delete(key) },
  }
}

describe('mobile connection diagnostics sync', () => {
  it('retains the outage across restart, resumes from the desktop cursor, and excludes other hosts', async () => {
    const storage = setupStorage()
    const first = new MobileDiagnosticsSync(storage)
    first.record('desktop-a', 'lan', { component: 'mobile', event: 'socket_closed', close_code: 1006, close_reason: 'secret' })
    first.record('desktop-a', 'lan', { component: 'mobile', event: 'frame_sent', bytes: 10 })
    first.record('desktop-b', 'lan', { component: 'mobile', event: 'socket_closed', close_code: 1001 })

    const restarted = new MobileDiagnosticsSync(storage)
    restarted.record('desktop-a', 'relay', { component: 'mobile', event: 'state', state: 'connected' })
    let cursor = 0
    const batches: Array<Array<Record<string, unknown>>> = []
    let stream = ''
    const send = async (request: TransportHttpRequest) => {
      expect(request.path).toBe('/diagnostics/mobile-connection')
      const payload = JSON.parse(new TextDecoder().decode(request.body))
      stream ||= payload.stream
      expect(payload.stream).toBe(stream)
      batches.push(payload.entries)
      cursor = payload.entries.at(-1)?.id ?? cursor
      return { status: 200, headers: {}, body: new TextEncoder().encode(JSON.stringify({ cursor })) }
    }

    await restarted.sync('desktop-a', send)
    expect(batches).toEqual([[], [
      { id: 1, at: expect.any(String), event: 'socket_closed', route: 'lan', close_code: 1006 },
      { id: 2, at: expect.any(String), event: 'state', route: 'relay', state: 'connected' },
    ]])
    await new MobileDiagnosticsSync(storage).sync('desktop-a', send)
    expect(batches.slice(2)).toEqual([[]])
  })

  it('retains unacknowledged records when a sync fails', async () => {
    const storage = setupStorage()
    const diagnostics = new MobileDiagnosticsSync(storage)
    diagnostics.record('desktop', 'lan', { component: 'mobile', event: 'socket_closed' })
    await diagnostics.sync('desktop', async () => { throw new Error('offline') })
    const bodies: string[] = []
    await new MobileDiagnosticsSync(storage).sync('desktop', async (request) => {
      bodies.push(new TextDecoder().decode(request.body))
      const cursor = bodies.length === 1 ? 0 : 1
      return { status: 200, headers: {}, body: new TextEncoder().encode(JSON.stringify({ cursor })) }
    })
    expect(bodies).toHaveLength(2)
    expect(bodies[1]).toContain('socket_closed')
  })
})
