import { describe, expect, it, vi } from 'vitest'
import type { PluginListenerHandle } from '@capacitor/core'
import type { ConnectionStatus } from '@capacitor/network'
import type { TransportConnectionState } from '@lamtools/ui/transport'
import { ConnectionManager } from '../src/connection/ConnectionManager'
import type { TunnelWire } from '../src/connection/TunnelTransport'
import { decodeTunnelFrames, encodeTunnelFrame } from '../src/connection/TunnelProtocol'
import { MobileDiagnosticsSync } from '../src/diagnostics/MobileDiagnosticsSync'

class FakeWire implements TunnelWire {
  private readonly dataListeners = new Set<(data: Uint8Array) => void>()
  private readonly stateListeners = new Set<(state: TransportConnectionState) => void>()
  private state: TransportConnectionState = 'disconnected'

  constructor(private readonly failure?: Error, private readonly onSend?: (data: Uint8Array, wire: FakeWire) => void) {}

  async connect(): Promise<void> {
    if (this.failure) throw this.failure
    this.emitState('connected')
  }

  send(data: Uint8Array): void { this.onSend?.(data, this) }

  receive(data: Uint8Array): void {
    for (const listener of this.dataListeners) listener(data)
  }

  onData(listener: (data: Uint8Array) => void): () => void {
    this.dataListeners.add(listener)
    return () => this.dataListeners.delete(listener)
  }

  onState(listener: (state: TransportConnectionState) => void): () => void {
    this.stateListeners.add(listener)
    listener(this.state)
    return () => this.stateListeners.delete(listener)
  }

  close(): void {
    this.emitState('disconnected')
  }

  emitState(state: TransportConnectionState): void {
    this.state = state
    for (const listener of this.stateListeners) listener(state)
  }
}

const trustedDevice = {
  deviceId: 'desktop-1',
  name: 'LamTools Desktop',
  publicKey: 'desktop-public-key',
  accessToken: 'desktop-access-token',
}

function fakeAccount(targetHostNodeId = 'desktop-1') {
  return {
    async getConnectionTicket(workspaceId: string) {
      return {
        ticket: `ticket-for-${workspaceId}`,
        workspaceId,
        sourceNodeId: 'mobile-1',
        targetHostNodeId,
        expiresAtMs: Date.now() + 60_000,
      }
    },
    getRelayEndpoint() {
      return 'ws://relay.example.test/v1/relay'
    },
  }
}

class FakeNetworkMonitor {
  private listener: ((status: ConnectionStatus) => void) | null = null

  async addListener(
    _eventName: 'networkStatusChange',
    listener: (status: ConnectionStatus) => void,
  ): Promise<PluginListenerHandle> {
    this.listener = listener
    return { remove: async () => { this.listener = null } }
  }

  async getStatus(): Promise<ConnectionStatus> {
    return { connected: true, connectionType: 'wifi' }
  }

  emit(status: ConnectionStatus): void {
    this.listener?.(status)
  }
}

