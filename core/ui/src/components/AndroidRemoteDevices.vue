<script setup lang="ts">
import SundayStatusMark, { type SundayStatusKind } from '@/components/SundayStatusMark.vue'
import { ArrowLeft, ArrowUpRight, ClipboardPaste, Plus, ScanLine } from 'lucide-vue-next'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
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
const surface = ref<HTMLElement>()
let returnFocus: HTMLElement | undefined
function select(device: PairedDevice, event: Event) {
  ++refreshId; clearWallpaper()
  returnFocus = event.currentTarget as HTMLElement; emit('enter',device)
}
function pair(action: 'scan' | 'paste' | undefined, event: Event) {
  returnFocus = event.currentTarget as HTMLElement
  emit('pair',action)
}
function deviceName(device: PairedDevice): string {
  const name = typeof device.name === 'string' ? device.name.trim() : ''
  return name && name !== device.id ? name : '电脑'
}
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
  return list.map(device => ({device, feedback: deviceFeedback(device)}))
})
// 说明：(一个设备只展示一个图形；打开时由右侧按钮显示进度)。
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
function onBack(e: Event) { if (!props.suspended) { e.preventDefault(); back() } }
watch(() => props.selecting, () => { void refresh() })
watch(() => props.suspended, (suspended, wasSuspended) => {
  void refresh()
  if (!suspended && wasSuspended) {
    // AndroidApp switches v-show after this component's own post-flush watcher.
    // Wait for the parent to reveal the device card before restoring focus.
    void nextTick(() => {
      if (disposed || props.suspended) return
      const target = returnFocus?.isConnected ? returnFocus : backButton.value
      target?.focus({ preventScroll: true })
    })
  }
}, { flush:'post' })
onMounted(() => {
  surface.value?.focus({ preventScroll:true })
  window.addEventListener('sunday:back', onBack)
  window.addEventListener('sunday:paired-devices-changed',refresh)
  document.addEventListener('visibilitychange',refresh)
  void refresh()
})
onBeforeUnmount(() => {
  disposed=true; clearTimeout(timer); clearWallpaper()
  window.removeEventListener('sunday:back',onBack)
  window.removeEventListener('sunday:paired-devices-changed',refresh)
  document.removeEventListener('visibilitychange',refresh)
})
</script>

<template>
  <!-- 说明：(设备就是入口；连接线索取自实际链路，省去重复标题和只有一项的菜单)。 -->
  <section ref="surface" class="rd-hub rd-page" role="dialog" aria-modal="true" tabindex="-1"
    aria-labelledby="rd-hub-title" @keydown.esc.stop.prevent="back">
    <header class="rd-rail rd-bar">
      <button ref="backButton" class="rd-nav-button" type="button" aria-label="返回聊天" @click="back">
        <ArrowLeft :size="21" aria-hidden="true" />
      </button>
      <h2 id="rd-hub-title">远程桌面</h2>
      <button v-if="rows.length" class="rd-nav-button" type="button" :disabled="!!selecting"
        aria-label="配对其他电脑" title="配对其他电脑" @click="pair(undefined, $event)">
        <Plus :size="22" aria-hidden="true" />
      </button>
    </header>
    <main class="rd-scroll">
      <div class="rd-rail rd-main" :class="{ 'rd-main--empty': !rows.length }">
        <p v-if="notice" class="rd-notice" role="status"><SundayStatusMark kind="notice" :size="18" />{{ notice }}</p>
        <div v-if="rows.length" class="rd-list">
          <button v-for="{ device, feedback } in rows" :key="device.id" class="rd-device" type="button"
            :class="{ 'is-live': hasCurrentDesktopLink(status, device.id) }"
            :disabled="!!selecting" :aria-busy="device.id === selecting" @click="select(device, $event)">
            <span class="rd-figure" aria-hidden="true">
              <span class="rd-display">
                <img v-if="picture && picture.peer === device.id" :src="picture.src" alt="" decoding="async" draggable="false" @error="decodeFailed" />
                <!-- A local illustration, not a live screenshot or a remote fetch. -->
                <svg v-else viewBox="0 0 320 180" preserveAspectRatio="xMidYMid slice" fill="none">
                  <path fill="var(--sky)" d="M0 0h320v180H0z" />
                  <circle cx="197" cy="83" r="49" fill="var(--sun)" />
                  <path fill="var(--haze)" d="M0 25h84l18 4H0zm58 14h65l27 3H44zm159 21h103v3H193zM0 104l35-15 27 3 54-20 16 3 32 18 30-6 55-18 13 4 58-8v56H0z" />
                  <path fill="var(--ridge)" d="M0 81l30-13 22 6 24 15 32 3 41 20 60-12 59-22 21-19 31-10v88H0z" />
                  <path fill="var(--lake)" d="M0 114h320v66H0z" />
                  <path fill="var(--sun)" d="M174 116h41l-12 2h-34zm9 7h50l-39 2h-20zm14 8h10l11 2h-30zm-36 7h33l-8 2h-36zm32 6h33l-13 2h-29zm-12 10h14l-4 2h-22z" />
                  <path fill="var(--land)" d="M0 88l36 8 16 8 24 4 48 14-72 2 47 6H0zm320 12-41 13-11 6-30 7 82 1zm0 36-41 4-49 13-20 12-64 15h174zM0 136l47 7 24 11 43 6 41 20H0z" />
                  <path stroke="var(--land)" stroke-width="1.7" stroke-linecap="round" d="M76 47q6 0 10 5 2-6 8-7m6-8q4 0 7 3 1-3 5-4m-9 18q4-1 7 3 2-4 6-5" />
                </svg>
              </span>
            </span>
            <span class="rd-device-text">
              <strong>{{ deviceName(device) }}</strong>
              <small>
                <SundayStatusMark v-if="feedback.kind !== 'loading'" :kind="feedback.kind" :size="15" />
                {{ feedback.text }}
              </small>
            </span>
            <span class="rd-go">
              <SundayStatusMark v-if="device.id === selecting" kind="loading" :size="19" />
              <template v-else>{{ hasCurrentDesktopLink(status, device.id) ? '进入桌面' : '连接' }}<ArrowUpRight :size="17" aria-hidden="true" /></template>
            </span>
          </button>
        </div>
        <div v-else class="rd-empty">
          <SundayStatusMark class="rd-empty__mark" kind="empty" :size="62" />
          <h3>添加一台电脑</h3>
          <p>扫描电脑上 Sunday 的配对二维码</p>
          <button class="rd-primary" type="button" @click="pair('scan', $event)">
            <ScanLine :size="19" aria-hidden="true" />扫码配对
          </button>
          <button class="rd-link" type="button" @click="pair('paste', $event)">
            <ClipboardPaste :size="16" aria-hidden="true" />粘贴配对码
          </button>
        </div>
      </div>
    </main>
  </section>
