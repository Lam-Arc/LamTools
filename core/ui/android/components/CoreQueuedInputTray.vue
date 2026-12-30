<script setup lang="ts">
import SundayStatusMark from '@/components/SundayStatusMark.vue'
import { computed, ref, useId, watch } from 'vue'

import { t } from '@/i18n/index.ts'

import { ChevronDown, Goal  } from 'lucide-vue-next'
import type { CoreGoal } from '@/durable/types.ts'

export interface CoreQueuedInputTrayItem {
  id: string
  text: string
  status?: string
  position?: number
}

const props = defineProps<{
  items: CoreQueuedInputTrayItem[]
  goal?: CoreGoal | null
  editingId?: string | null
  draft?: string
  canGuide?: boolean
  submittingIds?: Set<string>
  error?: string
}>()

const emit = defineEmits<{
  edit: [item: CoreQueuedInputTrayItem]
  save: [item: CoreQueuedInputTrayItem]
  cancel: []
  delete: [item: CoreQueuedInputTrayItem]
  guide: [item: CoreQueuedInputTrayItem]
  'cancel-goal': [goal: CoreGoal]
  'update:draft': [value: string]
  reorder: [items: CoreQueuedInputTrayItem[]]
}>()

// user:“点击后将小栏折叠到一行高，变成倒V”+(按实际行数显示按钮，收起时保留目标或首条排队消息)。
const folded = ref(false)
const rowsId = useId()
const hasMultipleRows = computed(() => props.items.length + Number(Boolean(props.goal)) > 1)
watch(hasMultipleRows, multiple => {
  if (!multiple) folded.value = false
})

function inputValue(event: Event): string {
  return (event.target as HTMLInputElement | null)?.value ?? ''
}

function isSubmitting(itemId: string): boolean {
  return props.submittingIds?.has(itemId) === true
}

// user:“排队项可拖拽上下移动重新排序”+(行内 HTML5 拖拽：按住行拖到目标位置，
//   上下半区决定插到目标行之前还是之后；松手提交一份完整新顺序，顺序没变不提交)。
const draggingId = ref('')
/** 拖拽悬停目标：id + 是否插到该行之前，用来画插入线。 */
const dropHint = ref<{ id: string; before: boolean } | null>(null)

function canDrag(item: CoreQueuedInputTrayItem): boolean {
  return item.status === 'queued' && !isSubmitting(item.id) && props.editingId !== item.id
}

function onDragStart(item: CoreQueuedInputTrayItem, event: DragEvent): void {
  if (!canDrag(item)) {
    event.preventDefault()
    return
  }
  draggingId.value = item.id
  event.dataTransfer?.setData('text/plain', item.id)
  if (event.dataTransfer) event.dataTransfer.effectAllowed = 'move'
}

function onDragOver(item: CoreQueuedInputTrayItem, event: DragEvent): void {
  if (!draggingId.value || draggingId.value === item.id) return
  event.preventDefault()
  if (event.dataTransfer) event.dataTransfer.dropEffect = 'move'
  const bounds = (event.currentTarget as HTMLElement | null)?.getBoundingClientRect()
  const before = bounds ? (event.clientY - bounds.top) < bounds.height / 2 : true
  dropHint.value = dropHint.value?.id === item.id && dropHint.value.before === before
    ? dropHint.value
    : { id: item.id, before }
}

function onDragLeave(item: CoreQueuedInputTrayItem): void {
  if (dropHint.value?.id === item.id) dropHint.value = null
}

function onDrop(item: CoreQueuedInputTrayItem, event: DragEvent): void {
  event.preventDefault()
  const hint = dropHint.value
  dropHint.value = null
  const draggedId = draggingId.value || event.dataTransfer?.getData('text/plain') || ''
  draggingId.value = ''
  if (!draggedId || draggedId === item.id) return
  const others = props.items.filter(candidate => candidate.id !== draggedId)
  const targetIndex = others.findIndex(candidate => candidate.id === item.id)
  if (targetIndex < 0) return
  const insertIndex = hint?.before ? targetIndex : targetIndex + 1
  const dragged = props.items.find(candidate => candidate.id === draggedId)
  if (!dragged) return
  const next = [...others.slice(0, insertIndex), dragged, ...others.slice(insertIndex)]
  if (next.every((candidate, index) => candidate.id === props.items[index]?.id)) return
  emit('reorder', next)
}

