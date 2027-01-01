<template>
  <div class="session-sidebar-content" data-ui-id="shell.sidebar">
    <span ref="dragImageRef" class="sidebar-drag-image" aria-hidden="true"></span>
    <div
      v-if="localFilter || $slots['toolbar-actions']"
      class="sidebar-toolbar"
      :class="{ 'sidebar-toolbar--actions': !localFilter }"
    >
      <div
        v-if="localFilter"
        class="sidebar-search-wrap"
        :class="{ 'is-expanded': searchExpanded || Boolean(normalizedQuery) }"
      >
        <button
          class="sidebar-search-toggle"
          type="button"
          :aria-label="t('搜索项目和会话')"
          :aria-expanded="searchExpanded || Boolean(normalizedQuery)"
          data-sidebar-search-toggle
          @click="focusSearchInput"
          @focus="searchExpanded = true"
        >
          <Search :size="15" :stroke-width="1.8" aria-hidden="true" />
        </button>
        <input
          ref="searchInputRef"
          v-model="searchQuery"
          class="sidebar-search"
          type="search"
          :placeholder="t('搜索项目和会话')"
          :aria-label="t('搜索项目和会话')"
          data-sidebar-search
          @focus="searchExpanded = true"
          @blur="collapseSearchIfEmpty"
        />
      </div>
      <slot name="toolbar-actions" />
    </div>
    <SundayProtagonistEntry v-if="protagonist" :session="protagonist" :active="activeSessionId === protagonist.id" @open="emit('select-session', protagonist.id)" />
    <div v-if="!hasProjectData" class="sidebar-empty">
      <slot name="empty"><SundayStatusMark kind="empty" :size="16" /> {{ t("暂无内容，创建一个开始。") }}</slot>
    </div>
    <div
      v-else-if="normalizedQuery && filteredGroups.length === 0"
      class="sidebar-empty sidebar-search-empty"
      data-sidebar-search-empty
    >
      <p><SundayStatusMark kind="empty" :size="16" /> {{ t("未找到匹配的项目或会话") }}</p>
      <button
        type="button"
        class="sidebar-search-clear"
        data-sidebar-search-clear
        @click="searchQuery = ''"
      >{{ t("清除搜索") }}</button>
    </div>

    <section
      v-for="section in renderedProjectSections"
      :key="section.id"
      class="sidebar-section"
      :data-sidebar-section="section.id"
    >
      <div v-if="section.label" class="sidebar-section-head">
        <h2 class="sidebar-section-title">{{ section.label }}</h2>
        <button
          v-if="section.groups.length > 0"
          class="sidebar-section-toggle"
          type="button"
          :title="isSectionCollapsed(section.id) ? t('展开') : t('收起')"
          :aria-label="isSectionCollapsed(section.id) ? t('展开{0}分区', { 0: section.label }) : t('折叠{0}分区', { 0: section.label })"
          :aria-expanded="!isSectionCollapsed(section.id)"
          :data-sidebar-section-more="section.id"
          @click.stop="toggleSectionCollapsed(section.id)"
        >
          <ChevronDown v-if="isSectionCollapsed(section.id)" :size="14" :stroke-width="1.8" aria-hidden="true" />
          <ChevronUp v-else :size="14" :stroke-width="1.8" aria-hidden="true" />
        </button>
      </div>
      <div v-reorder-motion="section.visibleGroups" class="sidebar-project-groups">
        <article
          v-for="{ group, sessions, hidden } in section.visibleGroups"
          :key="group.id"
          class="project-block"
          data-ui-template="template.project"
          :class="{ active: isGroupActive(group) }"
          :data-collapsed="isCollapsed(group.id) || undefined"
        >
      <div
        class="project-row"
        :class="{
          'is-dragging': isDragging('project', group.id, undefined, section.id),
          'has-project-new-session': allowProjectNewSession && group.canManage !== false,
        }"
        :draggable="!normalizedQuery"
        :data-project-row="group.id"
        @dragstart="startProjectDrag(group.id, section.id, $event)"
        @dragover.prevent="handleProjectDragOver(group.id, section.id, $event)"
        @drop.prevent="dropProject(group.id, section.id)"
        @dragend="finishDrag"
      >
        <button
          type="button"
          class="project-name project-main clickable"
          :data-project-entry="group.id"
          :title="isCollapsed(group.id) ? t('展开 {0}', { 0: group.name }) : t('收起 {0}', { 0: group.name })"
          :aria-expanded="!isCollapsed(group.id)"
          @click="toggleProjectCollapse(group.id)"
          @contextmenu="handleProjectContextMenu(section.id, group, $event)"
        >
          <ProjectVisualIcon :icon-key="group.iconKey" :color-key="group.colorKey" :size="22" :icon-size="14" />
          <!-- user:“我对项目名称进行了字号修改和文字颜色修改，但是并没有生效”+
               (文字在 strong 上有自己的字号/颜色规则，样式类型标识必须挂在文字节点本身，
                否则外层规则只能被继承、永远压不过这里的显式样式。) -->
          <strong data-ui-template="template.project-name">{{ group.name }}</strong>
        </button>
        <div class="project-btns">
          <button
            class="project-action menu-trigger project-menu-button"
            type="button"
            :title="t('项目操作')"
            :aria-label="t('{0} 项目操作', { 0: group.name })"
            :aria-expanded="isContextMenuOpen(projectMenuOwner(section.id, group.id))"
            data-context-menu-trigger
            :data-project-menu-trigger="group.id"
            @click.stop="toggleProjectMenu(section.id, group, $event)"
          ><MoreHorizontal :size="14" :stroke-width="1.8" aria-hidden="true" /></button>
        </div>
        <!-- user:“把“新建会话”按钮放在项目最右侧，它的左侧是“三个点更多”按钮”+
             (行内最右是该项目的“新建会话”图标，常驻可见；「···」浮层整体让在它左侧，
              悬停或菜单展开时才出现，不再压住新建入口。) -->
        <button
          v-if="allowProjectNewSession && group.canManage !== false"
          class="project-action project-new-session"
          type="button"
          :disabled="isProjectBusy(group.id)"
          :title="t('新建会话')"
          :aria-label="t('在 {0} 中新建会话', { 0: group.name })"
          :data-project-new-session="group.id"
          @click.stop="emit('new-session', group.id)"
        >
          <MessageCirclePlus :size="15" :stroke-width="1.8" aria-hidden="true" />
        </button>
      </div>

      <div class="conversation-list" v-show="!isCollapsed(group.id)">
        <div
          v-if="group.sessions.length === 0"
          class="sidebar-project-empty"
          data-project-empty
        >
          <span>{{ t("暂无会话") }}</span>
          <button
            v-if="allowProjectNewSession && group.canManage !== false"
            class="sidebar-project-empty-action"
            type="button"
            :disabled="isProjectBusy(group.id)"
            :data-project-empty-new="group.id"
            @click.stop="emit('new-session', group.id)"
          >
            {{ isProjectBusy(group.id) ? t("正在创建…") : `＋ ${defaultUiText(newSessionLabel, '新建会话')}` }}
          </button>
        </div>
        <div v-reorder-motion="isCollapsed(group.id) ? [] : sessions" class="conversation-items" data-ui-id="shell.sidebar-items">
          <div
            v-for="s in sessions"
            :key="s.id"
            v-motion-enter="!initialSessionIds.has(s.id)"
            class="conversation session-row"
            data-ui-template="template.conversation"
            :data-ui-instance="`conversation:${s.id}`"
            :class="{
              active: s.id === activeSessionId,
              'is-active': s.id === activeSessionId,
              'is-dragging': isDragging('session', s.id, group.id, section.id),
            }"
            :draggable="!normalizedQuery"
            :data-session-row="s.id"
            @dragstart="startSessionDrag(group.id, s.id, section.id, $event)"
            @dragover.prevent="handleSessionDragOver(group.id, s.id, section.id, $event)"
            @drop.prevent="dropSession(group.id, s.id, section.id)"
            @dragend="finishDrag"
            @contextmenu="handleSessionContextMenu(s.id, $event)"
          >
          <button
            v-if="editingSessionId !== s.id"
            class="conversation-select session-main"
            type="button"
            :data-session-select="s.id"
            :aria-current="s.id === activeSessionId ? 'true' : undefined"
            :aria-label="t('打开会话 {0}', { 0: s.title || s.id.slice(0, 8) })"
            @click="selectSession(s.id)"
          >
            <span class="conversation-main">
              <strong class="session-title" data-ui-template="template.session-title">{{ s.title || `Session ${s.id.slice(0, 8)}` }}</strong>
              <span v-if="s.meta">{{ s.meta }}</span>
            </span>
          </button>
          <div v-else class="conversation-select session-main session-editing" @click.stop>
            <span class="conversation-main">
              <input
                v-model="sessionNameDraft"
                class="session-name-input"
                type="text"
                :data-session-name-input="s.id"
                :aria-label="t('重命名会话 {0}', { 0: s.title || s.id.slice(0, 8) })"
                autocomplete="off"
                spellcheck="false"
                @click.stop
                @keydown.enter.prevent.stop="commitSessionRename(s.id)"
                @keydown.esc.prevent.stop="cancelSessionRename"
              />
              <span v-if="s.meta">{{ s.meta }}</span>
            </span>
          </div>
          <span class="conversation-actions">
            <span
              v-if="shouldShowStatus(s)"
              class="status conversation-status session-status"
              :class="statusClass(s.status || '')"
              :title="statusLabel(s.status || '')"
              :aria-label="t('状态：{0}', { 0: statusLabel(s.status || '') })"
              role="img"
            >
              <SundayStatusMark :kind="taskStatusKind(statusClass(s.status || ''))" :size="16" />
            </span>
            <button
              v-if="showSessionActions && editingSessionId !== s.id"
              class="conversation-action session-menu-button"
              type="button"
              :title="t('会话操作')"
              :aria-label="t('{0} 会话操作', { 0: s.title || s.id.slice(0, 8) })"
              :aria-expanded="isContextMenuOpen(sessionMenuOwner(s.id))"
              data-context-menu-trigger
              :data-session-menu-trigger="s.id"
              @click.stop="toggleSessionMenu(s.id, $event)"
            >
              <MoreHorizontal :size="14" :stroke-width="1.8" aria-hidden="true" />
            </button>
          </span>
          </div>
        </div>
        <button
          v-if="hidden > 0"
          type="button"
          class="conversation-more"
          :title="t('展开另外 {0} 个会话', { 0: hidden })"
          :aria-label="t('展开另外 {0} 个会话', { 0: hidden })"
          @click.stop="toggleGroupExpand(group.id)"
        >
          {{ hidden }} more…
        </button>
        </div>
        </article>
      </div>
    </section>

    <!-- 最近：跨项目的最近会话（平铺） -->
    <section
      v-if="hasProjectData && recentEntriesAll.length > 0"
      class="sidebar-section"
      data-sidebar-section="recent"
    >
      <div class="sidebar-section-head">
        <h2 class="sidebar-section-title">{{ t("最近") }}</h2>
        <button
          v-if="recentEntriesAll.length > 0"
          class="sidebar-section-toggle"
          type="button"
          :title="recentCollapsed ? t('展开') : t('收起')"
          :aria-label="recentCollapsed ? t('展开最近会话') : t('折叠最近会话')"
          :aria-expanded="!recentCollapsed"
          data-sidebar-recent-toggle
          @click.stop="recentCollapsed = !recentCollapsed"
        >
          <ChevronDown v-if="recentCollapsed" :size="14" :stroke-width="1.8" aria-hidden="true" />
          <ChevronUp v-else :size="14" :stroke-width="1.8" aria-hidden="true" />
        </button>
      </div>
      <div class="conversation-items" data-ui-id="shell.sidebar-items">
        <div
          v-for="entry in recentEntries"
          :key="`recent-${entry.session.id}`"
          class="conversation session-row"
          :class="{ active: entry.session.id === activeSessionId, 'is-active': entry.session.id === activeSessionId }"
          :data-sidebar-recent-row="entry.session.id"
          @contextmenu="handleSessionContextMenu(entry.session.id, $event)"
        >
          <button
            v-if="editingSessionId !== entry.session.id"
            class="conversation-select session-main"
            type="button"
            :data-sidebar-recent-select="entry.session.id"
            :aria-current="entry.session.id === activeSessionId ? 'true' : undefined"
            :aria-label="t('打开会话 {0}', { 0: entry.session.title || entry.session.id.slice(0, 8) })"
            @click="selectSession(entry.session.id)"
          >
            <span class="conversation-main">
              <strong class="session-title">{{ entry.session.title || `Session ${entry.session.id.slice(0, 8)}` }}</strong>
            </span>
          </button>
          <div v-else class="conversation-select session-main session-editing" @click.stop>
            <span class="conversation-main">
              <input
                v-model="sessionNameDraft"
                class="session-name-input"
                type="text"
                :data-sidebar-recent-name-input="entry.session.id"
                :aria-label="t('重命名会话 {0}', { 0: entry.session.title || entry.session.id.slice(0, 8) })"
                autocomplete="off"
                spellcheck="false"
                @click.stop
                @keydown.enter.prevent.stop="commitSessionRename(entry.session.id)"
                @keydown.esc.prevent.stop="cancelSessionRename"
              />
            </span>
          </div>
          <span class="conversation-actions">
            <button
              v-if="showSessionActions && editingSessionId !== entry.session.id"
              class="conversation-action session-menu-button"
              type="button"
              :title="t('会话操作')"
              :aria-label="t('{0} 会话操作', { 0: entry.session.title || entry.session.id.slice(0, 8) })"
              :aria-expanded="isContextMenuOpen(sessionMenuOwner(entry.session.id))"
              data-context-menu-trigger
              :data-sidebar-recent-menu="entry.session.id"
              @click.stop="toggleSessionMenu(entry.session.id, $event)"
            >
              <MoreHorizontal :size="14" :stroke-width="1.8" aria-hidden="true" />
            </button>
          </span>
        </div>
      </div>
    </section>

  </div>
