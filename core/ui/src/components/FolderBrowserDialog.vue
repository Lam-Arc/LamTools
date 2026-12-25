<template>
  <!-- Default mount point is document.body; a workspace-shell host may pass
       its own target (audit 19 S3 — hardcoding ".workspace-shell" silently
       broke rendering in hosts without the shell). -->
  <Teleport :to="resolvedTarget">
    <Transition name="sunday-motion-fade" @before-leave="el => el.setAttribute('inert', '')">
      <div
        v-if="visible"
        ref="backdropEl"
        class="fb-dialog-backdrop"
      >
      <section
        ref="dialogRef"
        class="fb-dialog sunday-motion-popover"
        role="dialog"
        aria-modal="true"
        aria-labelledby="fb-dialog-title"
        :aria-busy="loading"
        tabindex="-1"
        @keydown.escape.prevent.stop="cancel"
        @keydown.tab="trapDialogTab"
      >
        <header class="fb-dialog-header">
          <h2 id="fb-dialog-title">{{ t("选择目录") }}</h2>
          <button
            type="button"
            class="fb-dialog-close"
            :aria-label="t('关闭')"
            @click="cancel"
          >
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <line x1="18" y1="6" x2="6" y2="18" />
              <line x1="6" y1="6" x2="18" y2="18" />
            </svg>
          </button>
        </header>

        <div class="fb-dialog-body">
          <!-- Left: tree -->
          <aside class="fb-tree-panel">
            <div class="fb-tree-header">
              <span class="fb-current-path" :title="treePath">{{ displayPath }}</span>
              <button
                v-if="canGoUp"
                type="button"
                class="fb-tree-up"
                :title="t('上级目录')"
                @click="goUp"
              >
                <ArrowUp :size="14" :stroke-width="1.8" aria-hidden="true" />
              </button>
            </div>
            <div class="fb-tree-list">
              <div v-if="loading" class="fb-tree-loading" role="status">{{ t("加载中...") }}</div>
              <div v-else-if="error" class="fb-tree-error">
                <p role="alert">{{ error }}</p>
                <button type="button" class="fb-btn-cancel fb-tree-retry" @click="retryEntries">{{ t("重试") }}</button>
              </div>
              <template v-else>
                <FbTreeItem
                  v-for="entry in entries"
                  :key="entry.name"
                  :entry="entry"
                  :base-path="treePath"
                  :selected-path="selectedPath"
                  :transport="transport"
                  :depth="0"
                  @select="onSelect"
                  @navigate="onNavigate"
                />
              </template>
            </div>
          </aside>
        </div>

        <footer class="fb-dialog-footer">
          <button type="button" class="fb-btn-cancel" @click="cancel">{{ t("取消") }}</button>
          <button
            type="button"
            class="fb-btn-select"
            :disabled="loading || Boolean(error) || !selectedPath"
            @click="confirm"
          >{{ t("选择此目录") }}</button>
        </footer>
      </section>
      </div>
    </Transition>
  </Teleport>
</template>

<script setup lang="ts">
import { t } from '@/i18n/index.ts'

import { nextTick, onBeforeUnmount, onMounted, ref, computed, watch, defineAsyncComponent } from 'vue'
import { ArrowUp } from 'lucide-vue-next'
import type { LamToolsTransport, TransportHttpResponse } from '@/transport/index.ts'
import { useOutsidePointerDismiss } from '@/composables/useOutsidePointerDismiss.ts'
import { trapDialogTab } from '@/composables/trapDialogTab.ts'
import { parentFileLocation } from '@/helpers/fileLocation'

const FbTreeItem = defineAsyncComponent(() => import('@/components/FbTreeItem.vue'))

interface Props {
  modelValue?: boolean
  initialPath?: string
  transport: LamToolsTransport
  /** Teleport target selector; defaults to document.body (audit 19 S3). */
  teleportTarget?: string
}

const props = withDefaults(defineProps<Props>(), {
  modelValue: false,
  initialPath: '',
  teleportTarget: 'body',
})

/**
 * Resolved teleport target. A caller that renders the host inside its own
 * template cannot be resolved while that subtree is still being created — the
 * element only reaches the document when the whole tree is mounted, so the
 * selector matches nothing at setup time. Vue leaves a subtree it could not
 * teleport behind, and unmounting that subtree throws
 * (`Cannot read properties of null`), which is how the plugin config card
 * became impossible to close. Body is always a valid target, so render there
 * until the real host exists.
 */
const resolvedTarget = ref<string | HTMLElement>('body')

function resolveTeleportTarget(): void {
  const selector = props.teleportTarget
  if (!selector || selector === 'body') {
    resolvedTarget.value = 'body'
    return
  }
  const host = typeof document === 'undefined' ? null : document.querySelector<HTMLElement>(selector)
  resolvedTarget.value = host ?? 'body'
}

