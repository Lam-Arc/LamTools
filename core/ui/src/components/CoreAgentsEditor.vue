<template>
  <form class="core-agents-editor" :aria-busy="loading" @keydown.esc.prevent="!loading && emit('close')" @submit.prevent="save">
    <div class="core-agents-editor-head">
      <strong>AGENTS.md</strong>
      <button type="button" class="icon-btn" data-agents-close :disabled="loading" :title="t('关闭')" :aria-label="t('关闭')" @click="emit('close')">
        <X :size="13" :stroke-width="1.8" aria-hidden="true" />
      </button>
    </div>
    <textarea
      v-model="draft"
      data-agents-content
      :aria-label="t('AGENTS.md 内容')"
      spellcheck="false"
      :disabled="loading"
    />
    <p v-if="error" class="core-agents-error" role="alert">{{ error }}</p>
    <div class="core-agents-actions">
      <!-- user:“统一与去重：建立统一的 Design Tokens 和可复用组件体系”+(保存和取消使用共享按钮，保留紧凑尺寸与主题材质)。 -->
      <button type="button" class="btn btn--ghost btn--sm" :disabled="loading" @click="emit('close')">{{ t("取消") }}</button>
      <button type="submit" class="btn btn--primary btn--material btn--sm" data-agents-save :disabled="loading">{{ loading ? t("保存中") : t("保存") }}</button>
    </div>
  </form>
</template>

<script setup lang="ts">
import { t } from '@/i18n/index.ts'

import { ref, watch } from 'vue'
import { X } from 'lucide-vue-next'

const props = withDefaults(defineProps<{
  content: string
  loading?: boolean
  error?: string
}>(), {
  loading: false,
  error: '',
})

const emit = defineEmits<{
  save: [content: string]
  close: []
}>()

const draft = ref(props.content)

watch(() => props.content, (content) => {
  draft.value = content
})

function save() {
  if (!props.loading) emit('save', draft.value)
}
</script>

<style scoped>
.core-agents-editor {
  display: grid;
  gap: 8px;
  margin-top: 10px;
  padding: 10px;
  color: var(--theme-main-text, currentColor);
  border-top: 1px solid color-mix(in srgb, var(--theme-main-text, currentColor) 14%, transparent);
}

.core-agents-editor-head,
.core-agents-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.icon-btn {
  width: 28px;
  height: 28px;
  background: color-mix(in srgb, var(--theme-main-text, currentColor) 8%, transparent);
  color: var(--theme-main-text, currentColor);
  font-size: 18px;
  line-height: 1;
  border: 0;
  border-radius: var(--radius-sm);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  cursor: pointer;
}

.core-agents-actions {
  justify-content: flex-end;
}
/* user:“通过参数、变体和组合保留必要差异”+(取消按钮保留原有细边框)。 */
.core-agents-actions .btn--ghost { border-color: color-mix(in srgb, var(--theme-main-text, var(--text)) 14%, transparent); }

.core-agents-editor textarea {
  box-sizing: border-box;
  width: 100%;
  min-height: 180px;
  resize: vertical;
  border: 1px solid color-mix(in srgb, var(--theme-composer-text) 12%, transparent);
  border-radius: var(--radius-sm);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: color-mix(in srgb, var(--theme-composer-background) 70%, transparent);
  color: var(--theme-composer-text);
  caret-color: var(--theme-composer-text);
  font-family: var(--font-mono);
  font-size: 12px;
  line-height: 1.5;
  padding: 8px;
}

.core-agents-error {
  margin: 0;
  color: var(--red);
  font-size: 12px;
}
</style>
