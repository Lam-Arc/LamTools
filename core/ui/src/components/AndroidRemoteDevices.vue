<script setup lang="ts">
import SundayStatusMark, { type SundayStatusKind } from '@/components/SundayStatusMark.vue'
import { ArrowLeft, ChevronRight, ClipboardPaste, Ellipsis, Laptop, QrCode  } from 'lucide-vue-next'
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { readDevices, remoteStatus, type PairedDevice } from '@/app/remoteSession'
import { readWallpaperThumbnail } from '@/app/remoteWallpaper'
import { hasCurrentDesktopLink } from '@/core-app/androidRemoteFlow'

const props = defineProps<{
  peer?: string | null
  suspended?: boolean
  selecting?: string
  notice?: string
  devicesSource?: { list: typeof readDevices; status: typeof remoteStatus }
}>()
const emit = defineEmits<{ close: []; enter: [device: PairedDevice]; pair: [action?: 'scan' | 'paste'] }>()
const devices = ref<PairedDevice[]>((props.devicesSource?.list ?? readDevices)())
const status = ref<Awaited<ReturnType<typeof remoteStatus>>>(null)
const backButton = ref<HTMLButtonElement>()
const actions = ref<HTMLDetailsElement>()
let returnFocus: HTMLElement | undefined
function select(device: PairedDevice, event: Event) {
  if (actions.value) actions.value.open = false
  ++refreshId; clearWallpaper()
  returnFocus = event.currentTarget as HTMLElement; emit('enter',device)
}
function pair(action: 'scan' | 'paste' | undefined, event: Event) {
  returnFocus = actions.value?.open ? actions.value.querySelector('summary') ?? undefined : event.currentTarget as HTMLElement
  if (actions.value) actions.value.open = false
  emit('pair',action)
}
// Dismiss the secondary action without trapping a touch or keyboard user.
// Outside pointer/focus must keep its intended destination; only Esc restores
// focus to the summary through closeOrBack below.
function closeActionsOutside(event: PointerEvent) {
  if (!props.suspended && actions.value?.open && event.target instanceof Node && !actions.value.contains(event.target)) {
    actions.value.open = false
  }
}
function closeActionsOnBlur(event: FocusEvent) {
  if (actions.value?.open && !(event.relatedTarget instanceof Node && actions.value.contains(event.relatedTarget))) {
    actions.value.open = false
  }
}
function deviceName(device: PairedDevice): string {
  const name = typeof device.name === 'string' ? device.name.trim() : ''
  return name && name !== device.id ? name : '电脑'
}
function closeOrBack() { if (actions.value?.open) { actions.value.open = false; actions.value.querySelector('summary')?.focus(); return }; back() }
let timer: ReturnType<typeof setTimeout> | undefined
let disposed = false
let refreshId = 0
const picture = ref<{peer: string; src: string} | null>(null)
// Only the paired row for the existing active link is eligible. This cache
// lives with this visible view; no persistent device pictures or negative list.
let picturePeer = '', pictureVersion = 0, pictureUntil = 0, pictureBusy = false
function clearWallpaper() {
  ++pictureVersion; picture.value = null; picturePeer = ''; pictureUntil = 0; pictureBusy = false
}
function activeSavedPeer(): string {
  const current = status.value?.peer
  return !disposed && !document.hidden && !props.suspended && !props.selecting && current &&
    hasCurrentDesktopLink(status.value,current) && devices.value.some(d => d.id === current && !!d.ticket) ? current : ''
}
function scheduleWallpaper() {
  const peer = activeSavedPeer()
  if (peer !== picturePeer) clearWallpaper()
  if (!peer || pictureBusy || Date.now() < pictureUntil) return
  const version = ++pictureVersion
  picturePeer = peer; pictureBusy = true
  void readWallpaperThumbnail(peer).then(src => {
    if (version !== pictureVersion) return
    pictureBusy = false; pictureUntil = Date.now() + 60_000
    picture.value = src && activeSavedPeer() === peer ? {peer, src} : null
  })
}
function decodeFailed(event: Event) {
  const src = (event.currentTarget as HTMLImageElement).getAttribute('src')
  if (picture.value?.src === src) picture.value = null
}
const rows = computed(() => {
  const list = [...devices.value]
  if (props.peer && !list.some(device => device.id === props.peer)) list.unshift({ id: props.peer, name: '当前电脑', ticket: '' })
  const current = status.value?.peer
  if (current && hasCurrentDesktopLink(status.value,current)) list.sort((a,b) => Number(b.id === current) - Number(a.id === current))
  return list
})
function deviceFeedback(device: PairedDevice): { text: string; kind: SundayStatusKind } {
  if (props.selecting === device.id) return { text: '正在打开…', kind: 'loading' }
  if (hasCurrentDesktopLink(status.value, device.id)) return { text: '设备已连接', kind: 'success' }
  if (status.value?.peer === device.id && status.value.reason === 'device_rejected') return { text: '电脑拒绝了连接', kind: 'error' }
  if (status.value?.peer === device.id && status.value.view === 'offline') return { text: '上次连接已断开', kind: 'error' }
  return device.ticket ? { text: '已配对', kind: 'notice' } : { text: '状态未知', kind: 'empty' }
}
async function refresh() {
  clearTimeout(timer)
  const id = ++refreshId
  if (disposed || props.suspended || props.selecting || document.hidden) { clearWallpaper(); return }
  devices.value = (props.devicesSource?.list ?? readDevices)()
  let next: Awaited<ReturnType<typeof remoteStatus>> = null
  try { next = await (props.devicesSource?.status ?? remoteStatus)() }
  catch { /* A missing status is unknown, not proof that the computer is offline. */ }
  if (disposed || props.suspended || document.hidden || id !== refreshId) return
  status.value = next
  scheduleWallpaper()
  timer = setTimeout(refresh,2500)
}
function back() { emit('close') }
function onBack(e: Event) { if (!props.suspended) { e.preventDefault(); closeOrBack() } }
watch(() => props.selecting, () => { void refresh() })
watch(() => props.suspended, (suspended, wasSuspended) => {
  if (suspended && actions.value) actions.value.open = false
  void refresh()
  if (!suspended && wasSuspended) (returnFocus?.isConnected ? returnFocus : backButton.value)?.focus({ preventScroll:true })
}, { flush:'post' })
onMounted(() => {
  backButton.value?.focus({ preventScroll:true })
  window.addEventListener('sunday:back', onBack)
  window.addEventListener('sunday:paired-devices-changed',refresh)
  document.addEventListener('visibilitychange',refresh)
  document.addEventListener('pointerdown',closeActionsOutside)
  void refresh()
})
onBeforeUnmount(() => {
  disposed=true; clearTimeout(timer); clearWallpaper()
  window.removeEventListener('sunday:back',onBack)
  window.removeEventListener('sunday:paired-devices-changed',refresh)
  document.removeEventListener('visibilitychange',refresh)
  document.removeEventListener('pointerdown',closeActionsOutside)
})
</script>

