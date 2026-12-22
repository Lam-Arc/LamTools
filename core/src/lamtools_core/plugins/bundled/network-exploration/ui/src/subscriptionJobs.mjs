// This is a view of one backend job, not the owner of the transfer. Closing
// the iframe only stops observations; the next entry reads the backend again.
import { computed, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'

export function useSubscriptionJobs(context, rpc, onSettled, enabled) {
  const job = shallowRef(null), jobError = ref(''), jobReady = ref(false), request = ref('')
  const jobRunning = computed(() => job.value?.state === 'running')
  let timer, stopVisibility, disposed = false, generation = 0, readInFlight = false, readAgain = false
  const visible = () => enabled && !disposed && !context.signal?.aborted && context.visible !== false
  function schedule(delay) {
    clearTimeout(timer)
    if (visible()) timer = setTimeout(() => void refreshJob(), delay ?? (jobRunning.value ? 650 : 5000))
  }
  function accept(result) {
    if (!result || !Object.hasOwn(result, 'job')) throw new Error('没有收到订阅任务状态')
    const old = job.value
    const next = result.job
    job.value = next
    jobError.value = ''
    jobReady.value = true
    if (next && next.state !== 'running' && (next.id !== old?.id || next.state !== old?.state)) {
      void onSettled()
    }
  }
  async function refreshJob() {
    if (!visible()) return
    if (readInFlight || request.value) {
      readAgain = true
      return
    }
    clearTimeout(timer)
    readInFlight = true
    const token = generation
    try {
      const value = await rpc('proxy.subscription_job', { action: 'status' })
      if (!disposed && token === generation) accept(value)
    } catch {
      if (!disposed && token === generation) {
        // Keep the last reported job. A failed poll is not a failed import.
        jobError.value = '暂时无法读取订阅任务'
      }
    } finally {
      readInFlight = false
      const again = readAgain
      readAgain = false
      schedule(again ? 0 : undefined)
    }
  }
  async function mutate(action, method, payload, guard) {
    if (disposed || request.value || guard) return null
    const token = ++generation
    request.value = action
    jobError.value = ''
    try {
      const value = await rpc(method, payload)
      if (disposed || token !== generation) return null
      if (value?.cancelled) { schedule(0); return null }
      accept(value)
      return value.job
    } catch {
      if (!disposed && token === generation) jobError.value = '没有收到订阅操作回执，正在重新读取状态'
      return null
    } finally {
      if (!disposed && token === generation) {
        request.value = ''
        schedule(0)
      }
    }
  }
  onMounted(() => {
    if (!enabled) return
    void refreshJob()
    stopVisibility = context.onVisibilityChange?.(() => {
      if (visible()) void refreshJob()
      else clearTimeout(timer)
    })
  })
  onBeforeUnmount(() => {
    disposed = true
    ++generation
    clearTimeout(timer)
    stopVisibility?.()
  })
  return {
    subscriptionJob: job, subscriptionJobError: jobError, subscriptionJobReady: jobReady,
    subscriptionJobRunning: jobRunning, subscriptionRequest: request,
    refreshSubscriptionJob: refreshJob,
    submitSubscription: (payload) => mutate('submit', 'proxy.config', payload, jobRunning.value),
    activateSubscription: (id) => mutate('submit', 'proxy.subscriptions', { action: 'activate', id }, jobRunning.value),
    retrySubscriptionJob: (id) => mutate('retry', 'proxy.subscription_job', { action: 'retry', id }, job.value?.id !== id || !job.value.can_retry),
    cancelSubscriptionJob: (id) => mutate('cancel', 'proxy.subscription_job', { action: 'cancel', id }, job.value?.id !== id || !jobRunning.value),
  }
}