</template>

<script setup lang="ts">
import SundayProtagonistEntry from '@/components/SundayProtagonistEntry.vue'
import SundayStatusMark, { taskStatusKind } from '@/components/SundayStatusMark.vue'
import { defaultUiText } from '@/i18n/index.ts'

import { t } from '@/i18n/index.ts'

import { computed, nextTick, onBeforeUnmount, ref, reactive, watch } from 'vue'
import type { SidebarOrder } from '@/composables/useSidebarOrderSync.ts'
import {
  ChevronDown,
  ChevronUp,
  MessageCirclePlus,
  MessageSquarePlus,
  MoreHorizontal,
  Pencil,
  Pin,
  PinOff,
  Search,
  Settings,
  Trash2
} from 'lucide-vue-next'
import { motionEnterDirective } from '@/directives/motionEnter.ts'
import { reorderMotionDirective as vReorderMotion } from '@/directives/reorderMotion.ts'
import { closeContextMenu, contextMenuState, isContextMenuOpen, openContextMenu } from '@/components/context-menu/context-menu.ts'
import type { ContextMenuEntry } from '@/components/context-menu/types.ts'
import ProjectVisualIcon from '@/components/ProjectVisualIcon.vue'
import type {
  CoreSessionExportFormat,
  ProjectGroup as CoreProjectGroup,
  SessionItem as CoreSessionItem,
} from '@/types.ts'

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------
// Keep the component import path stable while the actual contract lives in
// the product-neutral type layer shared by desktop, mobile, and plugins.
export type SessionItem = CoreSessionItem
export type ProjectGroup = CoreProjectGroup