onMounted(() => {
  resolveTeleportTarget()
  // A host that appears in the same mount pass is in the document one tick on.
  void nextTick(resolveTeleportTarget)
})
watch(() => props.teleportTarget, resolveTeleportTarget)

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  selected: [path: string]
}>()

const visible = ref(props.modelValue)
const treePath = ref(props.initialPath || '')
const selectedPath = ref('')
const entries = ref<FbEntry[]>([])
const loading = ref(false)
const error = ref('')
let requestGeneration = 0
onBeforeUnmount(() => { requestGeneration++ })
const dialogRef = ref<HTMLElement | null>(null)
const backdropEl = ref<HTMLElement | null>(null)
// Focus management (audit 19 S3): remember who opened us so we can return
// focus on close; move focus into the dialog on open.
let previouslyFocused: HTMLElement | null = null

interface FbEntry {
  name: string
  type: 'directory' | 'file'
  size: number
  ext: string
  path?: string
}

watch(() => props.modelValue, (val) => {
  visible.value = val
  if (val) {
    treePath.value = props.initialPath || ''
    selectedPath.value = ''
    entries.value = []
    error.value = ''
    loadEntries()
    previouslyFocused = document.activeElement instanceof HTMLElement ? document.activeElement : null
    // user:“确保视觉、功能和交互不退化”+(目录弹窗渲染后立即接管焦点，已关闭时不再抢焦点)。
    void nextTick(() => { if (visible.value) dialogRef.value?.focus() })
  }
}, { immediate: true })

watch(() => props.transport, () => { if (visible.value) void loadEntries() })

watch(visible, (val) => {
  if (!val) emit('update:modelValue', false)
})

const displayPath = computed(() => {
  if (!treePath.value) return t("此电脑")
  return treePath.value
})

const canGoUp = computed(() => {
  return treePath.value.length > 0
})

useOutsidePointerDismiss({
  overlay: backdropEl,
  card: dialogRef,
  isActive: () => visible.value,
  onDismiss: cancel,
})

async function loadEntries() {
  const generation = ++requestGeneration
  const current = () => visible.value && generation === requestGeneration
  loading.value = true
  entries.value = []
  selectedPath.value = ''
  error.value = ''
  try {
    const query = treePath.value ? `?path=${encodeURIComponent(treePath.value)}` : ''
    const res = await props.transport.request<TransportHttpResponse>({
      kind: 'http',
      method: 'GET',
      path: `/browse-directory${query}`,
    })
    if (!current()) return
    if (res.status < 200 || res.status >= 300) {
      const text = new TextDecoder().decode(res.body)
      throw new Error(text || `${res.status}`)
    }
    const data = JSON.parse(new TextDecoder().decode(res.body)) as { entries?: FbEntry[] }
    entries.value = data.entries || []
  } catch (e) {
    if (!current()) return
    error.value = e instanceof Error ? e.message : String(e)
    entries.value = []
  } finally {
    if (current()) loading.value = false
  }
}

function retryEntries() {
  dialogRef.value?.focus({ preventScroll: true })
  void loadEntries()
}

function onSelect(path: string) {
  if (!loading.value && !error.value) selectedPath.value = path
}

function onNavigate(path: string) {
  treePath.value = path
  loadEntries()
}

function goUp() {
  // user:“修，如有类似问题都修”+(向上导航保留磁盘和共享根目录的分隔符)。
  treePath.value = parentFileLocation(treePath.value)
  if (!treePath.value) dialogRef.value?.focus({ preventScroll: true })
  selectedPath.value = ''
  loadEntries()
}

function restoreFocus() {
  if (previouslyFocused && typeof previouslyFocused.focus === 'function') {
    previouslyFocused.focus()
  }
  previouslyFocused = null
}

function cancel() {
  visible.value = false
  restoreFocus()
}

function confirm() {
  if (loading.value || error.value) return
  if (selectedPath.value) {
    emit('selected', selectedPath.value)
  }
  visible.value = false
  restoreFocus()
}
</script>

<style scoped>
/* ================================================================
   主题关联：挂 main area，本地重映射 --text 后用 color-mix 派生。
   设计 token 见 core/ui/src/styles/variables.css。
   ================================================================ */
