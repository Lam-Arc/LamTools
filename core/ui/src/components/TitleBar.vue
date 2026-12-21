<template>
  <!-- user:“把标题栏取消，主区自然向上填充，右侧预留出最小化，最大化，关闭的按钮区域”+(只保留右上角系统按钮和一小块窗口拖动区)。 -->
  <div
    v-if="visible || $slots.default"
    class="window-controls"
    :class="{ 'window-controls--preview': props.inline }"
    data-window-controls
    :data-native-window-controls="visible || undefined"
    data-ui-id="shell.window-controls"
    @pointerdown="startWindowDragFromBlank"
  >
    <!-- user:“不再留拖拽的空位”+(这一簇里不再单独占一段可拖拽空白；拖窗交给标题带的空白区域)。 -->
    <!-- user:“与最大化、最小化以及关闭并列”+(工作区按钮放在系统窗口按钮之前，和它们共用一行)。 -->
    <slot />
    <!-- user:“去掉窗口操作的胶囊吧，简单一些”+(三个原生操作各自直接放在标题带上，保留独立反馈与空白拖动。) -->
    <template v-if="visible">
      <button type="button" class="ctrl-btn window-control-button" data-window-control="minimize" :title="t('最小化')" :aria-label="t('最小化')" @click="onMinimize">
        <svg viewBox="0 0 14 14"><rect x="2" y="6" width="10" height="1.5" rx="0.75" /></svg>
      </button>
      <button
        type="button"
        class="ctrl-btn window-control-button"
        data-window-control="maximize"
        :title="t('最大化')"
        :aria-label="t('最大化')"
        @click="onMaximize"
      >
        <svg viewBox="0 0 14 14"><rect x="2" y="2" width="10" height="10" rx="1.5" fill="none" stroke="currentColor" stroke-width="1.5" /></svg>
      </button>
      <button type="button" class="ctrl-btn window-control-button close" data-window-control="close" :title="t('关闭')" :aria-label="t('关闭')" @click="onClose">
        <svg viewBox="0 0 14 14"><path d="M3.5 3.5l7 7M10.5 3.5l-7 7" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" /></svg>
      </button>
    </template>
  </div>
</template>

<script setup lang="ts">
import { t } from '@/i18n/index.ts'
// user:“非圆/胶囊区是否可拖拽移动？”+(外层依然是标题带的空白：按住就拖窗，按钮照旧)。
import { startWindowDragFromBlank } from '@/composables/useWindowDrag.ts'
import { getCurrentWindow } from '@tauri-apps/api/window'
import { isTauri } from '@tauri-apps/api/core'
import { computed } from 'vue'

const props = defineProps<{ showInPreview?: boolean; hideOnMobile?: boolean; inline?: boolean }>()
const visible = computed(() => !props.hideOnMobile && (isTauri() || props.showInPreview))

type WindowAction = 'minimize' | 'toggleMaximize' | 'close'

// user:“改用官方 window API，不再依赖全局注入”+
// (三个按钮分别调 getCurrentWindow() 的 minimize / toggleMaximize / close；
//  非 Tauri 环境（展厅、纯浏览器预览、单测）里 getCurrentWindow() 会抛，这里包一层，
//  dev 里留一条 error 日志，生产静默，不影响预览与测试)。
// user:“保留一条日志，但用 console.error”+(前端落盘只收 warn/error，之前用 info 所以一条都看不到)。
function runWindowAction(action: WindowAction): void {
  if (props.inline) return
  try {
    const win = getCurrentWindow()
    const pending = action === 'minimize' ? win.minimize() : action === 'toggleMaximize' ? win.toggleMaximize() : win.close()
    void Promise.resolve(pending).then(
      () => console.error('[window-ctl]', { command: action, ok: true }),
      (error: unknown) => console.error('[window-ctl]', { command: action, ok: false, error: String(error) }),
    )
  } catch (error) {
    if (import.meta.env?.DEV) console.error('[window-ctl]', { command: action, ok: false, error: String(error) })
  }
}

function onMinimize() { runWindowAction('minimize') }
function onMaximize() { runWindowAction('toggleMaximize') }
function onClose() { runWindowAction('close') }
</script>

<style scoped>
.window-controls {
  position: fixed;
  inset: 0 0 auto auto;
  z-index: var(--z-popover);
  display: flex;
  align-items: center;
  gap: var(--window-control-gap);
  height: var(--window-cluster-height);
  /* user:“灰色区去除，使用正常背景”+(只透出标题栏原底，空白区仍可拖拽，按钮各自保留底色)。 */
  padding: 0 var(--space-2);
  background: transparent;
  /* 圆形工作区入口继续使用独立描边。 */
  --window-capsule-border: color-mix(in srgb, var(--theme-main-text) 28%, transparent);
  color: color-mix(in srgb, var(--theme-main-text) 72%, transparent);
  user-select: none;
}

.window-controls--preview {
  position: static;
  width: fit-content;
  padding: 0 var(--space-2);
  border-radius: var(--radius-lg);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
}

.ctrl-btn.close:hover {
  background: var(--red);
  color: white;
}

.ctrl-btn svg { fill: currentColor; }
</style>