type DragPosition = 'before' | 'after'

type DragState =
  | { kind: 'project'; id: string; sectionId: string }
  | { kind: 'session'; id: string; groupId: string; sectionId: string }

interface DragOverTarget {
  kind: DragState['kind']
  id: string
  groupId?: string
  sectionId: string
  position: DragPosition
}

// ---------------------------------------------------------------------------
// Props / Emits
// ---------------------------------------------------------------------------
const props = withDefaults(
  defineProps<{
    projectGroups: ProjectGroup[]
    sharedOrder?: SidebarOrder | null
    protagonist?: { id: string; title?: string; status?: string }
    /** Whether real projects exist; separate from compatibility groups. */
    hasProjects?: boolean
    activeSessionId?: string
    /** Optional desktop projection; never changes the underlying session status. */
    unreadCompletionIds?: ReadonlySet<string>
    /** Max sessions visible per project before fold (0 = no limit) */
    projectSessionLimit?: number
    /** Show + button per project */
    allowProjectNewSession?: boolean
    /** Label for the per-project new-session button. */
    newSessionLabel?: string
    /** Show × delete button per project */
    allowProjectDelete?: boolean
    /** Show × delete button per session */
    allowSessionDelete?: boolean
    /** Allow right-click session actions (rename/export/pin/delete). */
    allowSessionContextMenu?: boolean
    /** Allow clicking project name to select */
    allowProjectClick?: boolean
    /** Allow right-click on project name */
    allowProjectContextMenu?: boolean
    /** Project ids with an in-flight new-session request. */
    busyProjectIds?: readonly string[]
    /** localStorage key used to persist pins, collapse state, and manual order. Empty disables persistence. */
    pinStorageKey?: string
    /** Render a touch-friendly session action button in addition to context menus. */
    showSessionActions?: boolean
    /** Include the project settings entry in the project action menu. */
    allowProjectSettings?: boolean
    /**
     * Render the toolbar's search as the in-list filter input (mobile drawer).
     * On desktop the global search lives in the toolbar-actions rail instead,
     * so nothing renders here.
     */
    localFilter?: boolean
  }>(),
  {
    hasProjects: undefined,
    projectSessionLimit: 0,
    allowProjectNewSession: true,
    newSessionLabel: '新建会话',
    allowProjectDelete: false,
    allowSessionDelete: false,
    allowSessionContextMenu: true,
    allowProjectClick: false,
    allowProjectContextMenu: false,
    busyProjectIds: () => [],
    pinStorageKey: '',
    showSessionActions: false,
    allowProjectSettings: true,
    localFilter: false,
  },
)

const emit = defineEmits<{
  'order-change': [patch: SidebarOrder]
  'select-session': [id: string]
  'select-project': [id: string]
  'new-session': [projectGroupId: string]
  'delete-project': [projectGroupId: string, revision?: number, name?: string]
  'delete-session': [sessionId: string]
  'rename-session': [sessionId: string, title: string]
  'export-session': [sessionId: string, format: SessionExportFormat]
  'project-context-menu': [projectGroupId: string]
  'rename-project': [projectGroupId: string]
}>()

export type SessionExportFormat = CoreSessionExportFormat

// ---------------------------------------------------------------------------
// Group expand/collapse
// ---------------------------------------------------------------------------
const groupExpanded = reactive<Record<string, boolean>>({})
const groupCollapsed = reactive<Record<string, boolean>>(loadCollapsedProjectIds())
const pinnedProjectIds = ref<string[]>(loadPinnedProjectIds())
const pinnedSessionIds = ref<string[]>(loadPinnedSessionIds())
const projectOrderIds = ref<string[]>(loadOrderIds('order.projects'))
const sessionOrderIds = ref<Record<string, string[]>>(loadSessionOrderIds())
const dragState = ref<DragState | null>(null)
const dragOverTarget = ref<DragOverTarget | null>(null)
const editingSessionId = ref<string | null>(null)
const sessionNameDraft = ref('')
const searchQuery = ref('')
const searchExpanded = ref(false)
const searchInputRef = ref<HTMLInputElement | null>(null)
const dragImageRef = ref<HTMLElement | null>(null)
const normalizedQuery = computed(() => searchQuery.value.trim().toLocaleLowerCase())
const hasProjectData = computed(() => props.hasProjects ?? props.projectGroups.length > 0)

