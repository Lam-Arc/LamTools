import type { MediaHandle, NativeMediaPort } from './native-video'
import type { NativeFrameDrain } from './frame-stage'
import { crossDeskOpenDiagnostics, type CrossDeskOpenDiagnostic, type CrossDeskNativePort, type CrossDeskNativeState, type CrossDeskViewport } from '../../../ui/src/remote-desktop/crossdesk-original'
import { NativeDiagnosticCollector } from '../../../ui/src/remote-desktop/crossdesk-diagnostics'
import { OriginalRateRequests } from '../../../ui/src/remote-desktop/original-rate-requests'
import { listen } from '@tauri-apps/api/event'

type Invoke = typeof import('@tauri-apps/api/core').invoke
// 说明：(区分 Android 专用画面接口与通用播放器，校验两条路径的调用参数)。
interface AndroidMediaPort extends NativeMediaPort {
  surface(link: MediaHandle & { backend?: string }, element: Element, signal: AbortSignal,
    submitted: (width: number, height: number) => void, nativeInputReady?: (generation: string) => void): Promise<void>
}

function live(signal: AbortSignal) {
  if (signal.aborted) throw new DOMException('Video attempt ended', 'AbortError')
}

/** The existing Android workbench peer is mandatory; a copied pairing code
 * cannot be passed to this adapter as a separate entry route. */
