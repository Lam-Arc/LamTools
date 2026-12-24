<script setup lang="ts">
import { invoke } from '@tauri-apps/api/core'
import { listen, type UnlistenFn } from '@tauri-apps/api/event'
import { t } from '@/i18n/index.ts'
import DevicePairingSheet from '@/components/DevicePairingSheet.vue'
import { nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import type { PairedDevice } from '@/app/remoteSession'
import RemoteConnectionProgress from '../../../ui/src/components/RemoteConnectionProgress.vue'
import { RemoteConnectionTimeout } from '../../../ui/src/remote-desktop/connection-progress'
import { androidPairingName, remoteAttemptId, remoteConnectMessage, watchDesktopDial } from '@/core-app/androidRemoteFlow'

type DialResult = { peer?: string; resume?: string; name?: string }
type Phase = 'ready' | 'scanning' | 'connecting' | 'waiting' | 'error' | 'opening'
type ConnectedDevice = { peer: string; ticket: string; resume: string; name: string }
const props = defineProps<{
  device?: PairedDevice
  initialAction?: 'scan' | 'paste'
  exactResume?: boolean
  prepare: (peer: string) => Promise<'opened' | 'not-ready' | 'dial-in-progress'>
  complete: (device: ConnectedDevice) => Promise<boolean>
}>()
const emit = defineEmits<{
  close: []
  'attempt-start': [peer: string]
  'attempt-failed': [phase: 'device-link-timeout' | 'device-link-unavailable']
}>()
const phase = ref<Phase>('ready')
const detail = ref('')
const showCode = ref(false)
const code = ref('')
const pairingSheet = ref<InstanceType<typeof DevicePairingSheet>>()
const pairedPanel = ref<HTMLElement>()
let generation = 0
let timer: ReturnType<typeof setTimeout> | undefined
let currentDial: { id: string; waitingForApproval: boolean; abort: AbortController } | undefined
let lastTicket = ''
let deadline = 0
let dismissing = false
let disposed = false
let progressReady: Promise<void> = Promise.resolve()
let stopProgress: UnlistenFn | undefined

function retireDial(dial = currentDial) {
  if (!dial || currentDial !== dial) return
  currentDial = undefined
  dial.abort.abort() // Leave the page and release UI timers without an IPC round trip.
  void invoke('p2p_cancel_connect_attempt', { connectAttempt: dial.id }).catch(() => {})
}

function reset(): number {
  clearTimeout(timer)
  timer = undefined
  return ++generation
}
function failureStage(error: unknown): 'device-link-timeout' | 'device-link-unavailable' {
  const message = error instanceof Error ? error.message : typeof error === 'string' ? error : ''
  return error instanceof RemoteConnectionTimeout || /desktop connection timeout|deadline has elapsed|连接超时/i.test(message)
    ? 'device-link-timeout' : 'device-link-unavailable'
}

function change(next: Phase, message = '',
  diagnostic: 'device-link-timeout' | 'device-link-unavailable' = 'device-link-unavailable') {
  phase.value = next
  detail.value = message
  if (next === 'error' && props.device) emit('attempt-failed', diagnostic)
  if (next === 'waiting' || next === 'error') void nextTick(() => {
    if (disposed || dismissing || phase.value !== next || document.visibilityState === 'hidden') return
    if (props.device) pairedPanel.value?.querySelector<HTMLElement>('[data-remote-connection-cancel]')?.focus()
    else pairingSheet.value?.focusHeading()
  })
}
function schedule(ticket: string, attempt: number) {
  if (document.visibilityState === 'hidden') return
  if (Date.now() >= deadline) {
    change('error', '这次确认等太久了。请在电脑上重新生成配对码。')
    return
  }
  timer = setTimeout(() => {
    timer = undefined
    if (document.visibilityState !== 'hidden') void dial(ticket, attempt, true)
  }, 2_500)
}
function onVisibility() {
  if (document.visibilityState === 'hidden') {
    clearTimeout(timer)
    timer = undefined
  } else if (phase.value === 'waiting' && !timer && !currentDial && lastTicket) {
    schedule(lastTicket, generation)
  }
}
async function dial(ticket: string, attempt: number, polling = false) {
  if (attempt !== generation) return
  if (!polling) change('connecting', props.device ? '正在连接这台电脑…' : '正在向电脑提交配对请求…')
  const waitingForApproval = !polling && !props.device
  const budgetMs = polling ? Math.min(10_000, deadline - Date.now()) : waitingForApproval ? 120_000 : 40_000
  if (budgetMs <= 0) {
    change('error', '这次确认等太久了。请在电脑上重新生成配对码。')
    return
  }
  const owner = { id: remoteAttemptId(), waitingForApproval, abort: new AbortController() }
  currentDial = owner
  const start = () => invoke<DialResult>('p2p_connect', {
    ticket, name: androidPairingName(), timeoutMs: budgetMs,
    ...(waitingForApproval ? { pairingAttempt: owner.id, pairingIntent: true } : { connectAttempt: owner.id }),
    // An automatic foreground reopen may never displace a different
    // native peer. The original explicitly selected different-PC flow
    // retains its ordinary authenticated handoff behavior.
    ...(props.exactResume && props.device ? { expectedPeer: props.device.id } : {}),
  })
  let settled = false
  const request = (waitingForApproval ? progressReady.then(() => {
    if (attempt !== generation || currentDial !== owner) throw new Error('connection canceled')
    return start()
  }) : start()).finally(() => { settled = true })
  try {
    const result = await watchDesktopDial(request, budgetMs + (waitingForApproval ? 75_000 : 0), () => {
      if (attempt === generation && phase.value === 'connecting') {
        detail.value = '连接比平时慢，仍在等待电脑回应。'
      }
    }, owner.abort.signal)
    if (attempt !== generation || currentDial !== owner) return
    if (!result?.peer || (props.device && result.peer !== props.device.id)) {
      retireDial(owner)
      change('error', '没能确认这台电脑。请返回设备列表重试。')
      return
    }
    currentDial = undefined // Hand off ownership of the authenticated link.
    const handoff = reset()
    change('opening', '正在打开桌面…')
    try {
      const opened = await props.complete({ peer: result.peer, ticket, resume: result.resume || '', name: result.name || props.device?.name || '电脑' })
      if (!opened && handoff === generation) change('error', '设备已连接，但未能打开桌面。请重试。')
    } catch (error) {
      if (handoff === generation) change('error', error instanceof RemoteConnectionTimeout
        ? '打开桌面超时，请重试。' : '未能打开这台电脑，请重试。',
        failureStage(error))
    }
  } catch (error) {
    if (attempt !== generation) return
    if (!settled) retireDial(owner) // Native IPC exceeded the independent UI deadline.
    const message = remoteConnectMessage(error)
    if (message.wait && !props.device) {
      if (phase.value !== 'waiting') change('waiting', message.text)
      // Only an actual legacy pending refusal redials. A progress event never polls.
      schedule(ticket, attempt)
    } else change('error', message.wait ? '这台电脑需要重新配对。' : message.text,
      failureStage(error))
  } finally {
    if (currentDial === owner) currentDial = undefined
  }
}
function connect(ticket: string) {
  if (currentDial || !ticket) return
  lastTicket = ticket
  deadline = Date.now() + 120_000
  void dial(ticket, reset())
}
async function connectPaired() {
  const device = props.device
  if (!device || dismissing || disposed || (phase.value !== 'ready' && phase.value !== 'error')) return
  emit('attempt-start', device.id)
  const attempt = reset()
  change('connecting', device.name)
  try {
    const result = await props.prepare(device.id)
    if (attempt !== generation) return
    if (result === 'opened') return
    if (result === 'dial-in-progress') {
      change('error', '未能准备这台电脑的连接，请重试。')
    } else if (device.ticket) {
      connect(device.ticket)
    } else {
      change('error', '没有可用的设备配对记录，请返回后重新配对。')
    }
  } catch (error) {
    if (attempt === generation) change('error', error instanceof RemoteConnectionTimeout
      ? '打开桌面超时，请重试。' : '未能打开这台电脑，请重试。',
        failureStage(error))
  }
}
async function scan() {
  if (phase.value === 'scanning' || currentDial) return
  const attempt = reset()
  showCode.value = false
  change('scanning', '正在打开相机…')
  try {
    const result = await invoke<{ ticket?: string | null }>('p2p_scan')
    if (attempt !== generation) return
    if (result?.ticket && /^sunday[23]:\S+$/i.test(result.ticket.trim())) connect(result.ticket.trim())
    else if (result?.ticket) change('error', '这不是 Sunday 的电脑配对码。请扫电脑上刚生成的二维码。')
    else if (props.initialAction === 'scan') void dismiss()
    else change('ready')
  } catch (error) {
    if (attempt === generation) change('error', remoteConnectMessage(error,'camera').text)
  }
}
async function showPaste() {
  reset()
  change('ready')
  showCode.value = true
  await nextTick()
  pairingSheet.value?.focusInput()
}
function submitCode() {
  showCode.value = true
  const ticket = code.value.trim()
  if (!/^sunday[23]:\S+$/i.test(ticket)) {
    change('error', '请输入电脑上显示的完整配对码。')
    return
  }
  connect(ticket)
}
function dismiss() {
  if (dismissing) return
  dismissing = true
  reset()
  retireDial()
  emit('close')
}
function onBack(event: Event) {
  event.preventDefault()
  void dismiss()
}
onMounted(() => {
  window.addEventListener('sunday:back', onBack)
  document.addEventListener('visibilitychange', onVisibility)
  if (props.device) {
    pairedPanel.value?.querySelector<HTMLElement>('[data-remote-connection-cancel]')?.focus()
    void connectPaired()
  } else {
    progressReady = listen<{ phase?: string; pairingAttempt?: string }>('p2p-progress', ({ payload }) => {
      if (disposed || dismissing || !currentDial?.waitingForApproval || payload?.pairingAttempt !== currentDial.id ||
          payload.phase !== 'pairing_pending' || phase.value !== 'connecting') return
      // The event is only a prompt. Only p2p_connect's authenticated result can open the viewer.
      change('waiting', remoteConnectMessage('pairing_pending').text)
    }).then(stop => {
      if (disposed) stop()
      else stopProgress = stop
    }).catch(() => { /* The same native request still returns its authoritative result. */ })
    if (props.initialAction === 'scan') void scan()
    else if (props.initialAction === 'paste') void showPaste()
    else pairingSheet.value?.focusPrimary()
  }
})
onBeforeUnmount(() => {
  disposed = true
  reset()
  retireDial()
  stopProgress?.()
  window.removeEventListener('sunday:back', onBack)
  document.removeEventListener('visibilitychange', onVisibility)
})
</script>

<template>
  <section v-if="device" ref="pairedPanel" class="rd-connect rd-connect--paired rd-page" role="dialog" aria-modal="true"
    aria-label="连接远程桌面" @keydown.esc.stop.prevent="dismiss">
    <RemoteConnectionProgress
      :title="phase === 'error' ? '未能连接电脑' : phase === 'opening' ? '正在打开桌面' : '正在连接电脑'"
      :detail="phase === 'error' || phase === 'connecting' ? detail || device.name : device.name"
      :failed="phase === 'error'" :retry="Boolean(device.ticket)"
      @cancel="dismiss" @retry="connectPaired"
    />
  </section>
  <!-- 说明：(未配对快捷页复用配对界面；已配对重连和原生扫码、进度、批准、取消保持原链路)。 -->
  <section v-else class="rd-connect rd-page rd-sunrise" role="dialog" aria-modal="true" :aria-label="t('设备配对')" @keydown.esc.stop.prevent="dismiss">
    <DevicePairingSheet ref="pairingSheet" v-model="code" mobile screen="connect"
      :busy="phase !== 'ready' && phase !== 'error'" :error="phase === 'error' ? detail : ''"
      :status="phase === 'error' ? '' : detail" @scan="scan" @pair="submitCode" @back="dismiss">
      <button v-if="phase === 'error' && !showCode && lastTicket" type="button" @click="connect(lastTicket)">{{ t('用刚才的配对码重试') }}</button>
    </DevicePairingSheet>
  </section>
</template>

<style src="./android-remote-layout.css"></style>
<style scoped>
.rd-connect{z-index:760;padding-top:var(--mobile-header-offset, var(--native-safe-area-top,env(safe-area-inset-top,0px)));padding-bottom:max(var(--native-keyboard-inset,0px),var(--native-safe-area-bottom,env(safe-area-inset-bottom,0px)));}
.rd-connect--paired { display: grid; grid-template-columns: min(100%, 312px); place-content: safe center; justify-items: center; padding-inline: 16px; overflow: auto; }
.rd-sunrise { overflow: auto; box-sizing: border-box; }
.rd-sunrise > * { flex-shrink: 0; }
</style>
