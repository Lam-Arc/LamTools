<template>
  <div class="composer-root" data-region="composer" data-ui-id="shell.composer" :class="'composer-root--' + variant">
    <div v-if="$slots['queue-panel']" class="composer-queue-panel-host">
      <slot name="queue-panel" />
    </div>
    <form
      class="floating-composer composer-surface message-surface-edge"
      :class="[{ dragover: dragOver }, 'composer-bar--' + variant]"
      @submit.prevent="$emit('submit')"
      @keydown="onFormKeydown"
      @dragover.prevent="dragOver = true"
      @dragleave="dragOver = false"
      @drop.prevent="$emit('drop', $event); dragOver = false"
    >
      <slot name="popover" />
      <slot name="preamble" />
      <div class="composer-main-card">
        <slot name="attachments" />
        <slot name="status" />
        <slot name="textarea">
          <textarea
            :value="modelValue"
            :placeholder="placeholder"
            :aria-label="textareaAriaLabel || placeholder"
            :disabled="disabled"
            rows="1"
            @input="$emit('update:modelValue', ($event.target as HTMLTextAreaElement).value)"
            @keydown.enter.exact="onEnterKey"
          />
        </slot>
        <div class="composer-bottom">
          <div class="tool-row">
            <slot name="attach-button" />
            <slot name="tools" />
          </div>
          <!-- user:“发送旁边加一个麦克风键”+(动作同组：麦克风不会挤进左侧模型工具栏，也不会成为提交按钮)。 -->
          <div class="composer-action-cluster" :data-composer-action-cluster="$slots['before-action'] ? '' : undefined">
            <slot name="before-action" />
            <slot name="action">
              <CoreSendStopButton
                :action-mode="actionMode"
                :disabled="actionMode === 'send' && (disabled || !(modelValue || '').trim())"
                :send-label="sendLabel"
                :stop-label="stopLabel"
                :send-title="defaultUiText(sendTitle, '发送')"
                :stop-title="defaultUiText(stopTitle, '停止运行')"
              />
            </slot>
          </div>
        </div>
      </div>
      <div class="drop-hint">{{ t("拖拽到这里上传") }}</div>
    </form>
    <div v-if="$slots.extras" class="composer-extras">
      <slot name="extras" />
    </div>
  </div>
</template>

<script setup lang="ts">
import { defaultUiText } from '@/i18n/index.ts'

import { t } from '@/i18n/index.ts'

/**
 * ComposerBar — floating composer bar (composer layer in the four-layer system)
 *
 * Renders a floating or embedded textarea with toolbar and send button.
 * Drag-and-drop support via slots and events.
 */
import { ref } from 'vue'
import CoreSendStopButton from '@/components/CoreSendStopButton.vue'

const props = withDefaults(defineProps<{
  modelValue?: string
  placeholder?: string
  textareaAriaLabel?: string
  disabled?: boolean
  actionMode?: 'send' | 'stop' | 'resume'
  /** 完整形态；compact = 单行胶囊（同一套外观，只收成一行）。 */
  variant?: 'floating' | 'embedded' | 'compact'
  sendLabel?: string
  stopLabel?: string
  sendTitle?: string
  stopTitle?: string
}>(), {
  modelValue: '',
  get placeholder() { return t("输入内容...") },
  textareaAriaLabel: '',
  actionMode: 'send',
  variant: 'floating',
  sendLabel: 'send',
  stopLabel: 'stop',
  sendTitle: '发送',
  stopTitle: '停止运行',
})

const emit = defineEmits<{
  'update:modelValue': [value: string]
  submit: []
  drop: [event: DragEvent]
}>()

const dragOver = ref(false)
// IME guard: the composition-confirm Enter must not submit the message
// (audit 19 S3 — the default textarea previously emitted submit on any
// plain Enter, which misfired for CJK users). Enter only sends: an empty
// composer must not reach the host, whose submit handler reads it as stop.
function onEnterKey(event: KeyboardEvent) {
  if (event.isComposing) return
  event.preventDefault()
  const value = (event.target as HTMLTextAreaElement | null)?.value || ''
  if (!value.trim()) return
  emit('submit')
}

// user:“ctrl+enter作为引导时会把最上面排队的发出去（光标不在输入框也可以）这是bug”
// +(点击发送/停止后焦点留在 type=submit 按钮上，之后再按 Enter 或 Ctrl+Enter 会
//   重新激活按钮、在输入框外触发表单提交（停止/继续/发送）。发送的键盘职责只属于
//   输入框：按钮聚焦时拦下 Enter 的隐式提交，空格激活保留给键盘操作。)
function onFormKeydown(event: KeyboardEvent) {
  if (event.key !== 'Enter' || event.isComposing) return
  const target = event.target as HTMLElement | null
  if (target?.closest('button[type="submit"]')) event.preventDefault()
}
</script>

<style scoped>
.composer-action-cluster:not([data-composer-action-cluster]) { display: contents; }
.composer-action-cluster {
  display: flex;
  flex: none;
  align-items: center;
  gap: var(--space-1, 4px);
}

/* user:“修复输入框缩窄时 @ 标签溢出的问题”+(卡片宽度只跟容器走：窄窗口或分屏里自身不设下限，内容不许把它顶宽)。 */
.composer-root {
  min-width: 0;
  max-width: 100%;
}

.composer-root--embedded {
  --composer-radius: var(--radius-lg);
  min-width: 0;
  width: 100%;
}

.composer-root--embedded > .composer-queue-panel-host {
  margin-inline: var(--composer-radius);
}

.composer-root .floating-composer.composer-bar--embedded {
  position: relative;
  inset: auto;
  left: auto;
  bottom: auto;
  width: 100%;
  max-width: none;
  transform: none;
  z-index: auto;
  transition: none;
}
</style>

<style src="../styles/composer-compact.css"></style>