// ── 新会话条目入场（C14）：挂载时已在列表中的会话不播，之后新出现的会话淡入。
//    集合 setup 期捕获、只读，不引入响应式状态（会话列表变更频率极低）。
const initialSessionIds = new Set(props.projectGroups.flatMap((g) => g.sessions.map((s) => s.id)))
const vMotionEnter = motionEnterDirective

const filteredGroups = computed(() => {
  if (!hasProjectData.value) return []

  const query = normalizedQuery.value
  if (!query) return props.projectGroups

  return props.projectGroups.flatMap((group) => {
    const projectMatches = group.name.toLocaleLowerCase().includes(query)
    const sessions = projectMatches
      ? group.sessions
      : group.sessions.filter((session) => (session.title || '').toLocaleLowerCase().includes(query))
    if (!projectMatches && sessions.length === 0) return []
    return [{ ...group, sessions }]
  })
})

const orderedGroups = computed(() => {
  const groups = filteredGroups.value
  const groupsById = new Map(groups.map((group) => [group.id, group]))
  return normalizeOrder(groups.map((group) => group.id), previewProjectOrderIds())
    .flatMap((id) => {
      const group = groupsById.get(id)
      return group ? [group] : []
    })
})

const projectSections = computed(() => {
  if (!hasProjectData.value) return []

  const pinned = orderedGroups.value.flatMap((group) => {
    if (isPinned(group.id)) return [group]
    const sessions = orderedSessions(group, 'pinned').filter((session) => isSessionPinned(session.id))
    return sessions.length > 0 ? [{ ...group, sessions }] : []
  })
  const others = orderedGroups.value.filter((group) => !isPinned(group.id))
  return [
    { id: 'pinned', get label() { return t("置顶") }, groups: pinned },
    { id: 'default', get label() { return t("项目") }, groups: others },
  ].filter((section) => section.groups.length > 0)
})

/* user:“这里不再显示项目”+(最近只显示会话标题，仍用原会话 ID 和项目数据定位)。 */
const RECENT_SESSION_LIMIT = 12
const recentCollapsed = ref(false)

const recentEntriesAll = computed(() => {
  const entries: Array<{ session: SessionItem }> = []
  for (const group of orderedGroups.value) {
    for (const session of group.sessions) {
      entries.push({ session })
    }
  }
  const now = Date.now()
  return entries
    .map((entry) => {
      const timestamp = Date.parse(entry.session.updatedAt || entry.session.createdAt || '')
      return { ...entry, timestamp: Number.isFinite(timestamp) ? timestamp : now }
    })
    .sort((left, right) => right.timestamp - left.timestamp)
})

/* 完全折叠（不列内容）/ 完全展开（最多 12 条）。 */
const recentEntries = computed(() => (
  recentCollapsed.value ? [] : recentEntriesAll.value.slice(0, RECENT_SESSION_LIMIT)
))

/* ---- 分区级折叠：完全折叠（不列内容）/ 完全展开（项目全量） ---- */
const sectionCollapsed = reactive<Record<string, boolean>>({})

function isSectionCollapsed(sectionId: string): boolean {
  if (normalizedQuery.value) return false
  return Boolean(sectionCollapsed[sectionId])
}

// user:“再track目前最大卡顿因素是什么，然后修复”+(排序动效和渲染共用已经算好的可见顺序)。
const renderedProjectSections = computed(() => projectSections.value.map(section => ({
  ...section,
  visibleGroups: isSectionCollapsed(section.id) ? [] : section.groups.map(group => ({
    id: group.id, group, ...sessionRows(group, section.id),
  })),
})))

function toggleSectionCollapsed(sectionId: string): void {
  sectionCollapsed[sectionId] = !sectionCollapsed[sectionId]
}

function focusSearchInput() {
  searchExpanded.value = true
  void nextTick(() => searchInputRef.value?.focus())
}

function collapseSearchIfEmpty() {
  if (!normalizedQuery.value) searchExpanded.value = false
}

function loadPinnedProjectIds(): string[] {
  if (!props.pinStorageKey || typeof localStorage === 'undefined') return []
  try {
    const stored = JSON.parse(localStorage.getItem(props.pinStorageKey) || '[]')
    return Array.isArray(stored) ? stored.filter((id): id is string => typeof id === 'string') : []
  } catch {
    return []
  }
}

function readSidebarStorage(suffix: string): unknown {
  if (!props.pinStorageKey || typeof localStorage === 'undefined') return null
  try {
    return JSON.parse(localStorage.getItem(`${props.pinStorageKey}.${suffix}`) || 'null')
  } catch {
    return null
  }
}

function loadOrderIds(suffix: string): string[] {
  const stored = readSidebarStorage(suffix)
  return Array.isArray(stored)
    ? stored.filter((id): id is string => typeof id === 'string')
    : []
}

function loadSessionOrderIds(): Record<string, string[]> {
  const stored = readSidebarStorage('order.sessions')
  if (!stored || typeof stored !== 'object' || Array.isArray(stored)) return {}

  const result: Record<string, string[]> = {}
  for (const [groupId, ids] of Object.entries(stored)) {
    if (Array.isArray(ids)) {
      result[groupId] = ids.filter((id): id is string => typeof id === 'string')
    }
  }
  return result
}

function persistSidebarOrder(suffix: string, value: unknown): void {
  if (!props.pinStorageKey || typeof localStorage === 'undefined') return
  try {
    localStorage.setItem(`${props.pinStorageKey}.${suffix}`, JSON.stringify(value))
  } catch {
    // Manual order remains available until reload when browser storage fails.
  }
}

function normalizeOrder(ids: string[], preferred: readonly string[]): string[] {
  const available = new Set(ids)
  const seen = new Set<string>()
  const result: string[] = []

  for (const id of preferred) {
    if (available.has(id) && !seen.has(id)) {
      seen.add(id)
      result.push(id)
    }
  }
  for (const id of ids) {
    if (!seen.has(id)) {
      seen.add(id)
      result.push(id)
    }
  }
  return result
}

