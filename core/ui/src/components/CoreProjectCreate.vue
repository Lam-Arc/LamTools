<template>
  <!-- Default mount point is document.body; hosts without a workspace shell
       still render the dialog (audit 19 S3). -->
  <Teleport :to="teleportTarget">
    <div ref="dialogBackdropEl" class="core-project-dialog-backdrop" data-project-backdrop>
      <section
        ref="dialogEl"
        class="core-project-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="core-project-dialog-title"
        :aria-busy="loading"
        @keydown.tab="trapDialogTab"
      >
        <header class="core-project-dialog-header">
          <h2 id="core-project-dialog-title">{{ t("新建项目") }}</h2>
          <p>{{ localOnly ? t("项目将保存在当前设备。") : t("选择一个工作目录，系统会为项目准备基础配置。") }}</p>
        </header>

        <form class="core-project-create" @keydown.esc.prevent="cancel" @submit.prevent="submit">
          <label v-if="!localOnly" class="core-project-field core-project-root-label">
            <span>{{ t("项目地址") }}</span>
            <div class="core-project-root-field">
              <input
                ref="workRootInput"
                v-model="workRoot"
                data-project-root
                class="core-project-input"
                autocomplete="off"
                :placeholder="t('选择或填写项目地址')"
                required
                :disabled="loading"
              />
              <button
                type="button"
                class="core-project-browse"
                data-project-browse
                :disabled="loading"
                :aria-label="t('选择项目目录')"
                :title="t('选择项目目录')"
                @click="openBrowser"
              >
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  <path d="M3.5 6.5A2.5 2.5 0 0 1 6 4h4l2 2h6A2.5 2.5 0 0 1 20.5 8.5v8A2.5 2.5 0 0 1 18 19H6a2.5 2.5 0 0 1-2.5-2.5z" />
                </svg>
              </button>
            </div>
            <small>{{ t("项目文件和自动生成的 AGENTS.md 将存放在此目录。") }}</small>
          </label>

          <label class="core-project-field">
            <span>{{ t("项目名称") }}<em v-if="!localOnly">{{ t("选填") }}</em></span>
            <input
              v-model="name"
              data-project-name
              class="core-project-input"
              autocomplete="off"
              :placeholder="localOnly ? t('例如：手机项目') : t('留空时使用目录名称')"
              :required="localOnly"
              :disabled="loading"
            />
          </label>

          <!-- user:“你来做 UI 吧，以易用/美观为第一性，深度重做”+(手机优先填名称，外观按需展开)。 -->
          <fieldset class="core-project-visual-field">
            <legend>
              <button v-if="compact" type="button" class="core-project-visual-toggle" :aria-expanded="visualExpanded" @click="visualExpanded = !visualExpanded">
                {{ t("项目外观") }} <em>{{ t("选填") }}</em>
                <ChevronDown :size="16" aria-hidden="true" />
              </button>
              <template v-else>{{ t("项目外观") }}<em>{{ t("选填") }}</em></template>
            </legend>
            <ProjectVisualPicker
              v-show="!compact || visualExpanded"
              v-model:icon-key="iconKey"
              v-model:color-key="colorKey"
              :disabled="loading"
            />
          </fieldset>

          <p v-if="error" class="core-project-error" role="alert">{{ error }}</p>

          <footer class="core-project-actions">
            <button type="button" class="core-project-cancel" data-project-cancel :disabled="loading" @click="cancel">{{ t("取消") }}</button>
            <button type="submit" class="core-project-submit" data-project-submit :disabled="loading || (localOnly ? !name.trim() : !workRoot.trim())">
              {{ loading ? t("创建中") : t("创建项目") }}
            </button>
          </footer>
</form>
    </section>

    <FolderBrowserDialog
      v-model="showBrowser"
      :initial-path="workRoot"
      :transport="transport"
      @selected="onDirectorySelected"
    />
  </div>
  </Teleport>
</template>

<script setup lang="ts">
import { t } from '@/i18n/index.ts'

import { nextTick, onMounted, onUnmounted, ref } from 'vue'
import { ChevronDown } from 'lucide-vue-next'
import { trapDialogTab } from '@/composables/trapDialogTab.ts'
import FolderBrowserDialog from '@/components/FolderBrowserDialog.vue'
import ProjectVisualPicker from '@/components/ProjectVisualPicker.vue'
import type { LamToolsTransport } from '@/transport/index.ts'
import {
  DEFAULT_CORE_PROJECT_COLOR_KEY,
  DEFAULT_CORE_PROJECT_ICON_KEY,
  type CoreProjectColorKey,
  type CoreProjectIconKey,
} from '@/projects/types.ts'
import { useOutsidePointerDismiss } from '@/composables/useOutsidePointerDismiss.ts'

