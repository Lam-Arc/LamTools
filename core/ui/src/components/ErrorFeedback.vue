<script setup lang="ts">
import { MessageSquare } from 'lucide-vue-next'
import { inject, ref } from 'vue'
import ErrorFeedbackDialog from '@/components/ErrorFeedbackDialog.vue'
import { getAppVersion } from '@/helpers/update'
import { t } from '@/i18n'
import { buildErrorFeedback, errorFeedbackKey } from '@/helpers/errorFeedback'

const props = defineProps<{ area: string; error?: string; diagnostics?: string; steps?: string; expected?: string }>()
const host = inject(errorFeedbackKey, null)
const localDraft = ref<string | null>(null)
function show() {
  if (!props.error?.trim()) return
  const ua = navigator.userAgent
  const platform = /Android/i.test(ua) ? 'Android' : /iPhone|iPad/i.test(ua) ? 'iOS'
    : /Windows/i.test(ua) ? 'Windows' : /Mac/i.test(ua) ? 'macOS' : /Linux/i.test(ua) ? 'Linux' : 'Web'
  const draft = buildErrorFeedback({ area: props.area, error: props.error, version: getAppVersion(), platform, diagnostics: props.diagnostics, steps: props.steps, expected: props.expected })
  if (host) host(draft)
  else localDraft.value = draft
}
</script>

<template>
  <button v-if="error?.trim()" type="button" class="error-feedback-trigger"
    :aria-label="t('反馈问题')" aria-haspopup="dialog" @click.stop="show">
    <MessageSquare :size="13" :stroke-width="1.7" aria-hidden="true" />
    <span>{{ t('反馈') }}</span>
  </button>
  <ErrorFeedbackDialog v-if="!host" :report="localDraft" @close="localDraft = null" />
</template>

<style scoped>
.error-feedback-trigger {
  display: inline-flex; align-items: center; justify-content: center; gap: 4px;
  flex: 0 0 auto; vertical-align: middle; min-height: 26px; padding: 3px 7px;
  color: inherit; background: transparent; border: 0;
  border-radius: var(--radius, 8px); corner-shape: var(--sunday-g2-corner, superellipse(2));
  font: inherit; font-size: 11px; font-weight: 600; line-height: 1.25; white-space: nowrap;
  transition: background .16s ease, color .16s ease; cursor: pointer;
}
.error-feedback-trigger:hover { background: color-mix(in srgb, currentColor 10%, transparent); }
.error-feedback-trigger:active { background: color-mix(in srgb, currentColor 16%, transparent); }
.error-feedback-trigger:focus-visible { outline: 2px solid currentColor; outline-offset: 2px; }
@media (pointer: coarse) { .error-feedback-trigger { min-height: 36px; } }
</style>