function normalizeSessionOrder(sessions: readonly SessionItem[], preferred: readonly string[]): string[] {
  const available = new Set(sessions.map((session) => session.id))
  const seen = new Set<string>()
  const result: string[] = []
  const newestFirst = sessions
    .map((session, index) => ({
      id: session.id,
      index,
      createdAt: Date.parse(session.createdAt || ''),
    }))
    .sort((left, right) => {
      const leftTime = Number.isFinite(left.createdAt) ? left.createdAt : 0
      const rightTime = Number.isFinite(right.createdAt) ? right.createdAt : 0
      return rightTime - leftTime || left.index - right.index
    })

  // Newly discovered sessions are placed above any persisted/manual order.
  // This keeps drag ordering stable while ensuring a freshly created session
  // never appears at the bottom of the project.
  for (const session of newestFirst) {
    if (!preferred.includes(session.id) && !seen.has(session.id)) {
      seen.add(session.id)
      result.push(session.id)
    }
  }
  for (const id of preferred) {
    if (available.has(id) && !seen.has(id)) {
      seen.add(id)
      result.push(id)
    }
  }
  for (const session of newestFirst) {
    if (!seen.has(session.id)) {
      seen.add(session.id)
      result.push(session.id)
    }
  }
  return result
}

function moveId(ids: readonly string[], sourceId: string, targetId: string, position: DragPosition): string[] {
  const sourceIndex = ids.indexOf(sourceId)
  const targetIndex = ids.indexOf(targetId)
  if (sourceIndex < 0 || targetIndex < 0 || sourceId === targetId) return [...ids]

  const next = [...ids]
  next.splice(sourceIndex, 1)
  const nextTargetIndex = next.indexOf(targetId)
  next.splice(nextTargetIndex + (position === 'after' ? 1 : 0), 0, sourceId)
  return next
}

function previewProjectOrderIds(): string[] {
  const current = normalizeOrder(props.projectGroups.map((group) => group.id), projectOrderIds.value)
  const state = dragState.value
  const target = dragOverTarget.value
  if (
    !state
    || state.kind !== 'project'
    || !target
    || target.kind !== 'project'
    || target.sectionId !== state.sectionId
  ) return current
  return moveId(current, state.id, target.id, target.position)
}

function dropPosition(event: DragEvent): DragPosition {
  const element = event.currentTarget as HTMLElement | null
  if (!element) return 'before'
  const rect = element.getBoundingClientRect()
  return event.clientY >= rect.top + rect.height / 2 ? 'after' : 'before'
}

function sameOrder(left: readonly string[], right: readonly string[]): boolean {
  return left.length === right.length && left.every((id, index) => id === right[index])
}

function syncOrderWithProps(groups: ProjectGroup[]): void {
  const nextProjects = normalizeOrder(groups.map((group) => group.id), props.sharedOrder ? props.sharedOrder.projectIds || [] : projectOrderIds.value)
  if (!sameOrder(nextProjects, projectOrderIds.value)) projectOrderIds.value = nextProjects

  const nextSessions = { ...sessionOrderIds.value }
  let changed = false
  for (const group of groups) {
    const current = sessionOrderIds.value[group.id] || []
    const preferred = props.sharedOrder ? props.sharedOrder.sessionOrders?.[group.id] || [] : current
    const next = normalizeSessionOrder(group.sessions, preferred)
    if (!sameOrder(next, current)) {
      nextSessions[group.id] = next
      changed = true
    }
  }
  if (changed) sessionOrderIds.value = nextSessions
}

watch(() => props.projectGroups, syncOrderWithProps, { immediate: true })
watch(() => props.sharedOrder, value => {
  if (!value) return
  projectOrderIds.value = [...(value.projectIds || [])]
  sessionOrderIds.value = { ...(value.sessionOrders || {}) }
  pinnedProjectIds.value = [...(value.pinnedProjects || [])]
  pinnedSessionIds.value = [...(value.pinnedSessions || [])]
  syncOrderWithProps(props.projectGroups)
}, { immediate: true })

function isPinned(groupId: string): boolean {
  return pinnedProjectIds.value.includes(groupId)
}

function toggleProjectPin(groupId: string) {
  pinnedProjectIds.value = isPinned(groupId)
    ? pinnedProjectIds.value.filter((id) => id !== groupId)
    : [...pinnedProjectIds.value, groupId]
  emit('order-change', { pinnedProjects: pinnedProjectIds.value })
  if (!props.pinStorageKey || typeof localStorage === 'undefined') return
  try {
    localStorage.setItem(props.pinStorageKey, JSON.stringify(pinnedProjectIds.value))
  } catch {
    // Pinning still works for this session when browser storage is unavailable.
  }
}

function loadCollapsedProjectIds(): Record<string, boolean> {
  if (!props.pinStorageKey || typeof localStorage === 'undefined') return {}
  try {
    const stored = JSON.parse(localStorage.getItem(`${props.pinStorageKey}.collapsed`) || '[]')
    if (!Array.isArray(stored)) return {}
    const map: Record<string, boolean> = {}
    for (const id of stored) {
      if (typeof id === 'string') map[id] = true
    }
    return map
  } catch {
    return {}
  }
}

function isCollapsed(groupId: string): boolean {
  if (normalizedQuery.value) return false
  return !!groupCollapsed[groupId]
}

function toggleProjectCollapse(groupId: string) {
  if (groupCollapsed[groupId]) {
    delete groupCollapsed[groupId]
  } else {
    groupCollapsed[groupId] = true
  }
  if (!props.pinStorageKey || typeof localStorage === 'undefined') return
  try {
    const ids = Object.keys(groupCollapsed)
    localStorage.setItem(`${props.pinStorageKey}.collapsed`, JSON.stringify(ids))
  } catch {
    // Collapse still works for this session when browser storage is unavailable.
  }
}

function loadPinnedSessionIds(): string[] {
  if (!props.pinStorageKey || typeof localStorage === 'undefined') return []
  try {
    const stored = JSON.parse(localStorage.getItem(`${props.pinStorageKey}.sessions`) || '[]')
    return Array.isArray(stored) ? stored.filter((id): id is string => typeof id === 'string') : []
  } catch {
    return []
  }
}

function isSessionPinned(sessionId: string): boolean {
  return pinnedSessionIds.value.includes(sessionId)
}

function toggleSessionPin(sessionId: string) {
  pinnedSessionIds.value = isSessionPinned(sessionId)
    ? pinnedSessionIds.value.filter((id) => id !== sessionId)
    : [...pinnedSessionIds.value, sessionId]
  emit('order-change', { pinnedSessions: pinnedSessionIds.value })
  if (!props.pinStorageKey || typeof localStorage === 'undefined') return
  try {
    localStorage.setItem(`${props.pinStorageKey}.sessions`, JSON.stringify(pinnedSessionIds.value))
  } catch {
    // Session pinning remains available until reload.
  }
}

