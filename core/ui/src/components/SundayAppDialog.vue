<template>
  <Teleport to="body" :disabled="embedded">
    <component :is="embedded ? 'section' : 'dialog'" v-if="!embedded || open" ref="element" class="sunday-app-dialog"
      :class="{ 'is-center-surface': centerSurface, 'is-inline': embedded, 'is-content-only': contentOnly, 'is-danger': danger, 'uses-viewport-insets': respectViewportInsets, 'is-ledger': variant === 'ledger', 'is-ledger-detail': ledgerDetail, 'is-compact-heading': compactHeading, 'has-danger-confirm': dangerConfirm }" :aria-labelledby="titleId"
      :aria-describedby="detail ? detailId : undefined"
      :role="embedded ? undefined : danger ? 'alertdialog' : 'dialog'" :tabindex="variant === 'ledger' ? -1 : undefined" :aria-modal="embedded ? undefined : true" :aria-busy="busy"
      data-sunday-app-dialog @cancel.prevent.stop="dismiss" @keydown.esc="!embedded && ($event.preventDefault(), $event.stopPropagation(), dismiss())"
      @keydown.tab="!embedded && trapDialogTab($event)" @click.self="onBackdrop">
      <div class="sunday-app-dialog__surface">
        <button v-if="!contentOnly && (embedded || (variant === 'ledger' && ledgerDetail))" ref="acceptEl" type="button" class="sunday-app-dialog__ledger-close"  :data-center-inline-back="embedded ? true : undefined" :data-sunday-dialog-confirm="embedded ? undefined : true" :aria-label="embedded ? t('delegationBack') : confirmLabel || title" @click="embedded ? dismiss() : accept()">‹</button>
        <slot name="ledger-toolbar" />
        <div class="sunday-app-dialog__heading" :class="{'is-visually-hidden':contentOnly}">
          <slot name="heading-prefix" />
          <span v-if="danger" class="sunday-app-dialog__warning"><TriangleAlert :size="22" :stroke-width="1.8" aria-hidden="true" /></span>
          <h2 :id="titleId">{{ title }}</h2>
        </div>
        <p v-if="detail" :id="detailId" class="sunday-app-dialog__detail">{{ detail }}</p>
        <slot name="content" />
        <form v-if="mode === 'prompt'" class="sunday-app-dialog__input-form" @submit.prevent="accept">
          <input ref="inputEl" :value="inputValue" :aria-label="title" :placeholder="inputPlaceholder"
            :disabled="busy" spellcheck="false" @input="emit('update:inputValue', ($event.target as HTMLInputElement).value)" />
        </form>
        <div v-if="!contentOnly && (embedded ? showActions : variant !== 'ledger' || !ledgerDetail)" class="sunday-app-dialog__actions" :class="{ 'is-confirm-pair': mode !== 'notice' && !$slots.actions || keepOpenOnConfirm && !!$slots.actions }">
          <button v-if="mode !== 'notice'" ref="cancelEl" type="button" :disabled="busy" data-sunday-dialog-cancel @click="dismiss">{{ cancelLabel || t('取消') }}</button>
          <slot name="actions" />
          <button ref="acceptEl" type="button" class="sunday-app-dialog__accept" :disabled="busy || confirmDisabled"
            data-sunday-dialog-confirm @click="accept">{{ confirmLabel || t('确认') }}</button>
        </div>
      </div>
    </component>
  </Teleport>
</template>