export function androidNativeMediaPort(peer: string, invoke: Invoke): AndroidMediaPort {
  return {
    ...(import.meta.env.VITE_SUNDAY_REMOTE_BACKEND === 'crossdesk-original'
      ? { crossDesk: crossDeskNativePort(peer, invoke) } : {}),
    async open(scope, signal, traceEnabled) {
      live(signal)
      if (scope.peer !== peer) throw new Error('Video peer changed')
      const selected = await invoke<MediaHandle>('p2p_video_open', {
        expectedPeer: peer,
        session: scope.session,
        ...(traceEnabled === true ? { traceEnabled: true } : {}),
      })
      if (signal.aborted && selected.peer === peer && selected.session === scope.session) {
        await invoke('p2p_video_close', { handle: selected.handle }).catch(() => {})
      }
      live(signal)
      return selected
    },
    async surface(link, element, signal, submitted, nativeInputReady) {
      live(signal)
      if (link.backend !== 'minirtc' || link.peer !== peer) throw new Error('Remote video route changed')
      let finish!: (error?: Error) => void
      let completed = false
      let describeSize: string | undefined
      let firstSubmit: ReturnType<typeof setTimeout> | undefined
      const ended = new Promise<void>((resolve, reject) => {
        finish = error => {
          if (completed) return
          completed = true
          error ? reject(error) : resolve()
        }
      })
      // Never leave a rejection unobserved during listener setup.
      void ended.catch(() => {})
      const stop = () => finish()
      let pendingInput: string | undefined
      let inputConfirmed = false
      const consumeInputProof = () => {
        if (inputConfirmed || completed || signal.aborted || !describeSize || !pendingInput) return
        inputConfirmed = true
        nativeInputReady?.(pendingInput)
        pendingInput = undefined
      }
      const unlisten = await listen<{ handle: number; kind: string; width?: number; height?: number;
        generation?: string; inputGeneration?: string }>(
        'sunday-remote-surface', ({ payload }) => {
          if (completed || signal.aborted || payload?.handle !== link.handle) return
          if (payload.kind === 'terminal') finish(new Error('Native video Surface ended'))
          if (payload.kind === 'submitted' && payload.width && payload.height
            && Number.isSafeInteger(payload.width) && Number.isSafeInteger(payload.height)) {
            const size = String(payload.width) + 'x' + String(payload.height)
            if (firstSubmit !== undefined) clearTimeout(firstSubmit)
            if (size !== describeSize) { describeSize = size; submitted(payload.width, payload.height) }
            consumeInputProof()
          }
          if (payload.kind === 'native-input-ready' && payload.generation === link.generation
              && typeof payload.inputGeneration === 'string' && payload.inputGeneration !== link.generation
              && /^[A-Za-z0-9_-]{22}$/.test(payload.inputGeneration)) {
            pendingInput = payload.inputGeneration
            consumeInputProof()
          }
        })
      let animation: number | undefined
      let update = ''
      let binding = false
      let dirty = false
      const schedule = () => {
        if (completed || signal.aborted) return
        if (binding) { dirty = true; return }
        if (animation !== undefined) return
        animation = requestAnimationFrame(async () => {
          animation = undefined
          if (completed || signal.aborted) return
          const rect = element.getBoundingClientRect()
          const viewport = window.visualViewport
          const scale = (window.devicePixelRatio || 1) * (viewport?.scale || 1)
          const x = viewport?.offsetLeft || 0, y = viewport?.offsetTop || 0
          const left = Math.max(0, Math.round((rect.left - x) * scale))
          const top = Math.max(0, Math.round((rect.top - y) * scale))
          const right = Math.round((Math.min(rect.right, x + (viewport?.width || innerWidth)) - x) * scale)
          const bottom = Math.round((Math.min(rect.bottom, y + (viewport?.height || innerHeight)) - y) * scale)
          const width = right - left, height = bottom - top
          if (width <= 0 || height <= 0) { finish(new Error('Native video is not in the viewer')); return }
          const key = [left, top, width, height].join(',')
          if (key === update) return
          update = key
          binding = true
          try {
            await invoke('p2p_video_surface_bind', { handle: link.handle, left, top, width, height })
          } catch {
            finish(new Error('Native video Surface unavailable'))
          } finally {
            binding = false
            if (dirty) { dirty = false; schedule() }
          }
        })
      }
      const observer = new ResizeObserver(schedule)
      try {
        signal.addEventListener('abort', stop, { once: true })
        if (signal.aborted) stop()
        observer.observe(element)
        window.addEventListener('resize', schedule)
        window.addEventListener('scroll', schedule, true)
        window.visualViewport?.addEventListener('resize', schedule)
        schedule()
        firstSubmit = setTimeout(() => {
          if (!describeSize) finish(new Error('Native video did not submit a picture'))
        }, 7000)
        await ended
      } finally {
        if (firstSubmit !== undefined) clearTimeout(firstSubmit)
        observer.disconnect()
        if (animation !== undefined) cancelAnimationFrame(animation)
        signal.removeEventListener('abort', stop)
        window.removeEventListener('resize', schedule)
        window.removeEventListener('scroll', schedule, true)
        window.visualViewport?.removeEventListener('resize', schedule)
        unlisten()
      }
    },
    async next(link, signal) {
      live(signal)
      if (link.peer !== peer) throw new Error('Video peer changed')
      const bytes = await invoke<ArrayBuffer>('p2p_video_next', { handle: link.handle })
      live(signal)
      return bytes.byteLength === 0 ? null : bytes
    },
    async drawn(link, receipt, signal) {
      live(signal)
      if (link.peer !== peer) return false
      const ready = await invoke<boolean>('p2p_video_drawn', { handle: link.handle, receipt })
      return ready && !signal.aborted
    },
    async traceConfigure(link, enabled) {
      if (link.peer !== peer || !Number.isSafeInteger(link.handle) || link.handle <= 0) {
        throw new Error('Video handle changed')
      }
      await invoke<void>('p2p_video_trace_configure', { handle: link.handle, enabled })
    },
    async traceDrain(link) {
      if (link.peer !== peer || !Number.isSafeInteger(link.handle) || link.handle <= 0) {
        throw new Error('Video handle changed')
      }
      return invoke<NativeFrameDrain>('p2p_video_trace_drain', { handle: link.handle })
    },
    async close(link) {
      if (link.peer === peer) await invoke('p2p_video_close', { handle: link.handle })
    },
  }
}