<template>
  <section class="rd-hub rd-page" role="dialog" aria-modal="true" aria-labelledby="rd-hub-title" @keydown.esc.stop.prevent="closeOrBack">
    <header class="rd-nav"><div class="rd-rail rd-bar">
      <button ref="backButton" class="rd-back" type="button" aria-label="返回聊天" @click="back"><ArrowLeft :size="22" aria-hidden="true" /></button>
      <span>远程桌面</span>
      <details v-if="rows.length" ref="actions" class="rd-more" @focusout="closeActionsOnBlur">
        <summary aria-label="更多操作"><Ellipsis :size="22" aria-hidden="true" /></summary>
        <button class="rd-menu-pair" type="button" :disabled="!!selecting" @click="pair(undefined, $event)"><QrCode :size="17" aria-hidden="true" />配对其他电脑</button>
      </details>
    </div></header>
    <main class="rd-scroll"><div class="rd-content rd-rail rd-main">
      <h2 id="rd-hub-title">远程操作已配对的电脑</h2>
      <div v-if="rows.length" class="rd-list">
        <button v-for="device in rows" :key="device.id" class="rd-device" type="button" :disabled="!!selecting" @click="select(device, $event)">
          <span class="rd-icon" aria-hidden="true">
            <img v-if="picture && picture.peer === device.id" :src="picture.src" alt="" decoding="async" draggable="false" @error="decodeFailed" />
            <Laptop v-else :size="26" :stroke-width="1.65" />
          </span>
          <span class="rd-device-text"><strong>{{ deviceName(device) }}</strong><small><SundayStatusMark v-if="deviceFeedback(device).kind !== 'loading'" :kind="deviceFeedback(device).kind" :size="15" />{{ deviceFeedback(device).text }}</small></span>
          <span v-if="device.id === selecting" role="status" aria-label="正在打开"><SundayStatusMark kind="loading" :size="19" /></span><ChevronRight v-else :size="20" aria-hidden="true" />
        </button>
      </div>
      <p v-if="notice" class="rd-notice" role="status"><SundayStatusMark kind="notice" :size="18" />{{ notice }}</p>
      <template v-if="!rows.length">
        <p class="rd-lead"><SundayStatusMark kind="empty" :size="20" /> 扫描电脑「远程桌面」里的二维码。</p>
        <div class="rd-actions"><button class="rd-primary" type="button" @click="pair('scan', $event)"><QrCode :size="19" aria-hidden="true" />扫码配对</button>
        <button class="rd-link" type="button" @click="pair('paste', $event)"><ClipboardPaste :size="16" aria-hidden="true" />粘贴配对码</button></div>
      </template>
    </div></main>
  </section>
