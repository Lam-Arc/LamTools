<script setup lang="ts">
import SundayStatus from '@/components/SundayStatus.vue'
import { ArrowRight, ChevronDown, Monitor  } from 'lucide-vue-next'
import { nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { readDevices, type PairedDevice } from '@/app/remoteSession'
import { t } from '@/i18n'
import { connectWindowsNativeMedia, windowsNativeMediaEnabled } from '@/remote-desktop/windows-native-media'
import SundayRemoteDesktop from './SundayRemoteDesktop.vue'
import RemoteConnectionPanel from './RemoteConnectionPanel.vue'
import { remoteDiagnosticError, remoteExpected } from '@/helpers/remoteConnectionFeedback'
import RemoteConnectionProgress from './RemoteConnectionProgress.vue'
import { awaitRemoteConnection, RemoteConnectionTimeout } from '@/remote-desktop/connection-progress'
import '@/styles/full-area-buttons.css'

const props = defineProps<{
  pairedDevices?: () => PairedDevice[]
  openDeviceConnection?: () => void
  requestedDeviceId?: string
  consumeDeviceRequest?: () => void
}>()
const launchError = ref('')
const pairedDevices = ref<PairedDevice[]>([])
const nativeSession = ref<{ key: number; controller: AbortController; bridge: ReturnType<typeof connectWindowsNativeMedia> }>()
const preparing = shallowRef<{ device: PairedDevice; controller: AbortController }>()
const preparationError = ref('')
const preparationDiagnostic = ref('')
const desktop = ref<HTMLElement>()
const prepControls = ref<HTMLElement>()
let sessionKey = 0
let mounted = false
let disposed = false
let returnFocus: HTMLElement | undefined

async function connectPairedDevice(device: PairedDevice) {
  if (disposed || nativeSession.value?.bridge.peer === device.id) return
  if (preparing.value?.device.id === device.id && !preparationError.value) return
  if (!preparing.value) returnFocus = document.activeElement instanceof HTMLElement ? document.activeElement : undefined
  launchError.value = ''
  preparationError.value = preparationDiagnostic.value = ''
  const started = performance.now()
  preparing.value?.controller.abort()
  closeSession()
  const owner = { device, controller: new AbortController() }
  preparing.value = owner
  void nextTick(() => { if (preparing.value === owner) prepControls.value?.querySelector<HTMLElement>('[data-remote-connection-cancel]')?.focus() })
  try {
    const enabled = await awaitRemoteConnection(windowsNativeMediaEnabled, 10_000, owner.controller.signal)
    if (preparing.value !== owner || disposed) return
    if (!enabled) {
      preparationDiagnostic.value = 'native-media-capability: unavailable (+' + Math.round(performance.now() - started) + 'ms)'
      preparationError.value = t('这台电脑未启用控制其他设备的远程桌面组件。')
      return
    }
    nativeSession.value = { key: ++sessionKey, controller: owner.controller, bridge: connectWindowsNativeMedia(device, owner.controller.signal) }
    preparing.value = undefined
  } catch (error) {
    if (preparing.value !== owner || disposed) return
    preparationDiagnostic.value = 'native-media-capability: ' + (error instanceof RemoteConnectionTimeout ? 'deadline' : 'failed') +
      ' (+' + Math.round(performance.now() - started) + 'ms)\n' + remoteDiagnosticError(error)
    preparationError.value = error instanceof RemoteConnectionTimeout
      ? t('检查远程桌面组件超时，请重试。')
      : t('未能打开远程桌面，请重试。')
  }
}

function closePreparation() {
  preparing.value?.controller.abort()
  preparing.value = undefined
  preparationError.value = preparationDiagnostic.value = ''
}

function restoreEntryFocus() {
  // user:“优化现有的，但是不加新功能”+(设备卡片重新挂载后按原设备恢复焦点，不抢走用户已经移动的焦点。)
  const trigger = returnFocus
  returnFocus = undefined
  if (!trigger || disposed || preparing.value || nativeSession.value || document.activeElement !== document.body) return
  if (trigger.isConnected) return trigger.focus()
  const id = trigger.dataset.deviceDesktop
  if (!id || !desktop.value) return
  const actions = desktop.value.querySelectorAll<HTMLButtonElement>('[data-device-desktop]')
  const target = Array.from(actions).find(button => button.dataset.deviceDesktop === id)
  if (target?.getClientRects().length) target.focus()
}

function closeSession() {
  nativeSession.value?.controller.abort()
  nativeSession.value = undefined
}

function loadPairedDevices() {
  pairedDevices.value = (props.pairedDevices ?? readDevices)()
}

function processDeviceRequest(peer: string | undefined) {
  if (!mounted || !peer) return
  loadPairedDevices()
  const device = pairedDevices.value.find(item => item.id === peer)
  props.consumeDeviceRequest?.()
  if (device) void connectPairedDevice(device)
  else launchError.value = t('此设备不在已配对列表中。')
}
watch(() => props.requestedDeviceId, processDeviceRequest)

onMounted(() => {
  mounted = true
  window.addEventListener('sunday:paired-devices-changed', loadPairedDevices)
  loadPairedDevices()
  processDeviceRequest(props.requestedDeviceId)
})

onBeforeUnmount(() => {
  disposed = true
  closePreparation()
  closeSession()
  window.removeEventListener('sunday:paired-devices-changed', loadPairedDevices)
})
</script>

<template>
  <main ref="desktop" class="remote-desktop" :aria-label="t('远程桌面')" data-ui-id="page.remote-desktop">
    <div class="remote-desktop__content" :class="{ 'is-viewing': nativeSession || preparing }">
      <div v-if="preparing" ref="prepControls" class="remote-desktop__prepare" role="dialog" aria-label="连接远程桌面"
        @keydown.esc.stop.prevent="closePreparation()">
        <RemoteConnectionProgress
          :title="preparationError ? '未能连接电脑' : '正在连接电脑'"
          :detail="preparationError || preparing.device.name"
          :failed="Boolean(preparationError)" retry :diagnostics="preparationDiagnostic" steps="Remote Desktop > select a saved computer > connect or retry" :expected="remoteExpected"
          @retry="connectPairedDevice(preparing.device)" @cancel="closePreparation()"
        />
      </div>
      <RemoteConnectionPanel
        v-else-if="!nativeSession" platform="desktop" hide-title desktop-bento
        :open-device-connection="openDeviceConnection" :open-device-desktop="connectPairedDevice"
        @cards-ready="restoreEntryFocus"
      />
      <p v-if="launchError && !nativeSession && !preparing" role="alert"><SundayStatus kind="error">{{ launchError }}</SundayStatus></p>
      <details v-if="nativeSession" class="remote-desktop__other">
        <summary><Monitor :size="17" aria-hidden="true" /><span>{{ t('从本机控制其他电脑') }}</span><ChevronDown :size="15" aria-hidden="true" /></summary>
        <div class="remote-desktop__list">
          <ul v-if="pairedDevices.length" class="remote-desktop__devices" :aria-label="t('已保存的电脑')">
            <li v-for="device in pairedDevices" :key="device.id">
              <button
                class="remote-desktop__device" type="button"
                :aria-pressed="nativeSession?.bridge.peer === device.id" :title="t('打开配对电脑')"
                data-paired-remote-desktop @click="connectPairedDevice(device)"
              >
                <Monitor :size="16" aria-hidden="true" /><span>{{ device.name }}</span><ArrowRight :size="14" aria-hidden="true" />
              </button>
            </li>
          </ul>
          <p v-else class="remote-desktop__empty"><SundayStatus kind="empty">没有已保存的电脑</SundayStatus></p>
        </div>
      </details>
      <div v-if="nativeSession" class="remote-desktop__workspace remote-desktop__workspace--session">
        <SundayRemoteDesktop
          :key="nativeSession.key"
          aria-modal="false"
          class="remote-desktop__session remote-desktop__native-session"
          :paired="true"
          :send="nativeSession.bridge.send"
          :native-media="nativeSession.bridge"
          @close="closeSession()"
        />
      </div>
    </div>
  </main>
</template>

<style scoped>
/* user:“不要搞得太复杂，先做的能用”+(沿用主区文字和通用按钮，两个操作按使用顺序排列)。 */
.remote-desktop {
  --text: var(--theme-main-text);
  container: remote-desktop / inline-size;
  flex: 1 1 auto;
  width: 100%;
  min-height: 0;
  overflow: auto;
  color: var(--text);
}
.remote-desktop__content { width: min(100%, 880px); margin-inline: auto; box-sizing: border-box; padding: clamp(16px, 3.5cqi, 32px) clamp(16px, 4cqi, 32px) var(--space-6); }
.remote-desktop__content.is-viewing { width: 100%; padding: 0; height: 100%; display: flex; flex-direction: column; }
.remote-desktop__prepare { flex: 1 1 0; min-block-size: 0; display: grid; grid-template-columns: min(100%, 248px); place-content: safe center; justify-items: center; padding: 16px; overflow: auto; }
.remote-desktop__other { border-block-start: 1px solid var(--theme-main-border); margin-block-start: 16px; }
.remote-desktop__other summary { display: flex; align-items: center; gap: 9px; min-height: 46px; cursor: pointer; font-size: 13px; font-weight: 600; }
.remote-desktop__other summary::-webkit-details-marker { display: none; }
.remote-desktop__other summary svg:last-child { margin-inline-start:auto; }
.remote-desktop__other[open] summary svg:last-child { transform: rotate(180deg); }
.remote-desktop__list { padding: 0 0 9px; }
.remote-desktop__workspace--session { min-height: 0; flex: 1; }
.remote-desktop__session { height: 100%; min-height: 280px; }
.remote-desktop__workspace :deep(.remote-desktop__native-session) { position: relative; inset: auto; z-index: auto; }
.remote-desktop__devices { display: grid; gap: var(--space-1); max-height: 46vh; overflow: auto; list-style: none; margin: 0 0 var(--space-3); padding: 0; }
.remote-desktop__devices li {
  display: flex;
  align-items: center;
  gap: var(--space-1);
  min-width: 0;
}
.remote-desktop__devices .icon-button { flex: none; }
.remote-desktop__device {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex: 1;
  min-width: 0;
  min-height: var(--interaction-height);
  border: 0;
  border-radius: var(--radius-sm);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  padding: var(--space-1) var(--space-2);
  background: transparent;
  color: var(--text);
  text-align: left;
  font: inherit;
  cursor: pointer;
}
.remote-desktop__device > svg { flex: none; }
.remote-desktop__device > span { min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.remote-desktop__device:hover { background: color-mix(in srgb, var(--text) var(--alpha-hover), transparent); }
.remote-desktop__device[aria-pressed='true'], .remote-desktop__device:active { background: color-mix(in srgb, var(--text) var(--alpha-active), transparent); }
.remote-desktop__device[aria-pressed='true'] { outline: 1px solid var(--theme-main-border); outline-offset: -1px; font-weight: 600; }
p { margin: var(--space-2) 0; color: color-mix(in srgb, var(--text) 75%, transparent); line-height: 1.5; }
[role='alert'] { color: var(--red); }
@media (max-height: 600px) {
  .remote-desktop__content:not(.is-viewing) { padding-block: var(--space-4); }
}
</style>
