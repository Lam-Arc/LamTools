<template>
  <div class="cu-root" :class="{ 'cu-root--paused': paused }">
    <ComputerUseCapsule
      v-if="sources.length"
      ref="capsuleRef"
      :sources="sources"
      :label="label"
      :stopping="!canStop"
      :agent-stopping="agentStopping"
      :external-stopping="externalStopping"
      :paused="paused"
      :screen-frame="!windowScoped || Boolean(external)"
      @stop="stopVisible"
      @stop-source="stop"
    />
    <ComputerUseCursor v-if="cursorPoint" :x="cursorPoint[0]" :y="cursorPoint[1]" />
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { getCurrentWebviewWindow } from '@tauri-apps/api/webviewWindow'
import { invoke } from '@tauri-apps/api/core'
import { windowsNativeMediaEnabled } from '@/remote-desktop/windows-native-media'
import { externalControlIcon, readExternalControl, type ControlSource, type ExternalControl } from './controlSources'
import {
  ESCAPE_EVENT, REQUEST_TIMEOUT_MS, WINDOW_PREFIX, isTaskId, readSnapshot, type ComputerUseStatus,
} from './computerUseStatus'
import ComputerUseCapsule from './ComputerUseCapsule.vue'
import ComputerUseCursor from './ComputerUseCursor.vue'

const POLL_MS = 900
const ACTIVE_AGENT_POLL_MS = 180
const nativeLabel = getCurrentWebviewWindow().label
const overlayId = nativeLabel.startsWith(WINDOW_PREFIX) ? nativeLabel.slice(WINDOW_PREFIX.length) : ''
const taskId = isTaskId(overlayId) ? overlayId : null
const agentActive = ref(taskId !== null)
const agentPresentation = ref<'capsule' | 'cursor-only' | null>(null)
const status = ref<ComputerUseStatus | null>(null)
const external = ref<ExternalControl | null>(null)
const externalIcon = ref<'phone' | 'computer'>('computer')
const agentRequest = ref(false)
const externalStopping = ref(false)
const agentUnconfirmed = ref(false)
const externalUnconfirmed = ref(false)
const capsuleRef = ref<InstanceType<typeof ComputerUseCapsule> | null>(null)
let timer: ReturnType<typeof setInterval> | undefined
let base: string | undefined
let disposed = false
let polling = false
let closing = false
let shown = false
let remoteEnabled = false
let lastRemotePoll = -Infinity
let revision = 0

const sources = computed<ControlSource[]>(() => {
  const list: ControlSource[] = []
  if (external.value) list.push(externalIcon.value)
  if (agentActive.value && agentPresentation.value === 'capsule') list.push('sunday')
  return list
})
const paused = computed(() => !external.value && status.value?.state === 'paused')
const windowScoped = computed(() => agentActive.value && status.value?.window_scoped === true)
const agentStopping = computed(() => agentRequest.value || (status.value?.state === 'stopping' && !agentUnconfirmed.value))
const canStop = computed(() => sources.value.some(source => source === 'sunday' ? !agentStopping.value : !externalStopping.value))
const label = computed(() => {
  const showsAgent = sources.value.includes('sunday')
  if ((showsAgent && agentRequest.value) || externalStopping.value) return '正在停止…'
  if ((showsAgent && agentUnconfirmed.value) || externalUnconfirmed.value) return '未确认停止，可重试'
  if (showsAgent && !external.value && agentStopping.value) return '正在停止…'
  return paused.value ? '已暂停操作' : '正在控制你的电脑'
})
const cursorPoint = computed<[number, number] | null>(() => {
  const point = status.value?.cursor
  // Realtime injects at the physical mouse pointer; a second drawn arrow is a duplicate.
  if (!point || point.length !== 2 || !agentActive.value || windowScoped.value || agentPresentation.value === 'cursor-only') return null
  const ratio = window.devicePixelRatio || 1
  return [point[0] / ratio, point[1] / ratio]
})

async function agentSnapshot(stopId?: string) {
  base ||= await invoke<string>('get_api_base')
  const action = stopId ? 'control' : 'status'
  const response = await fetch(`${base}/api/core/computer-use/${action}`, {
    ...(stopId ? {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action: 'stop', task_id: stopId }),
    } : {}),
    signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
  })
  if (!response.ok) throw Error('电脑操控状态不可用')
  return readSnapshot(await response.json())
}

async function poll(): Promise<void> {
  if (disposed || polling || agentRequest.value || externalStopping.value) return
  polling = true
  const before = revision
  try {
    const now = performance.now()
    const refreshRemote = remoteEnabled && now - lastRemotePoll >= POLL_MS
    if (refreshRemote) lastRemotePoll = now
    const [agent, remote] = await Promise.allSettled([
      taskId && agentActive.value ? agentSnapshot() : null,
      refreshRemote ? readExternalControl() : null,
    ])
    if (disposed || before !== revision) return
    if (refreshRemote && remote.status === 'fulfilled') {
      const next = remote.value
      if (next?.id !== external.value?.id) externalUnconfirmed.value = false
      if (next && (next.peer !== external.value?.peer || next.deviceType !== external.value?.deviceType)) {
        externalIcon.value = next.deviceType ?? 'computer'
        if (!next.deviceType) {
          void externalControlIcon(next.peer).then(icon => {
            if (!disposed && external.value?.id === next.id && !external.value.deviceType) externalIcon.value = icon
          }).catch(() => {})
        }
      }
      external.value = next
    }
    if (agent.status === 'rejected') {
      base = undefined
      if (agentActive.value && agentPresentation.value === null) agentPresentation.value = 'capsule'
      if (status.value?.state === 'stopping') agentUnconfirmed.value = true
    } else if (agent.value && (agent.value.session === null || agent.value.session.task_id === taskId)) {
      const next = agent.value
      if (next.session?.task_id === taskId) {
        agentPresentation.value = next.session.presentation === 'cursor-only' ? 'cursor-only' : 'capsule'
      }
      // Do not let a stale "running" response undo a confirmed stop request.
      if (!next.active || status.value?.state !== 'stopping' || next.session?.state === 'stopping') {
        status.value = next.session
        agentActive.value = next.active
        if (!next.active || next.session?.state === 'stopping') agentUnconfirmed.value = false
      }
    }
    await closeIfFinished()
  } finally {
    polling = false
  }
}

