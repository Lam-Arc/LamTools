<template>
  <section class="settings-panel">
    <header class="settings-title">
      <h1 data-section-heading>{{ t("钩子") }}</h1>
      <p>{{ t("管理事件钩子。未信任的 Hook 不会执行，需在此审核后启用。") }}</p>
    </header>

    <p v-if="error" class="hook-error">{{ error }}</p>

    <div class="subhead">
      <span class="muted">{{ loading ? t("加载中…") : t('共 {0} 个 · 已信任 {1}{2}', { 0: totalCount, 1: trustedCount, 2: trustableCount ? t(' · 待审核 {0}', { 0: trustableCount }) : '' }) }}</span>
      <div class="row-actions">
        <button
          v-if="!showHookForm && !showConfig"
          class="btn btn--primary"
          type="button"
          @click="openHookForm"
        >{{ t("新增 Hook") }}</button>
        <button
          class="btn btn--ghost"
          type="button"
          @click="toggleConfigView"
        >
          <ChevronLeft v-if="showConfig" :size="13" :stroke-width="1.8" aria-hidden="true" />
          {{ showConfig ? t("返回列表") : t("原始配置") }}
        </button>
      </div>
    </div>

    <!-- Hook creation form -->
    <section v-if="showHookForm" class="settings-editor hook-form">
      <div class="subhead">
        <h3>{{ t("新增 Hook") }}</h3>
      </div>
      <form class="config-form" @submit.prevent="saveHookForm">
        <label class="field">{{ t("事件") }}<UiSelect
            :model-value="hookForm.event"
            :options="hookEventOptions"
            :aria-label="t('事件')"
            @update:model-value="hookForm.event = $event"
          />
        </label>
        <label class="field">{{ t("匹配器") }}<input
            v-model.trim="hookForm.matcher"
            :placeholder="t('* 或工具名，多个用 | 分隔')"
          />
        </label>
        <label class="field">{{ t("处理器类型") }}<UiSelect
            :model-value="hookForm.handlerType"
            :options="handlerTypeOptions"
            :aria-label="t('处理器类型')"
            @update:model-value="hookForm.handlerType = $event"
          />
        </label>
        <label class="field">{{ t("超时 (秒)") }}<input
            v-model.number="hookForm.timeout"
            type="number"
            min="1"
            max="300"
          />
        </label>
        <label v-if="hookForm.handlerType === 'command'" class="field field-wide">{{ t("命令") }}<textarea
            v-model="hookForm.command"
            rows="3"
            spellcheck="false"
            placeholder="e.g. node &quot;path/to/hook.mjs&quot;"
          />
        </label>
        <label v-if="hookForm.handlerType === 'http'" class="field field-wide">URL
          <input
            v-model.trim="hookForm.url"
            type="url"
            placeholder="https://example.com/hook"
          />
        </label>
        <label v-if="hookForm.handlerType === 'mcp'" class="field field-wide">{{ t("MCP 工具名") }}<input
            v-model.trim="hookForm.tool"
            placeholder="mcp_server_tool_name"
          />
        </label>
        <label v-if="hookForm.handlerType === 'prompt'" class="field field-wide">{{ t("提示文本") }}<textarea
            v-model="hookForm.prompt"
            rows="3"
            spellcheck="false"
            :placeholder="t('注入到上下文的提示文本')"
          />
        </label>
        <label class="field field-wide">{{ t("状态消息 (可选)") }}<input
            v-model.trim="hookForm.statusMessage"
            :placeholder="t('执行前显示给用户的状态文字')"
          />
        </label>
        <div class="field field-wide checkbox-inline">
          <span>{{ t("hook 失败时阻断执行") }}</span>
          <!-- user:“统一与去重：建立统一的 Design Tokens 和可复用组件体系”+(钩子阻断设置使用共享开关，保留原表单提交语义)。 -->
          <SundaySwitch v-model="hookForm.required" :label="t('hook 失败时阻断执行')" />
        </div>
        <div class="editor-actions field-wide">
          <button type="button" class="btn btn--quiet" @click="showHookForm = false">{{ t("取消") }}</button>
          <button class="btn btn--primary" type="submit" :disabled="hookFormSaving">
            {{ hookFormSaving ? t("保存中…") : t("添加") }}
          </button>
        </div>
      </form>
    </section>

    <!-- Config editor view -->
    <article v-if="showConfig" class="setting-card hook-config">
      <h3>hooks.json</h3>
      <textarea
        v-model="configDraft"
        class="hook-config-textarea"
        spellcheck="false"
        :aria-label="t('hooks.json 内容')"
        :disabled="configSaving"
      />
      <div class="subhead">
        <span class="muted" :class="{ 'hook-config-error': configError }">{{ configMessage || t("修改后需重启后端生效。") }}</span>
        <div class="row-actions">
          <button class="btn btn--ghost" type="button" @click="revertConfig">{{ t("还原") }}</button>
          <button
            class="btn btn--secondary"
            type="button"
            :disabled="configSaving"
            @click="saveConfig"
          >{{ configSaving ? t("保存中…") : t("保存") }}</button>
        </div>
      </div>
    </article>

    <!-- Empty state -->
    <article v-else-if="!loading && !hooks.length && !showHookForm" class="setting-card">
      <p>{{ t("未发现任何 Hook。点击「新增 Hook」创建事件钩子，或切换到「原始配置」手写 JSON。") }}</p>
    </article>

    <!-- Hook 卡片墙：事件筛选 + 一面卡片网格 -->
    <template v-else-if="!showConfig && !showHookForm">
      <div class="hook-filters" role="group" :aria-label="t('按事件筛选')">
        <button
          class="hook-filter"
          :class="{ 'is-active': eventFilter === 'all' }"
          type="button"
          data-hook-filter="all"
          :aria-pressed="eventFilter === 'all'"
          @click="eventFilter = 'all'"
        >{{ t("全部") }}<span class="hook-filter-count">{{ hooks.length }}</span></button>
        <button
          v-for="event in presentEvents"
          :key="event"
          class="hook-filter"
          :class="{ 'is-active': eventFilter === event }"
          type="button"
          :data-hook-filter="event"
          :aria-pressed="eventFilter === event"
          @click="eventFilter = event"
        >{{ eventLabel(event) }}<span class="hook-filter-count">{{ eventCounts[event] || 0 }}</span></button>
      </div>

      <div v-if="visibleHooks.length" class="hook-grid">
        <article
          v-for="hook in visibleHooks"
          :key="hook.id"
          class="hook-card"
          :class="{ 'is-attention': !hook.trusted }"
          :data-hook-card="hook.id"
        >
          <div class="hook-card-head">
            <span class="hook-event" :data-event="hook.event">
              <i class="hook-event-dot" aria-hidden="true"></i>{{ eventLabel(hook.event) }}
            </span>
            <span class="hook-trust" :class="hook.trusted ? 'is-trusted' : 'is-pending'">
              {{ hook.trusted ? t("已信任") : t("待审核") }}
            </span>
          </div>
          <div class="hook-card-matcher">
            <strong>{{ hook.matcher === '*' ? t("全部工具") : hook.matcher }}</strong>
            <span class="hook-handler">{{ hook.handler_type }}</span>
          </div>
          <p v-if="hook.command" class="hook-card-target">{{ hook.command }}</p>
          <div class="hook-card-foot">
            <span class="hook-card-source">{{ hook.source_name || hook.source }}</span>
            <div class="row-actions">
              <button
                v-if="!hook.trusted"
                class="btn btn--ghost is-on"
                type="button"
                data-hook-trust
                :disabled="pendingTrust.has(hook.id)"
                @click="trustHook(hook.id)"
              >{{ t("信任") }}</button>
              <button
                v-else
                class="btn btn--ghost"
                type="button"
                data-hook-untrust
                :disabled="pendingTrust.has(hook.id)"
                @click="untrustHook(hook.id)"
              >{{ t("取消") }}</button>
              <button
                v-if="canDelete(hook)"
                class="btn btn--ghost btn--danger"
                type="button"
                :data-hook-delete="hook.id"
                :disabled="pendingTrust.has(hook.id)"
                @click="deleteHook(hook.id)"
              >{{ t("删除") }}</button>
            </div>
          </div>
        </article>
      </div>
      <p v-else class="muted hook-filter-empty"><SundayStatus kind="empty">{{ t("这个事件下没有 Hook。切回「全部」看看其他事件。") }}</SundayStatus></p>
    </template>

    <CoreConfirmDialog
      :open="Boolean(pendingDeleteHook)"
      :title="t('删除 Hook？')"
      :detail="pendingDeleteHook?.label || ''"
      @cancel="pendingDeleteHook = null"
      @confirm="confirmDeleteHook"
    />
  </section>
