<template>
  <Teleport to="body">
    <Transition name="core-confirm">
      <div
        v-if="open"
        ref="backdropEl"
        class="core-confirm__backdrop"
        @keydown.esc.prevent.stop="cancel"
      >
        <section
          ref="dialogEl"
          class="core-confirm"
          :class="{ 'core-confirm--input-feedback': input && inputFeedback }"
          role="dialog"
          aria-modal="true"
          :aria-labelledby="titleId"
          :aria-describedby="!input && (error || detail) ? feedbackId : undefined"
          :aria-busy="loading"
          @keydown.tab="trapDialogTab"
        >
          <span :id="titleId" class="core-confirm__title">{{ title }}</span>
          <input
            v-if="input"
            ref="inputEl"
            class="core-confirm__input"
            :value="inputValue"
            :placeholder="inputPlaceholder"
            :aria-label="title"
            :aria-describedby="inputFeedback && (error || detail) ? feedbackId : undefined"
            :aria-invalid="inputFeedback && Boolean(error) ? true : undefined"
            :disabled="inputFeedback && loading"
            spellcheck="false"
            @input="$emit('update:inputValue', ($event.target as HTMLInputElement).value)"
            @keydown.enter.prevent="confirm"
          />
          <!-- 一格说明位：平时显示对象名（文件/项目/插件…），出错时由错误文本顶上。 -->
          <span
            v-else-if="error || detail"
            :id="feedbackId"
            class="core-confirm__detail"
            :class="{ 'core-confirm__detail--error': Boolean(error) }"
            :title="error || detail"
          >{{ error || detail }}</span>
          <p v-if="input && inputFeedback && (error || detail)" :id="feedbackId" class="core-confirm__input-feedback"
            :class="{ 'core-confirm__input-feedback--error': Boolean(error) }" :role="error ? 'alert' : undefined">
            {{ error || detail }}
          </p>
          <span class="core-confirm__spacer" aria-hidden="true"></span>
          <span class="core-confirm__actions">
            <button ref="cancelButtonEl" type="button" class="core-confirm__cancel" :disabled="loading" @click="cancel">{{ t("取消") }}</button>
            <button v-if="discardLabel" type="button" class="core-confirm__cancel" :disabled="loading" @click="$emit('discard')">{{ discardLabel }}</button>
            <button
              ref="confirmButtonEl"
              type="button"
              class="core-confirm__submit"
              :disabled="loading || confirmDisabled"
              @click="confirm"
            >{{ confirmLabel || t("确认") }}</button>
          </span>
        </section>
      </div>
    </Transition>
  </Teleport>
</template>

<script setup lang="ts">
import { t } from '@/i18n/index.ts'

import { nextTick, onBeforeUnmount, ref, useId, watch } from 'vue'
import { useOutsidePointerDismiss } from '@/composables/useOutsidePointerDismiss.ts'
import { trapDialogTab } from '@/composables/trapDialogTab.ts'

const props = withDefaults(defineProps<{
  open: boolean
  /** 一行标题，说清要做什么（如「删除项目？」）。 */
  title: string
  /** 对象名等一行补充；与 error 共用同一格，出错时显示错误。 */
  detail?: string
  /** 需要用户填一个名字时给 true（如资料库归档的文件夹名）。 */
  input?: boolean
  inputValue?: string
  inputPlaceholder?: string
  /** Opt in to readable details and errors below the input. */
  inputFeedback?: boolean
  /** Additional caller-controlled guard for confirmations that require a delay. */
  confirmDisabled?: boolean
  loading?: boolean
  error?: string
  confirmLabel?: string
  discardLabel?: string
}>(), {
  detail: '',
  input: false,
  inputValue: '',
  inputPlaceholder: '',
  confirmDisabled: false,
  loading: false,
  error: '',
})

const emit = defineEmits<{
  confirm: []
  cancel: []
  discard: []
  'update:inputValue': [value: string]
}>()

const instanceId = useId()
const titleId = `core-confirm-title-${instanceId}`
const feedbackId = 'core-confirm-feedback-' + instanceId
const backdropEl = ref<HTMLElement | null>(null)
const dialogEl = ref<HTMLElement | null>(null)
const confirmButtonEl = ref<HTMLButtonElement | null>(null)
const cancelButtonEl = ref<HTMLButtonElement | null>(null)
const inputEl = ref<HTMLInputElement | null>(null)
let restoreFocus: HTMLElement | null = null

