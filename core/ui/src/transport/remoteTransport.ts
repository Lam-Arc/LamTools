import { invoke } from '@tauri-apps/api/core'
import { listen } from '@tauri-apps/api/event'

import { ensureRemote, remoteStatus } from '@/app/remoteSession.ts'
import { isUsable, MAX_RECONNECT_ATTEMPTS, retryDelayMs, type LayeredStatus } from '@/app/remoteReconnect.ts'
import { base64ToBytes, bytesToBase64, isReplaySafe } from '@/transport/remoteCodec.ts'

import {
  TransportRpcError,
  type LamToolsTransport,
  type TransportConnectionState,
  type TransportMessage,
  type TransportHttpRequest,
  type TransportHttpResponse,
  type TransportRequest,
} from '@/transport/types.ts'

/**
 * The transport used when the phone is driving the PC's Core.
 *
 * user:“手机可以连接电脑上的 Sunday，访问会话、发送消息……优先复用现有 Core API”+
 * (同一个 method、同一份 params，只是不再走本机 IPC，而是穿过加密隧道到电脑，由那边的
 * Core 执行业务。界面完全不知道自己在说哪一端)。
 *
 * user:“接收实时事件”+(Core 的通知由 PC 侧泵进隧道，宿主再抛成 `p2p-event`；
 * 这里把它接回成与本地 IPC 完全相同形状的 notification，工作台一行都不用改)。
 */
export async function requestRemoteHttp(
  request: TransportHttpRequest,
  expectedPeer?: string,
  expectedLinkEpoch?: number,
): Promise<TransportHttpResponse> {
  if (expectedLinkEpoch !== undefined && (!expectedPeer ||
      !Number.isSafeInteger(expectedLinkEpoch) || expectedLinkEpoch <= 0)) {
    throw new Error('Invalid authenticated desktop link scope')
  }
  const reply = await invoke<{ status?: number; headers?: Record<string, string>; body_b64?: string } | undefined>('p2p_call', {
    method: 'core_http',
    timeoutMs: request.timeoutMs ?? 120_000,
    ...(expectedPeer !== undefined ? { expectedPeer } : {}),
    ...(expectedLinkEpoch !== undefined ? { expectedLinkEpoch } : {}),
    params: {
      method: request.method,
      path: request.path,
      headers: request.headers ?? {},
      body_b64: request.body && request.body.length ? bytesToBase64(request.body) : '',
    },
  })
  return { status: reply?.status ?? 0, headers: reply?.headers ?? {}, body: base64ToBytes(reply?.body_b64) }
}

export class RemoteTransport implements LamToolsTransport {
  readonly supportsSequenceReplay = true
  private state: TransportConnectionState = 'disconnected'
  private readonly subscribers = new Set<(message: TransportMessage) => void>()
  private readonly stateSubscribers = new Set<(state: TransportConnectionState) => void>()
  private listeners: Array<() => void> = []
  private opening: Promise<void> | null = null
  private recovery: Promise<void> | null = null
  private closed = false
  private generation = 0
  private statusRevision = 0
  private gapRevision = 0
  private hasConnected = false

  constructor(private readonly expectedPeer?: string) {}

  // Recover from the last applied sequence when returning to the foreground,
  // even if the native connection survived the background transition.
  private readonly onVisibility = async () => {
    if (document.visibilityState !== 'visible' || this.closed) return
    const generation = this.generation
    const gapRevision = this.gapRevision
    const reachable = await invoke<boolean>('p2p_probe').catch(() => false)
    if (!this.isCurrent(generation)) return
    if (!reachable) {
      await this.recover(generation)
      return
    }
    const ready = await this.refreshStatus(generation)
    if (ready && this.isCurrent(generation) && gapRevision === this.gapRevision) {
      this.emitGap('foreground')
    }
  }

  async connect(): Promise<void> {
    if (this.opening) return await this.opening
    if (this.listeners.length) return
    this.closed = false
    const generation = ++this.generation
    this.setState('connecting')
    const pending = this.installListeners(generation).finally(() => {
      if (this.opening === pending) this.opening = null
    })
    this.opening = pending
    await pending
  }