function findSession(sessionId: string): SessionItem | undefined {
  for (const group of props.projectGroups) {
    const session = group.sessions.find((item) => item.id === sessionId)
    if (session) return session
  }
  return undefined
}

function selectSession(sessionId: string): void {
  closeContextMenu()
  cancelSessionRename()
  emit('select-session', sessionId)
}

function projectMenuOwner(sectionId: string, groupId: string): string {
  return `project:${sectionId}:${groupId}`
}

function sessionMenuOwner(sessionId: string): string {
  return `session:${sessionId}`
}

function contextMenuAttributes(attribute: string, value: string): Record<string, string> {
  return { [attribute]: value }
}

function projectMenuEntries(group: ProjectGroup): ContextMenuEntry[] {
  const entries: ContextMenuEntry[] = []
  if (props.allowProjectNewSession && group.canManage !== false) {
    entries.push({
      id: 'new-session',
      label: isProjectBusy(group.id) ? t("正在创建…") : defaultUiText(props.newSessionLabel, "新建会话"),
      icon: MessageSquarePlus,
      disabled: isProjectBusy(group.id),
      attributes: contextMenuAttributes('data-project-new', group.id),
      action: () => emit('new-session', group.id),
    })
  }
  entries.push({
    id: 'pin',
    label: isPinned(group.id) ? t("取消置顶") : t("置顶项目"),
    icon: isPinned(group.id) ? PinOff : Pin,
    attributes: contextMenuAttributes('data-project-pin', group.id),
    action: () => toggleProjectPin(group.id),
  })
  if (group.sessions.length > props.projectSessionLimit && props.projectSessionLimit > 0) {
    entries.push({
      id: 'fold',
      label: groupExpanded[group.id] ? t("收起会话") : t("展开全部会话"),
      action: () => toggleGroupExpand(group.id),
    })
  }
  if (props.allowProjectContextMenu && group.canManage !== false) {
    entries.push({
      id: 'rename',
      get label() { return t("重命名") },
      icon: Pencil,
      attributes: contextMenuAttributes('data-project-rename', group.id),
      action: () => emit('rename-project', group.id),
    })
    if (props.allowProjectSettings) {
      entries.push({
        id: 'settings',
        get label() { return t("项目设置") },
        icon: Settings,
        action: () => emit('project-context-menu', group.id),
      })
    }
  }
  if (props.allowProjectDelete && group.canManage !== false) {
    const { id, name, revision } = group
    entries.push(
      { type: 'separator', id: 'project-danger-separator' },
      {
        id: 'delete',
        get label() { return t("删除项目") },
        icon: Trash2,
        destructive: true,
        action: () => emit('delete-project', id, revision, name),
      },
    )
  }
  return entries
}

function openProjectContextMenu(sectionId: string, group: ProjectGroup, event: MouseEvent): void {
  const ownerId = projectMenuOwner(sectionId, group.id)
  const items = projectMenuEntries(group)
  if (!items.length) return
  openContextMenu({
    event,
    items,
    ownerId,
    ariaLabel: t("{0} 项目操作", { 0: group.name }),
    panelAttributes: contextMenuAttributes('data-project-menu', group.id),
  })
}

function handleProjectContextMenu(sectionId: string, group: ProjectGroup, event: MouseEvent): void {
  if (!props.allowProjectContextMenu || group.canManage === false) {
    event.preventDefault()
    event.stopPropagation()
    return
  }
  openProjectContextMenu(sectionId, group, event)
}

function toggleProjectMenu(sectionId: string, group: ProjectGroup, event: MouseEvent): void {
  const ownerId = projectMenuOwner(sectionId, group.id)
  if (isContextMenuOpen(ownerId)) {
    closeContextMenu()
    return
  }
  openProjectContextMenu(sectionId, group, event)
}

function toggleSessionMenu(sessionId: string, event: MouseEvent): void {
  const ownerId = sessionMenuOwner(sessionId)
  if (isContextMenuOpen(ownerId)) {
    closeContextMenu()
    return
  }
  const session = findSession(sessionId)
  if (!session) return
  openContextMenu({
    event,
    items: sessionMenuEntries(sessionId),
    ownerId,
    ariaLabel: t("{0} 会话操作", { 0: session.title || `Session ${sessionId.slice(0, 8)}` }),
    panelAttributes: contextMenuAttributes('data-session-menu', sessionId),
  })
}

function sessionMenuEntries(sessionId: string): ContextMenuEntry[] {
  return [
    {
      id: 'pin',
      label: isSessionPinned(sessionId) ? t("取消置顶") : t("置顶会话"),
      icon: isSessionPinned(sessionId) ? PinOff : Pin,
      attributes: {
        ...contextMenuAttributes('data-session-menu-pin', sessionId),
        'aria-pressed': isSessionPinned(sessionId),
      },
      action: () => toggleSessionPin(sessionId),
    },
    {
      id: 'rename',
      get label() { return t("重命名") },
      icon: Pencil,
      attributes: contextMenuAttributes('data-session-menu-rename', sessionId),
      action: () => startSessionRename(sessionId),
    },
    {
      type: 'submenu',
      id: 'export',
      get label() { return t("导出") },
      panelAttributes: contextMenuAttributes('data-session-export-menu', sessionId),
      attributes: contextMenuAttributes('data-session-menu-export', sessionId),
      children: [
        { type: 'label', get label() { return t("文本记录") } },
        { id: 'markdown', label: 'Markdown', attributes: { 'data-session-export-format': 'markdown' }, action: () => exportSession(sessionId, 'markdown') },
        { id: 'txt', label: 'TXT', attributes: { 'data-session-export-format': 'txt' }, action: () => exportSession(sessionId, 'txt') },
        { id: 'jsonl', label: 'JSONL', attributes: { 'data-session-export-format': 'jsonl' }, action: () => exportSession(sessionId, 'jsonl') },
        { id: 'handoff', label: 'Agent Handoff', attributes: { 'data-session-export-format': 'handoff', 'data-session-export-handoff': sessionId }, action: () => exportSession(sessionId, 'handoff') },
        { type: 'separator', id: 'export-separator' },
        { id: 'zip', get label() { return t("完整归档") }, attributes: { 'data-session-export-format': 'zip', 'data-session-export-full': sessionId }, action: () => exportSession(sessionId, 'zip') },
      ],
    },
    ...(props.allowSessionDelete ? [
      { type: 'separator' as const, id: 'session-danger-separator' },
      {
        id: 'delete',
        get label() { return t("删除") },
        icon: Trash2,
        destructive: true,
        attributes: contextMenuAttributes('data-session-menu-delete', sessionId),
        action: () => emit('delete-session', sessionId),
      },
    ] : []),
  ]
}