function moveItem(item: CoreQueuedInputTrayItem, offset: number): void {
  const index = props.items.findIndex(candidate => candidate.id === item.id)
  const target = index + offset
  if (index < 0 || target < 0 || target >= props.items.length || !canDrag(item) || !canDrag(props.items[target])) return
  const next = [...props.items]
  ;[next[index], next[target]] = [next[target], next[index]]
  emit('reorder', next)
}

function onDragEnd(): void {
  draggingId.value = ''
  dropHint.value = null
}
</script>

<template>
  <div
    v-if="goal || items.length"
    class="core-queued-input-tray core-guidance-queue-panel composer-surface message-surface-edge"
    :data-status="goal?.status"
    role="group"
    :aria-label="t('目标与待发送输入')"
  >
    <button
      v-if="hasMultipleRows"
      class="core-queued-input-fold"
      type="button"
      :aria-label="folded ? t('展开') : t('折叠')"
      :aria-controls="rowsId"
      :aria-expanded="!folded"
      @click="folded = !folded"
    >
      <ChevronDown :size="12" :stroke-width="2" aria-hidden="true" />
    </button>
    <p v-if="error" class="mobile-queue-error" role="alert">{{ error }}</p>
    <div :id="rowsId" class="core-queued-input-rows">
      <div v-if="goal" class="core-queued-goal-row" :data-status="goal.status" role="status">
        <span class="core-queued-goal-icon" aria-hidden="true"><SundayStatusMark :kind="goal.status === 'blocked' ? 'paused' : 'loading'" :size="15" /></span>
        <span class="core-queued-goal-objective" :title="goal.objective">{{ goal.objective }}</span>
        <span class="core-queued-goal-status">{{ goal.status === 'blocked' ? t("已暂停") : t("进行中") }}</span>
        <button type="button" class="core-queued-goal-cancel" @click="emit('cancel-goal', goal)">{{ t("取消") }}</button>
      </div>
      <div
        v-for="(item, index) in items"
        v-show="!folded || (!goal && index === 0)"
        :key="item.id"
        class="core-queued-input-row"
        :class="{
          'is-editing': editingId === item.id,
          'is-dragging': draggingId === item.id,
          'is-drop-before': dropHint?.id === item.id && dropHint.before,
          'is-drop-after': dropHint?.id === item.id && !dropHint.before,
        }"
        :draggable="canDrag(item)"
        :aria-label="t('排队项，可拖拽调整顺序')"
        @dragstart="onDragStart(item, $event)"
        @dragover="onDragOver(item, $event)"
        @dragleave="onDragLeave(item)"
        @drop="onDrop(item, $event)"
        @dragend="onDragEnd"
      >
        <div class="core-queued-input-copy">
          <span class="core-queued-input-status" :title="t('拖拽调整顺序')">{{ item.position || index + 1 }}.</span>
          <input
            v-if="editingId === item.id"
            :value="draft"
            class="core-queued-input-edit"
            :data-queued-input-edit="item.id"
            @input="emit('update:draft', inputValue($event))"
            @blur="emit('save', item)"
            @keydown.enter.prevent="emit('save', item)"
            @keydown.esc.prevent="emit('cancel')"
          />
          <span v-else class="core-queued-input-text" :title="item.text">{{ item.text }}</span>
        </div>
        <div class="core-queued-input-actions">
          <!-- 折叠态：省略号指示器 -->
          <!-- user:“确保视觉、功能和交互不退化”+(省略号只是装饰，不应成为可点击或提交表单的控件)。 -->
          <span class="core-queued-input-ellipsis" aria-hidden="true">
            <svg viewBox="0 0 16 4" aria-hidden="true" class="ellipsis-icon">
              <circle cx="2" cy="2" r="1.5" fill="currentColor" />
              <circle cx="8" cy="2" r="1.5" fill="currentColor" />
              <circle cx="14" cy="2" r="1.5" fill="currentColor" />
            </svg>
          </span>
          <!-- 展开态：三个操作按钮 -->
          <div class="core-queued-input-buttons">
            <button v-if="items.length > 1" class="core-queued-input-action" type="button" :disabled="index === 0 || !canDrag(item) || !canDrag(items[index - 1])" :aria-label="t('上移')" @click="moveItem(item, -1)">↑</button>
            <button v-if="items.length > 1" class="core-queued-input-action" type="button" :disabled="index === items.length - 1 || !canDrag(item) || !canDrag(items[index + 1])" :aria-label="t('下移')" @click="moveItem(item, 1)">↓</button>
            <button
              class="core-queued-input-action core-queued-input-delete"
              type="button"
              :disabled="item.status === 'dispatching' || isSubmitting(item.id)"
              :title="t('删除')"
              :aria-label="t('删除待发送内容')"
              @click="emit('delete', item)"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="M18 6 6 18M6 6l12 12" />
              </svg>
            </button>
            <button
              class="core-queued-input-action"
              type="button"
              :disabled="item.status !== 'queued' || isSubmitting(item.id)"
              :title="t('编辑')"
              :aria-label="t('编辑待发送内容')"
              @click="emit('edit', item)"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="M12 20h9" />
                <path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L8 18l-4 1 1-4 11.5-11.5Z" />
              </svg>
            </button>
            <button
              class="core-queued-input-action mobile-queue-guide"
              type="button"
              :disabled="!canGuide || item.status !== 'queued' || isSubmitting(item.id)"
              :aria-label="t('作为引导发送')"
              @click="emit('guide', item)"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="M12 19V5M5 12l7-7 7 7" />
              </svg>
              <span class="mobile-queue-guide-label">{{ t("发送引导") }}</span>
            </button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* ===== Goal and queued input panel, attached to the composer ===== */

