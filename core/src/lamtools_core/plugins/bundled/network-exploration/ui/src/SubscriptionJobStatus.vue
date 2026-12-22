<script setup>
import { computed } from 'vue'
import { t } from '../../../../../../../ui/src/i18n/index.ts'
import { bytes } from './session.mjs'

const props = defineProps({ session: { type: Object, required: true } })
const emit = defineEmits(['edit'])
const job = computed(() => props.session.subscriptionJob)
const stageLabels = {
  select_route: '正在选择线路',
  connecting: '正在连接订阅服务器',
  receiving: '正在接收订阅',
  validating: '正在检查配置',
  saving: '正在保存订阅',
  starting: '正在启动代理',
  done: '正在确认结果',
}
const received = computed(() => Math.max(0, Number(job.value?.received_bytes) || 0))
const total = computed(() => Number(job.value?.total_bytes) > 0 ? Number(job.value.total_bytes) : null)
const showByteProgress = computed(() => job.value?.stage === 'receiving')
const percent = computed(() => total.value ? Math.min(100, Math.floor(received.value * 100 / total.value)) : null)
const canCancel = computed(() => job.value?.can_cancel ??
  ['select_route', 'connecting', 'receiving', 'validating'].includes(job.value?.stage))
const title = computed(() => {
  if (!job.value) return t(props.session.subscriptionRequest ? '正在提交订阅任务' : '订阅状态暂不可用')
  if (job.value.state === 'running') return t(stageLabels[job.value.stage] || '正在处理订阅')
  if (job.value.state === 'failed') return t(job.value.saved ? '订阅已保存，代理启动失败' : '订阅未更新')
  if (job.value.state === 'cancelled') return t('订阅任务已取消')
  return t(job.value.running ? '订阅已更新，代理已启动' : '订阅已保存')
})
</script>

<template>
  <section v-if="job || session.subscriptionRequest || session.subscriptionJobError" class="nx-sub-job" aria-label="订阅任务" :data-subscription-job="job?.state || 'submitting'" :data-job-stage="job?.stage">
    <div class="nx-sub-job__head">
      <strong role="status">{{ title }}</strong>
      <div class="nx-sub-job__actions">
        <button v-if="job?.state === 'running' && canCancel" type="button" class="btn btn--ghost" :disabled="Boolean(session.subscriptionRequest)" @click="session.cancelSubscriptionJob(job.id)">{{ t('取消任务') }}</button>
        <button v-else-if="job?.state === 'failed' && job.can_retry" type="button" class="btn btn--secondary" :disabled="Boolean(session.subscriptionRequest)" @click="session.retrySubscriptionJob(job.id)">{{ t('重试') }}</button>
        <button v-else-if="job?.state === 'failed'" type="button" class="btn btn--ghost" @click="emit('edit')">{{ t('检查订阅地址') }}</button>
      </div>
    </div>
    <template v-if="job?.state === 'running'">
      <div v-if="showByteProgress" class="nx-sub-job__bytes">
        <progress class="nx-sub-progress" :value="total ? Math.min(received, total) : undefined" :max="total || 1" :aria-label="t('订阅下载进度')" />
        <span v-if="total" data-subscription-bytes>{{ bytes(received) }} / {{ bytes(total) }} · {{ percent }}%</span>
        <span v-else data-subscription-bytes>{{ t('已接收 {size}，总量未知', { size: bytes(received) }) }}</span>
      </div>
      <p class="nx-sub-job__detail">{{ t('可离开此页，任务会在后台继续。') }}</p>
    </template>
    <p v-else-if="job?.state === 'failed'" class="nx-sub-job__detail" role="alert">{{ job.error?.message || t('操作未完成，请检查后重试。') }}</p>
    <p v-if="session.subscriptionJobError" class="nx-sub-job__detail" role="alert">
      {{ t(session.subscriptionJobError) }}
      <button type="button" class="btn btn--ghost" @click="session.refreshSubscriptionJob()">{{ t('重新读取') }}</button>
    </p>
  </section>
</template>
