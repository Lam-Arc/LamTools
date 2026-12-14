<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { t, uiLanguage } from '@/i18n'
import { confirmPluginOperation, consentRpc } from '@/plugins/consent'
import { dispatchPluginDocumentRequest, pluginDocumentUrl } from '@/plugins/document'
import type { PluginPageEntry, PluginPageScope } from '@/plugins/pages'
import type { PluginRpc } from '@/plugins/types'
import { pickDirectory } from '@/split/native'

const props = defineProps<{ page: PluginPageEntry; scope: PluginPageScope; visible: boolean; requestRpc: PluginRpc }>()
const emit = defineEmits<{ 'open-page': [id: string]; 'open-file': [path: string] }>()
const frame = ref<HTMLIFrameElement | null>(null)
const challenge = crypto.randomUUID()
const source = computed(() => pluginDocumentUrl(props.page, challenge))
let connection: AbortController | null = null
let port: MessagePort | null = null
let lastState = ''
const themeTokens = [
  '--theme-main-background', '--theme-main-text', '--theme-main-border',
  '--theme-main-soft-background', '--theme-main-subtle-background', '--theme-main-sunken-background',
  '--theme-control-background', '--theme-control-text', '--theme-control-solid', '--theme-control-soft-background',
  '--theme-composer-background', '--theme-composer-text',
  '--font-sans', '--font-mono', '--radius', '--radius-sm', '--alpha-hover', '--alpha-active',
  '--green', '--blue', '--red', '--orange', '--row-fade',
]
function syncState() {
  if (!port || !frame.value) return
  const styles = getComputedStyle(frame.value)
  const theme = Object.fromEntries(themeTokens.map(token => [token, styles.getPropertyValue(token).trim()]).filter(([, value]) => value))
  const state = { type: 'sunday:state', visible: props.visible, theme, language: uiLanguage.value }
  const serialized = JSON.stringify(state)
  if (lastState !== serialized) { lastState = serialized; port.postMessage(state) }
}

// 说明：(侧栏的 EasyNet 快捷动作继续打开对应子页)。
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

// 说明：(当前文档拿独立的消息端口，移动后重载时释放旧会话并重新连接)。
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
    type: 'sunday:connected', challenge,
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
watch([() => props.visible, uiLanguage], () => { syncState(); syncEasyNetNavigation() }, { flush: 'post' })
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
    :src="source" :title="page.title" sandbox="allow-scripts allow-downloads" referrerpolicy="no-referrer" />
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
