<script setup lang="ts">
import SundayStatusMark from '@/components/SundayStatusMark.vue'
import SundayStatus from '@/components/SundayStatus.vue'
// user:“支持一下”+(标签只保存页面身份；从当前启用目录挂载，每个实例独立清理)。
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import type { SplitTab } from '@/workspace/types'
import type { PluginRpc } from '@/plugins/types'
import { contributionState, ensureContributions } from '@/plugins/contributions'
import { createPluginPageInstance, loadPluginPageModule, parsePluginPageKey } from '@/plugins/pages'
import PluginDocumentFrame from './PluginDocumentFrame.vue'
import ManagedDownloads from './ManagedDownloads.vue'
import { ArrowDownToLine, ArrowLeft } from 'lucide-vue-next'
import { localModelDownloadFocus, requestReturnToLocalModel } from '@/transfer/downloadHandoff'
import { pickDirectory } from '@/split/native'
import { easyNetDirectPage, isEasyNetPage } from '@/split/easyNetPage'
import { t } from '@/i18n'
const props = defineProps<{ tab: SplitTab; visible: boolean; workRoot: string; requestRpc: PluginRpc }>()
const emit = defineEmits<{ 'open-page': [target: { plugin: string; id: string }]; 'open-file': [path: string, scope: {workRoot: string; projectId?: string; sessionId?: string}] }>()
const host = ref<HTMLElement | null>(null), error = ref(''), loading = ref(false)
const page = computed(() => {
  const key = parsePluginPageKey(props.tab.resource)
  return key ? contributionState().pages.find(page => page.plugin === key[0] && page.id === key[1]) : undefined
})
const signature = computed(() => JSON.stringify([props.tab.id, page.value?.id, page.value?.entry_url, page.value?.version]))
const documentPage = computed(() => page.value && /\.html$/i.test(page.value.entry_url) ? page.value : null)
const bound = computed(() => ({ instanceId: props.tab.id, workRoot: props.tab.root || props.workRoot,
  projectId: props.tab.projectId, sessionId: props.tab.sessionId, filePath: parsePluginPageKey(props.tab.resource)?.[2] }))
