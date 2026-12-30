<script setup lang="ts">
import { computed } from 'vue'
import { ArrowDownToLine, ArrowRight, Check, CircleAlert, Pause } from 'lucide-vue-next'
import { t } from '@/i18n/index'
import type { DownloadReceipt } from '@/transfer/downloadHandoff'
const props = defineProps<{ task: DownloadReceipt; canOpen?: boolean }>()
const emit = defineEmits<{ open: [gid: string] }>()
const label = computed(() => ({
  active: t('正在下载'), paused: t('下载已暂停'), recoverable: t('可继续下载'),
  complete: t('下载完成'), error: t('下载失败'), removed: t('下载已取消'),
} as Record<string, string>)[props.task.status || ''] || t('已加入下载'))
const icon = computed(() => props.task.status === 'error' ? CircleAlert :
  props.task.status === 'active' ? ArrowDownToLine : props.task.status === 'paused' ? Pause : Check)
</script>

<template>
  <div class="download-join" data-download-join :data-gid="task.gid" :data-state="task.status">
    <span class="download-join__icon" aria-hidden="true"><component :is="icon" :size="16" /></span>
    <div class="download-join__copy">
      <strong role="status">{{ label }}</strong>
      <span v-if="task.filename" class="download-join__name" :title="task.filename">{{ task.filename }}</span>
    </div>
    <button v-if="canOpen" class="btn btn--secondary download-join__action" type="button" @click="emit('open', task.gid)">
      {{ t('查看下载') }}<ArrowRight :size="14" aria-hidden="true" />
    </button>
  </div>
</template>