function handleSessionContextMenu(sessionId: string, event: MouseEvent): void {
  // During inline rename the input must keep its browser editing menu.
  if (editingSessionId.value === sessionId) return
  if (!props.allowSessionContextMenu) {
    event.preventDefault()
    event.stopPropagation()
    return
  }
  const session = findSession(sessionId)
  if (!session) return
  openContextMenu({
    event,
    items: sessionMenuEntries(sessionId),
    ownerId: sessionMenuOwner(sessionId),
    ariaLabel: t("{0} 会话操作", { 0: session.title || `Session ${sessionId.slice(0, 8)}` }),
    panelAttributes: contextMenuAttributes('data-session-menu', sessionId),
  })
}

function exportSession(sessionId: string, format: SessionExportFormat): void {
  closeContextMenu()
  emit('export-session', sessionId, format)
}

function startSessionRename(sessionId: string): void {
  const session = findSession(sessionId)
  if (!session) return
  closeContextMenu()
  editingSessionId.value = sessionId
  sessionNameDraft.value = session.title || `Session ${sessionId.slice(0, 8)}`
  void nextTick(() => {
    const input = document.querySelector<HTMLInputElement>('[data-session-name-input]')
    input?.focus()
    input?.select()
  })
}

function cancelSessionRename(): void {
  editingSessionId.value = null
  sessionNameDraft.value = ''
}

function commitSessionRename(sessionId: string): void {
  const session = findSession(sessionId)
  const title = sessionNameDraft.value.trim()
  if (!session || !title || title === (session.title || `Session ${sessionId.slice(0, 8)}`)) {
    cancelSessionRename()
    return
  }
  cancelSessionRename()
  emit('rename-session', sessionId, title)
}

watch(() => props.activeSessionId, () => {
  closeContextMenu()
  cancelSessionRename()
})

onBeforeUnmount(() => {
  const ownerId = contextMenuState.ownerId || ''
  if (ownerId.startsWith('project:') || ownerId.startsWith('session:')) closeContextMenu()
})

watch(() => props.projectGroups, () => {
  const ownerId = contextMenuState.ownerId || ''
  if (ownerId.startsWith('session:') && !findSession(ownerId.slice('session:'.length))) {
    closeContextMenu()
  }
  if (editingSessionId.value && !findSession(editingSessionId.value)) cancelSessionRename()
  if (ownerId.startsWith('project:')) {
    const projectId = ownerId.slice(ownerId.lastIndexOf(':') + 1)
    if (!props.projectGroups.some((group) => group.id === projectId)) closeContextMenu()
  }
})

function toggleGroupExpand(groupId: string) {
  groupExpanded[groupId] = !groupExpanded[groupId]
}

function isProjectBusy(projectId: string): boolean {
  return props.busyProjectIds.includes(projectId)
}

function setTransparentDragImage(dataTransfer: DataTransfer): void {
  const dragImage = dragImageRef.value
  if (dragImage) dataTransfer.setDragImage(dragImage, 0, 0)
}

function startProjectDrag(groupId: string, sectionId: string, event: DragEvent): void {
  if (normalizedQuery.value) {
    event.preventDefault()
    return
  }
  dragState.value = { kind: 'project', id: groupId, sectionId }
  dragOverTarget.value = null
  if (event.dataTransfer) {
    event.dataTransfer.effectAllowed = 'move'
    event.dataTransfer.setData('text/plain', `project:${groupId}`)
    setTransparentDragImage(event.dataTransfer)
  }
}

function startSessionDrag(groupId: string, sessionId: string, sectionId: string, event: DragEvent): void {
  if (normalizedQuery.value) {
    event.preventDefault()
    return
  }
  dragState.value = { kind: 'session', id: sessionId, groupId, sectionId }
  dragOverTarget.value = null
  if (event.dataTransfer) {
    event.dataTransfer.effectAllowed = 'move'
    event.dataTransfer.setData('text/plain', `session:${groupId}:${sessionId}`)
    setTransparentDragImage(event.dataTransfer)
  }
}

function isDragging(
  kind: DragState['kind'],
  id: string,
  groupId?: string,
  sectionId?: string,
): boolean {
  const state = dragState.value
  if (!state || state.kind !== kind || state.id !== id) return false
  if (groupId !== undefined && (!('groupId' in state) || state.groupId !== groupId)) return false
  return sectionId === undefined || state.sectionId === sectionId
}

function handleProjectDragOver(groupId: string, sectionId: string, event: DragEvent): void {
  const state = dragState.value
  if (!state || state.kind !== 'project' || state.sectionId !== sectionId || state.id === groupId) return
  event.preventDefault()
  if (event.dataTransfer) event.dataTransfer.dropEffect = 'move'
  setDragOverTarget({
    kind: 'project',
    id: groupId,
    sectionId,
    position: dropPosition(event),
  })
}

function handleSessionDragOver(groupId: string, sessionId: string, sectionId: string, event: DragEvent): void {
  const state = dragState.value
  if (
    !state
    || state.kind !== 'session'
    || state.groupId !== groupId
    || state.sectionId !== sectionId
    || state.id === sessionId
  ) return
  event.preventDefault()
  if (event.dataTransfer) event.dataTransfer.dropEffect = 'move'
  setDragOverTarget({
    kind: 'session',
    id: sessionId,
    groupId,
    sectionId,
    position: dropPosition(event),
  })
}

function setDragOverTarget(next: DragOverTarget): void {
  const current = dragOverTarget.value
  if (
    current
    && current.kind === next.kind
    && current.id === next.id
    && current.groupId === next.groupId
    && current.sectionId === next.sectionId
    && current.position === next.position
  ) return
  dragOverTarget.value = next
}

function finishDrag(): void {
  dragState.value = null
  dragOverTarget.value = null
}

function dropProject(groupId: string, sectionId: string): void {
  const state = dragState.value
  if (!state || state.kind !== 'project' || state.sectionId !== sectionId) {
    finishDrag()
    return
  }

  const target = dragOverTarget.value
  const hasPreviewTarget = target?.kind === 'project'
    && target.sectionId === sectionId
    && target.id !== state.id
  const targetId = hasPreviewTarget && target ? target.id : (groupId === state.id ? null : groupId)
  if (!targetId) {
    finishDrag()
    return
  }
  const position = hasPreviewTarget && target ? target.position : 'before'
  const current = normalizeOrder(props.projectGroups.map((group) => group.id), projectOrderIds.value)
  const next = moveId(current, state.id, targetId, position)
  if (next.some((id, index) => id !== current[index])) {
    projectOrderIds.value = next
    persistSidebarOrder('order.projects', next)
    emit('order-change', { projectIds: next })
  }
  finishDrag()
}