</template>

<script setup lang="ts">
import SundayStatus from '@/components/SundayStatus.vue'
import { t } from '@/i18n/index.ts'

import { computed, onMounted, ref } from 'vue'
import { ChevronLeft  } from 'lucide-vue-next'
import UiSelect from '@/components/UiSelect.vue'
import SundaySwitch from '@/components/SundaySwitch.vue'
import CoreConfirmDialog from '@/components/CoreConfirmDialog.vue'
import type { CoreHookItem, CoreHookListPayload } from '@/types.ts'

const props = defineProps<{
  requestRpc: (method: string, params?: Record<string, unknown>) => Promise<Record<string, unknown>>
}>()

const hooks = ref<CoreHookItem[]>([])
const loading = ref(true)
const error = ref('')
const totalCount = ref(0)
const trustedCount = ref(0)
const trustableCount = ref(0)
const pendingTrust = ref(new Set<string>())

const showConfig = ref(false)
const configDraft = ref('')
const configOriginal = ref('')
const configSaving = ref(false)
const configMessage = ref('')
const configError = ref(false)

// ── Hook creation form ─────────────────────────────────────────────────

interface HookFormState {
  event: string
  matcher: string
  handlerType: string
  command: string
  url: string
  tool: string
  prompt: string
  timeout: number
  statusMessage: string
  required: boolean
}

