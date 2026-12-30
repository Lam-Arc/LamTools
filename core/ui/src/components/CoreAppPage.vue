<script setup lang="ts">
import SundayStatusMark from '@/components/SundayStatusMark.vue'
import { computed, defineAsyncComponent, ref, type Component } from 'vue'

import CoreConfirmDialog from './CoreConfirmDialog.vue'
import { usePageDraftNavigation } from '@/composables/usePageDraftNavigation'
import '@/styles/app-page.css'
const pages: Record<string, Component> = {
  library: defineAsyncComponent(() => import('./LibraryHomeView.vue')),
  // user:“实现，先读现在的模型配置与管理的代码，尽可能复用，如果代码与需求不匹配，咋考虑新增功能”
  // +(调用台与资料库、设置并列，是一个独立整版页面，不是塞进设置里的一小块。)
  direct: defineAsyncComponent(() => import('./DirectCallView.vue')),
  settings: defineAsyncComponent(() => import('./CoreSettings.vue')),
  arrange: defineAsyncComponent(() => import('./CoreArrangeManager.vue')),
  search: defineAsyncComponent(() => import('./SearchShell.vue')),
  plugins: defineAsyncComponent(() => import('./PluginsShell.vue')),
  account: defineAsyncComponent(() => import('./AccountShell.vue')),
  project: defineAsyncComponent(() => import('./CoreProjectSettings.vue')),
  // user:“希望sunday能够实现远程控制的功能”+(与其他桌面应用共用 Browser 标签)。
  'remote-desktop': defineAsyncComponent(() => import('./RemoteDesktopView.vue')),
}
const props = defineProps<{ page: string; bindings: Record<string, Record<string, any>>; auxiliary?: boolean; browserTab?: boolean }>()
const emit = defineEmits<{ close: [] }>()
const instance = ref<{ requestNavigation?: (proceed: () => void) => void; handleBack?: () => boolean; requestSection?: (id: string) => void; hasUnsavedChanges?: () => boolean; savePendingChanges?: () => Promise<boolean>; discardPendingChanges?: () => void } | null>(null)
const { pending, saving, error, request, save, discard, cancel } = usePageDraftNavigation(() => instance.value)
function requestNavigation(proceed: () => void) {
  if (instance.value?.requestNavigation) instance.value.requestNavigation(proceed)
  else request(proceed)
}
// user:“可以在分屏开一个库、设置等”+(复用原界面，辅助屏导航留在屏内，不接管主界面左侧栏)。
const bindings = computed(() => {
  const binding = { ...props.bindings[props.page] }
  if (!props.auxiliary) return binding
  delete binding.ref
  delete binding.onHeading
  // user:“全部都变成browser统一为browser的标签页”+(主工作区的设置与插件标签继承搜索等入口指定的分区)。
  if (!props.browserTab) {
    delete binding.onSectionChange
    delete binding.activeSection
    delete binding.section
    delete binding.initialSection
  }
  if (props.browserTab && props.page === 'plugins') binding.openPageInBrowser = true
  return { ...binding, hideNav: false, bandActions: false, onClose: () => emit('close'), onBack: () => emit('close') }
})
defineExpose({ requestNavigation, handleBack: () => instance.value?.handleBack?.() || false })
</script>
<template>
  <!-- user:“专门对小屏或者说分屏状态做一下适配”+(主区与辅助屏共用局部宽度容器，内部页面独立适配)。 -->
  <div class="core-app-page" data-ui-id="page.root" :class="{ 'core-app-page--auxiliary': auxiliary }">
    <component :is="pages[page as keyof typeof pages]" v-if="pages[page as keyof typeof pages]" ref="instance" v-bind="bindings" />
    <div v-else class="split-empty"><SundayStatusMark kind="notice" :size="40" /><span>这个界面暂时无法在分屏中打开</span></div>
    <CoreConfirmDialog :open="Boolean(pending)" title="保存修改？" :error="error" :loading="saving" confirm-label="保存并关闭" discard-label="不保存并关闭" @confirm="save" @discard="discard" @cancel="cancel" />
  </div>
</template>