.fb-dialog-backdrop {
  --text: var(--theme-main-text, #f2efeb);
  --dialog-width: 640px;
  --dialog-height: 460px;
  --dialog-font-size: 13px;
  --dialog-indent: 18px;
}

.fb-dialog-backdrop {
  position: fixed;
  inset: 0;
  z-index: var(--z-modal);
  display: grid;
  place-items: center;
  padding: 24px;
  background: rgb(0 0 0 / 38%);
}

.fb-dialog {
  width: min(var(--dialog-width), 100%);
  max-height: calc(100dvh - 48px);
  display: flex;
  flex-direction: column;
  border: 1px solid var(--theme-main-border);
  border-radius: var(--radius);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: var(--theme-main-background);
  color: var(--text);
  box-shadow: var(--shadow-md);
  overflow: hidden;
  transform-origin: center;
}

.fb-dialog-header {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 18px 22px 0;
}

.fb-dialog-header h2 {
  margin: 0;
  font-size: 17px;
  font-weight: 700;
}

.fb-dialog-close {
  width: 30px;
  height: 30px;


  background: transparent;
  color: color-mix(in srgb, var(--text) 60%, transparent);
  display: grid;
  place-items: center;
  border: 0;
  border-radius: var(--radius-sm);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  cursor: pointer;
}

.fb-dialog-close:hover {
  background: color-mix(in srgb, var(--text) var(--alpha-hover), transparent);
  color: var(--text);
}

.fb-dialog-close svg {
  width: 18px;
  height: 18px;
  stroke: currentColor;
  stroke-width: 1.8;
  stroke-linecap: round;
}

.fb-dialog-body {
  flex: 1;
  min-height: 0;
  display: flex;
  gap: 0;
  padding: 14px 20px;
  overflow: hidden;
}

/* Left tree panel */
.fb-tree-panel {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  border: 1px solid var(--theme-main-border);
  border-radius: var(--radius);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  overflow: hidden;
}

.fb-tree-header {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 10px;
  border-bottom: 1px solid var(--theme-main-border);
  background: color-mix(in srgb, var(--text) 3%, transparent);
}

.fb-current-path {
  flex: 1;
  min-width: 0;
  font-size: 12px;
  font-family: var(--font-mono, monospace);
  color: color-mix(in srgb, var(--text) 60%, transparent);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.fb-tree-up {
  width: 24px;
  height: 24px;
  border: 0;
  border-radius: var(--radius-sm);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: transparent;
  color: color-mix(in srgb, var(--text) 60%, transparent);
  font-size: 14px;
  display: grid;
  place-items: center;
  cursor: pointer;
  flex: 0 0 auto;
}

.fb-tree-up:hover {
  background: color-mix(in srgb, var(--text) var(--alpha-hover), transparent);
  color: var(--text);
}

.fb-tree-list {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: 4px 0;
  scrollbar-width: thin;
  scrollbar-color: color-mix(in srgb, var(--text) 18%, transparent) transparent;
}

.fb-tree-loading,
.fb-tree-error {
  padding: 12px 14px;
  font-size: 12px;
  color: color-mix(in srgb, var(--text) 60%, transparent);
}

.fb-tree-error {
  color: var(--red, #f55);
  color: color-mix(in srgb, var(--red, #f55) 62%, var(--text));
  overflow-wrap: anywhere;
}

.fb-tree-error p { margin: 0 0 8px; }
.fb-tree-retry.fb-btn-cancel {
  border: 1px solid var(--theme-main-border);
  color: var(--text);
  min-height: 36px;
  height: auto;
  max-width: 100%;
  white-space: normal;
  overflow-wrap: anywhere;
}
.fb-tree-retry:focus-visible {
  outline: 2px solid var(--blue);
  outline-offset: 2px;
}

/* Footer */
.fb-dialog-footer {
  flex: 0 0 auto;
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  padding: 14px 20px;
  border-top: 1px solid var(--theme-main-border);
}

.fb-btn-cancel,
.fb-btn-select {
  min-width: 80px;
  height: 36px;
  border-radius: var(--radius-sm);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  padding: 0 16px;
  font: inherit;
  font-size: 13px;
  font-weight: 650;
  cursor: pointer;
}

.fb-btn-cancel {
  border: 0;
  background: transparent;
  color: color-mix(in srgb, var(--text) 60%, transparent);
}

.fb-btn-cancel:hover {
  background: color-mix(in srgb, var(--text) var(--alpha-hover), transparent);
  color: var(--text);
}

.fb-btn-select {
  /* user:“暂不使用蓝色”+(文件夹选择器确认按钮使用中性控制配色)。 */
  border: 1px solid var(--library-selection-edge);
  background: var(--library-selection-fill);
  color: var(--theme-main-text);
}

.fb-btn-select:hover:not(:disabled) {
  opacity: 0.88;
}

.fb-btn-select:disabled {
  opacity: 0.4;
  cursor: default;
}

/* Responsive */
@media (max-width: 640px) {
  .fb-dialog-backdrop { padding: 12px; }
  .fb-dialog { max-height: calc(100dvh - 24px); }
  .fb-dialog-body { flex-direction: column; padding: 10px 14px; }
  .fb-tree-panel { flex: 1; }
  .fb-dialog-footer { padding: 10px 14px; }
}

</style>