  private async installListeners(generation: number): Promise<void> {
    const listeners = await Promise.allSettled([
      listen('p2p-event', (event) => {
        if (!this.isCurrent(generation)) return
        const payload = event.payload as { peer?: unknown; method?: unknown; params?: unknown } | undefined
        if (typeof payload?.method !== 'string' || !this.matchesPeer(payload.peer)) return
        this.emit({
          type: 'notification',
          channel: 'rpc',
          method: payload.method,
          params: (payload.params ?? {}) as Record<string, unknown>,
        })
      }),
      listen<LayeredStatus>('p2p-state', (event) => {
        if (!this.isCurrent(generation) || !event.payload) return
        this.statusRevision += 1
        this.applyStatus(event.payload)
      }),
      listen<{ phase?: string }>('p2p-progress', (event) => {
        if (!this.isCurrent(generation)) return
        const phase = event.payload?.phase
        if (phase === 'lost') {
          this.statusRevision += 1
          this.setState('disconnected')
          void this.recover(generation)
        } else if (phase === 'connected' || phase === 'degraded' || phase === 'failed' || phase === 'timeout') {
          // A progress event is a reason to refresh, not proof that Core and
          // its session are usable. The snapshot also supports older hosts.
          void this.refreshStatus(generation)
        }
      }),
    ])
    const cleanup = listeners.flatMap(item => item.status === 'fulfilled' ? [item.value] : [])
    const failed = listeners.find(item => item.status === 'rejected')
    if (failed || !this.isCurrent(generation)) {
      for (const unlisten of cleanup) unlisten()
      if (failed && this.isCurrent(generation)) {
        await this.close()
        throw failed.reason
      }
      return
    }
    this.listeners = cleanup
    if (typeof document !== 'undefined') document.addEventListener('visibilitychange', this.onVisibility)
    await this.refreshStatus(generation)
  }

  private async refreshStatus(generation: number): Promise<boolean> {
    const revision = ++this.statusRevision
    const status = await remoteStatus()
    if (!this.isCurrent(generation)) return false
    if (revision !== this.statusRevision) return this.state === 'connected'
    if (!status) return false
    this.applyStatus(status)
    return this.state === 'connected'
  }

  private applyStatus(status: LayeredStatus): void {
    if ((status.peer || isUsable(status)) && !this.matchesPeer(status.peer)) {
      this.setState('disconnected')
      return
    }
    if (isUsable(status)) {
      const recovered = this.hasConnected && this.state !== 'connected'
      this.hasConnected = true
      this.setState('connected')
      if (recovered && !this.closed) this.emitGap('remote_recovered')
      return
    }
    // A live tunnel with a stopped Core is not ready, but redialing that
    // tunnel cannot restart Core. Wait for the native business-layer update.
    if (status.connected || status.connecting || status.layers?.transport || status.view === 'degraded' || status.view === 'connecting') {
      this.setState(this.hasConnected ? 'reconnecting' : 'connecting')
    } else {
      this.setState(this.hasConnected ? 'disconnected' : 'connecting')
    }
  }

  /** Reconnect only a failed tunnel; the native host monitors Core readiness. */
  private async recover(generation: number): Promise<void> {
    if (!this.isCurrent(generation)) return
    if (this.recovery) return await this.recovery
    const operation = (async () => {
      for (let attempt = 1; attempt <= MAX_RECONNECT_ATTEMPTS; attempt += 1) {
        await new Promise((resolve) => setTimeout(resolve, retryDelayMs(attempt)))
        if (!this.isCurrent(generation)) return
        const peer = await ensureRemote(45_000)
        if (!this.isCurrent(generation)) return
        if (peer === null) continue
        if (!this.matchesPeer(peer)) return
        // ensureRemote checked the native tunnel; a healthy tunnel may still
        // be waiting for Core. It no longer needs transport recovery.
        await this.refreshStatus(generation)
        return
      }
      if (this.isCurrent(generation)) this.setState('disconnected')
    })().catch(() => undefined).finally(() => {
      if (this.recovery === operation) this.recovery = null
    })
    this.recovery = operation
    await operation
  }

  async close(): Promise<void> {
    this.closed = true
    this.generation += 1
    this.opening = null
    this.recovery = null
    this.hasConnected = false
    if (typeof document !== 'undefined') document.removeEventListener('visibilitychange', this.onVisibility)
    for (const unlisten of this.listeners) unlisten()
    this.listeners = []
    this.setState('disconnected')
  }

  private isCurrent(generation: number): boolean {
    return !this.closed && generation === this.generation
  }