<script setup lang="ts">
import { TriangleAlert } from 'lucide-vue-next'
import { nextTick, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue'
import { forgetSundayDialog, rememberSundayDialog, topSundayDialog } from '@/composables/sundayDialogStack'
import { trapDialogTab } from '@/composables/trapDialogTab'
import { t } from '@/i18n/index.ts'

const props = withDefaults(defineProps<{
  open: boolean
  mode?: 'confirm' | 'notice' | 'prompt'
  variant?: 'standard' | 'ledger'
  ledgerDetail?: boolean
  title: string
  detail?: string
  danger?: boolean
  respectViewportInsets?: boolean
  busy?: boolean
  confirmDisabled?: boolean
  embedded?: boolean
  contentOnly?: boolean
  centerSurface?: boolean
  showActions?: boolean
  keepOpenOnCancel?: boolean
  keepOpenOnConfirm?: boolean
  compactHeading?: boolean
  dangerConfirm?: boolean
  confirmLabel?: string
  cancelLabel?: string
  inputValue?: string
  inputPlaceholder?: string
}>(), { mode: 'confirm', variant: 'standard', detail: '', danger: false, respectViewportInsets: true, busy: false, confirmDisabled: false, inputValue: '' })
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
  if (props.embedded) return
  const dialog = element.value
  if (dialog) forgetSundayDialog(dialog)
  if (dialog?.open) {
    if (typeof dialog.close === 'function') dialog.close()
    else dialog.removeAttribute('open')
  }
  if (restore?.isConnected) restore.focus({ preventScroll: true })
  restore = undefined
}
function dismiss() {
  if (!props.open || props.busy || settled) return
  if (!props.keepOpenOnCancel && !props.embedded) settled = true
  emit('cancel')
}
function accept() {
  if (!props.open || props.busy || props.confirmDisabled || settled) return
  if (!props.keepOpenOnConfirm && !props.embedded) settled = true
  emit('confirm')
}
function onBackdrop(event: MouseEvent) {
  if (props.embedded) return
  const rect = element.value?.getBoundingClientRect()
  if (rect && (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom)) dismiss()
}
function onBack(event: Event) {
  if (props.embedded || event.defaultPrevented || !props.open || !element.value?.open) return
  if (topSundayDialog() !== element.value) return
  event.preventDefault()
  event.stopImmediatePropagation()
  dismiss()
}
watch(() => props.open, async open => {
  if (props.embedded) return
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
  rememberSundayDialog(element.value)
  if (props.variant === 'ledger') element.value.focus({ preventScroll: true })
  else if (props.mode === 'prompt') { inputEl.value?.focus(); inputEl.value?.select() }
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
.sunday-app-dialog__heading { display:flex; flex-direction:column; align-items:center; justify-content:center; gap:8px; min-width:0; text-align:center; }
.sunday-app-dialog__heading h2 { margin:0; font-size: clamp(17px, 4.4vw, 20px); line-height:1.35; font-weight:650; overflow-wrap:anywhere; min-width:0; }
.sunday-app-dialog__warning { flex:none; display:grid; place-items:center; width:32px; height:32px; border-radius:11px; corner-shape:var(--sunday-g2-corner,superellipse(2)); background:color-mix(in srgb, #c43b32 12%, transparent); color:var(--theme-danger, #ba251b); }
.sunday-app-dialog__detail { margin:0; font-size:14px; line-height:1.55; overflow-wrap:anywhere; color:color-mix(in srgb, currentColor 75%, transparent); white-space:pre-wrap; text-align:center; }
.sunday-app-dialog__input-form { min-width:0; }
.sunday-app-dialog__input-form input { box-sizing:border-box; width:100%; min-height:46px; padding:10px 12px; border:1px solid color-mix(in srgb,currentColor 16%,transparent); border-radius:12px; corner-shape:var(--sunday-g2-corner,superellipse(2)); color:inherit; background:color-mix(in srgb,currentColor 5%,transparent); font:inherit; font-size:16px; }
.sunday-app-dialog__actions { display:flex; flex-wrap:wrap; justify-content:flex-end; gap:8px; margin-top:6px; }
.sunday-app-dialog__actions.is-confirm-pair { display:grid; grid-template-columns:minmax(0,.382fr) minmax(0,.618fr); }
.sunday-app-dialog__actions button, .sunday-app-dialog__actions :slotted(button) { flex:1 1 110px; min-width:0; min-height:46px; padding:10px 14px; border:0; border-radius:14px; corner-shape:var(--sunday-g2-corner,superellipse(2)); font:inherit; font-size:14px; font-weight:600; line-height:1.3; color:inherit; background:color-mix(in srgb,currentColor 8%,transparent); cursor:pointer; white-space:normal; overflow-wrap:anywhere; }
.sunday-app-dialog__actions .sunday-app-dialog__accept { color:var(--theme-control-text,#fff); background:var(--theme-control-solid,#222); }
.sunday-app-dialog.is-danger .sunday-app-dialog__accept { color:#fff; background:#b42318; }
.sunday-app-dialog__actions button:focus-visible, .sunday-app-dialog__actions :slotted(button:focus-visible), .sunday-app-dialog__input-form input:focus-visible { outline:2px solid currentColor; outline-offset:2px; }
.sunday-app-dialog__actions button:disabled, .sunday-app-dialog__actions :slotted(button:disabled) { opacity:.45; cursor:default; }
@media (hover:hover) { .sunday-app-dialog__actions button:not(:disabled):hover, .sunday-app-dialog__actions :slotted(button:not(:disabled):hover) { filter:brightness(.94); } }
.sunday-app-dialog.is-ledger { outline:0; width:min(520px, calc(100vw - 32px)); }
.sunday-app-dialog.is-ledger .sunday-app-dialog__surface { position:relative; gap:18px; padding:26px clamp(18px, 6vw, 34px) 18px; }
.sunday-app-dialog.is-ledger .sunday-app-dialog__heading h2 { font:600 34px/1.15 "Georgia","Noto Serif CJK SC","Source Han Serif SC","Songti SC","SimSun",serif; letter-spacing:-.045em; }
.sunday-app-dialog.is-ledger .sunday-app-dialog__heading {padding-bottom:18px;}
.sunday-app-dialog.is-ledger.is-compact-heading .sunday-app-dialog__heading h2 {font-size:20px;letter-spacing:-.02em;}
.sunday-app-dialog.is-ledger.is-compact-heading .sunday-app-dialog__heading {padding-bottom:0;}
/* A modal card dismisses; only a real nested detail page navigates back. */
.sunday-app-dialog.is-ledger:not(.is-ledger-detail) .sunday-app-dialog__actions { margin-top:0; }
.sunday-app-dialog.is-ledger:not(.is-ledger-detail) .sunday-app-dialog__accept { min-height:44px; color:color-mix(in srgb,currentColor 76%,transparent); background:transparent; font-weight:500; }
.sunday-app-dialog.is-ledger:not(.is-ledger-detail) .sunday-app-dialog__actions.is-confirm-pair .sunday-app-dialog__accept { color:var(--theme-control-text,#fff); background:var(--theme-control-solid,#222); font-weight:600; }
.sunday-app-dialog.is-ledger.has-danger-confirm .sunday-app-dialog__actions.is-confirm-pair .sunday-app-dialog__accept {background:var(--theme-danger,#ad302b);color:#fff;}
.sunday-app-dialog.is-ledger:not(.is-ledger-detail) .sunday-app-dialog__actions:not(.is-confirm-pair) .sunday-app-dialog__accept:hover { background:color-mix(in srgb,currentColor 5%,transparent); }
.sunday-app-dialog__ledger-close { position:absolute; left:12px; top:12px; display:grid; place-items:center; width:44px; height:44px; font:inherit; font-size:32px; line-height:1; background:transparent; color:inherit; border:0; border-radius:16px; corner-shape:var(--sunday-g2-corner,superellipse(2)); cursor:pointer; }
.sunday-app-dialog__ledger-close:hover { background:color-mix(in srgb, currentColor 5%, transparent); }
.sunday-app-dialog__ledger-close:focus-visible { outline:2px solid currentColor; outline-offset:2px; }
.sunday-app-dialog.is-ledger-detail {width:min(620px,calc(100vw - 32px));max-height:calc(100dvh - 40px);}
.sunday-app-dialog.is-ledger-detail .sunday-app-dialog__surface {padding:28px clamp(22px,5.5vw,38px) 30px;gap:20px;}
.sunday-app-dialog.is-ledger-detail .sunday-app-dialog__heading {padding:0;gap:14px;}
.sunday-app-dialog.is-ledger-detail .sunday-app-dialog__heading h2 {font:500 clamp(24px,5.8vw,30px)/1.34 system-ui,sans-serif;letter-spacing:-.035em;}
.sunday-app-dialog.is-ledger-detail .sunday-app-dialog__ledger-close {left:18px;top:18px;border-radius:23px;background:color-mix(in srgb,currentColor 8%,transparent);}
@media(max-width:600px) {
  .sunday-app-dialog.is-ledger-detail {inset:0;width:100vw;max-width:100vw;height:100dvh;max-height:100dvh;border:0;border-radius:0;margin:0;box-shadow:none;}
  .sunday-app-dialog.is-ledger-detail .sunday-app-dialog__surface {padding-top:max(28px,calc(env(safe-area-inset-top,0px) + 16px),calc(var(--native-safe-area-top,0px) + 16px));padding-bottom:max(24px,env(safe-area-inset-bottom,0px),var(--native-safe-area-bottom,0px));}
  .sunday-app-dialog.is-ledger-detail .sunday-app-dialog__ledger-close {top:max(18px,calc(env(safe-area-inset-top,0px) + 8px),calc(var(--native-safe-area-top,0px) + 8px));}
}
@keyframes sunday-app-dialog-enter { from { opacity:0; transform:translateY(6px) scale(.985); } }
@media (prefers-reduced-motion: reduce) { .sunday-app-dialog[open] { animation:none; } }
/* Nested center pages share the parent's one surface and scroll container. */
.sunday-app-dialog.is-inline {position:static!important;inset:auto!important;margin:0!important;width:100%!important;max-width:none!important;height:auto!important;max-height:none!important;border:0;border-radius:0;background:transparent;box-shadow:none;overflow:visible;animation:none;}
.sunday-app-dialog.is-inline .sunday-app-dialog__surface {padding:0!important;gap:20px;min-height:0;position:relative;}
.sunday-app-dialog.is-inline .sunday-app-dialog__heading {min-height:44px;padding:0 44px!important;gap:8px;}
.sunday-app-dialog.is-inline .sunday-app-dialog__heading h2 {font:500 clamp(22px,5.8vw,30px)/1.34 system-ui,sans-serif;letter-spacing:-.035em;}
.sunday-app-dialog.is-inline .sunday-app-dialog__ledger-close {left:0;top:0!important;border-radius:18px;background:transparent;}
.sunday-app-dialog__heading.is-visually-hidden {position:absolute!important;width:1px;height:1px;clip-path:inset(50%);overflow:hidden;padding:0!important;white-space:nowrap;}
.sunday-app-dialog.is-content-only > .sunday-app-dialog__surface {gap:0;}
@media(min-width:601px){.sunday-app-dialog.is-center-surface{height:min(740px,calc(100dvh - 40px));}.sunday-app-dialog.is-center-surface>.sunday-app-dialog__surface{min-height:0;}}
.sunday-app-dialog.is-inline .sunday-app-dialog__ledger-close{background:color-mix(in srgb,currentColor 8%,transparent);border-radius:18px;}
.sunday-app-dialog.is-inline.is-danger .sunday-app-dialog__actions .sunday-app-dialog__accept{background:var(--theme-danger,#ad302b);color:#fff}
/* Device subpages already provide their own navigation heading. */
.sunday-app-dialog.is-center-surface:has(.device-page[data-inline-subpage]) > .sunday-app-dialog__surface > .sunday-app-dialog__ledger-close {display:none;}
.sunday-app-dialog.is-center-surface:has(.device-page[data-inline-subpage]) > .sunday-app-dialog__surface > .sunday-app-dialog__heading {position:absolute;width:1px;height:1px;clip-path:inset(50%);overflow:hidden;padding:0!important;}
</style>
