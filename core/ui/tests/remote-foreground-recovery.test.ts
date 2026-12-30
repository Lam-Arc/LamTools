import { expect, it, vi } from 'vitest'
import { invoke } from '@tauri-apps/api/core'
import { ensureRemote, remoteStatus } from '../src/app/remoteSession'
import { RemoteTransport } from '../src/transport/remoteTransport'

vi.mock('@tauri-apps/api/core', () => ({ invoke: vi.fn() }))
vi.mock('@tauri-apps/api/event', () => ({ listen: vi.fn(async () => () => {}) }))
vi.mock('../src/app/remoteSession', () => ({ ensureRemote: vi.fn(), remoteStatus: vi.fn() }))

it('foreground checks the native link and requests incremental recovery', async () => {
  vi.mocked(remoteStatus).mockResolvedValue({ connected: true, view: 'connected' })
  vi.mocked(invoke).mockResolvedValue(true)
  const transport = new RemoteTransport()
  const receive = vi.fn()
  transport.subscribe(receive)
  try {
    await transport.connect()
    const visible = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible')
    try {
      document.dispatchEvent(new Event('visibilitychange'))
      await vi.waitFor(() => expect(receive).toHaveBeenCalledWith(expect.objectContaining({ method: 'thread/gap' })))
      expect(invoke).toHaveBeenCalledWith('p2p_probe')
      expect(ensureRemote).not.toHaveBeenCalled()
    } finally {
      visible.mockRestore()
    }
  } finally {
    await transport.close()
  }
})
