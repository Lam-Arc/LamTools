<script setup>
import { computed, ref } from 'vue'
import { Link, FileUp, X, Eye, EyeOff } from 'lucide-vue-next'
import { t } from '../../../../../../../ui/src/i18n/index.ts'

const props = defineProps({ session: { type: Object, required: true } })
const emit = defineEmits(['close'])
const url = ref(''), visible = ref(false), fileInput = ref(null), urlInput = ref(null)
const advanced = ref(false), content = ref(''), localError = ref(''), readingFile = ref(false)
const blocked = computed(() => !props.session.subscriptionJobReady || props.session.subscriptionJobRunning ||
  Boolean(props.session.subscriptionRequest) || Boolean(props.session.busy) || readingFile.value)
async function save(payload) {
  if (blocked.value) return
  localError.value = ''
  if (payload.subscription != null && !payload.subscription) return
  if (payload.content != null && !payload.content.trim()) return
  // Keep this private draft only in this mounted form, so a failed update can be
  // corrected or resubmitted. Never copy it into persisted page/job state.
  const accepted = await props.session.submitSubscription(payload)
  if (accepted && accepted.state !== 'failed') emit('close')
}
function saveLink() { return save({ subscription: url.value.trim() }) }
function submitByEnter(event) {
  if (event.isComposing) return
  event.preventDefault()
  void saveLink()
}
async function readFile(event) {
  const file = event.target.files?.[0]
  event.target.value = ''
  if (!file || blocked.value) return
  if (file.size > 2 * 1024 * 1024) {
    localError.value = t('配置文件不能超过 2 MB')
    return
  }
  let value
  readingFile.value = true
  try { value = await file.text() }
  catch { localError.value = t('无法读取配置文件，请重新选择。') }
  finally { readingFile.value = false }
  if (value?.trim()) {
    content.value = value
    await save({ content: value })
  } else if (value != null) localError.value = t('配置文件为空')
}
defineExpose({ focus: () => urlInput.value?.focus() })
</script>

<template>
  <section class="nx-panel nx-import" data-profile-import>
    <div class="nx-panel-heading">
      <h2><Link :size="17" />{{ t('添加订阅') }}</h2>
      <button class="btn nx-button btn--quiet nx-icon-button" type="button" :aria-label="t('收起订阅设置')" @click="$emit('close')"><X :size="16" /></button>
    </div>
    <form class="nx-inline-form" @submit.prevent="saveLink">
      <label class="nx-input-with-action">
        <input ref="urlInput" v-model="url" :type="visible ? 'text' : 'password'" class="nx-input" required placeholder="https://…" :aria-label="t('订阅链接')" autocomplete="off" @keydown.enter="submitByEnter" />
        <button class="btn nx-button btn--quiet nx-icon-button" type="button" :aria-label="t(visible ? '隐藏订阅链接' : '显示订阅链接')" @click="visible = !visible"><component :is="visible ? EyeOff : Eye" :size="16" /></button>
      </label>
      <button class="btn nx-button btn--primary" type="button" :disabled="blocked || !url.trim()" @click="saveLink">{{ t('保存订阅') }}</button>
    </form>
    <p v-if="localError" class="nx-help" role="alert">{{ localError }}</p>
    <div class="nx-import-options">
      <button class="btn nx-button btn--quiet" type="button" :disabled="blocked" @click="fileInput.click()"><FileUp :size="14" />{{ t('导入配置文件') }}</button>
      <button class="btn nx-button btn--quiet" type="button" :aria-expanded="advanced" @click="advanced = !advanced">{{ t(advanced ? '收起文本配置' : '粘贴配置文本') }}</button>
      <input ref="fileInput" type="file" accept=".yaml,.yml,.txt" hidden @change="readFile" />
    </div>
    <form v-if="advanced" class="nx-form" @submit.prevent="save({ content })">
      <textarea v-model="content" class="nx-input nx-code" rows="7" :aria-label="t('代理配置文本')" placeholder="Mihomo / Clash YAML" required />
      <button class="btn nx-button btn--secondary" type="button" :disabled="blocked || !content.trim()" @click="save({ content })">{{ t('保存配置') }}</button>
    </form>
  </section>
</template>
