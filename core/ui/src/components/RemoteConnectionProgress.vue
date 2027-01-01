<script setup lang="ts">
import { remoteDiagnosticError } from '@/helpers/remoteConnectionFeedback'
import ErrorFeedback from '@/components/ErrorFeedback.vue'
import SundayStatusMark from '@/components/SundayStatusMark.vue'
import { nextTick, ref, watch } from 'vue'


const props = defineProps<{
  title: string
  detail?: string
  failed?: boolean
  retry?: boolean
  cancelLabel?: string
  diagnostics?: string
  steps?: string
  expected?: string
}>()
defineEmits<{ cancel: []; retry: [] }>()

const retryButton = ref<HTMLButtonElement>()
const cancelButton = ref<HTMLButtonElement>()
watch(() => Boolean(props.failed && props.retry), retryVisible => {
  const retry = retryButton.value
  const owner = retry?.ownerDocument
  if (retryVisible || !owner || owner.activeElement !== retry) return
  void nextTick(() => {
    const cancel = cancelButton.value
    if (!retryButton.value && cancel?.isConnected && owner.activeElement === owner.body) {
      cancel.focus({ preventScroll: true })
    }
  })
})
</script>

<template>
  <div class="remote-connection-progress" :class="{ 'is-failed': failed }" data-remote-connection-progress>
    <SundayStatusMark class="remote-connection-progress__mark" :kind="failed ? 'error' : 'loading'"
      :size="26" :data-remote-spinner="failed ? undefined : ''" />
    <div class="remote-connection-progress__message" :role="failed ? 'alert' : 'status'" aria-atomic="true">
      <h3>{{ title }}</h3>
      <p v-if="detail">{{ detail }}</p>
      <ErrorFeedback v-if="failed" area="Remote connection" :error="remoteDiagnosticError(detail || title)" :diagnostics="diagnostics" :steps="steps" :expected="expected" />
    </div>
    <div class="remote-connection-progress__actions">
      <button v-if="failed && retry" ref="retryButton" class="remote-connection-progress__retry" type="button" @click="$emit('retry')">重试</button>
      <button ref="cancelButton" type="button" data-remote-connection-cancel @click="$emit('cancel')">{{ cancelLabel ?? (failed ? '返回' : '取消连接') }}</button>
    </div>
  </div>
</template>

<style scoped>
.remote-connection-progress {
  --progress-surface: var(--connection-surface, var(--theme-main-background, #fff));
  --progress-ink: var(--connection-ink, var(--theme-main-text, #202229));
  --progress-line: var(--connection-line, var(--theme-main-border, #d9dde4));
  display: grid;
  justify-items: center;
  gap: 14px;
  box-sizing: border-box;
  inline-size: min(100%, 248px);
  padding: 22px 16px 14px;
  border: 1px solid var(--progress-line);
  border-radius: 14px;
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: var(--progress-surface);
  color: var(--progress-ink);
  text-align: center;
}
.is-failed .remote-connection-progress__mark { color: var(--connection-alert, var(--red, #ad3142)); }
.remote-connection-progress__message { display: grid; gap: 5px; min-inline-size: 0; }
.remote-connection-progress__message h3 { margin: 0; font-family: inherit; font-size: 1rem; font-weight: 630; line-height: 1.4; overflow-wrap: anywhere; color: inherit; }
.remote-connection-progress__message p { margin: 0; color: inherit; font-size: .8125rem; line-height: 1.55; text-wrap: pretty; overflow-wrap: anywhere; }
.remote-connection-progress__actions { display: flex; flex-wrap: wrap; justify-content: center; gap: 8px; }
.remote-connection-progress__actions button {
  display: inline-grid;
  place-items: center;
  appearance: none;
  border: 1px solid var(--progress-line);
  border-radius: 8px;
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  min-block-size: 44px;
  padding: 0 12px;
  background: transparent;
  color: inherit;
  font: inherit;
  font-size: .8125rem;
  font-weight: 600;
  cursor: pointer;
}
.remote-connection-progress__actions button:hover { background: color-mix(in srgb, currentColor 8%, transparent); }
.remote-connection-progress__actions button:active { background: color-mix(in srgb, currentColor 14%, transparent); }
.remote-connection-progress__actions button:focus-visible { outline: 2px solid currentColor; outline-offset: 2px; }
.remote-connection-progress__actions .remote-connection-progress__retry { background: var(--progress-ink); color: var(--progress-surface); border-color: var(--progress-ink); }
.remote-connection-progress__actions .remote-connection-progress__retry:hover { opacity: .88; }
</style>