.core-queued-input-tray {
  /* user:“上面的小栏 磨砂玻璃化”+(用输入区同色的半透明底板和背景模糊，让前景文字保持清晰)。 */
  --composer-surface-fill: color-mix(in srgb, var(--theme-composer-solid, var(--theme-composer-background)) 68%, transparent);
  --composer-surface-image: none;
  --composer-surface-filter: blur(var(--space-3));
  position: relative;
  margin: 0;
  /* user:“只在上面拼接一个下方不是圆角的矩形，上边是圆角”+(托盘只开上圆角，
     下方直角贴在输入栏上沿；宽度由输入栏上方的共享挂载点收窄)。 */
  border-radius: var(--composer-radius, var(--radius-lg)) var(--composer-radius, var(--radius-lg)) 0 0;
  corner-shape: var(--sunday-g2-corner, superellipse(2));
}

@supports not ((backdrop-filter: blur(1px)) or (-webkit-backdrop-filter: blur(1px))) {
  .core-queued-input-tray {
    --composer-surface-fill: color-mix(in srgb, var(--theme-composer-solid, var(--theme-composer-background)) 90%, transparent);
  }
}

.core-queued-input-rows {
  max-height: min(30dvh, 192px);
  overflow: auto;
  border-radius: inherit;
  corner-shape: inherit;
}

.core-queued-input-fold {
  position: absolute;
  z-index: 2;
  top: 0;
  left: 50%;
  transform: translate(-50%, -50%);
  display: grid;
  place-items: center;
  width: var(--space-6);
  height: var(--space-5);
  padding: 0;
  border: 0;
  border-radius: 999px;
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: transparent;
  color: color-mix(in srgb, var(--text) 70%, transparent);
  cursor: pointer;
}

/* user:“缩小‘v’的胶囊大小”+(胶囊缩到 24×16px，外层仍有 32×24px 点击范围)。 */
.core-queued-input-fold::before {
  content: '';
  position: absolute;
  z-index: -1;
  inset: var(--space-1);
  border: 1px solid color-mix(in srgb, var(--text) var(--alpha-active), transparent);
  border-radius: inherit;
  corner-shape: inherit;
  background: var(--theme-composer-solid, var(--theme-composer-background));
}

.core-queued-input-fold:hover { color: var(--text); }
.core-queued-input-fold[aria-expanded='false'] svg { transform: rotate(180deg); }

/* user:“圆角处很奇怪 修一下”+(小栏侧边直接接到输入栏上沿，底边由输入栏统一描绘)。 */
.core-queued-input-tray.message-surface-edge::before {
  padding-bottom: 0;
}

.core-queued-input-tray[data-status='blocked'] {
  --composer-surface-status-tint: color-mix(in srgb, var(--orange) 10%, transparent);
}

.core-queued-goal-row {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  min-height: 34px;
  padding: 6px 16px;
  color: var(--theme-composer-text);
  font-size: 13px;
  line-height: 1.4;
}

.core-queued-goal-icon {
  flex: 0 0 auto;
  opacity: .55;
}

