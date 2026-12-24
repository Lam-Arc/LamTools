<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import SundayAppDialog from '@/components/SundayAppDialog.vue'
import { copyText } from '@/helpers/clipboard.ts'
import { t } from '@/i18n/index.ts'

const props = defineProps<{ text: string | null }>()
const emit = defineEmits<{ close: [] }>()
const content = ref<HTMLElement>()
const copyStatus = ref<'idle' | 'busy' | 'done' | 'failed'>('idle')
let revision = 0
watch(() => props.text, () => {
  revision++
  copyStatus.value = 'idle'
})
const label = computed(() => copyStatus.value === 'done' ? t('已复制')
  : copyStatus.value === 'failed' ? t('复制失败') : t('复制'))
async function copy() {
  if (props.text === null || copyStatus.value === 'busy') return
  const current = revision
  const stillCurrent = () => revision === current && props.text !== null
  copyStatus.value = 'busy'
  try {
    // The fallback textarea needs to live inside the active modal, not the inert page.
    await copyText(props.text, stillCurrent, content.value?.parentElement ?? undefined)
    if (stillCurrent()) copyStatus.value = 'done'
  } catch {
    if (stillCurrent()) copyStatus.value = 'failed'
  }
}
</script>

<template>
  <SundayAppDialog :open="text !== null" mode="notice" respect-viewport-insets :title="t('诊断详情')"
    :confirm-label="t('关闭')" @confirm="emit('close')" @cancel="emit('close')">
    <template #content>
      <pre v-if="text !== null" ref="content" tabindex="0" class="core-diagnostic-details" :aria-label="t('完整诊断信息')">{{ text }}</pre>
    </template>
    <template #actions>
      <button type="button" data-core-diagnostic-copy :disabled="copyStatus === 'busy'" @click="copy">{{ label }}</button>
      <span class="core-diagnostic-copy-live" role="status">{{ copyStatus === 'done' ? t('已复制') : copyStatus === 'failed' ? t('复制失败') : '' }}</span>
    </template>
  </SundayAppDialog>
</template>

<style scoped>
.core-diagnostic-details {
  box-sizing: border-box;
  min-width: 0;
  max-width: 100%;
  max-height: min(48dvh, 360px, max(72px, calc(100dvh - var(--diagnostic-inset-top, 12px) - var(--diagnostic-inset-bottom, 12px) - 154px)));
  margin: 0;
  padding: 12px;
  overflow: auto;
  overscroll-behavior: contain;
  border: 1px solid color-mix(in srgb, currentColor 10%, transparent);
  border-radius: 14px;
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: color-mix(in srgb, currentColor 4%, transparent);
  color: inherit;
  font: 12px/1.55 var(--font-mono, monospace);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  user-select: text;
  -webkit-user-select: text;
}
.core-diagnostic-copy-live {
  position: absolute;
  width: 1px; height: 1px;
  overflow: hidden;
  clip-path: inset(50%);
}
</style>
