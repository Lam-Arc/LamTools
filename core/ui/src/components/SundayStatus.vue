<script setup lang="ts">
import SundayStatusMark, { type SundayStatusKind } from './SundayStatusMark.vue'

// 说明：(行内提示、居中空态共享同一个标记；文案、可访问性角色与业务动作仍由调用处提供)。
defineProps<{ kind: SundayStatusKind; stacked?: boolean }>()
</script>

<template>
  <span class="sunday-status" :class="{ 'sunday-status--stacked': stacked }">
    <SundayStatusMark :kind="kind" :size="stacked ? 40 : 18"/>
    <span class="sunday-status__text"><slot /></span>
  </span>
</template>

<style scoped>
.sunday-status {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  max-width: 100%;
  vertical-align: middle;
  text-align: start;
  line-height: 1.55;
  color: inherit;
}
/* Optically center the mark on the first line, not the entire paragraph.
   Keeping the container's center alignment preserves the single-line row. */
.sunday-status:not(.sunday-status--stacked) > .sunday-status-mark {
  align-self: flex-start;
  margin-block-start: max(0px, calc((1.55em - var(--status-size, var(--icon-lg, 18px))) / 2));
  margin-block-start: max(0px, calc((1lh - var(--status-size, var(--icon-lg, 18px))) / 2));
}
.sunday-status__text { min-width: 0; overflow-wrap: anywhere; }
.sunday-status--stacked {
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 14px;
  text-align: center;
  text-wrap: balance;
}
</style>