const showHookForm = ref(false)
const hookFormSaving = ref(false)
const defaultHookForm = (): HookFormState => ({
  event: 'PostToolUse',
  matcher: '*',
  handlerType: 'command',
  command: '',
  url: '',
  tool: '',
  prompt: '',
  timeout: 10,
  statusMessage: '',
  required: false,
})
const hookForm = ref<HookFormState>(defaultHookForm())

const eventOrder = [
  'SessionStart',
  'UserPromptSubmit',
  'PreToolUse',
  'PermissionRequest',
  'PostToolUse',
  'PostToolUseFailure',
  'Stop',
]

const hookEventOptions = computed(() =>
  eventOrder.map(ev => ({ value: ev, label: `${eventLabel(ev)} (${ev})` })),
)
const handlerTypeOptions = [
  { value: 'command', get label() { return t("command (Shell 命令)") } },
  { value: 'http', get label() { return t("http (HTTP 请求)") } },
  { value: 'mcp', get label() { return t("mcp (MCP 工具)") } },
  { value: 'prompt', get label() { return t("prompt (内联提示)") } },
]

// user:“hook 界面自行设计”+(事件筛选 chips：按事件过滤卡片墙，
// 没有出现的事件不占位置。)
const eventFilter = ref('all')

const eventCounts = computed(() => {
  const counts: Record<string, number> = {}
  for (const hook of hooks.value) {
    const ev = hook.event || 'PreToolUse'
    counts[ev] = (counts[ev] || 0) + 1
  }
  return counts
})

const presentEvents = computed(() => eventOrder.filter((event) => (eventCounts.value[event] || 0) > 0))

const visibleHooks = computed(() => {
  if (eventFilter.value === 'all') return hooks.value
  return hooks.value.filter((hook) => (hook.event || 'PreToolUse') === eventFilter.value)
})

function eventLabel(event: string): string {
  return ({
    SessionStart: '会话开始',
    UserPromptSubmit: '用户提交',
    PreToolUse: '工具调用前',
    PermissionRequest: '权限请求',
    PostToolUse: '工具调用后',
    PostToolUseFailure: '工具调用失败',
    Stop: '会话停止',
  } as Record<string, string>)[event] || event
}

function canDelete(hook: CoreHookItem): boolean {
  // Only allow deleting hooks from the unified config file (source=user, source_name=config)
  return hook.source === 'user' && hook.source_name === 'config'
}

async function fetchHooks() {
  loading.value = true
  error.value = ''
  try {
    const result = (await props.requestRpc('hook.list')) as unknown as CoreHookListPayload
    hooks.value = result.hooks || []
    totalCount.value = result.total_count || 0
    trustedCount.value = result.trusted_count || 0
    trustableCount.value = result.trustable_count || 0
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e)
  } finally {
    loading.value = false
  }
}

