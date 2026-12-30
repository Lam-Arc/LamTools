<script setup lang="ts">
import { computed } from 'vue'
import { Bot, ChevronDown, Globe, Menu } from 'lucide-vue-next'
import { closeContextMenu, contextMenuState, openContextMenu } from './context-menu/context-menu'
import type { ContextMenuEntry } from './context-menu/types'
import { t } from '@/i18n'
import { useOptionalWorkspace } from '@/workspace/context'
import type { WorkspaceController } from '@/workspace/types'
import type { WorkspaceLayout } from '@/workspace'
import { WORKSPACE_LAYOUTS } from '@/workspace/rootEntry'
import '@/styles/content-root.css'

const props = withDefaults(defineProps<{
  /** 已经有控制器时直接给（分屏工作区），没给就读注入的那一份（会话栏）。 */
  controller?: WorkspaceController | null
  /** bar：分屏主区的标题栏里；axis：Agent 纵向标签轴的顶端。 */
  variant?: 'bar' | 'axis'
  iconOnly?: boolean
  browserEntries?: ContextMenuEntry[]
  selectLayout?: (layout: WorkspaceLayout) => void
}>(), { controller: null, variant: 'bar' })

const injected = useOptionalWorkspace()
const split = computed(() => props.controller ?? injected)
const layout = computed(() => split.value?.state.layout ?? 'agent')
const label = computed(() => WORKSPACE_LAYOUTS[layout.value])
const moreOwner = 'desktop-workspace-more'
const moreOpen = computed(() => contextMenuState.open && contextMenuState.ownerId === moreOwner)

function openMenu(event: MouseEvent) {
  const controller = split.value
  if (!controller) return
  if (props.iconOnly && moreOpen.value) {
    closeContextMenu()
    return
  }
  const rect = props.iconOnly && event.currentTarget instanceof HTMLElement
    ? event.currentTarget.getBoundingClientRect() : undefined
  // user:“file作为标签页级受agent布局或者browser布局管理”+(布局菜单不混入内容或已打开标签)。
  const layouts = Object.keys(WORKSPACE_LAYOUTS) as WorkspaceLayout[]
  openContextMenu({
    event,
    ownerId: props.iconOnly ? moreOwner : undefined,
    anchor: rect ? { type: 'rect', left: rect.left, top: rect.top, right: rect.right, bottom: rect.bottom } : undefined,
    ariaLabel: props.browserEntries?.length ? t('Browser 与工作区菜单') : t('切换工作区布局'),
    items: [...layouts.map(id => ({
      label: WORKSPACE_LAYOUTS[id],
      // user:“agent无图标，修一下”+(Agent 沿用工作区标签的机器人图标，与 Browser 图标同列)。
      icon: id === 'browser' ? Globe : Bot,
      checked: layout.value === id,
      action: () => props.selectLayout ? props.selectLayout(id) : controller.setLayout(id),
    })), ...(props.browserEntries?.length ? [{ type: 'separator' as const }, ...props.browserEntries] : [])],
  })
}
</script>

<template>
  <button
    v-if="split"
    type="button"
    class="content-root"
    :class="['content-root--' + variant, { 'content-root--icon-only': props.iconOnly }]"
    data-content-root
    :data-workspace-more="props.iconOnly ? '' : undefined"
    :data-context-menu-trigger="props.iconOnly ? '' : undefined"
    :data-split-main-switch="variant === 'bar' ? '' : undefined"
    :data-content-root-variant="variant"
    :title="props.iconOnly ? undefined : props.browserEntries?.length ? t('打开 Browser 与工作区菜单') : t('切换工作区布局')"
    :aria-label="props.iconOnly ? t('更多') : props.browserEntries?.length ? t('打开 Browser 与工作区菜单') : t('切换工作区布局')"
    :aria-expanded="props.iconOnly ? moreOpen : undefined"
    aria-haspopup="menu"
    @click="openMenu"
  >
    <Menu v-if="props.iconOnly" :size="16" :stroke-width="1.8" aria-hidden="true" />
    <template v-else>
      <span class="content-root__label">{{ label }}</span>
      <ChevronDown class="content-root__chevron" :size="12" :stroke-width="1.8" aria-hidden="true" />
    </template>
  </button>
</template>
