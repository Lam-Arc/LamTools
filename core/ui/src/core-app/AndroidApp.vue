<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, provide, ref, shallowRef, watch } from 'vue'
import LamToolsApp from '@/app/LamToolsApp.vue'
import { readDevices, remoteStatus, reserveDesktopRemote, desktopReservationBlockReason, saveConnectedDevice, type DesktopLinkReservation, type PairedDevice } from '@/app/remoteSession'
import type { LamToolsRuntime } from '@/app/runtime'
import type { TransportHttpRequest, TransportHttpResponse } from '@/transport/types'
import { canReuseDesktopLink, desktopWorkbenchOwnership, hasCurrentDesktopLink, queueRemoteDesktop, takeRemoteDesktopHandoff } from './androidRemoteFlow'
import { RemotePreparationFailure, remoteLinkDiagnostic, remoteDiagnosticError, type RemotePreparationResult } from '@/helpers/remoteConnectionFeedback'
import { requestRemoteHttp } from '@/transport/remoteTransport'
import { diagnosticSenderRefused, type OriginalDiagnosticSender } from '../../../ui/src/remote-desktop/crossdesk-diagnostics'
import AndroidRemoteConnect from '@/components/AndroidRemoteConnect.vue'
import AndroidRemoteDevices from '@/components/AndroidRemoteDevices.vue'
import SundayRemoteDesktop from '@/components/SundayRemoteDesktop.vue'
import { androidNativeMediaPort } from '@/remote-desktop/native-video-android'
import type { NativeMediaPort } from '@/remote-desktop/native-video'
import { remoteAttemptDiagnostics, type RemoteAttempt, type RemoteAttemptPhase } from '@/remote-desktop/attempt-diagnostics'
import { t } from '@/i18n'
import { awaitRemoteConnection, RemoteConnectionTimeout } from '../../../ui/src/remote-desktop/connection-progress'
import { pairedDeviceDesktopAction } from './deviceDesktopAction'

const props = defineProps<{ runtime: LamToolsRuntime }>()
// This Android build exposes only the original media owner; a disabled native
// bridge or an old host must not silently select the old Android/JPEG pipeline.
const requireOriginalDesktop = import.meta.env.VITE_SUNDAY_REMOTE_BACKEND === 'crossdesk-original'
const desktopSession = shallowRef<{
  peer: string
  connectionDiagnostic?: string
  send: (request: TransportHttpRequest) => Promise<TransportHttpResponse>
  createDetachedDiagnosticSender?: (peer:string, session:string) => OriginalDiagnosticSender | undefined
  onStartupDiagnostic?: (phase: RemoteAttemptPhase | 'native-first-submit') => void
  nativeMedia?: { peer: string; port: NativeMediaPort }
  resumeNativeDesktop?: (previousLinkEpoch: number, signal: AbortSignal) => Promise<number | null>
  onNativeLinkBound?: (linkEpoch: number) => boolean
  declineNativeDesktop?: () => void
  beginNativeDesktop?: () => boolean
}>()
let activeReservation: DesktopLinkReservation | undefined
function retireDesktopLink() {
  ++desktopEntry
  openingDesktop?.controller.abort()
  openingDesktop = undefined
  activeReservation?.release()
  activeReservation = undefined
}
// A native view is retired on Activity pause. Its closures must never be
// reused after that epoch is released. Resume only the same still-paired
// device through the ordinary exact-link preparation path on foreground.
let suspendedDesktop: { peer: string; runtime: LamToolsRuntime; workbenchPeer?: string } | undefined
const stopHiddenDesktop = () => {
  if (document.hidden) {
    const peer = desktopSession.value?.peer
    if (peer) {
      suspendedDesktop = { peer, runtime: props.runtime, workbenchPeer: props.runtime.capabilities.remote?.peer }
      retireDesktopLink()
      desktopSession.value = undefined
    } else if (openingDesktop || activeReservation) retireDesktopLink()
    return
  }
  const resume = suspendedDesktop
  suspendedDesktop = undefined
  if (!resume || desktopSession.value || connecting.value || openingDesktop ||
      props.runtime !== resume.runtime || props.runtime.capabilities.remote?.peer !== resume.workbenchPeer) return
  const device = readDevices().find(item => item.id === resume.peer)
  if (device) enterDevice(device, true)
}
type EnterResult = RemotePreparationResult