// user:“确保视觉、功能和交互不退化”+(同一钩子的信任变更只提交一次，完成前禁止重复操作)。
async function setHookTrust(id: string, trusted: boolean) {
  if (pendingTrust.value.has(id)) return
  pendingTrust.value = new Set([...pendingTrust.value, id])
  try {
    await props.requestRpc(trusted ? 'hook.trust' : 'hook.untrust', { hook_id: id })
    const idx = hooks.value.findIndex((h) => h.id === id)
    if (idx >= 0) {
      const previous = hooks.value[idx]
      hooks.value[idx] = { ...previous, trusted, status: trusted ? 'trusted' : 'pending_review' }
      if (previous.trusted !== trusted) trustedCount.value = Math.max(0, trustedCount.value + (trusted ? 1 : -1))
      if (previous.status === 'pending_review' && trusted) trustableCount.value = Math.max(0, trustableCount.value - 1)
      else if (previous.status !== 'pending_review' && !trusted) trustableCount.value++
    }
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e)
  } finally {
    const next = new Set(pendingTrust.value); next.delete(id); pendingTrust.value = next
  }
}
function trustHook(id: string) { return setHookTrust(id, true) }
function untrustHook(id: string) { return setHookTrust(id, false) }

const pendingDeleteHook = ref<{ label: string; id: string } | null>(null)

function deleteHook(id: string): void {
  const hook = hooks.value.find((h) => h.id === id)
  const label = hook ? `${hook.event} · ${hook.handler_type || ''}` : id
  // A hook (command hooks can execute arbitrary shell) is deleted
  // irreversibly — require confirmation (audit 17 S3).
  pendingDeleteHook.value = { label, id }
}

async function confirmDeleteHook(): Promise<void> {
  const pending = pendingDeleteHook.value
  pendingDeleteHook.value = null
  if (!pending) return
  const id = pending.id
  try {
    await props.requestRpc('hook.delete', { hook_id: id })
    // user:“确保视觉、功能和交互不退化”+(删除时按原信任状态分别更新统计)。
    const removed = hooks.value.find(hook => hook.id === id)
    hooks.value = hooks.value.filter((h) => h.id !== id)
    if (removed) {
      totalCount.value = Math.max(0, totalCount.value - 1)
      if (removed.trusted) trustedCount.value = Math.max(0, trustedCount.value - 1)
      if (removed.status === 'pending_review') trustableCount.value = Math.max(0, trustableCount.value - 1)
    }
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e)
  }
}

// ── Hook form ──────────────────────────────────────────────────────────

function openHookForm() {
  hookForm.value = defaultHookForm()
  showHookForm.value = true
}

async function saveHookForm() {
  const f = hookForm.value
  // Build the handler object
  const handler: Record<string, unknown> = {
    type: f.handlerType,
    timeout: f.timeout,
  }
  if (f.statusMessage) handler.statusMessage = f.statusMessage
  if (f.required) handler.required = true
  if (f.handlerType === 'command') {
    if (!f.command.trim()) { error.value = t("command 不能为空"); return }
    handler.command = f.command
  } else if (f.handlerType === 'http') {
    if (!f.url.trim()) { error.value = t("URL 不能为空"); return }
    handler.url = f.url
  } else if (f.handlerType === 'mcp') {
    if (!f.tool.trim()) { error.value = t("MCP 工具名不能为空"); return }
    handler.tool = f.tool
  } else if (f.handlerType === 'prompt') {
    if (!f.prompt.trim()) { error.value = t("提示文本不能为空"); return }
    handler.prompt = f.prompt
  }

  hookFormSaving.value = true
  error.value = ''
  try {
    // 1. Read current config
    const getResult = await props.requestRpc('hook.config.get')
    const rawContent = typeof getResult.content === 'string' ? getResult.content : '{}'
    const unparsable = t("hooks.json 当前无法解析（不是合法 JSON），已取消保存。请先到「原始配置」视图修复后再添加 Hook。")
    let config: Record<string, unknown>
    try {
      config = JSON.parse(rawContent) || {}
    } catch {
      // 随包 hooks.json 是带注释的 JSONC，严格解析必然失败；后端同时给出归一化
      // 形态（parsed），用它继续。两者都不可解析时才中止——绝不退回 {}，否则
      // 会静默清空既有 Hook（audit 17 S2）。
      const normalized = typeof getResult.parsed === 'string' ? getResult.parsed : ''
      if (!normalized) {
        error.value = unparsable
        return
      }
      try {
        config = JSON.parse(normalized) || {}
      } catch {
        error.value = unparsable
        return
      }
    }
    // 2. Merge the new hook
    const hooksSection = (config.hooks as Record<string, unknown[]>) || {}
    if (!hooksSection[f.event] || !Array.isArray(hooksSection[f.event])) {
      hooksSection[f.event] = []
    }
    // Find existing group with same matcher, or create one
    const groups = hooksSection[f.event] as Array<Record<string, unknown>>
    let group = groups.find((g) => g.matcher === f.matcher)
    if (!group) {
      group = { matcher: f.matcher, hooks: [] }
      groups.push(group)
    }
    const handlers = (group.hooks as unknown[]) || []
    handlers.push(handler)
    group.hooks = handlers
    config.hooks = hooksSection
    // 3. Save back
    const newContent = JSON.stringify(config, null, 2)
    await props.requestRpc('hook.config.update', { content: newContent })
    // 4. Close form & refresh
    showHookForm.value = false
    await fetchHooks()
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e)
  } finally {
    hookFormSaving.value = false
  }
}

