<template>
  <div class="message-view sunday-outcome-row">
    <div class="assistant-row">
      <button type="button" class="outcome-card" :disabled="receipt.target_available === false" :data-kind="receipt.kind" :title="receipt.summary" :aria-label="accessibleLabel" @click="emit('open', receipt.thread_id)">
        <strong v-if="!hideTitle" class="outcome-title">{{ receipt.title }}</strong>
        <span class="outcome-watermarks">
          <span class="outcome-subtitle">{{ receipt.stage || receipt.summary }}</span>
          <time v-if="formattedTime" class="outcome-time" :datetime="receipt.created_at">{{ formattedTime }}</time>
          <span class="outcome-mark" :class="{ 'is-final': receipt.kind === 'completed' }" aria-hidden="true">✓<span v-if="receipt.kind === 'completed'">{{ t('delegationComplete') }}</span></span>
        </span>
      </button>
    </div>
  </div>
</template>
<script setup lang="ts">
import { computed } from 'vue'
import { t } from '@/i18n/index.ts'
import type { SundayOutcome } from '@/composables/useSundayDelegations'
const props = defineProps<{receipt: SundayOutcome; hideTitle?: boolean}>()
const emit = defineEmits<{open: [threadId: string]}>()
const formattedTime = computed(() => {
  if (!props.receipt.created_at) return ''
  const date = new Date(props.receipt.created_at)
  return Number.isNaN(date.getTime()) ? '' : new Intl.DateTimeFormat(document.documentElement.lang || undefined, {year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'}).format(date)
})
const accessibleLabel = computed(() => [props.receipt.title, props.receipt.stage, props.receipt.summary, formattedTime.value, props.receipt.kind === 'completed' ? t('delegationComplete') : ''].filter(Boolean).join(' · '))
</script>
<style scoped>
.sunday-outcome-row { min-width: 0; }
@supports not (overflow-clip-margin: 48px) {
  .sunday-outcome-row { content-visibility: visible; contain-intrinsic-size: none; }
}
.sunday-outcome-row .assistant-row { padding-bottom: 5px; }
 .outcome-card {
  display:grid;grid-template-columns:minmax(0,1fr);gap:8px;
  width:fit-content;max-width:100%;box-sizing:border-box;padding:16px;
  border:1px solid color-mix(in srgb,var(--theme-main-text) 10%,transparent);
  border-radius:22px;corner-shape:var(--sunday-g2-corner,superellipse(2));
  background:var(--theme-main-background);color:var(--theme-main-text);
  font:inherit;text-align:start;cursor:pointer;overflow-wrap:anywhere;
  box-shadow:0 8px 24px color-mix(in srgb,var(--shadow-ink,#000) 10%,transparent),
             0 2px 5px color-mix(in srgb,var(--shadow-ink,#000) 9%,transparent);
  transition:background-color 180ms ease,border-color 180ms ease,box-shadow 180ms ease;
}
.outcome-title {font:600 22px/1.3 "Georgia","Noto Serif CJK SC","Source Han Serif SC","Songti SC","SimSun",serif;letter-spacing:-.03em;text-align:start;}
.outcome-subtitle {font:400 15px/1.55 "Georgia","Noto Serif CJK SC","Source Han Serif SC","Songti SC","SimSun",serif;min-width:0;text-align:start;text-decoration:line-through;text-decoration-color:color-mix(in srgb,currentColor 55%,transparent);text-decoration-thickness:1px;color:color-mix(in srgb,currentColor 70%,transparent);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}
.outcome-watermarks {display:grid;grid-template-columns:minmax(0,1fr) max-content max-content;align-items:center;gap:10px;min-width:0;color:color-mix(in srgb,currentColor 55%,transparent);}
.outcome-time {grid-column:2;font:italic 12px/1.4 Georgia,system-ui,serif;white-space:nowrap;font-variant-numeric:tabular-nums;}
.outcome-mark {grid-column:3;display:inline-flex;align-items:center;gap:4px;font:400 15px/1 system-ui,sans-serif;white-space:nowrap;color:color-mix(in srgb,currentColor 75%,var(--green,#397f5b));}
.outcome-mark.is-final {font-size:13px;color:color-mix(in srgb,var(--green,#397f5b) 70%,currentColor);}
.outcome-card:disabled {cursor:default;opacity:1;}
.outcome-card:not(:disabled):hover {background:color-mix(in srgb,var(--theme-main-text) 3%,var(--theme-main-background));border-color:color-mix(in srgb,currentColor 24%,transparent);}
.outcome-card:not(:disabled):active {background:color-mix(in srgb,var(--theme-main-text) 5%,var(--theme-main-background));box-shadow:var(--shadow-xs,0 1px 3px rgba(0,0,0,.08));}
.outcome-card:focus-visible {outline:2px solid var(--blue);outline-offset:3px;}
@media(prefers-reduced-motion: reduce) { .outcome-card { transition: none; } }
</style>