let openingDesktop: { controller: AbortController } | undefined
let desktopEntry = 0
const devicesOpen = ref(false)
const connecting = shallowRef<{ device?: PairedDevice; initialAction?: 'scan' | 'paste'; exactResume?: boolean }>()
let deviceTrigger: HTMLElement | undefined
type PendingDiagnostic = { peer: string; handle: RemoteAttempt }
let pendingDiagnostic: PendingDiagnostic | undefined
let stopAttemptWake: (() => void) | undefined
let restoringAttempt: Promise<void> | undefined
let diagnosticPageActive = false

function beginAttemptDiagnostic(peer: string): PendingDiagnostic | undefined {
  if (!requireOriginalDesktop || !readDevices().some(device => device.id === peer)) return
  if (pendingDiagnostic?.peer === peer) return pendingDiagnostic
  if (pendingDiagnostic) finishPendingAttempt('device-link-aborted')
  const handle = remoteAttemptDiagnostics.begin(peer)
  if (!handle) return
  remoteAttemptDiagnostics.note(handle, 'device-open-start')
  return pendingDiagnostic = { peer, handle }
}

function finishPendingAttempt(phase: 'device-link-unavailable' | 'device-link-timeout' | 'device-link-aborted') {
  const item = pendingDiagnostic
  pendingDiagnostic = undefined
  if (!item) return
  remoteAttemptDiagnostics.note(item.handle, phase)
  remoteAttemptDiagnostics.finish(item.handle)
  void flushAttemptDiagnostics()
}

/** Existing connected, authenticated peer only. Never starts a link, obtains
 * remote input, or borrows a lease from a different desktop. */
async function flushAttemptDiagnostics(reported?: Awaited<ReturnType<typeof remoteStatus>>) {
  await restoringAttempt
  if (!requireOriginalDesktop || document.hidden || !remoteAttemptDiagnostics.hasQueued()) return
  const runtime = props.runtime
  const snapshot = reported ?? await remoteStatus()
  const peer = snapshot?.peer
  if (!peer || !hasCurrentDesktopLink(snapshot, peer)) return
  const current = () => {
    const pinned = runtime.capabilities.remote?.peer
    return diagnosticPageActive && props.runtime === runtime && (!pinned || pinned === peer) &&
      !document.hidden && readDevices().some(device => device.id === peer)
  }
  await remoteAttemptDiagnostics.flush(peer, async payload => {
    if (!current() || !hasCurrentDesktopLink(await remoteStatus(), peer) || !current()) return null
    const response = await requestRemoteHttp({
      kind: 'http', method: 'POST', path: '/native-remote-desktop/stop', timeoutMs: 1200,
      cache: 'no-store', headers: { 'Content-Type': 'application/json' },
      body: new TextEncoder().encode(JSON.stringify(payload)),
    }, peer)
    if (!current() || response.status !== 200) return null
    try { return JSON.parse(new TextDecoder().decode(response.body)) ?? null }
    catch { return null }
  }, current)
}

async function wakeAttemptsOnNativeLink() {
  if (!requireOriginalDesktop) return
  try {
    const { listen } = await import('@tauri-apps/api/event')
    if (!diagnosticPageActive) return
    const stop = await listen<NonNullable<Awaited<ReturnType<typeof remoteStatus>>>>('p2p-state', ({ payload }) => {
      if (payload?.peer && hasCurrentDesktopLink(payload, payload.peer)) void flushAttemptDiagnostics(payload)
    })
    if (!diagnosticPageActive) stop()
    else stopAttemptWake = stop
  } catch { /* Foreground/detach can still retry, without opening a connection. */ }
  if (diagnosticPageActive) void flushAttemptDiagnostics()
}
function onAttemptForeground() {
  if (!document.hidden) void flushAttemptDiagnostics()
}