// ── Config raw editor ──────────────────────────────────────────────────

async function toggleConfigView() {
  showConfig.value = !showConfig.value
  showHookForm.value = false
  configMessage.value = ''
  configError.value = false
  if (showConfig.value && !configDraft.value) {
    try {
      const result = await props.requestRpc('hook.config.get')
      const content = typeof result.content === 'string' ? result.content : '{}'
      try {
        configDraft.value = JSON.stringify(JSON.parse(content), null, 2)
      } catch {
        // JSONC（带注释）原文无法直接编辑：优先展示后端归一化后的形态。
        const normalized = typeof result.parsed === 'string' ? result.parsed : ''
        configDraft.value = normalized || content
      }
      configOriginal.value = configDraft.value
    } catch (e) {
      configMessage.value = e instanceof Error ? e.message : String(e)
      configError.value = true
    }
  }
}

function revertConfig() {
  configDraft.value = configOriginal.value
  configMessage.value = ''
  configError.value = false
}

async function saveConfig() {
  configSaving.value = true
  configMessage.value = ''
  configError.value = false
  try {
    await props.requestRpc('hook.config.update', { content: configDraft.value })
    configOriginal.value = configDraft.value
    configMessage.value = t("已保存，重启后端后生效。")
    await fetchHooks()
  } catch (e) {
    configMessage.value = e instanceof Error ? e.message : String(e)
    configError.value = true
  } finally {
    configSaving.value = false
  }
}

onMounted(fetchHooks)
</script>