</template>

<style src="./android-remote-layout.css"></style>
<style scoped>
.rd-hub{z-index:var(--z-modal,700);padding-top:var(--mobile-header-offset,env(safe-area-inset-top,0px));padding-bottom:var(--native-safe-area-bottom,env(safe-area-inset-bottom,0px));}
.rd-more{margin-inline-start:auto;margin-inline-end:-10px;position:relative;}
.rd-more summary{list-style:none;color:var(--rd-muted);}
.rd-more summary::-webkit-details-marker{display:none}
.rd-more[open] summary{background:var(--rd-tint)}
.rd-menu-pair{position:absolute;inset-inline-end:0;top:calc(100% + 2px);z-index:1;
  display:flex;align-items:center;gap:8px;min-height:44px;min-width:max-content;padding:0 14px;
  background:var(--rd-bg);color:var(--rd-fg);border:1px solid var(--rd-line);border-radius:8px;font:inherit;font-size:14px;}
.rd-list{display:grid;margin-top:16px;border-block:1px solid var(--rd-line);}
.rd-device{
  display:grid;grid-template-columns:clamp(80px,13vw,112px) minmax(0,1fr) 20px;align-items:center;gap:16px;
  text-align:start;background:transparent;border:0;color:inherit;padding:12px 4px 12px 0;min-height:72px;box-sizing:border-box;width:100%;
}
.rd-device+.rd-device{border-top:1px solid var(--rd-line);}
.rd-device:not(:disabled):active{background:var(--rd-tint)}
@media(hover:hover){.rd-device:not(:disabled):hover{background:var(--rd-tint)}}
.rd-device:disabled{cursor:default;}
.rd-device-text{display:grid;min-width:0;gap:2px;}
.rd-device-text strong{font-size:17px;line-height:24px;font-weight:620;overflow-wrap:anywhere;
  display:block;word-break:normal;}
.rd-device-text small{display:flex;align-items:center;gap:6px;font-size:14px;line-height:21px;color:var(--rd-muted);}
.rd-icon{display:grid;place-items:center;overflow:hidden;background:var(--rd-tint);color:var(--rd-muted);border-radius:6px;aspect-ratio:16/9;width:100%;}
.rd-icon img{display:block;width:100%;height:100%;object-fit:cover;}
.rd-device>svg{color:var(--rd-muted);}
.rd-notice{margin:16px 0 0;display:flex;align-items:flex-start;gap:8px;font-size:14px;line-height:22px;color:var(--rd-fg);overflow-wrap:anywhere;}
.rd-notice svg{flex:none;margin-top:2px;}
@media(max-width:560px){.rd-device{grid-template-columns:80px minmax(0,1fr) 18px;gap:12px;}.rd-device-text strong{font-size:16px;}}
@media(max-width:340px){.rd-device{grid-template-columns:68px minmax(0,1fr) 16px;gap:10px;}}
</style>