watch(() => props.open, async open => {
  if (open) {
    restoreFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
    await nextTick()
    // user:“确保视觉、功能和交互不退化”+(快速关闭时不抢焦点，确认不可用时聚焦可用的取消按钮)。
    if (!props.open) return
    if (props.input) inputEl.value?.focus()
    else if (!props.loading && props.confirmDisabled) cancelButtonEl.value?.focus()
    else cancelButtonEl.value?.focus()
  } else {
    restoreFocus?.focus()
    restoreFocus = null
  }
}, { immediate: true })

onBeforeUnmount(() => {
  restoreFocus?.focus()
  restoreFocus = null
})

function cancel(): void {
  if (!props.loading) emit('cancel')
}

function confirm(): void {
  if (props.loading || props.confirmDisabled) return
  emit('confirm')
}

useOutsidePointerDismiss({
  overlay: backdropEl,
  card: dialogEl,
  isActive: () => props.open,
  onDismiss: cancel,
})
</script>

<style scoped>
.core-confirm__backdrop {
  --text: var(--theme-main-text);
  position: fixed;
  inset: 0;
  z-index: var(--z-modal);
  display: grid;
  place-items: center;
  padding: var(--space-4);
  background: color-mix(in srgb, var(--theme-backdrop-text) 20%, transparent);
}

/* 胶囊：一行说清做什么，两端是取消与确认。 */
.core-confirm {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  width: min(520px, 100%);
  border-radius: 999px;
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  padding: var(--space-1) var(--space-1) var(--space-1) var(--space-3);
  background: var(--theme-main-background);
  box-shadow: var(--shadow-lg);
  color: var(--text);
}

