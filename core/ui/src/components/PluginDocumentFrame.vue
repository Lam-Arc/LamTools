<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { t, uiLanguage } from '@/i18n'
import { easyNetPageTitle } from '@/split/easyNetPage'
import { confirmPluginOperation, consentRpc } from '@/plugins/consent'
import { dispatchPluginDocumentRequest, pluginDocumentUrl } from '@/plugins/document'
import type { PluginPageEntry, PluginPageScope } from '@/plugins/pages'
import type { PluginRpc } from '@/plugins/types'
import { downloadDocumentHeight } from '@/plugins/downloadDocumentLayout'
import { pickDirectory } from '@/split/native'
import type { DownloadFocus } from '@/transfer/downloadHandoff'

const props = defineProps<{ page: PluginPageEntry; scope: PluginPageScope; visible: boolean; requestRpc: PluginRpc; contentHeight?: boolean; downloadFocus?: DownloadFocus | null }>()
const emit = defineEmits<{ 'open-page': [id: string]; 'open-file': [path: string] }>()
const frame = ref<HTMLIFrameElement | null>(null)
const challenge = crypto.randomUUID()
const measuredHeight = ref(400)
const contentLayout = computed(() => props.contentHeight && downloadDocumentHeight(props.page, 400) !== null)
const source = computed(() => pluginDocumentUrl(props.page, challenge))
let connection: AbortController | null = null
let port: MessagePort | null = null
let lastState = ''
const themeTokens = [
  '--theme-main-background', '--theme-main-text', '--theme-main-border',
  '--theme-main-soft-background', '--theme-main-subtle-background', '--theme-main-sunken-background',
  '--theme-control-background', '--theme-control-text', '--theme-control-solid', '--theme-control-soft-background',
  '--theme-composer-background', '--theme-composer-text',
  '--space-1', '--space-2', '--space-3', '--space-4', '--space-5', '--space-6',
  '--interaction-height-sm', '--interaction-height', '--interaction-height-lg', '--interaction-progress-height', '--interaction-track-radius',
  '--dur-fast', '--dur-base', '--dur-slow', '--ease-out', '--ease-emphasized', '--alpha-press',
  '--type-2xs', '--type-xs', '--type-sm', '--type-md', '--type-base', '--type-lg', '--type-xl', '--type-2xl', '--type-3xl',
  '--font', '--font-sans', '--font-mono', '--radius', '--radius-sm', '--alpha-hover', '--alpha-active',
  '--green', '--blue', '--red', '--orange', '--row-fade',
]
function syncState() {
  if (!port || !frame.value) return
  const styles = getComputedStyle(frame.value)
  const theme = Object.fromEntries(themeTokens.map(token => [token, styles.getPropertyValue(token).trim()]).filter(([, value]) => value))
  const state = { type: 'sunday:state', visible: props.visible, theme, language: uiLanguage.value,
    ...(contentLayout.value ? { downloadFocus: props.downloadFocus || null } : {}) }
  const serialized = JSON.stringify(state)
  if (lastState !== serialized) { lastState = serialized; port.postMessage(state) }
}

// user:“包括内置的easy net插件页面”+(侧栏的 EasyNet 快捷动作继续打开对应子页)。
function syncEasyNetNavigation() {
  if (!props.visible || !port || props.page.plugin !== 'easynet' || props.page.id !== 'network') return
  try {
    const page = sessionStorage.getItem('easynet:page')
    if (page) {
      sessionStorage.removeItem('easynet:page')
      port.postMessage({ type: 'sunday:navigate', page })
    }
  } catch { /* Storage may be unavailable. */ }
}

