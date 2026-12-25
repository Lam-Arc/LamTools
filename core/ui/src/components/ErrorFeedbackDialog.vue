<script setup lang="ts">
import { ref, useId, watch } from 'vue'
import SundayAppDialog from '@/components/SundayAppDialog.vue'
import { copyText } from '@/helpers/clipboard'
import { openExternalUrl } from '@/helpers/openUrl'
import { t } from '@/i18n'
import { feedbackUrl } from '@/helpers/errorFeedback'

const props = defineProps<{ report: string | null }>()
const emit = defineEmits<{ close: [] }>()
const busy = ref(false)
const draft = ref('')
const notice = ref('')
const draftId = useId()
const content = ref<HTMLElement>()
let revision = 0
watch(() => props.report, report => {
  revision++
  busy.value = false
  draft.value = report ?? ''
  notice.value = ''
}, { immediate: true })
async function copy(openPage: boolean) {
  if (busy.value || !draft.value.trim()) return
  const current = revision
  const stillCurrent = () => revision === current && props.report !== null
  busy.value = true
  notice.value = ''
  try {
    await copyText(draft.value, stillCurrent, content.value)
    if (!stillCurrent()) return
    if (!openPage) {
      notice.value = t('已复制反馈草稿。')
      return
    }
    // The issue is public. Never attach diagnostics to the URL or submit it here.
    let opened = false
    try { opened = await openExternalUrl(feedbackUrl) } catch { /* keep the draft */ }
    if (stillCurrent()) notice.value = opened
      ? t('已复制。请在 GitHub 粘贴并提交反馈。')
      : t('已复制，但未能打开反馈页。请手动打开链接。')
  } catch {
    if (stillCurrent()) notice.value = t('复制失败，请手动选中草稿复制。')
  } finally { if (stillCurrent()) busy.value = false }
}
</script>

<template>
  <SundayAppDialog :open="report !== null" :title="t('反馈问题')" mode="notice" respect-viewport-insets :busy="busy"
    :confirm-label="t('关闭')" @cancel="emit('close')" @confirm="emit('close')">
    <template #content>
      <div ref="content" class="error-feedback-body">
        <p>{{ t('以下是可编辑的报错草稿。GitHub 反馈为公开内容，请检查是否包含隐私信息。不会自动提交。') }}</p>
        <label :for="draftId">{{ t('反馈草稿') }}</label>
        <textarea :id="draftId" v-model="draft" rows="8" :disabled="busy" spellcheck="false" />
        <a :href="feedbackUrl" @click.prevent="openExternalUrl(feedbackUrl)">github.com/Lam-Arc/LamTools/issues</a>
        <p v-if="notice" role="status" class="error-feedback-notice">{{ notice }}</p>
      </div>
    </template>
    <template #actions>
      <button type="button" data-feedback-copy :disabled="busy || !draft.trim()" @click="copy(false)">{{ t('仅复制') }}</button>
      <button type="button" data-feedback-open class="feedback-open" :disabled="busy || !draft.trim()" @click="copy(true)">{{ t('复制并打开反馈页') }}</button>
    </template>
  </SundayAppDialog>
</template>
<style scoped>
.error-feedback-body { display: grid; min-width: 0; gap: var(--space-2, 8px); font-size: 13px; line-height: 1.5; }
.error-feedback-body p { margin: 0; color: color-mix(in srgb, currentColor 76%, transparent); overflow-wrap: anywhere; }
.error-feedback-body label { font-weight: 600; }
.error-feedback-body textarea {
  display: block; box-sizing: border-box; width: 100%; min-height: 120px; max-height: min(45dvh, 280px);
  resize: vertical; padding: 12px; color: inherit; background: color-mix(in srgb, currentColor 5%, transparent);
  border: 1px solid color-mix(in srgb, currentColor 14%, transparent); border-radius: 12px;
  corner-shape: var(--sunday-g2-corner, superellipse(2)); font: inherit; overflow-wrap: anywhere;
}
.error-feedback-body textarea:focus-visible { outline: 2px solid currentColor; outline-offset: 2px; }
.error-feedback-body a { color: inherit; font-size: 11px; overflow-wrap: anywhere; }
.error-feedback-notice { font-size: 12px; }

.feedback-open { color: var(--theme-control-text, #fff) !important; background: var(--theme-control-solid, #222) !important; }
:deep(.sunday-app-dialog__accept) { color: inherit; background: color-mix(in srgb, currentColor 8%, transparent); }
</style>