.core-confirm--input-feedback {
  display: grid; grid-template-columns: minmax(0, 1fr); align-items: start;
  gap: var(--space-2, 8px); width: min(360px, 100%); padding: var(--space-4, 16px); border-radius: 20px; corner-shape: var(--sunday-g2-corner, superellipse(2));
}
.core-confirm--input-feedback .core-confirm__title { font-size: 16px; }
.core-confirm--input-feedback .core-confirm__input { height: 44px; font-size: 16px; }
.core-confirm--input-feedback .core-confirm__spacer { display: none; }
.core-confirm--input-feedback .core-confirm__actions { justify-self: end; }
.core-confirm--input-feedback .core-confirm__actions button { min-height: 44px; }
.core-confirm__input-feedback { margin: 0; overflow-wrap: anywhere; font-size: 13px; color: color-mix(in srgb, var(--text) 70%, transparent); }
.core-confirm__input-feedback--error { color: var(--theme-danger, #ff626e); }
.core-confirm__title {
  flex: 0 0 auto;
  font-size: 13px;
  font-weight: 680;
  white-space: nowrap;
}

.core-confirm__detail {
  overflow: hidden;
  min-width: 0;
  color: color-mix(in srgb, var(--text) 65%, transparent);
  font-size: 12px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.core-confirm__detail--error {
  color: var(--red);
}

.core-confirm__spacer {
  flex: 1 1 auto;
}

.core-confirm__input {
  flex: 1 1 auto;
  min-width: 0;
  height: 30px;
  border: 0;
  border-radius: 999px;
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  padding: 0 var(--space-3);
  background: color-mix(in srgb, var(--text) var(--alpha-hover), transparent);
  color: var(--text);
  font: inherit;
  font-size: 12px;
}

.core-confirm__input::placeholder {
  color: color-mix(in srgb, var(--text) 45%, transparent);
}

.core-confirm__actions {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  flex: 0 0 auto;
}

.core-confirm__actions button {
  min-width: 56px;
  height: 30px;
  border: 0;
  border-radius: 999px;
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  padding: 0 var(--space-3);
  font: inherit;
  font-size: 12px;
  font-weight: 680;
}

/* 取消是浮在主区胶囊上的文字动作：用主区文字色，不能借控件文字色——
   深色主题里控件是亮底深字，直接复用会让“取消”消失在深色胶囊里。 */
.core-confirm__cancel {
  background: transparent;
  color: color-mix(in srgb, var(--text) 65%, transparent);
}

.core-confirm__cancel:hover:not(:disabled) {
  background: color-mix(in srgb, var(--text) var(--alpha-hover), transparent);
  color: var(--text);
}

.core-confirm__cancel:active:not(:disabled) {
  background: color-mix(in srgb, var(--text) var(--alpha-active), transparent);
}

.core-confirm__submit {
  background: var(--theme-control-background);
  color: var(--theme-control-text);
}

.core-confirm__submit:hover:not(:disabled) {
  filter: brightness(.94);
}

.core-confirm__actions button:disabled {
  opacity: .45;
}

/* A draft decision has three actions; keep all choices readable on narrow
   settings surfaces without changing the compact default confirmation. */
@media (max-width: 640px) {
  .core-confirm:has(.core-confirm__actions button:nth-child(3)) {
    flex-wrap: wrap;
    border-radius: var(--radius);
    corner-shape: var(--sunday-g2-corner, superellipse(2));
    padding: var(--space-3);
  }
  .core-confirm:has(.core-confirm__actions button:nth-child(3)) .core-confirm__detail {
    flex: 1 1 100%;
    white-space: normal;
  }
  .core-confirm:has(.core-confirm__actions button:nth-child(3)) .core-confirm__actions {
    margin-left: auto;
    flex-wrap: wrap;
  }
}

.core-confirm-enter-active,
.core-confirm-leave-active {
  transition: opacity 160ms ease-out;
}

.core-confirm-enter-active .core-confirm,
.core-confirm-leave-active .core-confirm {
  transition: transform 160ms ease-out, opacity 160ms ease-out;
}

.core-confirm-enter-from,
.core-confirm-leave-to,
.core-confirm-enter-from .core-confirm,
.core-confirm-leave-to .core-confirm {
  opacity: 0;
}

.core-confirm-enter-from .core-confirm,
.core-confirm-leave-to .core-confirm {
  transform: translateY(8px) scale(.98);
}

@media (prefers-reduced-motion: reduce) {
  .core-confirm-enter-active,
  .core-confirm-leave-active,
  .core-confirm-enter-active .core-confirm,
  .core-confirm-leave-active .core-confirm {
    transition-duration: 0ms;
  }
}

/* The Android entry owns this card, including portrait, tablet and landscape.
   Do not truncate decision-critical content to fit a desktop pill. */
.core-confirm__backdrop {
  box-sizing: border-box;
  padding: max(16px, var(--native-safe-area-top, 0px)) 16px
    max(16px, var(--native-keyboard-inset, 0px), var(--safe-area-bottom, 0px));
  overflow-y: auto;
  overscroll-behavior: contain;
  place-items: safe center;
}
.core-confirm {
  box-sizing: border-box;
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  align-items: start;
  width: min(100%, 420px);
  min-width: 0;
  max-height: 100%;
  overflow-y: auto;
  gap: 12px;
  padding: 20px;
  border: 1px solid color-mix(in srgb, var(--text) 10%, transparent);
  border-radius: 24px;
  box-shadow: 0 18px 52px color-mix(in srgb, var(--text) 13%, transparent), 0 2px 6px color-mix(in srgb, var(--text) 9%, transparent);
}
.core-confirm__title { font-size: 19px; line-height: 1.3; white-space: normal; overflow-wrap: anywhere; }
.core-confirm__detail { font-size: 14px; line-height: 1.65; white-space: pre-wrap; overflow: visible; overflow-wrap: anywhere; }
.core-confirm__spacer { display: none; }
.core-confirm__input { width: 100%; box-sizing: border-box; min-height: 48px; border-radius: 14px; padding: 10px 12px; font-size: 16px; }
.core-confirm__actions, .core-confirm--input-feedback .core-confirm__actions {
  display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); width: 100%; justify-self: stretch; gap: 8px; margin: 4px 0 0;
}
.core-confirm__actions:has(button:nth-child(3)) { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.core-confirm__actions:has(button:nth-child(3)) .core-confirm__submit { grid-column: 1 / -1; }
.core-confirm__actions button { box-sizing: border-box; min-width: 0; height: auto; min-height: 48px; border-radius: 14px; font-size: 14px; padding: 10px 8px; white-space: normal; overflow-wrap: anywhere; }
.core-confirm__cancel { background: color-mix(in srgb, var(--text) 6%, transparent); color: var(--text); }
@media (max-height: 430px) { .core-confirm { padding: 16px; gap: 8px; } }
</style>