async function handleRequest(event: MessageEvent) {
  const request = event.data
  const signal = connection?.signal
  // Layout-only event from this document's current authenticated MessagePort.
  if (request?.type === 'sunday:document-height' && contentLayout.value && signal && !signal.aborted) {
    const height = downloadDocumentHeight(props.page, request.height)
    if (height !== null) measuredHeight.value = height
    return
  }
  if (!request || request.type !== 'sunday:request' || !Number.isSafeInteger(request.id) || !port || !signal || signal.aborted) return
  const channel = port
  try {
    let result: unknown
    const { method, params } = request
    if (method === 'page.open' && typeof params?.id === 'string') {
      if (props.visible) emit('open-page', params.id)
    } else if (method === 'directory.pick') {
      result = props.visible ? await pickDirectory() : null
    } else if (method === 'file.open' && typeof params?.path === 'string' && params.path.trim()) {
      if (props.visible && await confirmPluginOperation(t('打开文件'), params.path, signal) && props.visible) emit('open-file', params.path)
    } else if (props.page.plugin === 'easynet' && method === 'easynet.ui.openDevices') {
      if (props.visible) window.dispatchEvent(new CustomEvent('sunday:open-app-page', { detail: { view: 'account' } }))
    } else if (props.page.plugin === 'easynet' && method === 'easynet.ui.networkChanged') {
      window.dispatchEvent(new CustomEvent('sunday:easynet-network-changed'))
    } else {
      const approvedRpc = consentRpc(props.requestRpc, signal)
      result = await dispatchPluginDocumentRequest(props.page, props.scope, approvedRpc, request)
    }
    if (!signal.aborted) channel.postMessage({ id: request.id, result })
  } catch (error) {
    if (!signal.aborted) channel.postMessage({ id: request.id, error: error instanceof Error ? error.message : String(error) })
  }
}

// user:“浏览器直接渲染”+(当前文档拿独立的消息端口，移动后重载时释放旧会话并重新连接)。
function connect(event: MessageEvent) {
  if (!frame.value?.contentWindow || event.source !== frame.value.contentWindow || event.origin !== 'null'
    || event.data?.type !== 'sunday:connect' || event.data?.challenge !== challenge) return
  connection?.abort()
  port?.close()
  connection = new AbortController()
  lastState = ''
  const channel = new MessageChannel()
  port = channel.port1
  port.onmessage = event => { if (port === channel.port1) void handleRequest(event) }
  frame.value.contentWindow.postMessage({
    type: 'sunday:connected', challenge, layout: contentLayout.value ? 'content-height' : undefined, pageId: props.page.id, visible: props.visible, language: uiLanguage.value,
    scope: { projectId: props.scope.projectId, sessionId: props.scope.sessionId, filePath: props.scope.filePath },
  }, '*', [channel.port2])
  syncState()
  syncEasyNetNavigation()
}
const themeObserver = new MutationObserver(syncState)
onMounted(() => {
  for (let element: HTMLElement | null = frame.value; element; element = element.parentElement) {
    themeObserver.observe(element, { attributes: true, attributeFilter: ['class', 'style'] })
  }
})
window.addEventListener('message', connect)
window.addEventListener('sunday:network-plugin-page', syncEasyNetNavigation)
watch([() => props.visible, uiLanguage, () => props.downloadFocus], () => { syncState(); syncEasyNetNavigation() }, { flush: 'post' })
onBeforeUnmount(() => {
  connection?.abort()
  port?.close()
  themeObserver.disconnect()
  window.removeEventListener('message', connect)
  window.removeEventListener('sunday:network-plugin-page', syncEasyNetNavigation)
})
</script>

<template>
  <iframe v-if="source" ref="frame" class="plugin-document-frame" data-plugin-document
    :style="contentLayout ? { height: `${measuredHeight}px`, flex: 'none' } : undefined" :src="source" :title="easyNetPageTitle(page, page.title)" sandbox="allow-scripts allow-downloads" referrerpolicy="no-referrer" />
  <p v-else class="split-content-error" role="alert">{{ t('插件页面地址无效') }}</p>
</template>

<style scoped>
.plugin-document-frame {
  display: block;
  flex: 1;
  width: 100%;
  height: 100%;
  min-height: 0;
  border: 0;
  background: var(--theme-main-background);
}
</style>