</template>

<style src="./android-remote-layout.css"></style>
<style scoped>
.rd-hub {
  --paper: var(--theme-main-solid, #fdfbf7);
  --muted: color-mix(in srgb, var(--rd-fg) 75%, var(--paper));
  --plate: color-mix(in srgb, var(--rd-fg) 6%, var(--paper));
  z-index: var(--z-modal, 700);
  padding-block: var(--mobile-header-offset, var(--native-safe-area-top, env(safe-area-inset-top, 0px)))
    var(--native-safe-area-bottom, env(safe-area-inset-bottom, 0px));
  font-family: var(--font-sans, system-ui);
  outline: none;
}
.rd-hub button {
  appearance: none;
  border: 0;
  color: inherit;
  -webkit-tap-highlight-color: transparent;
}
.rd-hub button:focus-visible { outline: 2px solid var(--rd-fg); outline-offset: 3px; }
.rd-hub button:disabled { cursor: default; }
.rd-rail {
  box-sizing: border-box;
  width: min(100%, 960px);
  margin-inline: auto;
  padding-inline: max(var(--rd-gutter), env(safe-area-inset-left, 0px)) max(var(--rd-gutter), env(safe-area-inset-right, 0px));
}
.rd-bar {
  flex: none;
  display: grid;
  grid-template-columns: 44px minmax(0, 1fr) 44px;
  gap: 12px;
  align-items: center;
  padding-block: 10px;
}
.rd-bar h2 { margin: 0; text-align: center; font-size: 17px; font-weight: 600; line-height: 1.4; }
.rd-nav-button { background: var(--plate); height: 44px; border-radius: 50%; display: grid; place-items: center; }
.rd-scroll { flex: 1; min-height: 0; overflow: auto; overscroll-behavior: contain; }
.rd-main { padding-block: 14px 32px; }
@media (min-width: 640px) and (min-height: 540px) {
  .rd-main { display: grid; min-height: 100%; align-content: safe center; }
}
.rd-list {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
  align-items: start;
}
.rd-list:has(> :only-child) { grid-template-columns: minmax(0, 448px); justify-content: center; }
.rd-device {
  --sky: #ffc3a2;
  --sun: #fff3c7;
  --haze: #f39781;
  --ridge: #9e5874;
  --lake: #f69072;
  --land: #3d3058;
  --mist: #af7967;
  background: color-mix(in srgb, var(--mist) 10%, var(--paper));
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: 18px 12px;
  text-align: start;
  padding: 24px 20px 18px;
  width: 100%;
  border-radius: 26px;
}
.rd-device.is-live {
  --sky: #9ad6fa;
  --sun: #fffbe1;
  --haze: #74b6e8;
  --ridge: #347dc7;
  --lake: #64b9e9;
  --land: #123a71;
  --mist: #528ecc;
}
.rd-figure { grid-column: 1 / -1; display: grid; justify-items: center; padding-top: 6px; }
.rd-figure::before, .rd-figure::after { content: ""; background: #78808d; }
.rd-figure::before { width: 12%; height: 12px; grid-row: 2; clip-path: polygon(7% 0, 93% 0, 100% 100%, 0 100%); }
.rd-figure::after { width: 23%; height: 4px; border-radius: 3px 3px 1px 1px; }
.rd-display {
  width: min(71%, 264px);
  border-radius: 10px;
  overflow: hidden;
  box-sizing: border-box;
  border: 5px solid #242933;
  outline: 1px solid #697483;
  background: #242933;
  aspect-ratio: 16 / 9;
  grid-row: 1;
}
.rd-display :is(img,svg) { display: block; width: 100%; height: 100%; object-fit: cover; }
.rd-device-text { display: grid; min-width: 0; gap: 4px; }
.rd-device-text strong { font-size: 18px; line-height: 1.35; font-weight: 600; overflow-wrap: anywhere; }
.rd-device-text small { display: flex; align-items: center; gap: 7px; font-size: 13px; line-height: 1.5; color: var(--muted); }
/* 13px 标记＋7px 间距。切换到按钮动画时文字原地不动。 */
.rd-device[aria-busy="true"] small { padding-inline-start: 20px; }
.rd-go {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  min-height: 44px;
  padding-inline: 16px 13px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--rd-fg) 9%, transparent);
  font-size: 14px;
  font-weight: 500;
}
.is-live .rd-go { --sunday-state-ink: var(--paper); background: var(--rd-fg); color: var(--paper); }
.rd-notice {
  margin: 0 0 16px;
  display: flex;
  align-items: flex-start;
  gap: 8px;
  font-size: 14px;
  line-height: 22px;
  color: var(--rd-fg);
  overflow-wrap: anywhere;
}
.rd-notice svg { flex: none; margin-top: 2px; }
.rd-main--empty { min-height: 100%; display: grid; align-content: safe center; justify-items: center; }
.rd-empty { width: min(100%, 320px); text-align: center; }
.rd-empty__mark { display: block; margin: 0 auto 24px; }
.rd-empty h3 { margin: 0; font-size: 21px; font-weight: 600; }
.rd-empty p { margin: 8px 0 24px; font-size: 14px; color: var(--muted); }
.rd-empty button {
  display: flex;
  margin-inline: auto;
  align-items: center;
  justify-content: center;
  gap: 8px;
  border-radius: 999px;
  padding-inline: 24px;
  min-height: 48px;
  font-size: 15px;
}
.rd-empty .rd-primary { color: var(--paper); background: var(--rd-fg); width: min(100%, 230px); }
.rd-empty .rd-link { color: var(--muted); background: transparent; margin-top: 4px; }
@media (max-width: 639px) {
  .rd-list { grid-template-columns: minmax(0, 448px); justify-content: center; }
  .rd-rail { max-width: calc(448px + 2 * var(--rd-gutter)); }
}
@media (max-width: 352px) {
  .rd-device { padding: 16px; gap: 16px 8px; }
  .rd-device-text strong { font-size: 16px; }
  .rd-go { padding-inline: 12px 10px; font-size: 13px; }
}
@media (max-height: 440px) and (min-width: 480px) {
  .rd-bar { padding-block: 4px; }
  .rd-main { padding-block: 6px 16px; }
  .rd-list { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
  .rd-device { padding: 12px; gap: 12px 6px; }
  .rd-figure { padding: 0; }
  .rd-display { width: min(68%, 28vh); }
  .rd-go { padding-inline: 10px; font-size: 13px; }
  .rd-empty__mark { display: none; }
}
@media (hover: hover) {
  .rd-device:enabled:hover { background: color-mix(in srgb, var(--mist) 16%, var(--paper)); }
  .rd-nav-button:hover, .rd-link:hover { background: color-mix(in srgb, var(--rd-fg) 10%, var(--paper)); }
}
@media (prefers-reduced-motion: no-preference) {
  .rd-device, .rd-nav-button, .rd-empty button { transition: transform .16s ease-out, background-color .16s ease-out; }
  .rd-hub button:enabled:active { transform: scale(.985); }
}
</style>