// A click takes a snapshot of its owner(s). A later task or peer never inherits the request.
async function stopAgent(id: string) {
  agentRequest.value = true
  agentUnconfirmed.value = false
  try {
    const reply = await agentSnapshot(id)
    if (disposed) return
    if (reply?.session?.task_id !== id || (reply.active && reply.session.state !== 'stopping')) {
      agentUnconfirmed.value = true
      return
    }
    status.value = reply.session
    agentActive.value = reply.active
  } catch {
    base = undefined
    agentUnconfirmed.value = true
  } finally {
    agentRequest.value = false
  }
}

async function stopExternal(id: string) {
  externalStopping.value = true
  externalUnconfirmed.value = false
  try {
    const reply = await invoke<{ state: string }>('native_remote_desktop_host', { id, allow: false })
    if (disposed || external.value?.id !== id) return
    if (reply?.state === 'ended') external.value = null
    else externalUnconfirmed.value = true
  } catch {
    externalUnconfirmed.value = true
  } finally {
    externalStopping.value = false
  }
}

async function stop(source?: ControlSource) {
  if (disposed || closing) return
  const agent = (!source || source === 'sunday') && agentActive.value && !agentStopping.value ? taskId : null
  const remote = (!source || source === externalIcon.value) && !externalStopping.value ? external.value : null
  if (!agent && !remote) return
  revision++
  await Promise.all([agent ? stopAgent(agent) : null, remote ? stopExternal(remote.id) : null])
  await closeIfFinished()
}

function stopAll() { void stop() }
function stopVisible() {
  if (agentPresentation.value === 'cursor-only' && external.value) void stop(externalIcon.value)
  else void stop()
}

async function closeIfFinished() {
  // The main window alone closes the reusable external-only label. A delayed
  // close from that WebView must never tear down a replacement session.
  if (!taskId || agentActive.value || external.value || disposed || closing) return
  closing = true
  try {
    await invoke('computer_use_overlay_close', { taskId: overlayId })
    disposed = true
    if (timer !== undefined) clearInterval(timer)
  } catch {
    // Retry after the next poll.
  } finally {
    closing = false
  }
}

async function reportCapsuleRect() {
  const box = capsuleRef.value?.barEl?.getBoundingClientRect()
  const ratio = window.devicePixelRatio || 1
  const rects = box ? [[box.left * ratio, box.top * ratio, box.width * ratio, box.height * ratio]] : []
  try {
    await invoke('computer_use_overlay_set_rects', { taskId: overlayId, rects })
  } catch {
    // Native initialization may still be in progress.
  }
}

async function showOverlay() {
  // Keep the invisible input-transparent native host alive for Escape in realtime.
  if (disposed || shown || (!sources.value.length && !agentActive.value)) return
  await nextTick()
  await reportCapsuleRect()
  if (disposed) return
  try {
    await invoke('computer_use_overlay_ready', { taskId: overlayId })
    shown = true
  } catch {
    // Retry on the next tick, after the native window is configured.
  }
}

onMounted(async () => {
  if (!taskId && overlayId !== 'external') return
  window.addEventListener(ESCAPE_EVENT, stopAll)
  window.addEventListener('resize', reportCapsuleRect)
  remoteEnabled = await windowsNativeMediaEnabled()
  if (disposed) return
  void poll()
  void showOverlay()
  timer = setInterval(() => {
    void poll()
    void showOverlay()
  }, taskId ? ACTIVE_AGENT_POLL_MS : POLL_MS)
})

onBeforeUnmount(() => {
  disposed = true
  window.removeEventListener(ESCAPE_EVENT, stopAll)
  window.removeEventListener('resize', reportCapsuleRect)
  if (timer !== undefined) clearInterval(timer)
})

watch([label, sources, agentPresentation], async () => {
  await nextTick()
  if (disposed) return
  if (!shown) await showOverlay()
  else await reportCapsuleRect()
})
</script>

<style scoped>
.cu-root {
  position: fixed;
  inset: 0;
  pointer-events: none;
  overflow: hidden;
  /* user:“同角度，转起来”+(流光角度只在这里转一次，标签、胶囊、光标都继承同一个值。) */
  animation: cu-angle-flow 6.5s linear infinite;
}

.cu-root--paused {
  animation-play-state: paused;
}

@keyframes cu-angle-flow {
  to {
    --cu-angle: 360deg;
  }
}


</style>
