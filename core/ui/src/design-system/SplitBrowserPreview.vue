<script setup lang="ts">
import { reactive, ref } from 'vue'
import { CalendarClock, LibraryBig, Settings } from 'lucide-vue-next'
import CoreSplitBrowser, { type SplitBrowserServices } from '@/components/CoreSplitBrowser.vue'
import PluginIcon from '@/icons/PluginIcon.vue'
import type { BrowserHomeShortcuts } from '@/split/browserHome'
import type { BrowserNativeEvent } from '@/split/native'
import type { SplitTab } from '@/workspace/types'
import { t } from '@/i18n'
import '@/styles/split-workspace.css'

// user:“交互测试”+(所有浏览器动作只记录在内存，绝不打开网页或系统浏览器)。
const tab = reactive<SplitTab>({ id: 'gallery-browser', kind: 'browser', resource: '', title: '浏览器' })
const fail = ref(false), navigation = ref(''), external = ref('')
// user:“新标签页这里下方加上那几个浏览器项”+(展厅用真实新标签页展示同款入口，点击后在本地回显)。
const openedShortcut = ref('')
const homeShortcuts: BrowserHomeShortcuts = {
  apps: [
    { id: 'arrange', label: t('定时任务'), icon: CalendarClock },
    { id: 'settings', label: t('设置'), icon: Settings },
    // user:“现在的插件图标太丑了，你自绘一个吧”+(展厅展示实际使用的自绘图标)。
    { id: 'plugins', label: t('插件'), icon: PluginIcon },
    { id: 'library', label: t('资料库'), icon: LibraryBig },
  ].map(entry => ({ ...entry, action: () => { openedShortcut.value = entry.label } })),
  plugins: [{ id: 'easynet:network', label: 'EasyNet', icon: PluginIcon, action: () => { openedShortcut.value = 'EasyNet' } }],
}
let callback: ((event: BrowserNativeEvent) => void) | undefined
// user:“而且无法进入全屏，不知道为什么？点一下就跳转然后刷新”+(展厅模拟播放器全屏事件，可检查宿主切换与退出)。
function setPlayerFullscreen(fullscreen: boolean) { callback?.({ id: tab.id, fullscreen }) }
const services: SplitBrowserServices = {
  available: () => true,
  async call(id, action, options) {
    if ((action === 'create' || action === 'navigate') && fail.value) throw new Error('示例导航失败')
    if (action === 'create' || action === 'navigate') { navigation.value = String(options?.url || ''); callback?.({ id, url: navigation.value, loading: false }) }
    if (action === 'fullscreen') setPlayerFullscreen(Boolean(options?.on))
  },
  async subscribe(next) { callback = next; return () => { callback = undefined } },
  async openExternal(url) { external.value = url },
}
</script>

<template>
  <div class="browser-example">
    <label><input v-model="fail" class="sunday-checkbox" type="checkbox" />模拟导航失败</label>
    <button v-if="navigation" class="split-text-button" type="button" @click="setPlayerFullscreen(true)">模拟播放器全屏</button>
    <div class="browser-example-view">
      <CoreSplitBrowser :tab="tab" :visible="true" :services="services" :home-shortcuts="homeShortcuts">
        <template #fullscreen-preview>
          <div class="browser-example-fullscreen">
            <button class="split-text-button" type="button" @click="setPlayerFullscreen(false)">退出全屏</button>
          </div>
        </template>
      </CoreSplitBrowser>
    </div>
    <span v-if="navigation">本地导航：{{ navigation }}</span>
    <span v-if="external">本地外部打开：{{ external }}</span>
    <span v-if="openedShortcut" role="status">本地预览：{{ openedShortcut }}</span>
  </div>
</template>

<style scoped>
.browser-example { width: 100%; display: grid; gap: var(--space-3); }
/* user:“新标签页这里下方加上那几个浏览器项”+(预览容器给搜索区和入口组留出展示空间)。 */
.browser-example-view { height: 520px; min-width: 0; overflow: hidden; border: 1px solid var(--theme-main-border); border-radius: var(--radius); }
.browser-example-fullscreen { display: grid; place-items: center; width: 100%; height: 100%; color: var(--theme-main-text); background: var(--theme-main-background); }
</style>