function desktopAttemptDiagnostics(peer: string) {
  let owned = pendingDiagnostic?.peer === peer ? pendingDiagnostic : undefined
  if (owned) pendingDiagnostic = undefined
  return (phase: RemoteAttemptPhase | 'native-first-submit') => {
    if (!owned && phase === 'request-start') {
      owned = beginAttemptDiagnostic(peer)
      if (pendingDiagnostic === owned) pendingDiagnostic = undefined
    }
    if (!owned) return
    if (phase === 'native-first-submit') {
      // The original lease ledger owns normal session diagnostics. This is
      // submission only; it is not an optical first-frame measurement.
      remoteAttemptDiagnostics.finish(owned.handle, true)
      owned = undefined
      return
    }
    remoteAttemptDiagnostics.note(owned.handle, phase)
    if (phase === 'viewer-closed') {
      remoteAttemptDiagnostics.finish(owned.handle)
      owned = undefined
      void flushAttemptDiagnostics()
    }
  }
}

// 说明：(在现有 Sunday 环境开启会话，锁定设备和传输，不用第二个 ID 或密码)。

provide(pairedDeviceDesktopAction, (device) => {
  if (desktopSession.value || openingDesktop || connecting.value) return
  deviceTrigger = document.activeElement instanceof HTMLElement ? document.activeElement : undefined
  enterDevice(device)
})

function enterDevice(device: PairedDevice, exactResume = false) {
  if (openingDesktop || connecting.value || desktopSession.value) return
  if (!props.runtime.capabilities.remote?.peer) desktopWorkbenchOwnership.begin()
  beginAttemptDiagnostic(device.id)
  connecting.value = { device, exactResume }
}
async function preparePaired(peer: string): Promise<EnterResult> {
  // A different pinned workbench still uses the existing checked dial and switch path.
  if (!canReuseDesktopLink(props.runtime.capabilities.remote?.peer, peer)) return {
    state: 'not-ready', diagnostic: 'prepare: a different workbench is selected; authenticated device switch required'
  }
  const prompt = connecting.value
  const result = await enterPinned(peer)
  if (result === 'opened' && connecting.value === prompt) connecting.value = undefined
  return result
}

