<script setup lang="ts">
import { defineAsyncComponent, ref } from 'vue'
import { createLibraryPreviewData, type NativeCatalogPreviewState } from './libraryPreviewData'
const Desktop = defineAsyncComponent(() => import('@/components/LocalFilesView.vue'))
const Mobile = defineAsyncComponent(() => import('../../android/components/LocalFilesView.vue'))
defineProps<{ mobile: boolean }>()
const fixture = createLibraryPreviewData()
const selected = ref<NativeCatalogPreviewState>('ready')
const epoch = ref(0)
const states: {value: NativeCatalogPreviewState; label: string}[] = [
  {value:'ready', label:'索引就绪'},
  {value:'indexing', label:'建立索引'},
  {value:'partial', label:'部分中断'},
  {value:'offline', label:'连接中断'},
]
function selectState(state: NativeCatalogPreviewState) {
  const previous = selected.value
  selected.value = state
  fixture.setNativeCatalogState(state)
  // Let the real component poll a running index or reconnect after a failure.
  // Entering a new simulated failure starts a fresh, isolated scenario.
  if (state !== 'ready' || previous === 'ready') epoch.value++
}
const rpc = fixture.localFilesRpc
</script>
<template>
  <section class="library-journey" data-library-journey>
    <div class="library-journey-controls" aria-label="模拟索引状态">
      <span>本机文件 · 仅内存示例，不访问真实磁盘</span>
      <button v-for="state in states" :key="state.value" type="button"
        :data-catalog-state="state.value" :aria-pressed="selected===state.value"
        @click="selectState(state.value)">{{state.label}}</button>
    </div>
    <div class="library-journey-body core-app-page core-app-page--auxiliary">
      <component :is="mobile ? Mobile : Desktop" :key="epoch" :request-rpc="rpc"/>
    </div>
  </section>
</template>
<style scoped>
.library-journey{display:flex;flex-direction:column;gap:12px;min-height:0;min-width:0;flex:1}
.library-journey-controls{display:flex;align-items:center;flex-wrap:wrap;gap:8px;color:inherit;font-size:13px}
.library-journey-controls span{flex:1 0 min(100%,260px)}
.library-journey-controls button{background:transparent;color:inherit;border:1px solid #8884;padding:8px 12px;border-radius:12px;corner-shape:superellipse(2);cursor:pointer}
.library-journey-controls button[aria-pressed=true]{background:#8882;border-color:#8888}
.library-journey-body{flex:1;min-height:0;min-width:0;overflow:hidden;display:flex;flex-direction:column}
.library-journey-body :deep(.library-local-files){flex:1;min-height:0}
</style>