.core-queued-goal-objective {
  min-width: 0;
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.core-queued-goal-status {
  flex: 0 0 auto;
  margin-left: auto;
  color: color-mix(in srgb, var(--text) 65%, transparent);
  font-size: 11px;
  white-space: nowrap;
}

.core-queued-goal-cancel {
  flex: 0 0 auto;
  padding: 2px 8px;
  border: 1px solid color-mix(in srgb, var(--text) 16%, transparent);
  border-radius: var(--radius-sm);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: transparent;
  color: color-mix(in srgb, var(--text) 65%, transparent);
  font-size: 11px;
  cursor: pointer;
  line-height: 1.4;
}

.core-queued-goal-cancel:hover {
  background: color-mix(in srgb, var(--text) var(--alpha-hover), transparent);
  color: var(--text);
}

.core-queued-input-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  min-height: 34px;
  gap: 8px;
  padding: 6px 10px;
  font-size: 12px;
}

.core-queued-input-row + .core-queued-input-row,
.core-queued-goal-row + .core-queued-input-row {
  border-top: 1px solid color-mix(in srgb, var(--theme-composer-text) 6%, transparent);
}

/* --- 拖拽重排序：抓手、拖动中的行、插入位置线 --- */

.core-queued-input-row[draggable='true'] {
  cursor: grab;
}

.core-queued-input-row.is-dragging {
  opacity: 0.45;
}

/* 插入线画在目标行的上/下边缘，覆盖相邻行共享的 border。 */
.core-queued-input-row.is-drop-before {
  box-shadow: inset 0 2px 0 color-mix(in srgb, var(--theme-composer-text) 55%, transparent);
}

.core-queued-input-row.is-drop-after {
  box-shadow: inset 0 -2px 0 color-mix(in srgb, var(--theme-composer-text) 55%, transparent);
}

.core-queued-input-copy {
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 7px;
  flex: 1;
}

.core-queued-input-status {
  position: relative;
  z-index: 6;
  flex: 0 0 auto;
  color: color-mix(in srgb, var(--theme-composer-text) 40%, transparent);
}

