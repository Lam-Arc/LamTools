<script setup lang="ts">
import { ref } from 'vue'
import SundayStatusMark, { type SundayStatusKind } from '@/components/SundayStatusMark.vue'
import SundayStatus from '@/components/SundayStatus.vue'
import RemoteConnectionProgress from '@/components/RemoteConnectionProgress.vue'

// 说明：(展示实际标记、小提示与可重试的连接状态卡；不接触真实会话)。
const samples: Array<[SundayStatusKind,string]> = [
  ['loading', '运行中'], ['paused', '暂停中'], ['success', '已完成'],
]
const failed = ref(true)
</script>

<template>
  <section data-state-samples class="status-samples">
    <div class="status-samples__marks">
      <div v-for="[kind, label] in samples" :key="kind">
        <SundayStatusMark :kind="kind" :size="76"/>
        <span>{{ label }}</span>
      </div>
    </div>
    <div class="status-samples__contexts">
      <RemoteConnectionProgress :failed="failed" retry
        :title="failed ? '未能连接电脑' : '正在连接电脑'"
        :detail="failed ? '未能准备这台电脑的连接，请重试。' : '书房电脑'"
        @retry="failed = false" @cancel="failed = !failed" />
      <div class="status-samples__list">
        <SundayStatus kind="notice">等待设备回应</SundayStatus>
        <SundayStatus kind="empty">没有匹配的文件</SundayStatus>
        <SundayStatus kind="success">已保存到手机</SundayStatus>
        <SundayStatus kind="error">发送失败</SundayStatus>
      </div>
    </div>
  </section>
</template>

<style scoped>
.status-samples { width: 100%; container-type: inline-size; color: var(--theme-main-text); }
.status-samples__marks { display:grid; grid-template-columns: repeat(3,minmax(0,1fr)); padding-block: 24px 32px; }
.status-samples__marks > div { display:grid; justify-items:center; gap:17px; font-size:14px; }
.status-samples__contexts {
  display: grid;
  grid-template-columns: 1fr 1fr;
  align-items: center;
  justify-items: center;
  gap: 24px;
  padding-block: 36px 24px;
  border-top: 1px solid color-mix(in srgb,currentColor 10%,transparent);
}
.status-samples__list { display:grid; gap:20px; font-size:14px; }
@container (width < 584px) {
  .status-samples__contexts { grid-template-columns: 1fr; padding-top: 24px; gap:32px; }
  .status-samples__list { width: min(100%,280px); }
  .status-samples__marks > div { font-size:12px; }
  .status-samples__marks svg { width: 46px; height: 52.9px; }
}
</style>