const props = withDefaults(defineProps<{
  loading?: boolean
  error?: string
  transport: LamToolsTransport
  teleportTarget?: string
  localOnly?: boolean
  compact?: boolean
  useNativePicker?: boolean
}>(), {
  loading: false,
  error: '',
  teleportTarget: 'body',
  localOnly: false,
  useNativePicker: true,
})

const emit = defineEmits<{
  submit: [payload: {
    name: string
    work_root: string
    icon_key: CoreProjectIconKey
    color_key: CoreProjectColorKey
  }]
  cancel: []
}>()

const name = ref('')
const visualExpanded = ref(false)
const workRoot = ref('')
const iconKey = ref<CoreProjectIconKey>(DEFAULT_CORE_PROJECT_ICON_KEY)
const colorKey = ref<CoreProjectColorKey>(DEFAULT_CORE_PROJECT_COLOR_KEY)
const workRootInput = ref<HTMLInputElement | null>(null)
const showBrowser = ref(false)
const dialogBackdropEl = ref<HTMLElement | null>(null)
const dialogEl = ref<HTMLElement | null>(null)

// user:“确保视觉、功能和交互不退化”+(创建弹窗关闭后恢复原焦点，Tab 始终留在弹窗内)。
let previousFocus: HTMLElement | null = null
onMounted(() => {
  previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
  void nextTick(() => workRootInput.value?.focus())
})
onUnmounted(() => { if (previousFocus?.isConnected) previousFocus.focus() })

function submit() {
  const root = workRoot.value.trim()
  if (props.loading || (props.localOnly ? !name.value.trim() : !root)) return
  emit('submit', {
    name: name.value.trim(),
    work_root: props.localOnly ? '' : root,
    icon_key: iconKey.value,
    color_key: colorKey.value,
  })
}

function cancel() {
  if (!props.loading) emit('cancel')
}

useOutsidePointerDismiss({
  overlay: dialogBackdropEl,
  card: dialogEl,
  onDismiss: cancel,
})

async function openBrowser() {
  if (props.loading) return
  // Prefer the native OS directory picker when available (Tauri desktop).
  const nativePick = (window as any).__LAMTOOLS_PICK_DIRECTORY as
    | (() => Promise<string | null>)
    | undefined
  // user:“直接渲染项目真实组件”+(展厅可关闭系统目录选择并使用本地示例数据)。
  if (props.useNativePicker && nativePick) {
    const picked = await nativePick()
    if (picked) workRoot.value = picked
    return
  }
  // Browser capability: use the in-app tree dialog when native picking is absent.
  showBrowser.value = true
}

function onDirectorySelected(path: string) {
  workRoot.value = path
  showBrowser.value = false
  nextTick(() => workRootInput.value?.focus())
}
</script>

<style scoped>
.core-project-dialog-backdrop {
  position: fixed;
  inset: 0;
  z-index: var(--z-modal-backdrop, 80);
  display: grid;
  place-items: center;
  padding: 24px;
  background: rgb(0 0 0 / 34%);
}