function dropSession(groupId: string, sessionId: string, sectionId: string): void {
  const state = dragState.value
  if (
    !state
    || state.kind !== 'session'
    || state.groupId !== groupId
    || state.sectionId !== sectionId
  ) {
    finishDrag()
    return
  }

  const group = props.projectGroups.find((item) => item.id === groupId)
  if (!group) {
    finishDrag()
    return
  }
  const target = dragOverTarget.value
  const hasPreviewTarget = target?.kind === 'session'
    && target.groupId === groupId
    && target.sectionId === sectionId
    && target.id !== state.id
  const targetId = hasPreviewTarget && target ? target.id : (sessionId === state.id ? null : sessionId)
  if (!targetId) {
    finishDrag()
    return
  }
  const position = hasPreviewTarget && target ? target.position : 'before'
  const current = orderedSessionIds(group)
  const next = moveId(current, state.id, targetId, position)
  if (next.some((id, index) => id !== current[index])) {
    sessionOrderIds.value = { ...sessionOrderIds.value, [groupId]: next }
    persistSidebarOrder('order.sessions', sessionOrderIds.value)
    emit('order-change', { sessionOrders: { [groupId]: next } })
  }
  finishDrag()
}

function orderedSessionIds(group: ProjectGroup): string[] {
  return normalizeSessionOrder(group.sessions, sessionOrderIds.value[group.id] || [])
}

function previewSessionOrderIds(group: ProjectGroup, sectionId = 'default'): string[] {
  const current = orderedSessionIds(group)
  const state = dragState.value
  const target = dragOverTarget.value
  if (
    !state
    || state.kind !== 'session'
    || state.groupId !== group.id
    || state.sectionId !== sectionId
    || !target
    || target.kind !== 'session'
    || target.groupId !== group.id
    || target.sectionId !== sectionId
  ) return current
  return moveId(current, state.id, target.id, target.position)
}

function orderedSessions(group: ProjectGroup, sectionId = 'default'): SessionItem[] {
  const sessionsById = new Map(group.sessions.map((session) => [session.id, session]))
  const orderedIds = previewSessionOrderIds(group, sectionId)
  const visibleIds = sectionId === 'default' && !isPinned(group.id)
    ? orderedIds.filter((id) => !isSessionPinned(id))
    : orderedIds
  return visibleIds.flatMap((id) => {
    const session = sessionsById.get(id)
    return session ? [session] : []
  })
}

function isSessionPinProjection(group: ProjectGroup, sectionId: string): boolean {
  return sectionId === 'pinned' && !isPinned(group.id)
}

function sessionRows(group: ProjectGroup, sectionId: string): { sessions: SessionItem[]; hidden: number } {
  const ordered = orderedSessions(group, sectionId)
  if (
    isSessionPinProjection(group, sectionId)
    || normalizedQuery.value
    || props.projectSessionLimit <= 0
    || groupExpanded[group.id]
  ) return { sessions: ordered, hidden: 0 }
  return {
    sessions: ordered.slice(0, props.projectSessionLimit),
    hidden: Math.max(0, ordered.length - props.projectSessionLimit),
  }
}

function isGroupActive(group: ProjectGroup): boolean {
  return group.sessions.some((s) => s.id === props.activeSessionId)
}

function statusClass(status: string): string {
  const s = status.toLowerCase()
  if (s === 'running') return 'running'
  if (s === 'paused') return 'paused'
  if (s === 'completed' || s === 'done') return 'completed'
  if (s === 'failed' || s === 'error') return 'failed'
  if (s === 'waiting' || s === 'pending') return 'waiting'
  // 状态 b：主代理已结束、子代理仍在运行 —— 走等待配方（安静、非转圈）
  if (s === 'sub_agents') return 'sub_agents'
  if (s === 'idle' || s === 'active') return 'idle'
  return ''
}

function shouldShowStatus(session: SessionItem): boolean {
  const status = session.status?.toLowerCase()
  return status === 'running'
    || ((status === 'completed' || status === 'done')
      && (props.unreadCompletionIds?.has(session.id) ?? true))
    || status === 'waiting'
    || status === 'pending'
    || status === 'sub_agents'
    || status === 'paused'
    || status === 'failed'
    || status === 'error'
}

function statusLabel(status: string): string {
  const s = status.toLowerCase()
  if (s === 'running') return t("运行中")
  if (s === 'paused') return t("已暂停")
  if (s === 'completed' || s === 'done') return t("已完成")
  if (s === 'failed' || s === 'error') return t("失败")
  if (s === 'waiting' || s === 'pending') return t("等待中")
  if (s === 'sub_agents') return t("子代理运行中")
  if (s === 'idle' || s === 'active') return t("空闲")
  return status
}

</script>

<style scoped>
.conversation-more {
  width: 100%;
  height: var(--sidebar-row-height);
  padding: 0 var(--space-2);
  border-radius: var(--sidebar-row-radius);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: transparent;
  color: var(--sidebar-text-muted);
  font-size: var(--sidebar-font);
  font-weight: 400;
  line-height: var(--sidebar-line-height-item);
  text-align: center;
}
.conversation-more:hover {
  background: color-mix(in srgb, var(--theme-backdrop-text) var(--alpha-hover), transparent);
  color: var(--theme-backdrop-text);
}
.sidebar-project-empty {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 0;
  padding: var(--space-1) var(--space-2);
  color: var(--sidebar-text-muted);
  font-size: var(--sidebar-font-section);
}
.sidebar-project-empty-action {
  height: var(--sidebar-row-height);
  min-height: var(--sidebar-row-height);
  padding: 0 var(--space-2);
  border: 0;
  border-radius: var(--sidebar-row-radius);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: transparent;
  color: var(--theme-backdrop-text);
  font: inherit;
  font-size: var(--sidebar-font);
  font-weight: 400;
  cursor: pointer;
}
.sidebar-project-empty-action:hover,
.sidebar-project-empty-action:focus-visible {
  background: color-mix(in srgb, var(--theme-backdrop-text) var(--alpha-hover), transparent);
}
.sidebar-project-empty-action:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
.project-name {
  width: 100%;
  padding: 0;
  border: 0;
  background: transparent;
  font: inherit;
  text-align: left;
}
</style>
