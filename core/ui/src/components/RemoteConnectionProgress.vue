<script setup lang="ts">
import ErrorFeedback from '@/components/ErrorFeedback.vue'
import SundayStatusMark from './SundayStatusMark.vue'

defineProps<{
  title: string
  detail?: string
  failed?: boolean
  retry?: boolean
  cancelLabel?: string
}>()
defineEmits<{ cancel: []; retry: [] }>()
</script>

<template>
  <div class="remote-connection-progress" :class="{ 'is-failed': failed }" data-remote-connection-progress>
    <!-- 说明：(准备、等待首帧、重连与报错共用立方标记)。 -->
    <SundayStatusMark class="remote-connection-progress__mark" :kind="failed ? 'error' : 'loading'"
      :size="46" :data-remote-spinner="failed ? undefined : ''" />
    <div class="remote-connection-progress__message" :role="failed ? 'alert' : 'status'" aria-atomic="true">
      <h3>{{ title }}</h3>
      <p v-if="detail">{{ detail }}</p>
      <ErrorFeedback v-if="failed" area="Remote connection" :error="detail || title" />
    </div>
    <div class="remote-connection-progress__actions">
      <button v-if="failed && retry" class="remote-connection-progress__retry" type="button" @click="$emit('retry')">重试</button>
      <button type="button" data-remote-connection-cancel @click="$emit('cancel')">{{ cancelLabel ?? (failed ? '返回' : '取消连接') }}</button>
    </div>
  </div>
</template>

<style scoped>
.remote-connection-progress {
  --sunday-state-ink: var(--connection-ink, var(--theme-state-ink, currentColor));
  --progress-ink: var(--connection-ink, var(--theme-main-text, #202229));
  --progress-paper: var(--theme-main-solid, var(--theme-main-background, #fff));
  --progress-surface: var(--connection-surface, color-mix(in srgb, var(--progress-ink) 5%, var(--progress-paper)));
  display: grid;
  justify-items: center;
  gap: 16px;
  box-sizing: border-box;
  inline-size: min(100%, 312px);
  padding: 26px 20px 18px;
  border: none;
  border-radius: 28px;
  background: var(--progress-surface);
  color: var(--progress-ink);
  text-align: center;
}
.remote-connection-progress__mark { display: block; color: var(--progress-ink); }
.remote-connection-progress__message { display: grid; gap: 6px; min-inline-size: 0; }
.remote-connection-progress__message h3 {
  margin: 0; font: inherit; font-size: 17px; font-weight: 600; line-height: 1.4;
  overflow-wrap: anywhere; color: inherit;
}
.remote-connection-progress__message p {
  margin: 0; color: color-mix(in srgb, var(--progress-ink) 78%, var(--progress-surface));
  font-size: 14px; line-height: 1.55; text-wrap: balance; overflow-wrap: anywhere;
}
.remote-connection-progress__actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
  width: 100%;
  margin-top: 4px;
}
.remote-connection-progress__actions button {
  flex: 1 1 85px;
  display: inline-grid;
  place-items: center;
  appearance: none;
  box-sizing: border-box;
  border: none;
  border-radius: 999px;
  min-block-size: 44px;
  max-inline-size: 152px;
  padding: 0 12px;
  background: color-mix(in srgb, currentColor 9%, transparent);
  color: inherit;
  font: inherit;
  font-size: 14px;
  font-weight: 500;
  cursor: pointer;
  -webkit-tap-highlight-color: transparent;
}
.remote-connection-progress__actions .remote-connection-progress__retry {
  background: var(--remote-selected, var(--progress-ink));
  color: var(--remote-selected-ink, var(--progress-paper));
}
.remote-connection-progress__actions button:focus-visible { outline: 2px solid var(--progress-ink); outline-offset: 2px; }
@media (hover: hover) {
  .remote-connection-progress__actions button:hover { opacity: .86; }
}
.remote-connection-progress__actions button:active { opacity: .72; }
@media (max-height: 380px) {
  .remote-connection-progress { gap: 10px; padding-block: 14px; }
  .remote-connection-progress__mark { width: 30px; height: 34.5px; }
}
</style>