async function enterPinned(peer: string): Promise<EnterResult> {
  if (desktopSession.value || openingDesktop) throw new RemotePreparationFailure(
    'prepare', desktopSession.value ? 'viewer_already_open' : 'desktop_open_in_progress',
    '已有远程桌面连接正在打开，请先退出原连接或稍后重试。')
  const runtime = props.runtime
  const workbenchPeer = runtime.capabilities.remote?.peer
  if (!canReuseDesktopLink(workbenchPeer, peer)) throw new RemotePreparationFailure(
    'prepare', 'workbench_changed', '工作环境已切换，请重新选择要连接的电脑。')
  if (document.hidden) throw new RemotePreparationFailure(
    'prepare', 'application_backgrounded', '应用已切到后台，请返回 Sunday 后重试。')
  let reservation = requireOriginalDesktop ? reserveDesktopRemote(peer) : undefined
  if (requireOriginalDesktop && !reservation) {
    const reason = desktopReservationBlockReason(peer) ?? 'reservation_unavailable'
    throw new RemotePreparationFailure('reserve-link', reason,
      reason === 'background_native_dial_in_progress' ? '设备正在后台重连，请等待连接完成后重试。'
      : reason === 'device_switch_in_progress' ? '设备正在切换，请稍后重试。'
      : reason === 'application_backgrounded' ? '应用已切到后台，请返回 Sunday 后重试。'
      : '已有远程桌面连接占用当前连接，请返回后重试。')
  }
  activeReservation = reservation
  const entry = ++desktopEntry
  const owner = { controller: new AbortController() }
  openingDesktop = owner
  let opened = false
  let boundEpoch: number | undefined
  const chosenView = () => entry === desktopEntry && props.runtime === runtime &&
    runtime.capabilities.remote?.peer === workbenchPeer && !document.hidden
  const current = () => chosenView() && (!requireOriginalDesktop ||
    (reservation !== undefined && activeReservation === reservation && reservation.current()))
  let preparationStage = 'read-native-status'
  let preparationDiagnostic = ''
  const retiredReason = () => document.hidden ? 'application_backgrounded'
    : entry !== desktopEntry ? 'entry_retired'
    : props.runtime !== runtime || runtime.capabilities.remote?.peer !== workbenchPeer ? 'workbench_changed'
    : activeReservation !== reservation || (reservation && !reservation.current()) ? 'reservation_lost'
    : desktopSession.value ? 'viewer_already_open' : 'setup_unavailable'
  try {
    const setup = await awaitRemoteConnection(async () => {
      let statusIssue = ''
      const [status, api] = await Promise.all([remoteStatus(error => { statusIssue = remoteDiagnosticError(error) }), import('@tauri-apps/api/core').catch(() => undefined)])
      preparationDiagnostic = remoteLinkDiagnostic(status, peer) + (statusIssue ? '\nStatus error: ' + statusIssue : '')
      owner.controller.signal.throwIfAborted()
      if (!current()) return
      if (!hasCurrentDesktopLink(status, peer)) return { linked: false as const }
      // 说明：(原版播放器只查询自己的能力，旧播放器在原版构建里必定关闭)。
      const capability = requireOriginalDesktop ? 'p2p_crossdesk_enabled' : 'p2p_video_candidate_enabled'
      preparationStage = 'native-media-capability'
      const nativeEnabled = await api?.invoke<boolean>(capability).catch(error => {
        preparationDiagnostic += '\nNative capability error: ' + remoteDiagnosticError(error)
        return false
      })
      preparationDiagnostic += '\nNative media capability: ' + (nativeEnabled === true ? 'available' : 'unavailable')
      return { linked: true as const, port: nativeEnabled === true && api ? androidNativeMediaPort(peer, api.invoke) : undefined }
    }, 10_000, owner.controller.signal)
    if (!current() || desktopSession.value || !setup) throw new RemotePreparationFailure(
      preparationStage, retiredReason(), '准备连接期间设备或应用状态已变化，请重新打开远控。', preparationDiagnostic)
    if (!setup.linked) {
      if (pendingDiagnostic?.peer === peer) remoteAttemptDiagnostics.note(pendingDiagnostic.handle, 'device-link-unavailable')
      return { state: 'not-ready', diagnostic: preparationDiagnostic }
    }
    const port = setup.port
    if (reservation && !port?.crossDesk) {
      // Keep original-only unavailable UI; release the dial reservation rather
      // than block the workbench needed to repair it.
      reservation.release()
      activeReservation = undefined
    }
    desktopSession.value = {
      peer, connectionDiagnostic: preparationDiagnostic,
      ...(requireOriginalDesktop ? { onStartupDiagnostic: desktopAttemptDiagnostics(peer) } : {}),
      createDetachedDiagnosticSender(expectedPeer, session) {
        if (expectedPeer !== peer || !/^[A-Za-z0-9_-]{22}$/.test(session)) return
        // Keep the transport identity selected by the native viewer, not the
        // UI reservation. This closure cannot dial, control or request a lease.
        const epoch = boundEpoch
        return async payload => {
          const currentPeer = runtime.capabilities.remote?.peer
          if (props.runtime !== runtime || (currentPeer && currentPeer !== peer) ||
              !readDevices().some(device => device.id === peer)) return diagnosticSenderRefused
          const response = await requestRemoteHttp({
            kind:'http', method:'POST', path:'/native-remote-desktop/stop', timeoutMs:1200,
            cache:'no-store', headers:{'X-Sunday-Remote-Session':session,'Content-Type':'application/json'},
            body:new TextEncoder().encode(JSON.stringify({crossDeskDiagnostics:payload.crossDeskDiagnostics})),
          }, peer, epoch)
          if (response.status === 403 || response.status === 422) return diagnosticSenderRefused
          if (response.status !== 200) return null
          try { return JSON.parse(new TextDecoder().decode(response.body)) ?? null }
          catch { return null }
        }
      },
      ...(port ? { nativeMedia: { peer, port } } : {}),
      ...(reservation && port?.crossDesk ? {
        beginNativeDesktop() {
          if (current()) return true
          if (!chosenView() || reservation || activeReservation) return false
          reservation = reserveDesktopRemote(peer)
          activeReservation = reservation
          return Boolean(reservation)
        },
        declineNativeDesktop() {
          if (!reservation || activeReservation !== reservation) return
          reservation.release()
          activeReservation = reservation = undefined
          boundEpoch = undefined
        },
        async resumeNativeDesktop(previousLinkEpoch: number, signal: AbortSignal) {
          const owner = reservation
          if (!owner || !current() || boundEpoch !== previousLinkEpoch || signal.aborted) return null
          const epoch = await owner.resume(previousLinkEpoch, signal)
          if (reservation !== owner || !current() || signal.aborted || boundEpoch !== previousLinkEpoch || epoch === null) return null
          boundEpoch = epoch
          return epoch
        },
        onNativeLinkBound(epoch: number) {
          if (!current() || !Number.isSafeInteger(epoch) || epoch <= 0 ||
              (boundEpoch !== undefined && boundEpoch !== epoch)) return false
          boundEpoch = epoch
          return true
        },
      } : {}),
      async send(request) {
        if (!current()) throw new Error('已切换工作环境，请重新打开远控。')
        // This stays on the existing paired RPC. After original port.open (and
        // after recovery), native also checks the exact latest authenticated
        // epoch before forwarding the narrow old stop or new session request.
        return requestRemoteHttp(request, peer, boundEpoch)
      },
    }
    opened = true
    if (!runtime.capabilities.remote?.peer) desktopWorkbenchOwnership.finish(true)
    return 'opened'
  } catch (error) {
    if (error instanceof RemotePreparationFailure) throw error
    throw new RemotePreparationFailure(preparationStage,
      error instanceof RemoteConnectionTimeout ? 'deadline' : owner.controller.signal.aborted ? retiredReason() : 'preparation_failed',
      error instanceof RemoteConnectionTimeout ? '准备远程桌面超时，请重试。' : '未能准备远程桌面，请重试。',
      [preparationDiagnostic, remoteDiagnosticError(error)].filter(Boolean).join('\n'))
  } finally {
    if (!opened) {
      reservation?.release()
      if (activeReservation === reservation) activeReservation = undefined
    }
    owner.controller.abort()
    if (openingDesktop === owner) openingDesktop = undefined
  }
}

