<script setup lang="ts">
import ErrorFeedback from '@/components/ErrorFeedback.vue'
import { ref } from 'vue'
import CoreDiagnosticDetails from '@/components/CoreDiagnosticDetails.vue'
import { coreDiagnosticSummary } from '@/helpers/coreDiagnosticSummary.ts'
import SundayStatusMark from '@/components/SundayStatusMark.vue'
import { t } from '@/i18n/index.ts'

import { useCoreToast, type CoreToast } from '@/composables/useCoreToast.ts'

const { toasts, dismiss } = useCoreToast()
const detail = ref<string | null>(null)
function preview(toast: CoreToast) { return coreDiagnosticSummary(toast.text) }
function hasDetails(toast: CoreToast) { return toast.kind === 'error' || preview(toast) !== toast.text || Array.from(toast.text).length > 32 }
function openDetails(toast: CoreToast) {
  detail.value = toast.rawText ?? toast.text
}

function activate(toast: CoreToast): void {
  try {
    toast.action?.run()
  } finally {
    dismiss(toast.id)
  }
}
</script>

<template>
  <div
    class="core-toast-host"
    aria-live="polite"
  >
    <TransitionGroup name="core-toast">
      <div
        v-for="toast in toasts"
        :key="toast.id"
        :class="['core-toast', `core-toast--${toast.kind}`, { 'core-toast--with-details': hasDetails(toast) }]"
        :role="toast.kind === 'error' ? 'alert' : 'status'"
        aria-atomic="true"
      >
        <SundayStatusMark :kind="toast.kind" :size="21" />
        <button
          v-if="toast.action"
          type="button"
          class="core-toast__text core-toast__action"
          :title="toast.action.label"
          @click="activate(toast)"
        >{{ preview(toast) }}</button>
        <span v-else class="core-toast__text">{{ preview(toast) }}</span>
        <button v-if="hasDetails(toast)" type="button" class="core-toast__details"
          :aria-label="t('查看诊断详情')" @click="openDetails(toast)">{{ t('详情') }}</button>
        <ErrorFeedback v-if="toast.kind === 'error'" area="Application" :error="toast.rawText ?? toast.text" />
        <button
          type="button"
          class="core-toast__dismiss"
          :aria-label="t('关闭提示：{0}', { 0: preview(toast) })"
          @click="dismiss(toast.id)"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <line x1="18" y1="6" x2="6" y2="18" />
            <line x1="6" y1="6" x2="18" y2="18" />
          </svg>
        </button>
      </div>
    </TransitionGroup>
  </div>
  <CoreDiagnosticDetails :text="detail" @close="detail = null" />
</template>
