<template>
  <article v-if="customPromptAvailable || customPromptError" class="setting-card" data-custom-system-prompt-card>
    <div class="subhead">
      <span class="muted subhead-title">{{ t("自定义系统提示词模式") }}</span>
      <div class="subhead-actions">
        <button class="btn btn--ghost" type="button" :disabled="customPromptLoading || customPromptSaving" @click="customPromptDraftGuard.requestReplace(() => void fetchCustomSystemPrompt())">{{ t("刷新") }}</button>
        <button data-custom-system-prompt-save class="btn btn--ghost" type="button" :disabled="!customPromptAvailable || customPromptLoading || customPromptSaving" @click="saveCustomSystemPrompt">{{ t("保存") }}</button>
      </div>
    </div>
    <SundaySwitch data-custom-system-prompt-enable v-model="customPromptEnabled"
      :disabled="!customPromptAvailable || customPromptLoading || customPromptSaving" :label="t('启用自定义系统提示词模式')">
      {{ t("启用自定义系统提示词模式") }}
    </SundaySwitch>
    <p class="hook-meta">{{ t("启用并保存后，从下一轮起替换通用系统提示词；必要的工具协议和上下文仍会保留。关闭后恢复默认，自定义文本不会删除。") }}</p>
    <textarea data-custom-system-prompt-text v-model="customPromptText" class="guide-editor" rows="10" spellcheck="false"
      :aria-label="t('自定义系统提示词')" :placeholder="t('在此填写自定义系统提示词（可留空）')"
      :disabled="!customPromptAvailable || customPromptLoading || customPromptSaving" />
    <p v-if="customPromptError" class="skill-error" role="alert">{{ customPromptError }}</p>
  </article>
</template>
<script setup lang="ts">
import { onMounted, ref } from 'vue'
import SundaySwitch from '@/components/SundaySwitch.vue'
import { useSettingsDraft } from '@/composables/useSettingsDraftGuard.ts'
import { t } from '@/i18n'
const props = defineProps<{ requestRpc?: (method: string, params?: Record<string, unknown>) => Promise<Record<string, unknown>> }>()
// Custom system prompt is an independent setting, not an AGENTS.md replacement.
const customPromptAvailable = ref(false)
const customPromptEnabled = ref(false)
const customPromptText = ref('')
const customPromptLoading = ref(false)
const customPromptSaving = ref(false)
const customPromptError = ref('')
const customPromptDraftGuard = useSettingsDraft({
  section: 'agents', label: () => t('自定义系统提示词模式'),
  read: () => ({ enabled: customPromptEnabled.value, text: customPromptText.value }),
  restore: value => {
    customPromptEnabled.value = value.enabled; customPromptText.value = value.text; customPromptError.value = ''
  }, save: saveCustomSystemPrompt, busy: customPromptSaving, error: customPromptError,
})
async function fetchCustomSystemPrompt() {
  if (!props.requestRpc) return
  customPromptLoading.value = true
  customPromptError.value = ''
  try {
    const value = await props.requestRpc('config.custom_system_prompt.get')
    if (typeof value.enabled !== 'boolean' || typeof value.text !== 'string') {
      // Some older Core implementations return an empty result for unknown operations.
      customPromptAvailable.value = false
      return
    }
    customPromptAvailable.value = true
    customPromptEnabled.value = value.enabled
    customPromptText.value = value.text
    customPromptDraftGuard.accept()
  } catch (e) {
    const message = e instanceof Error ? e.message : String(e)
    const lower = message.toLowerCase()
    if (lower.includes('unsupported method') || lower.includes('method not found') || lower.includes('unsupported operation')) {
      customPromptAvailable.value = false
    } else customPromptError.value = message
  } finally { customPromptLoading.value = false }
}
async function saveCustomSystemPrompt() {
  if (!customPromptAvailable.value || !props.requestRpc || customPromptSaving.value) return false
  const value = { enabled: customPromptEnabled.value, text: customPromptText.value }
  customPromptSaving.value = true
  customPromptError.value = ''
  try {
    const saved = await props.requestRpc('config.custom_system_prompt.set', value)
    if (typeof saved.enabled !== 'boolean' || typeof saved.text !== 'string') throw new Error(t('保存失败，请重试。'))
    customPromptEnabled.value = saved.enabled
    customPromptText.value = saved.text
    customPromptDraftGuard.accept()
    return true
  } catch (e) {
    customPromptError.value = e instanceof Error ? e.message : String(e)
    return false
  } finally { customPromptSaving.value = false }
}
onMounted(() => { void fetchCustomSystemPrompt() })
</script>
<style scoped>
.guide-editor {
  width: 100%;
  min-height: 320px;
  margin-top: 10px;
  border: 1px solid color-mix(in srgb, var(--theme-composer-text) 12%, transparent);
  border-radius: var(--radius-sm);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: color-mix(in srgb, var(--theme-composer-background) 70%, transparent);
  color: var(--theme-composer-text);
  caret-color: var(--theme-composer-text);
  padding: 9px;
  font-family: var(--font-mono);
  font-size: 13px;
  resize: vertical;
}
.subhead-actions {
  display: flex;
  gap: 6px;
}
.subhead-title {
  display: flex;
  flex-direction: column;
  gap: 1px;
}
.hook-meta {
  margin-top: 10px;
  font-size: 12px;
  color: var(--muted);
  line-height: 1.5;
}
.skill-error {
  margin: 8px 0 0;
  color: var(--red);
  font-size: 12px;
  line-height: 1.35;
}
</style>
