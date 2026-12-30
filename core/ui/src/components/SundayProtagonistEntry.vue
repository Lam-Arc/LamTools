<template>
  <button class="sunday-home-entry" type="button" :aria-current="active ? 'page' : undefined" data-sunday-protagonist @click="$emit('open')">
    <span class="sunday-home-entry__body"><strong>{{ assistantDisplayPreferences.name.trim() || "Sunday" }}</strong><small>{{ t('个人助手') }}</small></span>
    <SundayStatusMark v-if="session.status && session.status !== 'idle'" :kind="taskStatusKind(session.status)" :size="16" />
  </button>
</template>
<script setup lang="ts">
import SundayStatusMark, { taskStatusKind } from '@/components/SundayStatusMark.vue'
import { t } from '@/i18n/index.ts'
import { assistantDisplayPreferences } from '@/composables/useAssistantDisplayPreferences'
defineProps<{ session: { id: string; title?: string; status?: string }; active?: boolean }>()
defineEmits<{ open: [] }>()
</script>
<style scoped>
.sunday-home-entry {
  position: relative; display: flex; align-items: center; gap: 10px; text-align: left; box-sizing: border-box;
  width: calc(100% - 16px); margin: 8px; padding: 12px 14px;
  min-height: 56px; border: 1px solid transparent; border-radius: 18px; corner-shape: var(--sunday-g2-corner, superellipse(2));
  color: inherit; background: transparent; cursor: pointer;
  transition: background 150ms ease-out, border-color 150ms ease-out;
}
.sunday-home-entry:hover, .sunday-home-entry[aria-current] { background: color-mix(in srgb, currentColor 8%, transparent); }
.sunday-home-entry[aria-current]::before { content: ""; position: absolute; inset-inline-start: 0; top: 50%; transform: translateY(-50%); width: 2px; height: 20px; border-radius: 2px; background: currentColor; opacity: .72; }
.sunday-home-entry:focus-visible { outline: 2px solid currentColor; outline-offset: 2px; }
.sunday-home-entry__body { flex: 1; min-width: 0; display: grid; gap: 2px; }
.sunday-home-entry__body strong { font-size: 15px; font-weight: 650; letter-spacing: -.02em; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.sunday-home-entry__body small { font-size: 11px; opacity: .65; }
</style>