  private matchesPeer(peer: unknown): boolean {
    return this.expectedPeer === undefined || this.expectedPeer === peer
  }

  private emitGap(reason: 'foreground' | 'remote_recovered'): void {
    this.gapRevision += 1
    this.emit({ type: 'notification', channel: 'rpc', method: 'thread/gap', params: { reason } })
  }

  async request<TResponse = unknown>(request: TransportRequest): Promise<TResponse> {
    const generation = this.generation
    if (!this.isCurrent(generation)) throw new TransportRpcError('transport_closed', '远程连接已关闭')
    try {
      return await this.perform<TResponse>(request)
    } catch (error) {
      // user:“网络切换后尽可能恢复连接及会话状态”+(PC 重启或换网之后，先按记住的票据
      // 重连一次；重连成功就把这次请求补上)。
      //
      // 但重连只在隧道真的断了的时候做：Core 自己回的业务错误（比如参数不对）不该触发
      // 一次拨号，否则一个普通失败会被说成「连接断开」，还白等 1.2 秒。
      // A request belonging to a retired workspace must never redial the shared
      // native tunnel or replay after the caller has switched devices.
      if (!this.isCurrent(generation)) throw error
      const status = await remoteStatus()
      if (!this.isCurrent(generation) || status?.connected) throw error
      if (!isReplaySafe(request)) {
        throw new TransportRpcError(
          undefined,
          '和电脑的连接断开了，这条操作没有确认送达：在「设备连接」里重连之后再试一次',
        )
      }
      // 单飞之后这里不会再顶掉正在进行的拨号；蜂窝和走中继时握手要十几秒，8 秒太紧，
      // 过去一个普通抖动就会被报成「连接断开」。
      const peer = await ensureRemote(20_000)
      if (!this.isCurrent(generation)) throw error
      if (peer === null) {
        throw new TransportRpcError(undefined, '和电脑的连接断开了：打开抽屉底部的「设备连接」，可以重连或切回本机')
      }
      // user:“只有业务真正可用才显示已连接”+(隧道回来了但 Core 没响，不能把这次请求
      // 当成已经恢复；如实告诉用户电脑上的 Sunday 还没有响应)。
      if (!this.matchesPeer(peer)) throw error
      const recovered = await remoteStatus()
      if (!this.isCurrent(generation) || !this.matchesPeer(recovered?.peer)) throw error
      if (!isUsable(recovered)) {
        throw new TransportRpcError(undefined, '电脑上的 Sunday 还没有响应，请稍后重试')
      }
      return await this.perform<TResponse>(request)
    }
  }

  private async perform<TResponse>(request: TransportRequest): Promise<TResponse> {
    try {
      if (request.kind === 'http') return await requestRemoteHttp(request, this.expectedPeer) as TResponse
      const result = (await invoke('p2p_call', {
        method: request.method,
        expectedPeer: this.expectedPeer,
        timeoutMs: request.timeoutMs ?? 120_000,
        params: request.params ?? {},
      })) as TResponse
      return result
    } catch (error) {
      throw new TransportRpcError(undefined, String(error))
    }
  }

  send(message: TransportMessage): void {
    // 反向 RPC（服务端请求客户端）在远程模式下走不通：应答帧没有 method，
    // 而隧道的每一帧都要一个 Core 方法名。当前只有 `initialized` 这类通知会走这里。
    if (this.closed || message.channel !== 'rpc' || !message.method) return
    void invoke('p2p_call', {
      method: message.method,
      params: message.params ?? {},
      expectedPeer: this.expectedPeer,
    }).catch(() => undefined)
  }

  subscribe(handler: (message: TransportMessage) => void): () => void {
    this.subscribers.add(handler)
    return () => this.subscribers.delete(handler)
  }

  onState(handler: (state: TransportConnectionState) => void): () => void {
    this.stateSubscribers.add(handler)
    handler(this.state)
    return () => this.stateSubscribers.delete(handler)
  }

  getState(): TransportConnectionState {
    return this.state
  }

  private setState(state: TransportConnectionState): void {
    if (this.state === state) return
    this.state = state
    for (const handler of this.stateSubscribers) handler(state)
  }

  private emit(message: TransportMessage): void {
    for (const handler of this.subscribers) handler(message)
  }
}

export function createRemoteTransport(expectedPeer?: string): RemoteTransport {
  return new RemoteTransport(expectedPeer)
}