describe('ConnectionManager route selection', () => {
  it.each(['lan', 'relay'] as const)('automatically syncs diagnostics over a connected %s tunnel', async (path) => {
    let sequence = 0
    const batches: Array<{ entries: Array<{ id: number; event: string; route: string; state?: string }> }> = []
    const diagnosticsSync = new MobileDiagnosticsSync()
    const manager = new ConnectionManager({
      trustedDevice,
      account: fakeAccount(),
      workspaceId: 'workspace-1',
      diagnosticSink: () => {},
      diagnosticsSync,
      lanDiscovery: {
        async discover() {
          return path === 'lan' ? [{ deviceId: 'desktop-1', host: '192.168.1.21', port: 4001 }] : []
        },
      },
      wireFactory: (context) => {
        expect(context.path).toBe(path)
        return new FakeWire(undefined, (data, wire) => {
          const { frames: [frame] } = decodeTunnelFrames(data)
          expect(frame.type).toBe('http.request')
          const http = JSON.parse(frame.payload || '{}')
          expect(http.path).toBe('/diagnostics/mobile-connection')
          const batch = JSON.parse(atob(http.body))
          batches.push(batch)
          const cursor = batch.entries.at(-1)?.id ?? 0
          queueMicrotask(() => wire.receive(encodeTunnelFrame({
            version: 1, type: 'http.response', stream_id: frame.stream_id, request_id: frame.request_id,
            sequence: ++sequence,
            payload: JSON.stringify({ status: 200, body: btoa(JSON.stringify({ cursor })) }),
          })))
        })
      },
    })

    try {
      await manager.transport.connect()
      await vi.waitFor(() => expect(batches[1].entries).toContainEqual(
        expect.objectContaining({ event: 'state', route: path, state: 'connected' }),
      ))
      const send = manager.transport.connectedRequester()!
      manager.setTrustedDevice({ ...trustedDevice, deviceId: 'other-desktop' })
      await expect(send({ kind: 'http', method: 'POST', path: '/diagnostics/mobile-connection' })).rejects.toThrow('尚未连接')
      expect(batches).toHaveLength(2)
    } finally {
      manager.close()
    }
  })

  it('only selects a LAN advertisement belonging to the paired desktop', async () => {
    const paths: string[] = []
    const manager = new ConnectionManager({
      trustedDevice: { ...trustedDevice, gatewayUrl: 'ws://127.0.0.1:4000/_lamtools/tunnel' },
      lanDiscovery: {
        async discover() {
          return [
            { deviceId: 'untrusted-desktop', host: '192.168.1.20', port: 4000 },
            { deviceId: 'desktop-1', host: '192.168.1.21', port: 4001 },
          ]
        },
      },
      wireFactory: ({ path }) => {
        paths.push(path)
        return new FakeWire()
      },
    })

    await manager.transport.connect()

    expect(paths).toEqual(['lan'])
    expect(manager.path.value).toBe('lan')
    expect(manager.state.value).toBe('connected_lan')
    manager.close()
  })

  it('falls back to Relay in the same attempt after the paired LAN route fails', async () => {
    const paths: string[] = []
    let attempt = 0
    const manager = new ConnectionManager({
      trustedDevice,
      relayEndpoint: 'ws://relay.example.test/v1/relay',
      account: fakeAccount(),
      workspaceId: 'workspace-1',
      lanDiscovery: {
        async discover() {
          return [{ deviceId: 'desktop-1', host: '192.168.1.21', port: 4001 }]
        },
      },
      wireFactory: ({ path }) => {
        paths.push(path)
        attempt += 1
        return attempt === 1 ? new FakeWire(new Error('LAN unavailable')) : new FakeWire()
      },
    })

    await manager.transport.connect()

    expect(paths).toEqual(['lan', 'relay'])
    expect(manager.path.value).toBe('relay')
    expect(manager.state.value).toBe('connected_remote')
    manager.close()
  })

  it('falls back to Relay when a saved direct gateway is unreachable', async () => {
    const paths: string[] = []
    const manager = new ConnectionManager({
      trustedDevice: {
        ...trustedDevice,
        gatewayUrl: 'ws://10.0.0.2:4000/_lamtools/tunnel',
        relayUrl: 'wss://relay.example.test/v1/relay',
      },
      account: fakeAccount(),
      workspaceId: 'workspace-1',
      lanDiscovery: { async discover() { return [] } },
      wireFactory: ({ path }) => {
        paths.push(path)
        return new FakeWire(path === 'lan' ? new Error('direct unavailable') : undefined)
      },
    })

    await manager.transport.connect()

    expect(paths).toEqual(['lan', 'relay'])
    expect(manager.path.value).toBe('relay')
    expect(manager.state.value).toBe('connected_remote')
    manager.close()
  })

  it('does not close a live Relay transport on a connected network event', async () => {
    const network = new FakeNetworkMonitor()
    const manager = new ConnectionManager({
      trustedDevice,
      relayEndpoint: 'ws://relay.example.test/v1/relay',
      account: fakeAccount(),
      workspaceId: 'workspace-1',
      lanDiscovery: { async discover() { return [] } },
      networkMonitor: network,
      wireFactory: () => new FakeWire(),
    })

    await manager.startNetworkMonitoring()
    await manager.transport.connect()
    expect(manager.transport.getState()).toBe('connected')

    network.emit({ connected: true, connectionType: 'wifi' })

    expect(manager.transport.getState()).toBe('connected')
    manager.close()
  })

  it('applies an account workspace route as one connection-context update', async () => {
    const manager = new ConnectionManager({
      lanDiscovery: { async discover() { return [] } },
      wireFactory: () => new FakeWire(),
    })
    const account = fakeAccount()

    await manager.setConnectionContext({
      account,
      workspaceId: 'workspace-1',
      trustedDevice,
    })
    await manager.transport.connect()

    expect(manager.path.value).toBe('relay')
    expect(manager.transport.getState()).toBe('connected')
    manager.close()
  })

  it('invalidates a live wire when the app resumes', async () => {
    const manager = new ConnectionManager({
      trustedDevice: { ...trustedDevice, gatewayUrl: 'ws://127.0.0.1:4000/_lamtools/tunnel' },
      lanDiscovery: { async discover() { return [] } },
      wireFactory: () => new FakeWire(),
    })

    await manager.transport.connect()
    expect(manager.transport.getState()).toBe('connected')
    manager.prepareForResume()
    await Promise.resolve()

    expect(manager.transport.getState()).toBe('disconnected')
    expect(manager.state.value).toBe('offline')
    manager.close()
  })

  it('keeps a failed route offline until a reconnect completes a handshake', async () => {
    const wires: FakeWire[] = []
    const manager = new ConnectionManager({
      trustedDevice: { ...trustedDevice, gatewayUrl: 'ws://127.0.0.1:4000/_lamtools/tunnel' },
      lanDiscovery: { async discover() { return [] } },
      wireFactory: () => {
        const wire = new FakeWire()
        wires.push(wire)
        return wire
      },
    })

    await manager.transport.connect()
    expect(manager.state.value).toBe('connected_lan')
    wires[0]!.emitState('failed')
    await Promise.resolve()
    expect(manager.state.value).toBe('offline')
    expect(manager.message.value).toBe('电脑离线')

    await manager.transport.connect()
    expect(manager.state.value).toBe('connected_lan')
    manager.close()
  })
})