<style scoped>
.hook-error {
  margin: 0;
  padding: 9px 12px;
  border-radius: var(--radius);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  border: 1px solid color-mix(in srgb, var(--red) 22%, transparent);
  background: color-mix(in srgb, var(--red) 10%, transparent);
  color: color-mix(in srgb, var(--red) 64%, var(--settings-main-text, #fff));
  font-size: 13px;
}

/* ── 事件筛选行（与技能页分组筛选同一配方）────────────────────────────── */

.hook-filters {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-1);
  margin-bottom: var(--space-3);
}

.hook-filter {
  min-height: 28px;
  display: inline-flex;
  align-items: center;
  padding: 0 var(--space-2);
  border-radius: 999px;
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  border: 1px solid transparent;
  background: transparent;
  color: color-mix(in srgb, var(--settings-main-text, #fff) 64%, transparent);
  font-size: 12px;
  white-space: nowrap;
  transition:
    background var(--dur-fast) var(--ease-out),
    color var(--dur-fast) var(--ease-out);
}

.hook-filter:hover {
  background: color-mix(in srgb, var(--settings-main-text, #fff) var(--alpha-hover), transparent);
  color: var(--settings-main-text, #fff);
}

.hook-filter.is-active {
  background: color-mix(in srgb, var(--settings-main-text, #fff) var(--alpha-active), transparent);
  color: var(--settings-main-text, #fff);
}

.hook-filter-count {
  margin-left: var(--space-1);
  color: color-mix(in srgb, var(--settings-main-text, #fff) 45%, transparent);
  font-variant-numeric: tabular-nums;
}

.hook-filter-empty {
  font-size: 12px;
  padding: var(--space-4) 0;
  text-align: center;
}

/* ── Hook 卡片网格（事件徽标 + 信任状态 + 目标预览）────────────────────── */

.hook-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(min(100%, 300px), 1fr));
  gap: var(--space-2);
  padding-bottom: var(--space-4);
}

.hook-card {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: var(--space-3);
  border: 1px solid color-mix(in srgb, var(--settings-main-text, #fff) 10%, transparent);
  border-radius: var(--radius);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: var(--settings-card-background, color-mix(in srgb, var(--settings-main-text, #fff) 4%, transparent));
  transition:
    border-color var(--dur-fast) var(--ease-out),
    box-shadow var(--dur-base) var(--ease-out);
}

.hook-card:hover {
  border-color: color-mix(in srgb, var(--settings-main-text, #fff) 24%, transparent);
  box-shadow: var(--shadow-sm);
}

/* 待审核 = 需要用户处理的卡片：边框混入警示色，不只靠文字。 */
.hook-card.is-attention {
  border-color: color-mix(in srgb, var(--orange) 32%, transparent);
}

.hook-card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
}

.hook-event {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  font-weight: 600;
}

.hook-event-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  corner-shape: round;
  background: color-mix(in srgb, var(--settings-main-text, #fff) 45%, transparent);
}

/* 事件色：语义色固定，不随主题走。 */
.hook-event[data-event='SessionStart'] .hook-event-dot { background: var(--blue); }
.hook-event[data-event='UserPromptSubmit'] .hook-event-dot { background: var(--purple); }
.hook-event[data-event='PreToolUse'] .hook-event-dot,
.hook-event[data-event='PermissionRequest'] .hook-event-dot { background: var(--orange); }
.hook-event[data-event='PostToolUse'] .hook-event-dot { background: var(--green); }
.hook-event[data-event='PostToolUseFailure'] .hook-event-dot { background: var(--red); }

.hook-trust {
  flex: 0 0 auto;
  padding: 1px 8px;
  border-radius: 999px;
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  font-size: 10.5px;
}

.hook-trust.is-trusted {
  color: color-mix(in srgb, var(--green) 78%, var(--settings-main-text, #fff));
  background: color-mix(in srgb, var(--green) 14%, transparent);
}

.hook-trust.is-pending {
  color: color-mix(in srgb, var(--orange) 78%, var(--settings-main-text, #fff));
  background: color-mix(in srgb, var(--orange) 14%, transparent);
}

.hook-card-matcher {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
}

.hook-card-matcher strong {
  font-size: 13px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.hook-handler {
  flex: 0 0 auto;
  padding: 1px 7px;
  border-radius: var(--radius-sm);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: .04em;
  color: color-mix(in srgb, var(--settings-main-text, #fff) 58%, transparent);
  background: color-mix(in srgb, var(--settings-main-text, #fff) 8%, transparent);
}

.hook-card-target {
  margin: 0;
  font-family: var(--font-mono);
  font-size: 11px;
  line-height: 1.5;
  color: color-mix(in srgb, var(--settings-main-text, #fff) 55%, transparent);
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  overflow: hidden;
  word-break: break-all;
}

.hook-card-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  margin-top: auto;
}

.hook-card-source {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 11px;
  color: color-mix(in srgb, var(--settings-main-text, #fff) 45%, transparent);
}

.btn--ghost.is-on {
  color: var(--green);
}

.hook-config h3 {
  margin: 0;
}

.hook-config-textarea {
  box-sizing: border-box;
  width: 100%;
  min-height: 280px;
  resize: vertical;
  border: 1px solid color-mix(in srgb, var(--theme-composer-text) 12%, transparent);
  border-radius: var(--radius);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: color-mix(in srgb, var(--theme-composer-background) 70%, transparent);
  color: var(--theme-composer-text);
  caret-color: var(--theme-composer-text);
  font-family: var(--font-mono);
  font-size: 12px;
  line-height: 1.6;
  padding: 12px;
}

.hook-config-error {
  color: var(--red) !important;
}

.hook-form .config-form textarea {
  min-height: 72px;
}

/* UiSelect 在 hook 表单内对齐 .field input 的 control 配方 */
.hook-form :deep(.ui-select-trigger) {
  min-height: 34px;
  border: 1px solid color-mix(in srgb, var(--settings-control-text, var(--theme-control-text)) 12%, transparent);
  border-radius: var(--radius-sm);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: color-mix(in srgb, var(--settings-control-solid, var(--theme-control-background)) 70%, transparent);
  color: var(--settings-control-text, var(--theme-control-text));
}

.checkbox-inline {
  display: flex !important;
  flex-direction: row !important;
  align-items: center;
  gap: 8px;
  font-size: 13px;
}

.hook-form .editor-actions {
  gap: 14px;
}

@media (prefers-reduced-motion: reduce) {
  .hook-card,
  .hook-filter {
    transition: none;
  }
}
</style>
