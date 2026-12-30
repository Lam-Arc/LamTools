<template>
  <section class="settings-panel">
    <header class="settings-title">
      <h1>{{ t("生图") }}</h1>
      <p>{{ t("启用后 generate_image 工具才会上传工具集；未启用时调用会被拦截。") }}</p>
    </header>

    <p v-if="error" class="skill-error" role="alert"><SundayStatus kind="error">{{ error }}</SundayStatus></p>

    <article class="setting-card agent-toggle">
      <div class="agent-toggle-row">
        <div>
          <h3>{{ t("启用 generate_image 工具") }}</h3>
          <p>{{ t("关闭后工具从工具集移除；启用但 API 地址为空时，调用返回“未配置生图 API”。") }}</p>
        </div>
        <button
          class="btn btn--ghost toggle-btn"
          :class="{ 'is-on': form.enabled }"
          type="button"
          :aria-label="t('启用或关闭生图工具')"
          :title="form.enabled ? t('已开启') : t('已关闭')"
          @click="toggleEnabled"
        >
          <ToggleRight v-if="form.enabled" :size="16" :stroke-width="1.8" aria-hidden="true" />
          <ToggleLeft v-else :size="16" :stroke-width="1.8" aria-hidden="true" />
        </button>
      </div>
    </article>

    <article class="setting-card">
      <div class="subhead">
        <span class="muted subhead-title">{{ t("API 配置") }}</span>
        <div class="subhead-actions">
          <button class="btn btn--ghost" type="button" :disabled="loading" @click="fetchConfig">{{ t("刷新") }}</button>
          <button class="btn btn--ghost" type="button" :disabled="loading || saving" @click="saveConfig">{{ t("保存") }}</button>
        </div>
      </div>

      <label class="field">
        <span>{{ t("API 地址") }}<em>{{ t("必填") }}</em></span>
        <input
          v-model="form.api_url"
          type="url"
          spellcheck="false"
          placeholder="https://api.example.com/v1"
          :disabled="loading || saving"
        />
      </label>

      <label class="field">
        <span>API Key</span>
        <input
          v-model="form.api_key"
          type="password"
          spellcheck="false"
          :placeholder="hasApiKey ? t('已配置（留空保持原密钥）') : 'sk-...'"
          autocomplete="off"
          :disabled="loading || saving"
        />
      </label>

      <label class="field">
        <span>{{ t("模型") }}</span>
        <input
          v-model="form.model"
          type="text"
          spellcheck="false"
          :placeholder="t('如 gpt-image-1 / flux 等，留空使用服务端默认')"
          :disabled="loading || saving"
        />
      </label>

      <p v-if="saved" class="hook-meta" role="status"><SundayStatusMark kind="success" :size="15" />{{ t("已保存") }}</p>
    </article>
  </section>
</template>

<script setup lang="ts">
import SundayStatusMark from '@/components/SundayStatusMark.vue'
import SundayStatus from '@/components/SundayStatus.vue'
import { t } from '@/i18n/index.ts'

import { onMounted, reactive, ref } from 'vue'
import { ToggleLeft, ToggleRight  } from 'lucide-vue-next'

const props = defineProps<{
  requestRpc: (method: string, params?: Record<string, unknown>) => Promise<Record<string, unknown>>
}>()

const NAMESPACE = 'core.imagegen'

const form = reactive({
  enabled: false,
  api_url: '',
  api_key: '',
  model: '',
})
const hasApiKey = ref(false)
const loading = ref(true)
const saving = ref(false)
const saved = ref(false)
const error = ref('')

async function fetchConfig() {
  loading.value = true
  error.value = ''
  try {
    const result = await props.requestRpc('settings.get', { namespace: NAMESPACE })
    const value = result.value as Record<string, unknown> | undefined
    form.enabled = value ? !!value.enabled : false
    form.api_url = value ? String(value.api_url || '') : ''
    // The backend returns a masked key + has_api_key flag — never echo the
    // real key into the DOM (audit 17 S3).
    form.api_key = ''
    hasApiKey.value = value ? !!value.has_api_key : false
    form.model = value ? String(value.model || '') : ''
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e)
  } finally {
    loading.value = false
  }
}

async function toggleEnabled() {
  const next = !form.enabled
  form.enabled = next
  saved.value = false
  try {
    await props.requestRpc('settings.update', {
      namespace: NAMESPACE,
      value: { enabled: next },
    })
    saved.value = true
  } catch (e) {
    form.enabled = !next
    error.value = e instanceof Error ? e.message : String(e)
  }
}

async function saveConfig() {
  saving.value = true
  error.value = ''
  saved.value = false
  try {
    const payload: Record<string, unknown> = {
      enabled: form.enabled,
      api_url: form.api_url.trim(),
      model: form.model.trim(),
    }
    // Empty key field keeps the stored key (backend contract); only a
    // non-empty value replaces it (audit 17 S3).
    const key = form.api_key.trim()
    if (key) payload.api_key = key
    await props.requestRpc('settings.update', {
      namespace: NAMESPACE,
      value: payload,
    })
    form.api_key = ''
    saved.value = true
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e)
  } finally {
    saving.value = false
  }
}

onMounted(fetchConfig)
</script>

<style scoped>
.agent-toggle {
  padding: 12px 14px;
}

.agent-toggle-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 14px;
  align-items: center;
}

.agent-toggle h3 {
  margin: 0 0 4px;
  font-size: 14px;
}

.agent-toggle p {
  margin: 0;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.5;
}

.btn--ghost.is-on {
  color: var(--green);
}

.skill-error {
  margin: 0;
  padding: 9px 12px;
  border-radius: var(--radius);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  border: 1px solid color-mix(in srgb, var(--red) 22%, transparent);
  background: color-mix(in srgb, var(--red) 10%, transparent);
  color: color-mix(in srgb, var(--red) 64%, var(--settings-main-text, #fff));
  font-size: 13px;
}

.field {
  display: grid;
  gap: 5px;
  margin-bottom: 13px;
}

.field > span {
  font-size: 12px;
  font-weight: 600;
}

.field em {
  color: var(--red, #e5484d);
  font-style: normal;
  font-weight: 400;
}

.field input {
  width: 100%;
  padding: 7px 10px;
  border-radius: var(--radius-sm, 8px);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  border: 1px solid color-mix(in srgb, var(--theme-composer-text) 12%, transparent);
  background: color-mix(in srgb, var(--theme-composer-background) 70%, transparent);
  color: var(--theme-composer-text);
  caret-color: var(--theme-composer-text);
  font-size: 13px;
}

.hook-meta {
  margin: 0;
  font-size: 12px;
  color: var(--green);
}
</style>