// Ordinary SCV2/MiniRTC remains untouched in other build profiles. This branch
// has no canvas, frame payload, session key, naked JNI handle or WebSocket.
function crossDeskNativePort(peer: string, invoke: Invoke): CrossDeskNativePort {
  return {
    async open(scope, measureViewport, signal, diagnose, diagnostics) {
      live(signal)
      if (scope.peer !== peer) throw new Error('Video peer changed')
      let handle = 0
      let linkEpoch: number | undefined
      let stop: Promise<void> | undefined
      let terminal = false
      let terminalState: Extract<CrossDeskNativeState, { kind: 'ended' | 'original-ending' | 'original-ended' | 'transport-ended' }> | undefined
      let latestFrame: CrossDeskNativeState | undefined
      // 说明：(原生弹框可能先于页面订阅，保留本次连接的最新阶段)。
      let passwordStage: CrossDeskNativeState | undefined
      let latestInput: CrossDeskNativeState | undefined
      let latestRate: Extract<CrossDeskNativeState, { kind: 'original-rate' }> | undefined
      const rateRequests = new OriginalRateRequests(() => publish({ handle, kind: 'original-rate', rate: 0 }))
      type WireState = CrossDeskNativeState & { handle: number }
      const early: WireState[] = []
      type DiagnosticEvent={kind:'original-diagnostics';handle:number;firstNativeSeq:number;rows:unknown[]}
      const collector=diagnostics ? new NativeDiagnosticCollector(diagnostics) : undefined
      const earlyDiagnostics:DiagnosticEvent[]=[]
      const subscribers = new Set<(state: CrossDeskNativeState) => void>()
      const publish = (wire: WireState) => {
        if (!wire || wire.handle !== handle || stop || signal.aborted) return
        if (terminal && (terminalState?.kind === 'transport-ended' ||
            (wire.kind !== 'transport-ended' && !((wire.kind === 'original-ended' || wire.kind === 'ended') &&
              terminalState?.kind === 'original-ending')))) return
        let state: CrossDeskNativeState
        switch (wire.kind) {
          case 'password-prompt':
          case 'password-submitted':
          case 'password-rejected':
          case 'password-cancelled':
            if (latestFrame || scope.managedRegistrationVersion !== 1) return
            state = passwordStage = { kind: wire.kind }
            break
          case 'connecting':
            // Do not replay a previous frame/input grant when a pending open
            // has already moved to a new connection state.
            rateRequests.stop()
            latestFrame = latestInput = latestRate = undefined
            state = { kind: 'connecting' }
            break
          case 'frame-submitted':
            passwordStage = undefined
            if (!Number.isSafeInteger(wire.width) || !Number.isSafeInteger(wire.height)
              || wire.width < 1 || wire.height < 1 || wire.width > 16384 || wire.height > 16384) return
            state = latestFrame = { kind: 'frame-submitted', width: wire.width, height: wire.height }
            break
          case 'ready-for-native-input': state = latestInput = { kind: 'ready-for-native-input' }; break
          case 'input-revoked': rateRequests.stop(); state = latestInput = { kind: 'input-revoked' }; break
          case 'original-rate':
            if (![0, 30, 60, 120, 144].includes(wire.rate)) return
            if (wire.rate === 0) rateRequests.stop()
            state = latestRate = { kind: 'original-rate', rate: wire.rate }; break
          case 'original-rate-result':
            if (!Number.isSafeInteger(wire.ticket) || wire.ticket <= 0 || ![0, 30, 60].includes(wire.rate)) return
            if (!rateRequests.received(wire.ticket, wire.rate) || !wire.rate) return
            state = latestRate = { kind: 'original-rate', rate: wire.rate }; break
          case 'original-ending':
          case 'original-ended':
            if (!linkEpoch || wire.linkEpoch !== linkEpoch) return
            rateRequests.stop()
            latestFrame = latestInput = latestRate = undefined
            terminal = true
            state = terminalState = { kind: wire.kind, linkEpoch }
            break
          case 'transport-ended':
            if (!linkEpoch || wire.linkEpoch !== linkEpoch || wire.cause !== 'transport_timed_out') return
            rateRequests.stop()
            latestFrame = latestInput = latestRate = undefined
            terminal = true
            state = terminalState = { kind: 'transport-ended', cause: 'transport_timed_out', linkEpoch }
            break
          case 'ended':
            rateRequests.stop()
            latestFrame = latestInput = latestRate = undefined
            terminal = true; state = terminalState = { kind: 'ended' }
            break
          default: return
        }
        for (const listener of subscribers) listener(state)
      }
      const unlisten = await listen<WireState|DiagnosticEvent>('sunday-crossdesk-remote', ({ payload }) => {
        if (!payload || !Number.isSafeInteger(payload.handle) || payload.handle <= 0) return
        if (payload.kind === 'original-diagnostics') {
          if (collector && Array.isArray(payload.rows) && payload.rows.length>0 && payload.rows.length<=64) {
            if(handle) collector.receive(payload,handle)
            else { if(earlyDiagnostics.length>=256) earlyDiagnostics.shift(); earlyDiagnostics.push(payload) }
          }
          return
        }
        if (handle) publish(payload)
        else {
          if (early.length === 16) early.shift()
          early.push(payload)
        }
      })
      let listening = true
      const detach = () => {
        if (!listening) return
        listening = false
        unlisten()
      }
      const close = () => stop ??= (async () => {
        terminal = true
        rateRequests.stop(); latestRate = undefined
        latestFrame = latestInput = undefined
        subscribers.clear()
        signal.removeEventListener('abort', abort)
        try {
          if (handle) {
            const tail=await invoke('p2p_crossdesk_close', { handle })
            collector?.receive(tail,handle)
          }
        } finally { collector?.finish(); detach() }
      })()
      const abort = () => {
        if (handle) void close().catch(() => {})
        else {
          detach()
          early.length = earlyDiagnostics.length = 0
          // Do not resolve close yet: if IPC reports a handle late, the
          // existing post-await abort check must still close that exact one.
        }
      }
      let phase: 'open' | 'viewport' = 'open'
      const bindViewport = async (rect: CrossDeskViewport) => {
        live(signal)
        if (terminal) throw new Error('Native remote view ended')
        // 说明：(可视区按整数 CSS 像素上报时，只收回边缘的取整误差，真正裁切仍交由原生端拒绝)。
        const { clip } = rect
        if (clip && clip.width > 0 && clip.height > 0) {
          const edges = [clip.left - rect.left, clip.top - rect.top,
            rect.left + rect.width - (clip.left + clip.width),
            rect.top + rect.height - (clip.top + clip.height)]
          // 说明：(小数边缘对齐不丢失用户主动缩放的范围)。
          if (edges.every(delta => delta >= -1e-9 && delta < 1)) rect = { ...rect, ...clip, clip }
        }
        return invoke<boolean>('p2p_crossdesk_viewport', { handle, rect })
      }
      const viewport = async (rect: CrossDeskViewport) => { await bindViewport(rect) }
      try {
        live(signal)
        signal.addEventListener('abort', abort, { once: true })
        const opened = await invoke<{ handle: number; linkEpoch?: number }>('p2p_crossdesk_open', {
          expectedPeer: peer,
          session: scope.session,
          managedRegistrationVersion: scope.managedRegistrationVersion,
        })
        if (!Number.isSafeInteger(opened.handle) || opened.handle <= 0) throw new Error('Invalid native view lease')
        handle = opened.handle
        for(const event of earlyDiagnostics.splice(0)) collector?.receive(event,handle)
        if (Number.isSafeInteger(opened.linkEpoch) && Number(opened.linkEpoch) > 0) linkEpoch = opened.linkEpoch
        live(signal)
        for (const event of early.splice(0)) publish(event)
        // 说明：(握手完成后再测画面位置，短暂布局变化由后续测量补齐)。
        phase = 'viewport'
        const initial = measureViewport()
        // 说明：(等待画面绑定时密码框可能已关闭，优先保留本次取消或拒绝的原因)。
        const passwordEnded = () => passwordStage?.kind === 'password-cancelled' || passwordStage?.kind === 'password-rejected'
        if (!passwordEnded()) {
          let bound = false
          try {
            if (initial) bound = await bindViewport(initial)
          } catch (error) {
            if (!passwordEnded()) throw error
          }
          if (!bound && !passwordEnded()) diagnose?.('viewport-deferred')
        }
        live(signal)
        if (terminal && !passwordEnded()) throw new Error('Native remote view ended')
        return {
          linkEpoch,
          async transportState() {
            if (!linkEpoch || stop || signal.aborted) return 'unknown'
            const answer = await invoke<{ state?: string; resumeReady?: boolean }>('p2p_crossdesk_link_state', { handle, linkEpoch }).catch(() => null)
            if (stop || signal.aborted) return 'unknown'
            if (answer?.state === 'live' || answer?.state === 'ended' || answer?.state === 'observing') return answer.state
            if (answer?.state !== 'timed-out' || typeof answer.resumeReady !== 'boolean') return 'unknown'
            return answer.resumeReady ? 'ready' : 'pending'
          },
          async authenticatedControl(timeoutMs) {
            if (!linkEpoch || stop || signal.aborted || !Number.isFinite(timeoutMs) || timeoutMs < 1000) return false
            const reply = await invoke<{ pong?: unknown }>('p2p_call', { method: 'ping', expectedPeer: peer,
              expectedLinkEpoch: linkEpoch, timeoutMs: Math.min(1500, Math.floor(timeoutMs)) }).catch(() => null)
            return !stop && !signal.aborted && reply?.pong === true
          },
          viewport,
          subscribe(listener) {
            if (passwordStage?.kind === 'password-cancelled' || passwordStage?.kind === 'password-rejected') {
              listener(passwordStage)
              return () => {}
            }
            if (terminal) {
              listener(terminalState ?? { kind: 'ended' })
              return () => {}
            }
            subscribers.add(listener)
            listener({ kind: 'connecting' })
            if (passwordStage) listener(passwordStage)
            if (latestFrame) listener(latestFrame)
            if (latestInput) listener(latestInput)
            if (latestRate) listener(latestRate)
            return () => subscribers.delete(listener)
          },
          async setOriginalRate(fps) {
            if (signal.aborted || terminal || !latestFrame || latestInput?.kind !== 'ready-for-native-input' || !latestRate?.rate) return false
            return rateRequests.set(fps, ticket => invoke<boolean>('p2p_crossdesk_command', { handle, op: 'frame-rate', data: { fps, ticket } }))
          },
          // 说明：(剪贴板不走旧版远控点击接口，必须在当前画面允许输入时调用)。
          haptic() {
            if (!signal.aborted && !terminal && latestFrame && latestInput?.kind === 'ready-for-native-input')
              void invoke('p2p_crossdesk_command',{handle,op:'haptic',data:{}}).catch(()=>{})
          },
          async clipboard(text) {
            if (signal.aborted || terminal || !latestFrame || latestInput?.kind !== 'ready-for-native-input') throw new Error('Control unavailable')
            return invoke<{text?:string|null;ok?:boolean}>('p2p_crossdesk_clipboard',{handle,text:text ?? null})
          },
          async command(input) {
            if (signal.aborted || terminal || !latestFrame || latestInput?.kind !== 'ready-for-native-input') return false
            const { op, ...data } = input
            return invoke<boolean>('p2p_crossdesk_command', { handle, op, data })
          },
          close,
        }
      } catch (error) {
        if (!signal.aborted) {
          const stage = typeof error === 'string' ? error as CrossDeskOpenDiagnostic : undefined
          diagnose?.(phase === 'open' && stage && crossDeskOpenDiagnostics.includes(stage) ? stage : 'android-open')
        }
        await close().catch(() => {})
        throw error
      }
    },
  }
}
