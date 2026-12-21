<script setup lang="ts">
import { computed } from 'vue'

const props = withDefaults(defineProps<{
  fps?: number
  latencyMs?: number
  mbps?: number
  latencyLabel?: string
}>(), { latencyLabel: '视频确认往返延迟' })

function numberText(value: number | undefined, digits: number): string {
  return value !== undefined && Number.isFinite(value) && value >= 0 ? value.toFixed(digits) : '—'
}

const metrics = computed(() => [
  { label: '帧率', value: `${numberText(props.fps, 1)} FPS` },
  { label: props.latencyLabel, value: `${numberText(props.latencyMs, 0)} ms` },
  { label: '视频接收网速', value: `${numberText(props.mbps, 2)} Mbps` },
])
</script>

<template>
  <!-- user:“网络状态简化显示，小字FPS/延迟/网速，均直接显示数值加单位”+(浮层和详情共用三项数值)。 -->
  <span class="remote-network-stats" aria-label="网络状态">
    <span v-for="metric in metrics" :key="metric.label" :aria-label="metric.label + ' ' + metric.value" :title="metric.label">{{ metric.value }}</span>
  </span>
</template>

<style scoped>
.remote-network-stats { display: inline-flex; align-items: center; gap: var(--space-2, 8px); white-space: nowrap; font-size: 11px; font-variant-numeric: tabular-nums; }
.remote-network-stats > span + span { border-inline-start: 1px solid color-mix(in srgb, currentColor 25%, transparent); padding-inline-start: var(--space-2, 8px); }
</style>
