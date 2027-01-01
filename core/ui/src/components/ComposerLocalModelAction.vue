<template>
  <div class="composer-local-action" data-composer-local-action>
    <span role="status" class="composer-local-action__status" :class="{ 'is-switch': switchDescription }" :title="label">{{ label }}</span>
    <button v-if="action" type="button" class="composer-local-action__button" :disabled="pending" data-composer-local-start @click="start">{{ action === 'switch_saved' ? t('切换并启动') : t('启动') }}</button>
    <button v-if="needsManagement" type="button" class="composer-local-action__button" data-composer-local-manage @click="emit('manage')">{{ t('本地模型') }} ›</button>
  </div>
</template>
<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { t } from '@/i18n/index.ts'
import { splitNative } from '@/split/native'
import type { LibraryRecord } from '@/components/DesktopLocalAcquisition.vue'
const props = defineProps<{ reference: string }>()
const emit = defineEmits<{ manage: [] }>()
type State = { library: LibraryRecord[]; activeRef?: string | null; loadingRef?: string | null; busy: boolean }
const state = ref<State>()
const error = ref('')
const pending = ref(false)
let generation = 0
let requestedStart = false
let timer: ReturnType<typeof setTimeout> | undefined
const record = computed(() => state.value?.library.find(row => row.ref === props.reference))
const blocked = computed(() => !record.value?.configured || record.value.runtimeState === 'missing' || record.value.migration?.state === 'moving' || ['downloading','interrupted','error'].includes(record.value.acquisition || ''))
const action = computed(() => !state.value || state.value.busy || state.value.activeRef === props.reference || state.value.loadingRef === props.reference || blocked.value || error.value ? null : state.value.activeRef ? 'switch_saved' : 'start_saved')
// user: “切换并启动是什么” (show the current model that will stop and the selected model that will start before the user clicks).
const switchDescription = computed(() => {
  if (action.value !== 'switch_saved' || pending.value) return ''
  const active = state.value?.library.find(row => row.ref === state.value?.activeRef)
  return t('会停止 {active}，再启动 {target}', {
    active: active?.name?.trim() || t('当前模型'),
    target: record.value?.name?.trim() || t('所选模型'),
  })
})
const needsManagement = computed(() => Boolean(error.value || state.value && !state.value.busy && blocked.value))
const label = computed(() => error.value || switchDescription.value || (!state.value ? t('正在检查本地模型…') : state.value.loadingRef === props.reference || pending.value ? t('正在启动…') : state.value.activeRef === props.reference ? t('运行中') : state.value.busy ? t('本地模型正在处理') : blocked.value ? t('需要配置或修复') : t('未启动')))
async function refresh(token: number) {
  clearTimeout(timer)
  try {
    const result = await splitNative<State>('native_local_models', {action:'library_status'})
    if (token !== generation) return
    if (!Array.isArray(result.library)) throw new Error(t('未能读取本地模型状态'))
    state.value = result
    if (requestedStart && !result.busy && result.loadingRef !== props.reference) {
      requestedStart = false
      if (result.activeRef !== props.reference) {
        const status = await splitNative<{error?: string}>('native_local_models', {action:'status'})
        if (token === generation) error.value = status.error || t('模型未能启动，请在本地模型中查看详情')
      }
    }
  } catch (cause) {
    if (token === generation) error.value = cause instanceof Error ? cause.message : String(cause)
  } finally {
    if (token === generation) timer = setTimeout(() => void refresh(token), state.value?.busy || pending.value ? 1000 : 4000)
  }
}
async function start() {
  const operation = action.value
  if (!operation || pending.value) return
  const token = ++generation
  const reference = props.reference
  pending.value = true
  error.value = ''
  clearTimeout(timer)
  timer = undefined
  try {
    const result = await splitNative<{error?: string}>('native_local_models', {action: operation, reference})
    if (token !== generation) return
    if (result?.error) error.value = result.error
    else requestedStart = true
    await refresh(token)
  } catch (cause) {
    if (token === generation) error.value = cause instanceof Error ? cause.message : String(cause)
  } finally {
    if (token === generation) { pending.value = false; if (!timer) timer = setTimeout(() => void refresh(token), 1000) }
  }
}
// user:在会话内的模型选择页面，如果选到本地部署的模型，可以直接就地启动吗？
// Only a deliberate start click invokes the runtime. Closing the menu stops status polling, not the runtime.
watch(() => props.reference, () => { generation++; requestedStart = false; state.value = undefined; error.value = ''; pending.value = false; void refresh(generation) }, {immediate:true})
onBeforeUnmount(() => { generation++; clearTimeout(timer) })
</script>
<style scoped>
.composer-local-action { display:flex; align-items:center; gap:8px; min-width:0; width:100%; padding:4px 0; }
.composer-local-action__status { flex:1; min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; color:var(--text-muted); font-size:12px; }
.composer-local-action__status.is-switch { white-space:normal; overflow-wrap:anywhere; line-height:1.4; display:-webkit-box; -webkit-box-orient:vertical; -webkit-line-clamp:3; }
.composer-local-action__button { flex:none; min-height:30px; padding:0 12px; border:0; border-radius:var(--radius-pill, 999px); corner-shape:var(--sunday-g2-corner, superellipse(2)); background:color-mix(in srgb,currentColor 8%,transparent); color:var(--text); font-size:12px; cursor:pointer; }
.composer-local-action__button:disabled { opacity:.5; cursor:default; }
</style>
