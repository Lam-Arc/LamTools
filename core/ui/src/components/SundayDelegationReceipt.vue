<template>
  <div class="message-view sunday-delegation-row">
    <div class="assistant-row">
      <button type="button" class="sunday-delegation-receipt" :disabled="task.target_available === false" :title="name"
        :aria-label="label + '：' + name" @click="emit('open', task.thread_id)">
        <span class="sunday-delegation-icon" aria-hidden="true">📋</span>
        <span class="sunday-delegation-copy">
          <span class="sunday-delegation-label">{{ label }}</span>
          <span class="sunday-delegation-name">{{ name }}</span>
        </span>
        <svg v-if="task.target_available !== false" class="sunday-delegation-arrow" aria-hidden="true" width="16" height="16" viewBox="0 0 16 16" fill="none"><path d="m6 3.5 4.5 4.5L6 12.5" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>
      </button>
    </div>
  </div>
</template>
<script setup lang="ts">
import { computed } from 'vue'
import { t } from '@/i18n/index.ts'
import type { SundayDelegation } from '@/composables/useSundayDelegations'
const props = defineProps<{ task: SundayDelegation }>()
const emit = defineEmits<{ open: [threadId: string] }>()
const name = computed(() => props.task.title || props.task.summary || t('任务'))
const label = computed(() => props.task.target_available === false ? t(props.task.outcome_status === 'confirmed' ? 'delegationComplete' : 'delegationCancelled') : props.task.status === 'unconfirmed' ? t('delegationReceiptPending') : t('delegationReceiptAccepted'))
</script>
<style scoped>
/* Older WebViews without overflow-clip-margin need a narrow fallback.
   Modern renderers preserve the common offscreen message optimization. */
.sunday-delegation-row { min-width: 0; }
@supports not (overflow-clip-margin: 48px) {
  .sunday-delegation-row { content-visibility: visible; contain-intrinsic-size: none; }
}
.sunday-delegation-row .assistant-row { padding-bottom: 4px; }
.sunday-delegation-receipt {
  display: grid; grid-template-columns: 44px minmax(0, 1fr) 16px; align-items: center; gap: 12px;
  box-sizing: border-box; width: fit-content; max-width: 100%; min-height: 72px;
  padding: 12px; border: 1px solid color-mix(in srgb, var(--theme-main-text) 14%, transparent);
  border-radius: 18px; corner-shape: var(--sunday-g2-corner, superellipse(2)); cursor: pointer;
  background: var(--theme-main-background);
  color: var(--theme-main-text); font: inherit; text-align: start;
  box-shadow: 0 2px 4px color-mix(in srgb, #000 5%, transparent),
              0 8px 24px color-mix(in srgb, #000 6%, transparent);
  transition: background-color 180ms ease, box-shadow 180ms ease, border-color 180ms ease;
}
.sunday-delegation-icon {
  box-sizing: border-box; display: grid; place-items: center; width: 44px; height: 44px;
  border-radius: 12px; corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: color-mix(in srgb, var(--theme-main-text) 6%, var(--theme-main-background));
  font-size: 23px; line-height: 1;
}
.sunday-delegation-copy { display: grid; min-width: 0; gap: 2px; }
.sunday-delegation-label { font-size: 13px; line-height: 1.4; color: color-mix(in srgb, var(--theme-main-text) 72%, var(--theme-main-background)); }
.sunday-delegation-name {
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  font-size: 16px; line-height: 1.4; font-weight: 600; min-width: 0;
}
.sunday-delegation-arrow { opacity: .65; }
.sunday-delegation-receipt:disabled { cursor: default; opacity: 1; grid-template-columns: 44px minmax(0, 1fr); }
.sunday-delegation-receipt:not(:disabled):hover { border-color: color-mix(in srgb, var(--theme-main-text) 27%, transparent); background: color-mix(in srgb, var(--theme-main-text) 2%, var(--theme-main-background)); }
.sunday-delegation-receipt:not(:disabled):active { background: color-mix(in srgb, var(--theme-main-text) 5%, var(--theme-main-background)); box-shadow: none; }
.sunday-delegation-receipt:focus-visible { outline: 2px solid var(--blue); outline-offset: 3px; }
@media (prefers-reduced-motion: reduce) { .sunday-delegation-receipt { transition: none; } }
</style>