.core-project-dialog {
  width: min(520px, 100%);
  max-height: calc(100dvh - 48px);
  overflow-y: auto;
  border: 1px solid color-mix(in srgb, var(--theme-main-text, #f2efeb) 14%, transparent);
  border-radius: 12px;
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: color-mix(in srgb, var(--theme-main-background, #111111) 97%, var(--theme-main-text, #f2efeb) 3%);
  color: var(--theme-main-text, #f2efeb);
  box-shadow: var(--shadow-md);
}

.core-project-dialog-header {
  padding: 30px 32px 0;
}

.core-project-dialog-header h2 {
  margin: 0;
  font-size: 25px;
  font-weight: 760;
  letter-spacing: 0;
  line-height: 1.2;
}

.core-project-dialog-header p {
  margin: 8px 0 0;
  color: color-mix(in srgb, var(--theme-main-text, #f2efeb) 62%, transparent);
  font-size: 13px;
  line-height: 1.5;
}

.core-project-create {
  display: grid;
  gap: 20px;
  padding: 26px 32px 28px;
}

.core-project-field {
  display: grid;
  gap: 8px;
  min-width: 0;
  color: color-mix(in srgb, var(--theme-main-text, #f2efeb) 82%, transparent);
  font-size: 13px;
  font-weight: 680;
}

.core-project-field em {
  color: color-mix(in srgb, var(--theme-main-text, #f2efeb) 48%, transparent);
  font-size: 12px;
  font-style: normal;
  font-weight: 520;
}

.core-project-visual-field {
  min-width: 0;
  margin: 0;
  padding: 0;
  border: 0;
}

.core-project-visual-field legend {
  margin-bottom: var(--space-3);
  color: color-mix(in srgb, var(--theme-main-text) 82%, transparent);
  font-size: 13px;
  font-weight: 680;
}

.core-project-visual-field legend em {
  color: color-mix(in srgb, var(--theme-main-text) 48%, transparent);
  font-size: 12px;
  font-style: normal;
  font-weight: 520;
}

.core-project-field small {
  color: color-mix(in srgb, var(--theme-main-text, #f2efeb) 54%, transparent);
  font-size: 12px;
  font-weight: 480;
  line-height: 1.45;
}

.core-project-root-field {
  position: relative;
  min-width: 0;
}

.core-project-input {
  width: 100%;
  min-width: 0;
  height: 46px;
  box-sizing: border-box;
  border: 1px solid color-mix(in srgb, var(--theme-composer-text) 12%, transparent);
  border-radius: var(--radius-sm);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  outline: none;
  background: color-mix(in srgb, var(--theme-composer-background) 70%, transparent);
  color: var(--theme-composer-text);
  caret-color: var(--theme-composer-text);
  padding: 0 var(--space-3);
  font: inherit;
  font-weight: 520;
  transition: border-color 160ms ease;
}

.core-project-root-field .core-project-input {
  padding-right: 50px;
}

.core-project-input::placeholder {
  color: color-mix(in srgb, var(--theme-composer-text) 52%, transparent);
}

.core-project-input:focus {
  outline: none;
}

.core-project-browse {
  position: absolute;
  top: 5px;
  right: 5px;
  display: grid;
  place-items: center;
  width: 36px;
  height: 36px;
  border: 0;
  border-radius: 6px;
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: transparent;
  color: var(--theme-main-text, #f2efeb);
}

.core-project-browse:hover {
  background: color-mix(in srgb, var(--theme-main-text, #f2efeb) 8%, transparent);
}

.core-project-browse:focus-visible,
.core-project-cancel:focus-visible,
.core-project-submit:focus-visible {
  outline: 2px solid var(--theme-main-text, #f2efeb);
  outline-offset: 2px;
}

.core-project-browse svg {
  width: 21px;
  height: 21px;
  fill: none;
  stroke: currentColor;
  stroke-linecap: round;
  stroke-linejoin: round;
  stroke-width: 1.7;
}

.core-project-error {
  margin: -6px 0 0;
  color: var(--red, #f5555d);
  font-size: 12px;
  line-height: 1.4;
}

.core-project-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  padding-top: 2px;
}

.core-project-cancel,
.core-project-submit {
  min-width: 84px;
  height: 38px;
  border-radius: var(--radius-sm);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  padding: 0 16px;
  font: inherit;
  font-size: 13px;
  font-weight: 680;
}

.core-project-cancel {
  border: 0;
  background: transparent;
  color: color-mix(in srgb, var(--theme-main-text, #f2efeb) 72%, transparent);
}

.core-project-cancel:hover {
  background: color-mix(in srgb, var(--theme-main-text, #f2efeb) 7%, transparent);
  color: var(--theme-main-text, #f2efeb);
}

.core-project-submit {
  border: 1px solid var(--theme-main-text, #f2efeb);
  background: var(--theme-main-text, #f2efeb);
  color: var(--theme-main-background, #111111);
}

.core-project-submit:hover:not(:disabled) {
  opacity: .86;
}

.core-project-dialog button:disabled,
.core-project-dialog input:disabled {
  cursor: default;
  opacity: .48;
}

@media (max-width: 600px) {
  .core-project-dialog-backdrop {
    padding: 12px;
  }

  .core-project-dialog {
    max-height: calc(100dvh - 24px);
    border-radius: var(--radius);
    corner-shape: var(--sunday-g2-corner, superellipse(2));
  }

  .core-project-dialog-header {
    padding: 24px 22px 0;
  }

  .core-project-create {
    gap: 18px;
    padding: 22px;
  }

  .core-project-actions {
    display: grid;
    grid-template-columns: 1fr 1fr;
  }

  .core-project-cancel,
  .core-project-submit {
    width: 100%;
  }
}

@media (prefers-reduced-motion: reduce) {
  .core-project-input {
    transition: none;
  }
}

.core-project-visual-toggle {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  min-height: 44px;
  padding: 0 var(--space-1);
  border: 0;
  background: transparent;
  color: inherit;
  font: inherit;
  cursor: pointer;
}

.core-project-visual-toggle[aria-expanded="true"] svg {
  transform: rotate(180deg);
}
</style>
