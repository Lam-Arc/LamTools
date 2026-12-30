<script setup lang="ts">
import { ref } from 'vue'
import TrayPanel from '@/tray/TrayPanel.vue'
import type { TrayServices } from '@/tray/bridge'
import { emptyTrayData, type TrayData } from '@/tray/model'

const result = ref('')
const data: TrayData = {
  ...emptyTrayData,
  theme: new URL(location.href).searchParams.get('tray-theme') === 'dark' ? 'dark' : 'light',
  realtime: 'idle',
  sessions: [{ id: 'test-a', title: '代码审查' }, { id: 'test-b', title: '界面优化' }],
  proxy: { running: true, node: '日本·东京', group: 'Fixture', nodes: [
    { name: '日本·东京', selected: true, delay: 32 },
    { name: '新加坡', selected: false, delay: 48 },
    { name: '中国香港', selected: false, delay: 41 },
  ] },
  downloads: [
    { gid: 'test-stt', name: '语音识别模块', percent: 68, status: 'active' },
    { gid: 'test-tts', name: '语音播报模块', percent: 24, status: 'active' },
  ],
}
const services: TrayServices = {
  async request(_section, action) {
    const proxy = data.proxy!
    if (action?.type === 'realtime') data.realtime = data.realtime === 'idle' ? 'active' : 'idle'
    if (action?.type === 'proxy') proxy.running = action.enabled
    if (action?.type === 'node') {
      proxy.node = action.name
      proxy.nodes.forEach(node => { node.selected = node.name === action.name })
    }
    if (action?.type === 'download') {
      const job = data.downloads?.find(job => job.gid === action.gid)
      if (job) job.status = action.action === 'pause' ? 'paused' : 'active'
    }
    if (action?.type === 'session') result.value = action.id
    if (action && ['settings','all-sessions','manage-proxy','manage-downloads'].includes(action.type)) result.value = action.type
    return { data: structuredClone(data) }
  },
  async layout(row) { return { primaryX: 10, primaryY: 10, primaryWidth: 224, secondaryX: 236, secondaryY: Math.max(10, (row ?? 0) + 8), secondaryWidth: 178, maxHeight: 310, side: 'right' } },
  async onVisibility() { return () => undefined },
  async painted() { return data.theme },
  async close() { result.value = '关闭' },
  async reveal() { result.value = '打开' },
  async quit() { result.value = '退出' },
}
</script>
<template><div><TrayPanel :services="services" /><span v-if="result">示例操作：{{ result }}</span></div></template>
