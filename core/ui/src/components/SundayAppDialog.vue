<template>
  <Teleport to="body">
    <dialog ref="element" class="sunday-app-dialog"
      :class="{ 'is-danger': danger, 'uses-viewport-insets': respectViewportInsets }" :aria-labelledby="titleId"
      :aria-describedby="detail ? detailId : undefined"
      :role="danger ? 'alertdialog' : 'dialog'" aria-modal="true" :aria-busy="busy"
      data-sunday-app-dialog @cancel.prevent.stop="dismiss" @keydown.esc.prevent.stop="dismiss"
      @keydown.tab="trapDialogTab" @click.self="onBackdrop">
      <div class="sunday-app-dialog__surface">
        <div class="sunday-app-dialog__heading">
          <span v-if="danger" class="sunday-app-dialog__warning"><TriangleAlert :size="22" :stroke-width="1.8" aria-hidden="true" /></span>
          <h2 :id="titleId">{{ title }}</h2>
        </div>
        <p v-if="detail" :id="detailId" class="sunday-app-dialog__detail">{{ detail }}</p>
        <slot name="content" />
        <form v-if="mode === 'prompt'" class="sunday-app-dialog__input-form" @submit.prevent="accept">
          <input ref="inputEl" :value="inputValue" :aria-label="title" :placeholder="inputPlaceholder"
            :disabled="busy" spellcheck="false" @input="emit('update:inputValue', ($event.target as HTMLInputElement).value)" />
        </form>
        <div class="sunday-app-dialog__actions">
          <button v-if="mode !== 'notice'" ref="cancelEl" type="button" :disabled="busy" data-sunday-dialog-cancel @click="dismiss">{{ cancelLabel || t('取消') }}</button>
          <slot name="actions" />
          <button ref="acceptEl" type="button" class="sunday-app-dialog__accept" :disabled="busy || confirmDisabled"
            data-sunday-dialog-confirm @click="accept">{{ confirmLabel || t('确认') }}</button>
        </div>
      </div>
    </dialog>
  </Teleport>
</template>