async function onConnected(value: { peer: string; ticket: string; resume: string; name: string }): Promise<boolean> {
  const prompt = connecting.value
  if (!prompt || document.hidden) throw new RemotePreparationFailure('handoff',
    document.hidden ? 'application_backgrounded' : 'entry_retired', '连接已中止，请重新打开远控。')
  const fromLocalWorkbench = !props.runtime.capabilities.remote?.peer
  if (fromLocalWorkbench) desktopWorkbenchOwnership.begin()
  saveConnectedDevice(value.ticket, value.resume, value.name)
  if (canReuseDesktopLink(props.runtime.capabilities.remote?.peer, value.peer)) {
    try {
      const opened = await enterPinned(value.peer)
      if (connecting.value !== prompt) throw new RemotePreparationFailure('handoff', 'entry_retired', '连接已中止，请重新打开远控。')
      if (opened !== 'opened') throw new RemotePreparationFailure('handoff', 'authenticated_link_unavailable',
        '设备已连接，但未能打开桌面。请重试。', typeof opened === 'object' ? opened.diagnostic : '')
      connecting.value = undefined
      return true
    } finally {
      if (connecting.value === prompt && fromLocalWorkbench) desktopWorkbenchOwnership.finish(false)
    }
  }
  // Retain the existing authenticated workbench switch when targeting a different PC.
  const pending = pendingDiagnostic
  let stream: string | undefined
  if (pending?.peer === value.peer) {
    try { stream = await awaitRemoteConnection(() => remoteAttemptDiagnostics.handoff(pending.handle), 100) }
    catch { /* Diagnostics cannot delay a successful device handoff. */ }
    if (connecting.value !== prompt || document.hidden) throw new RemotePreparationFailure('handoff',
      document.hidden ? 'application_backgrounded' : 'entry_retired', '连接已中止，请重新打开远控。')
    // If browser storage cannot hand over this measurement, the new page
    // records its subsequent native phases independently instead.
    if (!stream) remoteAttemptDiagnostics.discard(pending.handle)
  }
  queueRemoteDesktop(value.peer, stream)
  window.location.reload()
  return true
}

async function restoreDeviceFocus() {
  const trigger = deviceTrigger
  deviceTrigger = undefined
  await nextTick()
  if (desktopSession.value || connecting.value || devicesOpen.value) return
  if (trigger?.isConnected) trigger.focus()
  else document.querySelector<HTMLElement>('[data-mobile-nav="settings"]')?.focus()
}
function closeConnect() {
  suspendedDesktop = undefined
  finishPendingAttempt('device-link-aborted')
  desktopWorkbenchOwnership.finish(false)
  retireDesktopLink()
  connecting.value = undefined
  void restoreDeviceFocus()
}