const downloadPage = computed(() => easyNetDirectPage(props.tab)?.id === 'transfer')
const downloadFocus = computed(() => {
  const focus = localModelDownloadFocus.value
  return downloadPage.value && focus?.tabId === props.tab.id ? { gid: focus.gid, sequence: focus.sequence } : null
})
const documentOpened = ref(props.visible)
// 同一个文档连接沿用握手时的项目，首次显示或换实例才重新绑定。
const documentScope = shallowRef(bound.value)
watch([signature, documentOpened], () => { documentScope.value = bound.value })
function openFile(path: string, { workRoot, projectId, sessionId }: typeof bound.value) {
  emit('open-file', path, { workRoot, projectId, sessionId })
}
watch(() => props.visible, visible => { if (visible) documentOpened.value = true })
let instance: ReturnType<typeof createPluginPageInstance> | undefined, lastSignature = '', generation = 0, alive = true
function dispose() {
  const previous = instance; instance = undefined
  if (previous) void previous.dispose().catch(cause => { if (alive) error.value = String(cause) })
}
function start(force = false) {
  if (!alive || !host.value || (!force && instance && lastSignature === signature.value)) return
  const current = ++generation
  dispose(); lastSignature = signature.value; error.value = ''; loading.value = false
  const entry = page.value
  // user:“同时将easy net从插件变成正式功能”+(恢复的旧标签使用内置服务自己的错误提示)。
  if (!entry) {
    error.value = t(isEasyNetPage(props.tab) ? 'EasyNet 暂不可用，请检查 Sunday 的网络服务' : '插件页面暂不可用：可能已禁用、移除或连接尚未就绪')
    return
  }
  if (documentPage.value) return
  loading.value = true
  // user:“优化现有的，但是不加新功能”+(打开文件与 RPC 使用同一份实例上下文，避免切换项目后串到新目录。)
  const scope = bound.value
  instance = createPluginPageInstance(host.value, entry, scope, props.requestRpc, { visible: props.visible, loadModule: loadPluginPageModule,
    openPage: id => emit('open-page', { plugin: entry.plugin, id }),
    openFile: path => openFile(path, scope),
    pickDirectory: () => pickDirectory(),
  })
  void instance.ready.catch(cause => { if (alive && current === generation) error.value = String(cause) })
    .finally(() => { if (alive && current === generation) loading.value = false })
}
async function refresh(force = true) {
  await ensureContributions(props.requestRpc)
  start(force)
}
watch(signature, () => start(), { flush: 'post' })
watch(() => props.visible, value => instance?.setVisible(value))
onMounted(() => { void refresh(false) })
onBeforeUnmount(() => { alive = false; generation++; dispose() })
</script>
<template>
  <div class="split-plugin-page" :class="{ 'download-workbench': downloadPage }">
    <!-- user:“全部都变成browser统一为browser的标签页”+(HTML 文档铺满标签内容，页名由统一标签栏承担) -->
    <div v-if="!documentPage && !downloadPage" class="split-content-toolbar"><span>{{ page?.title || tab.title }}</span><button class="split-text-button" type="button" :disabled="loading" @click="refresh()">{{ t('刷新') }}</button></div>
    <p v-if="loading" class="split-content-notice"><SundayStatus kind="loading">{{ t('正在打开插件页面…') }}</SundayStatus></p>
    <p v-if="error" class="split-content-error" role="alert"><SundayStatusMark kind="error" :size="18" /> {{ error }}</p>
    <header v-if="downloadPage" class="download-workbench__heading download-workbench__handoff">
      <div><span class="download-workbench__eyebrow"><ArrowDownToLine :size="14" aria-hidden="true" /> SUNDAY</span><h1>{{ t('下载') }}</h1><p>{{ t('下载在后台继续，随时回来查看。') }}</p></div>
      <button v-if="visible && downloadFocus" class="btn btn--secondary" type="button" @click="requestReturnToLocalModel"><ArrowLeft :size="14" aria-hidden="true" />{{ t('返回本地模型') }}</button>
    </header>
    <!-- Official transfers stay in the trusted shell; the EasyNet file queue
         below remains sandboxed and cannot invoke the app installer. -->
    <div v-if="downloadPage" class="split-plugin-page__managed">
      <ManagedDownloads :visible="visible" :request-rpc="requestRpc" />
    </div>
    <PluginDocumentFrame v-if="documentPage && documentOpened" :key="signature" :page="documentPage" :scope="documentScope" :visible="visible" :request-rpc="requestRpc" :content-height="downloadPage" :download-focus="downloadFocus"
      @open-page="id => emit('open-page', { plugin: documentPage!.plugin, id })" @open-file="path => openFile(path, documentScope)" />
    <div v-show="!documentPage" ref="host" class="split-plugin-page__host" />
  </div>
</template>
<style scoped>
.split-plugin-page { display: flex; flex-direction: column; min-height: 0; height: 100%; color: var(--theme-main-text); background: var(--theme-main-background); }
.split-plugin-page__host { flex: 1; min-height: 0; overflow: auto; padding: var(--space-3); }
.download-workbench { display: block; overflow: auto; scrollbar-gutter: stable; }
.split-plugin-page__managed { padding: 0; }
.download-workbench :deep(.plugin-document-frame) { flex: none; min-block-size: 200px; }
.download-workbench__handoff { display: flex; flex-wrap: wrap; align-items: flex-end; justify-content: space-between; gap: var(--space-3, 12px); }
.download-workbench .split-plugin-page__host { padding: 0; }
.download-workbench :deep(.nx-mount) { height: auto; min-height: 0; }
</style>