<script setup lang="ts">
import { TriangleAlert } from 'lucide-vue-next'
import { nextTick, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue'
import { trapDialogTab } from '@/composables/trapDialogTab'
import { t } from '@/i18n/index.ts'

const props = withDefaults(defineProps<{
  open: boolean
  mode?: 'confirm' | 'notice' | 'prompt'
  title: string
  detail?: string
  danger?: boolean
  respectViewportInsets?: boolean
  busy?: boolean
  confirmDisabled?: boolean
  confirmLabel?: string
  cancelLabel?: string
  inputValue?: string
  inputPlaceholder?: string
}>(), { mode: 'confirm', detail: '', danger: false, busy: false, confirmDisabled: false, inputValue: '' })
const emit = defineEmits<{ confirm: []; cancel: []; 'update:inputValue': [value: string] }>()
const element = ref<HTMLDialogElement>()
const inputEl = ref<HTMLInputElement>()
const cancelEl = ref<HTMLButtonElement>()
const acceptEl = ref<HTMLButtonElement>()
const titleId = useId()
const detailId = useId()
let restore: HTMLElement | undefined
let settled = false
let revision = 0

function closeSurface() {
  const dialog = element.value
  if (dialog?.open) {
    if (typeof dialog.close === 'function') dialog.close()
    else dialog.removeAttribute('open')
  }
  if (restore?.isConnected) restore.focus({ preventScroll: true })
  restore = undefined
}
function dismiss() {
  if (!props.open || props.busy || settled) return
  settled = true
  emit('cancel')
}
function accept() {
  if (!props.open || props.busy || props.confirmDisabled || settled) return
  settled = true
  emit('confirm')
}
function onBackdrop(event: MouseEvent) {
  const rect = element.value?.getBoundingClientRect()
  if (rect && (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom)) dismiss()
}
function onBack(event: Event) {
  if (!props.open || !element.value?.open) return
  // Let the topmost modal own the hardware Back key, not the settings page.
  const opened = Array.from(document.querySelectorAll<HTMLDialogElement>('dialog[open]'))
  if (opened.at(-1) !== element.value) return
  event.preventDefault()
  event.stopImmediatePropagation()
  dismiss()
}
watch(() => props.open, async open => {
  const request = ++revision
  if (!open) { closeSurface(); return }
  settled = false
  restore = document.activeElement instanceof HTMLElement ? document.activeElement : undefined
  await nextTick()
  if (!props.open || request !== revision || !element.value) return
  if (!element.value.open) {
    if (typeof element.value.showModal === 'function') element.value.showModal()
    else element.value.setAttribute('open', '')
  }
  if (props.mode === 'prompt') { inputEl.value?.focus(); inputEl.value?.select() }
  else if (props.mode === 'notice') acceptEl.value?.focus()
  else cancelEl.value?.focus()
}, { immediate: true })
onMounted(() => window.addEventListener('sunday:back', onBack, true))
onBeforeUnmount(() => { ++revision; window.removeEventListener('sunday:back', onBack, true); closeSurface() })
</script>

<style scoped>
.sunday-app-dialog {
  box-sizing: border-box;
  position: fixed; inset: 0; margin: auto;
  width: min(408px, calc(100vw - 32px));
  max-width: calc(100vw - 32px);
  max-height: calc(100dvh - 40px);
  padding: 0;
  border: 1px solid color-mix(in srgb, var(--theme-main-text, #252525) 10%, transparent);
  border-radius: 24px;
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  color: var(--theme-main-text, #252525);
  background: var(--theme-main-background, #faf9f5);
  box-shadow: var(--shadow-lg);
  overflow: auto;
  overscroll-behavior: contain;
}
.sunday-app-dialog.uses-viewport-insets {
  --diagnostic-inset-top: max(12px, var(--native-safe-area-top, 0px), env(safe-area-inset-top, 0px));
  --diagnostic-inset-bottom: max(12px, var(--native-safe-area-bottom, 0px), var(--native-keyboard-inset, 0px), env(safe-area-inset-bottom, 0px));
  inset: var(--diagnostic-inset-top) 0 var(--diagnostic-inset-bottom);
  max-height: min(calc(100dvh - 40px), calc(100dvh - var(--diagnostic-inset-top) - var(--diagnostic-inset-bottom)));
}
.sunday-app-dialog::backdrop {
  background: rgba(0,0,0,.38);
}
.sunday-app-dialog[open] { animation: sunday-app-dialog-enter 160ms ease-out; }
.sunday-app-dialog__surface { padding: clamp(18px, 5vw, 24px); display:grid; gap: 12px; min-width:0; }
.sunday-app-dialog__heading { display:flex; align-items:center; gap:12px; min-width:0; }
.sunday-app-dialog__heading h2 { margin:0; font-size: clamp(17px, 4.4vw, 20px); line-height:1.35; font-weight:650; overflow-wrap:anywhere; min-width:0; }
.sunday-app-dialog__warning { flex:none; display:grid; place-items:center; width:40px; height:40px; border-radius:13px; corner-shape:var(--sunday-g2-corner,superellipse(2)); background:color-mix(in srgb, #c43b32 12%, transparent); color:var(--theme-danger, #ba251b); }
.sunday-app-dialog__detail { margin:0; font-size:14px; line-height:1.55; overflow-wrap:anywhere; color:color-mix(in srgb, currentColor 75%, transparent); white-space:pre-wrap; }
.sunday-app-dialog__input-form { min-width:0; }
.sunday-app-dialog__input-form input { box-sizing:border-box; width:100%; min-height:46px; padding:10px 12px; border:1px solid color-mix(in srgb,currentColor 16%,transparent); border-radius:12px; corner-shape:var(--sunday-g2-corner,superellipse(2)); color:inherit; background:color-mix(in srgb,currentColor 5%,transparent); font:inherit; font-size:16px; }
.sunday-app-dialog__actions { display:flex; flex-wrap:wrap; justify-content:flex-end; gap:8px; margin-top:6px; }
.sunday-app-dialog__actions button, .sunday-app-dialog__actions :slotted(button) { flex:1 1 110px; min-width:0; min-height:46px; padding:10px 14px; border:0; border-radius:14px; corner-shape:var(--sunday-g2-corner,superellipse(2)); font:inherit; font-size:14px; font-weight:600; line-height:1.3; color:inherit; background:color-mix(in srgb,currentColor 8%,transparent); cursor:pointer; white-space:normal; overflow-wrap:anywhere; }
.sunday-app-dialog__actions .sunday-app-dialog__accept { color:var(--theme-control-text,#fff); background:var(--theme-control-solid,#222); }
.sunday-app-dialog.is-danger .sunday-app-dialog__accept { color:#fff; background:#b42318; }
.sunday-app-dialog__actions button:focus-visible, .sunday-app-dialog__actions :slotted(button:focus-visible), .sunday-app-dialog__input-form input:focus-visible { outline:2px solid currentColor; outline-offset:2px; }
.sunday-app-dialog__actions button:disabled, .sunday-app-dialog__actions :slotted(button:disabled) { opacity:.45; cursor:default; }
@media (hover:hover) { .sunday-app-dialog__actions button:not(:disabled):hover, .sunday-app-dialog__actions :slotted(button:not(:disabled):hover) { filter:brightness(.94); } }
@keyframes sunday-app-dialog-enter { from { opacity:0; transform:translateY(6px) scale(.985); } }
@media (prefers-reduced-motion: reduce) { .sunday-app-dialog[open] { animation:none; } }
</style>
