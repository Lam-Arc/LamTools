import { createCoreProjectClient } from '../src/projects/client'
import type { LamToolsTransport } from '../src/transport'
import { mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import { awaitRemoteConnection, RemoteConnectionTimeout } from '../src/remote-desktop/connection-progress'
import { watchDesktopDial } from '../src/core-app/androidRemoteFlow'
import { deviceFileTransfer } from '../src/file-library/device-transfer'
import MobileBottomNav from '../src/components/MobileBottomNav.vue'

describe('Sunday device entry points', () => {
  it('submits the confirmed project revision and treats a stale confirmation as a conflict', async () => {
    const request = vi.fn().mockResolvedValue({ status: 409, body: new TextEncoder().encode('stale') })
    const client = createCoreProjectClient({ request } as unknown as LamToolsTransport)
    await expect(client.delete('project', 0)).rejects.toThrow()
    expect(request).not.toHaveBeenCalled()
    await expect(client.delete('project', 3)).rejects.toHaveProperty('status', 409)
    expect(request).toHaveBeenCalledWith(expect.objectContaining({
      method: 'DELETE', path: '/projects/project?expected_revision=3',
    }))
  })
  it('does not start an already cancelled connection and reports a deadline separately', async () => {
    const start = vi.fn(() => 'started')
    const controller = new AbortController()
    controller.abort()
    await expect(awaitRemoteConnection(start, 1000, controller.signal)).rejects.toHaveProperty('name', 'AbortError')
    expect(start).not.toHaveBeenCalled()
    await expect(awaitRemoteConnection(() => new Promise(() => {}), 1)).rejects.toBeInstanceOf(RemoteConnectionTimeout)
  })
  it('releases the Android dial UI without waiting for the native promise', async () => {
    const controller = new AbortController()
    const slow = vi.fn()
    const pending = watchDesktopDial(new Promise(() => {}), 30000, slow, controller.signal)
    controller.abort()
    await expect(pending).rejects.toHaveProperty('name', 'AbortError')
    expect(slow).not.toHaveBeenCalled()
  })
  it('binds each save receipt to its own paired peer, including cancellation', async () => {
    const invoke = vi.fn().mockResolvedValueOnce({ id: 'other', saved: true }).mockResolvedValueOnce({ id: 'mine', saved: false })
    const transfer = deviceFileTransfer(invoke, 'desktop')
    await expect(transfer.save('mine')).rejects.toThrow()
    await expect(transfer.save('mine')).resolves.toBe('cancelled')
    expect(invoke).toHaveBeenCalledWith('p2p_save_received_file', { id: 'mine', expectedPeer: 'desktop' })
    expect(() => deviceFileTransfer(invoke, '')).toThrow()
  })
  it('shows three accessible labeled root destinations and no fabricated notification', async () => {
    const wrapper = mount(MobileBottomNav, { props: { active: 'chat', sessions: [] } })
    const buttons = wrapper.findAll('button')
    expect(buttons.map(item => item.attributes('data-mobile-nav'))).toEqual(['sunday', 'chat', 'settings'])
    expect(buttons.every(item => item.attributes('aria-label') && item.find('svg').exists() && item.text() === item.attributes('aria-label'))).toBe(true)
    await buttons[0].trigger('click')
    expect(wrapper.emitted('select')).toEqual([['sunday']])
    await wrapper.setProps({ sundayAvailable: false })
    expect(buttons[0].attributes('disabled')).toBeDefined()
    wrapper.unmount()
  })
})
