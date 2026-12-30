<script setup lang="ts">
import { Ellipsis, Keyboard, Settings2, X } from 'lucide-vue-next'
import { ref } from 'vue'
import CoreMessageSurface from './CoreMessageSurface.vue'
import '@/styles/remote-message-surface.css'

const open = defineModel<boolean>('open', { required: true })
const side = defineModel<'left' | 'right'>('side', { required: true })
defineProps<{ keyboardActive: boolean; operationActive: boolean; keyboardDisabled: boolean }>()
const emit = defineEmits<{ keyboard: []; operation: [] }>()
const offset = ref(0)
let gesture: { id: number; x: number; y: number } | undefined
let dragged = false

function begin(event: PointerEvent) {
  if (event.button !== 0 || gesture) return
  dragged = false
  gesture = { id: event.pointerId, x: event.clientX, y: event.clientY }
  ;(event.currentTarget as HTMLElement).setPointerCapture?.(event.pointerId)
}

function move(event: PointerEvent) {
  if (gesture?.id !== event.pointerId) return
  const x = event.clientX - gesture.x
  const y = event.clientY - gesture.y
  if (Math.hypot(x, y) < 12) return
  dragged = true
  offset.value = Math.abs(x) > Math.abs(y) ? x : 0
}

function finish(event: PointerEvent, cancelled = false) {
  if (!gesture || gesture.id !== event.pointerId) return
  const x = event.clientX - gesture.x
  const y = event.clientY - gesture.y
  if (!cancelled && Math.hypot(x, y) >= 12) {
    dragged = true
    if (Math.abs(x) > Math.abs(y)) {
      const viewer = (event.currentTarget as HTMLElement).closest('.sunday-remote-desktop')?.getBoundingClientRect()
      if (viewer) side.value = event.clientX < viewer.left + viewer.width / 2 ? 'left' : 'right'
    } else open.value = true
  }
  gesture = undefined
  offset.value = 0
}

function toggle(event: MouseEvent) {
  const swiped = dragged && event.detail > 0
  dragged = false
  if (!swiped) open.value = !open.value
}
</script>

<template>
  <!-- user:“悬浮圆钮点击或纵向拉长为竖胶囊，并靠至左/右侧（键盘/操作）”+(点按或纵向拖动展开，横拖换边)。 -->
  <CoreMessageSurface shape="capsule" class="remote-tool-dock remote-message-glass"
    :class="['remote-tool-dock--' + side, { 'remote-tool-dock--expanded': open }]"
    :style="{ '--remote-dock-drag': offset + 'px' }">
    <button type="button" class="remote-tool-dock__handle" :aria-expanded="open"
      :aria-label="open ? '收起远控工具' : '展开远控工具'" @click="toggle"
      @pointerdown="begin" @pointermove="move" @pointerup="finish($event)"
      @pointercancel="finish($event, true)" @lostpointercapture="finish($event, true)">
      <component :is="open ? X : Ellipsis" :size="open ? 16 : 22" aria-hidden="true" />
    </button>
    <template v-if="open">
      <button type="button" class="remote-tool-dock__action" aria-label="键盘" :aria-pressed="keyboardActive" :disabled="keyboardDisabled" @pointerdown.prevent @click="emit('keyboard')"><Keyboard :size="19" aria-hidden="true" />键盘</button>
      <button type="button" class="remote-tool-dock__action" aria-label="操作" :aria-pressed="operationActive" @click="emit('operation')"><Settings2 :size="19" aria-hidden="true" />操作</button>
    </template>
  </CoreMessageSurface>
</template>

<style scoped>
.remote-tool-dock { position: absolute; z-index: 4; top: var(--remote-dock-center, 50%); width: 48px; height: 48px; transform: translate(var(--remote-dock-drag, 0px), -50%); }
.remote-tool-dock--left { left: max(var(--remote-dock-inset, 12px), env(safe-area-inset-left)); }
.remote-tool-dock--right { right: max(var(--remote-dock-inset, 12px), env(safe-area-inset-right)); }
/* user:“纵胶囊再长一点，让 x 键光学对称”+(加长胶囊，给居中的收起键和底部留出空间) */
.remote-tool-dock--expanded { width: var(--remote-dock-width, 64px); height: 160px; }
.remote-tool-dock :deep(.message-surface__body) { display: flex; flex-direction: column; align-items: center; height: 100%; overflow: hidden; }
.remote-tool-dock button { display: grid; place-items: center; width: 100%; min-width: 0; border: 0; background: transparent; color: inherit; font: inherit; cursor: pointer; -webkit-tap-highlight-color: transparent; }
.remote-tool-dock__handle { flex: none; height: 48px; touch-action: none; user-select: none; }
.remote-tool-dock--expanded .remote-tool-dock__handle { height: 44px; }
.remote-tool-dock button.remote-tool-dock__action { flex: none; align-content: center; gap: var(--space-1, 4px); width: calc(100% - 8px); height: 50px; border-radius: 999px; corner-shape: var(--sunday-g2-corner, superellipse(2)); font-size: 12px; }
.remote-tool-dock__action + .remote-tool-dock__action { margin-block-start: var(--space-1, 4px); }
.remote-tool-dock button[aria-pressed=true] { background: color-mix(in srgb, currentColor var(--alpha-press, 16%), transparent); }
.remote-tool-dock button:focus-visible { outline: 2px solid var(--blue, #79bcff); outline-offset: -3px; }
.remote-tool-dock button:disabled { opacity: .45; cursor: default; }
@media (prefers-reduced-motion: no-preference) {
  .remote-tool-dock { transition: height .16s ease-out, width .16s ease-out; }
}
</style>