.core-queued-input-text {
  min-width: 0;
  overflow: hidden;
  color: color-mix(in srgb, var(--theme-composer-text) 75%, transparent);
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* --- Inline edit field replaces the preview text, so the two never overlap. --- */

.core-queued-input-edit {
  min-width: 0;
  flex: 1;
  font: inherit;
  font-size: 12px;
  line-height: 1.4;
  color: var(--theme-composer-text);
  background: color-mix(in srgb, var(--theme-composer-background) 70%, transparent);
  border: 1px solid color-mix(in srgb, var(--theme-composer-text) 12%, transparent);
  border-radius: var(--radius-sm);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  outline: none;
  padding: 2px var(--space-1);
  box-sizing: border-box;
}

/* ===== Hover-expand action buttons ===== */

.core-queued-input-actions {
  flex: 0 0 auto;
  position: relative;
  display: flex;
  align-items: center;
  justify-content: flex-end;
  height: 28px;
  width: 28px;
  overflow: hidden;
  border-radius: var(--radius);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  transition: width 250ms cubic-bezier(0.4, 0, 0.2, 1),
              border-radius 200ms ease 50ms;
}

/* user:“做吧”+(键盘进入队列操作区时，同样展开并显示操作按钮)。 */
.core-queued-input-actions:hover,
.core-queued-input-actions:focus-within {
  width: 92px;
  border-radius: var(--radius);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  transition: width 250ms cubic-bezier(0.4, 0, 0.2, 1);
}

/* --- Ellipsis indicator (collapsed state) --- */

.core-queued-input-ellipsis {
  position: absolute;
  right: 0;
  top: 0;
  width: 28px;
  height: 28px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: none;
  border-radius: 50%;
  corner-shape: round;
  background: color-mix(in srgb, var(--theme-composer-text) 4%, transparent);
  color: color-mix(in srgb, var(--theme-composer-text) 45%, transparent);
  cursor: pointer;
  pointer-events: auto;
  opacity: 1;
  transition: opacity 120ms ease;
}

.ellipsis-icon {
  width: 16px;
  height: 4px;
}

.core-queued-input-actions:hover .core-queued-input-ellipsis,
.core-queued-input-actions:focus-within .core-queued-input-ellipsis {
  opacity: 0;
  pointer-events: none;
  transition: opacity 80ms ease;
}

/* --- Action buttons (expanded state) --- */

.core-queued-input-buttons {
  display: flex;
  align-items: center;
  gap: 2px;
  opacity: 0;
  transform: translateX(6px);
  pointer-events: none;
  transition: opacity 180ms ease 60ms, transform 180ms ease 60ms;
}

.core-queued-input-actions:hover .core-queued-input-buttons,
.core-queued-input-actions:focus-within .core-queued-input-buttons {
  opacity: 1;
  transform: translateX(0);
  pointer-events: auto;
  transition: opacity 180ms ease 100ms, transform 180ms ease 100ms;
}

/* --- Individual action buttons --- */

.core-queued-input-action {
  width: 28px;
  height: 28px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 0;
  border: none;
  border-radius: 50%;
  corner-shape: round;
  background: color-mix(in srgb, var(--theme-composer-text) 4%, transparent);
  color: color-mix(in srgb, var(--theme-composer-text) 60%, transparent);
  cursor: pointer;
  font-size: 11px;
  white-space: nowrap;
  transition: background 140ms ease, color 140ms ease;
}

.core-queued-input-action:hover:not(:disabled) {
  background: color-mix(in srgb, var(--theme-composer-text) var(--alpha-hover), transparent);
  color: var(--theme-composer-text);
}

.core-queued-input-action:disabled {
  cursor: default;
  opacity: 0.38;
}

.core-queued-input-action svg {
  width: 14px;
  height: 14px;
  flex: 0 0 auto;
  fill: none;
  stroke: currentColor;
  stroke-linecap: round;
  stroke-linejoin: round;
  stroke-width: 1.8;
}

/* --- Delete button: red on hover --- */

.core-queued-input-delete:hover:not(:disabled) {
  background: color-mix(in srgb, var(--red) var(--alpha-hover), transparent);
  color: var(--red, #e53e3e);
}

/* Mobile tray — each goal or pending message owns exactly one horizontal row. */
.core-queued-input-tray { border-radius: 22px; corner-shape: superellipse(2); padding: 4px 8px; }
.core-queued-input-tray.message-surface-edge::before { padding-bottom: var(--composer-edge-width, 1px); }
.core-queued-input-rows { max-height: min(34dvh, 270px); overscroll-behavior: contain; }
.core-queued-input-tray .core-queued-input-fold { position: relative; left: auto; top: auto; transform: none; width: 100%; height: 24px; }
.core-queued-input-fold::before { display: none; }
.core-queued-input-tray .core-queued-goal-row {
  display: flex;
  flex-wrap: nowrap;
  align-items: center;
  gap: 6px;
  min-height: 40px;
  padding: 0 4px;
}
.core-queued-input-tray .core-queued-goal-objective {
  flex: 1 1 0;
  min-width: 0;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.core-queued-input-tray .core-queued-goal-status { display: inline; flex: 0 0 auto; margin: 0; white-space: nowrap; }
.core-queued-input-tray .core-queued-goal-cancel { flex: 0 0 auto; min-height: 36px; margin: 0; padding-inline: 10px; white-space: nowrap; }
.core-queued-input-row { flex-direction: row; align-items: center; gap: 4px; min-height: 42px; padding: 1px 4px; }
.core-queued-input-copy { width: auto; min-width: 0; flex: 1 1 0; gap: 4px; }
.core-queued-input-text { min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.core-queued-input-edit { min-height: 36px; width: 0; }
.core-queued-input-actions, .core-queued-input-actions:hover, .core-queued-input-actions:focus-within {
  width: auto;
  height: auto;
  overflow: visible;
  flex: 0 0 auto;
  align-self: center;
}
.core-queued-input-ellipsis { display: none; }
.core-queued-input-buttons {
  opacity: 1;
  transform: none;
  pointer-events: auto;
  flex-wrap: nowrap;
  justify-content: flex-end;
  gap: 2px;
}
.core-queued-input-action {
  flex: 0 0 auto;
  width: 30px;
  height: 38px;
  border-radius: 11px;
  corner-shape: superellipse(2);
  background: transparent;
}
.core-queued-input-action:active:not(:disabled) {
  background: color-mix(in srgb, var(--theme-composer-text) 9%, transparent);
  color: var(--theme-composer-text);
}
.core-queued-input-action:focus-visible { outline: 2px solid currentColor; outline-offset: -2px; }
.mobile-queue-guide {
  width: auto;
  min-width: 34px;
  max-width: 92px;
  padding: 0 7px;
  gap: 4px;
  font-size: 11px;
  font-weight: 600;
  background: color-mix(in srgb, var(--theme-composer-text) 6%, transparent);
}
.mobile-queue-guide-label { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
/* Compact icon keeps the direct guide action reachable without squeezing out the message. */
@media (max-width: 359px) {
  .core-queued-input-action { width: 28px; }
  .mobile-queue-guide { width: 34px; padding: 0; }
  .mobile-queue-guide-label { display: none; }
}
.mobile-queue-error { margin: 5px 6px; font-size: 12px; color: var(--red); overflow-wrap: anywhere; }
</style>