onMounted(() => {
  document.addEventListener('visibilitychange', stopHiddenDesktop)
  document.addEventListener('visibilitychange', onAttemptForeground)
  diagnosticPageActive = true
  const request = takeRemoteDesktopHandoff()
  if (requireOriginalDesktop && request?.diagnosticStream && !document.hidden &&
      props.runtime.capabilities.remote?.peer === request.peer &&
      readDevices().some(device => device.id === request.peer)) {
    // Restore the intentional reload before a link event can mistake the
    // still-running attempt for the remains of a terminated process.
    restoringAttempt = remoteAttemptDiagnostics.resume(request.peer, request.diagnosticStream).then(handle => {
      if (handle && diagnosticPageActive && !pendingDiagnostic && !connecting.value && !desktopSession.value && !document.hidden) {
        pendingDiagnostic = { peer: request.peer, handle }
      } else if (handle) remoteAttemptDiagnostics.finish(handle)
    }).catch(() => {}).finally(() => { restoringAttempt = undefined })
  }
  void wakeAttemptsOnNativeLink()
  void (async () => {
    await restoringAttempt
    if (!diagnosticPageActive || !request || document.hidden) return
    const device = readDevices().find(item => item.id === request.peer)
    if (device && request.peer === props.runtime.capabilities.remote?.peer) enterDevice(device)
    else devicesOpen.value = true
  })()
})

onBeforeUnmount(() => {
  diagnosticPageActive = false
  suspendedDesktop = undefined
  document.removeEventListener('visibilitychange', stopHiddenDesktop)
  document.removeEventListener('visibilitychange', onAttemptForeground)
  stopAttemptWake?.()
  stopAttemptWake = undefined
  retireDesktopLink()
})
watch([() => props.runtime, () => props.runtime.capabilities.remote?.peer], () => {
  suspendedDesktop = undefined
  retireDesktopLink()
  desktopSession.value = undefined
}, { flush: 'sync' })
watch(() => props.runtime.capabilities.remote?.peer, () => { void flushAttemptDiagnostics() })

async function closeDesktop() {
  suspendedDesktop = undefined
  retireDesktopLink()
  desktopSession.value = undefined
  await restoreDeviceFocus()
}
async function closeDevices() {
  desktopWorkbenchOwnership.finish(false)
  retireDesktopLink()
  devicesOpen.value = false
  await nextTick()
  document.querySelector<HTMLElement>('[data-mobile-nav="settings"]')?.focus()
}
</script>

<template>
  <div :inert="!!desktopSession || !!connecting || devicesOpen" style="display: contents">
    <LamToolsApp :runtime="runtime" :mobile-dialog-open="!!desktopSession || !!connecting || devicesOpen" />
  </div>
  <AndroidRemoteDevices
    v-if="devicesOpen" v-show="!desktopSession && !connecting" :suspended="!!desktopSession || !!connecting"
    :peer="runtime.capabilities.remote?.peer"
    @close="closeDevices" @enter="enterDevice" @pair="action => connecting = { initialAction: action }"
  />
  <AndroidRemoteConnect v-if="connecting && !desktopSession" :device="connecting.device" :initial-action="connecting.initialAction" :exact-resume="connecting.exactResume"
    :prepare="preparePaired" :complete="onConnected" @close="closeConnect"
    @attempt-start="beginAttemptDiagnostic" @attempt-failed="finishPendingAttempt" />
  <SundayRemoteDesktop
    v-if="desktopSession"
    :paired="Boolean(desktopSession.peer)" :connection-diagnostic="desktopSession.connectionDiagnostic"
    :require-original="requireOriginalDesktop"
    :send="desktopSession.send"
    :diagnostic-context="runtime"
    :create-detached-diagnostic-sender="desktopSession.createDetachedDiagnosticSender"
    :on-startup-diagnostic="desktopSession.onStartupDiagnostic"
    :native-media="desktopSession.nativeMedia"
    :resume-native-desktop="desktopSession.resumeNativeDesktop"
    :on-native-link-bound="desktopSession.onNativeLinkBound"
    :begin-native-desktop="desktopSession.beginNativeDesktop"
    :decline-native-desktop="desktopSession.declineNativeDesktop"
    @close="closeDesktop"
  />
</template>
