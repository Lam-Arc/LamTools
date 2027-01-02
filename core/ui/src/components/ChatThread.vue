<template>
  <div class="chat-thread" data-ui-id="chat.thread" :data-chat-kind="personalAssistant ? 'personal' : 'project'">
    <div v-if="messages.length === 0 && showEmptyState" class="sidebar-empty">
      <slot name="empty">
        <span><SundayStatus kind="empty">{{ t("暂无消息，发送一个任务。") }}</SundayStatus></span>
      </slot>
    </div>

    <template v-for="{ message: msg, receipts } in timelineRows" :key="msg.id"
      v-memo="[msg, receipts, personalAssistant, assistantLabelForMessage(msg), processExpandedIds.has(msg.id), messageActions, voiceScope, messageTurnActive(msg), messageTurnStatus(msg), messageActiveTurnId(msg), lockedMessageIds.has(msg.id), autoPlotMath, decisionsDisabled, readEditBasis, submitQuestion]">
    <div v-if="receipts" class="message-view sunday-receipt-run">
      <div class="sunday-receipt-stack" :class="{ 'is-grouped': receipts.length > 1 }" :data-receipt-count="receipts.length">
        <template v-for="(entry, index) in receipts" :key="entry.id">
          <SundayOutcomeReceipt v-if="entry.receipt.kind === 'outcome'" :receipt="entry.receipt.value" :hide-title="sameOutcomeTitle(receipts[index - 1]?.receipt, entry.receipt)" @open="emit('open-delegation', $event)" />
          <SundayDelegationReceipt v-else :task="entry.receipt.value" @open="emit('open-delegation', $event)" />
        </template>
      </div>
    </div>
    <MessageView v-else
      :data-message-id="msg.id"
      :motion-enter="!initialMessageIds.has(msg.id)"
      :personal-assistant="personalAssistant"
      :msg="msg"
        :assistant-label="assistantLabelForMessage(msg)"
        :process-expanded-ids="processExpandedIds"
        :message-actions="messageActions"
        :voice-scope="voiceScope"
        :transport="transport"
      :project-id="projectId"
      :work-root="workRoot"
      :active-turn-id="messageActiveTurnId(msg)"
      :turn-active="messageTurnActive(msg)"
      :turn-status="messageTurnStatus(msg)"
      :locked-message-ids="lockedMessageIds"
      :read-edit-basis="readEditBasis"
      :auto-plot-math="autoPlotMath"
      :sub-agent-rows-inert="subAgentRowsInert"
      :decisions-disabled="decisionsDisabled"
      :submit-question="submitQuestion"
      @toggle-process="onToggleProcess"
        @decision-select="onDecisionSelect"
        @question-submit="onQuestionSubmit"
        @question-skip="onQuestionSkip"
        @fork-message="onForkMessage"
        @rollback-message="onRollbackMessage"
        @edit-message="onEditMessage"
        @open-sub-agent="onOpenSubAgent"
      >
        <template v-if="$slots['message-product']" #message-product="slotProps">
          <slot name="message-product" v-bind="slotProps" />
        </template>
        <template v-if="$slots['assistant-content']" #assistant-content="slotProps">
          <slot name="assistant-content" v-bind="slotProps" />
        </template>
        <template v-if="$slots['reasoning-content']" #reasoning-content="slotProps">
          <slot name="reasoning-content" v-bind="slotProps" />
        </template>
        <template v-if="$slots['message-footer']" #message-footer="slotProps">
          <slot name="message-footer" v-bind="slotProps" />
        </template>
      </MessageView>
    </template>

      <PluginSystemContributions region="message" />
    <slot name="tail" />
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { groupAdjacentReceipts } from '@/helpers/receiptGroups'
import SundayDelegationReceipt from '@/components/SundayDelegationReceipt.vue'
import SundayOutcomeReceipt from '@/components/SundayOutcomeReceipt.vue'
import type { SundayDelegation, SundayOutcome } from '@/composables/useSundayDelegations'
import SundayStatus from '@/components/SundayStatus.vue'
import { t } from '@/i18n/index.ts'

import type { CoreMessage, CoreMessageEditBasis, CoreMessageEditRequest } from '@/types.ts'
import type { CoreQuestionSubmit } from '@/helpers/questionGroupAnswered'
import type { LamToolsTransport } from '@/transport/index.ts'
import type { CoreSubAgentRef } from '@/agents/subAgentProjection.ts'
import { assistantSegmentTurnId } from '@/appServer/selectors.ts'
import MessageView from '@/components/MessageView.vue'
import PluginSystemContributions from '@/components/PluginSystemContributions.vue'

defineOptions({ name: 'ChatThread' })

defineSlots<{
  empty?: () => unknown
  tail?: () => unknown
  'message-product'?: (props: { message: CoreMessage }) => unknown
  'assistant-content'?: (props: { content: string; live?: boolean }) => unknown
  'reasoning-content'?: (props: { content: string; live?: boolean }) => unknown
  'message-footer'?: (props: { message: CoreMessage }) => unknown
}>()

const props = withDefaults(
  defineProps<{
    messages: CoreMessage[]
    personalAssistant?: boolean
    delegations?: readonly SundayDelegation[]
    recentOutcomes?: readonly SundayOutcome[]
    historyStartedAt?: string
    /** Render the generic empty message when there are no messages. */
    showEmptyState?: boolean
    assistantLabel?: string
    /** Labels keyed by the model id frozen into each turn's runtime snapshot. */
    assistantModelLabels?: Readonly<Record<string, string>>
    /** Set of message ids whose process section is expanded */
    processExpandedIds?: Set<string>
    /** Show hover actions (copy / fork / roll back) under assistant replies */
    messageActions?: boolean
    voiceScope?: string
    /** Connection-neutral backend used for artifact bytes. */
    transport: LamToolsTransport
    /** Project id whose work_root contains the image artifact paths */
    projectId?: string | null
    /** Project work_root — enables direct local file reads in Tauri (asset protocol) */
    workRoot?: string | null
    /** 当前 active turn id（与 turnActive 搭配：消息属于运行中的 turn 时显示底部三圆点） */
    activeTurnId?: string | null
    /** 当前 turn 是否在运行（与 composer stop 按钮同一信号源） */
    turnActive?: boolean
    /** 当前 turn 的精确状态；耗时只在 running 时按墙钟推进。 */
    turnStatus?: string
    /** 最后一次上下文压缩边界之前的消息 id：编辑/分叉/回退入口在这些回合隐藏。 */
    lockedMessageIds?: Set<string>
    /** user:“全修”+(编辑入口读取版本时不使整条消息列表随每次回执重绘)。 */
    readEditBasis?: () => CoreMessageEditBasis | undefined
    /** Automatically plot supported display-math formulas in final answers. */
    autoPlotMath?: boolean
    /** 面板内部：子代理行明确不可点（点击不抛事件、无障碍标注不可交互）。 */
    subAgentRowsInert?: boolean
    /** user:“多界面分屏”+(跨聊天过程可读，审批须在来源聊天处理)。 */
    decisionsDisabled?: boolean
    submitQuestion?: CoreQuestionSubmit
  }>(),
  {
    showEmptyState: true,
    assistantLabel: 'Assistant',
    assistantModelLabels: () => ({}),
    processExpandedIds: () => new Set(),
    messageActions: false,
    projectId: null,
    workRoot: null,
    activeTurnId: null,
    turnActive: false,
    turnStatus: 'idle',
    lockedMessageIds: () => new Set(),
    autoPlotMath: false,
    subAgentRowsInert: false,
  },
)

// Presentation-only timeline receipts. Never alter the conversation or model context.
function timestamp(value?: string): number {
  if (!value) return NaN
  return Date.parse(/[zZ]|[+-]\d{2}:?\d{2}$/.test(value) ? value : value + 'Z')
}
function timelineStart(): number {
  const first = timestamp(props.messages[0]?.timestamp)
  const boundary = timestamp(props.historyStartedAt)
  if (!Number.isFinite(boundary)) return first
  return Number.isFinite(first) ? Math.max(first, boundary) : boundary
}
const receiptById = computed(() => {
  const rows = new Map<string, SundayDelegation>()
  if (!props.personalAssistant || !props.messages.length) return rows
  const start = timelineStart()
  if (!Number.isFinite(start)) return rows
  for (const task of props.delegations || []) {
    const time = timestamp(task.created_at)
    if (task.id && task.thread_id && Number.isFinite(time) && time >= start) rows.set('delegation:' + task.id, task)
  }
  return rows
})
const outcomeById = computed(() => {
  const rows = new Map<string, SundayOutcome>()
  if (!props.personalAssistant) return rows
  const start = timelineStart()
  for (const receipt of [...(props.recentOutcomes || []), ...(props.delegations || []).flatMap(task => task.outcomes || [])]) {
    const time = timestamp(receipt.created_at)
    if (receipt.id && Number.isFinite(time) && (!Number.isFinite(start) || time >= start)) rows.set('outcome:' + receipt.id, receipt)
  }
  return rows
})
const visibleMessages = computed(() => {
  if (!receiptById.value.size && !outcomeById.value.size) return props.messages
  const receipts = [...receiptById.value, ...outcomeById.value].map(([id, task]) => ({
    id, role: 'system' as const, content: '', timestamp: task.created_at!
  })).sort((a, b) => timestamp(a.timestamp) - timestamp(b.timestamp))
  const rows: CoreMessage[] = []
  let cursor = 0
  for (const message of props.messages) {
    const time = timestamp(message.timestamp)
    while (cursor < receipts.length && timestamp(receipts[cursor].timestamp) < time) rows.push(receipts[cursor++])
    rows.push(message)
  }
  rows.push(...receipts.slice(cursor))
  return rows
})

// Group only consecutive presentation receipts. Every receipt keeps its own key,
// record and click destination; real messages (including decisions) are barriers.
type TimelineReceipt = { kind: 'outcome'; value: SundayOutcome } | { kind: 'delegation'; value: SundayDelegation }
function sameOutcomeTitle(previous: TimelineReceipt | undefined, current: TimelineReceipt): boolean {
  return previous?.kind === 'outcome' && current.kind === 'outcome'
    && previous.value.delegation_id === current.value.delegation_id
    && previous.value.title === current.value.title
}
const timelineRows = computed(() => groupAdjacentReceipts<CoreMessage, TimelineReceipt>(visibleMessages.value, id => {
  const outcome = outcomeById.value.get(id)
  if (outcome) return { kind: 'outcome', value: outcome }
  const delegation = receiptById.value.get(id)
  return delegation ? { kind: 'delegation', value: delegation } : undefined
}))

function assistantLabelForMessage(message: CoreMessage): string {
  const runtimeModelId = typeof message.metadata?.runtime_model_id === 'string'
    ? message.metadata.runtime_model_id.trim()
    : ''
  if (!runtimeModelId) return props.assistantLabel
  return props.assistantModelLabels[runtimeModelId] || runtimeModelId.toUpperCase()
}

// user:“我发消息的一瞬间也是”“修，不要出错”+(运行状态只影响本轮助手消息；
// 历史消息与用户消息保持稳定，锁定集合按本条成员关系参与缓存，避免整段历史重绘)。
function messageTurnActive(message: CoreMessage): boolean {
  return props.turnActive && message.role === 'assistant' && Boolean(props.activeTurnId)
    && assistantSegmentTurnId(message.id) === props.activeTurnId
}

function messageActiveTurnId(message: CoreMessage): string | null {
  return messageTurnActive(message) ? props.activeTurnId : null
}

function messageTurnStatus(message: CoreMessage): string {
  return messageTurnActive(message) ? props.turnStatus : 'idle'
}

const emit = defineEmits<{
  'open-delegation': [threadId: string]
  'toggle-process': [messageId: string]
  'decision-select': [payload: { partId: string; option: DecisionOption; response: string }]
  'question-submit': [payload: { partId: string; groupId: string; text: string; answers: Record<string, string> }]
  'question-skip': [payload: { partId: string; groupId: string }]
  'fork-message': [payload: AssistantActionPayload]
  'rollback-message': [payload: AssistantActionPayload]
  'edit-message': [payload: CoreMessageEditRequest]
  'open-sub-agent': [ref: CoreSubAgentRef]
}>()

interface DecisionOption {
  id: string
  label: string
  description?: string
  response?: string
}

interface AssistantActionPayload {
  turnId: string
  content: string
}

// Stable function references (not inline arrows) so MessageView props keep
// their identity across parent re-renders — inline handlers would force every
// message to re-render on every stream tick.
function onToggleProcess(messageId: string): void {
  emit('toggle-process', messageId)
}

function onDecisionSelect(payload: { partId: string; option: DecisionOption; response: string }): void {
  emit('decision-select', payload)
}

function onQuestionSubmit(payload: {
  partId: string
  groupId: string
  text: string
  answers: Record<string, string>
}) {
  emit('question-submit', payload)
}

function onQuestionSkip(payload: { partId: string; groupId: string }): void {
  emit('question-skip', payload)
}

function onForkMessage(payload: AssistantActionPayload): void {
  emit('fork-message', payload)
}

function onRollbackMessage(payload: AssistantActionPayload): void {
  emit('rollback-message', payload)
}

function onEditMessage(payload: CoreMessageEditRequest): void {
  emit('edit-message', payload)
}

function onOpenSubAgent(ref: CoreSubAgentRef): void {
  emit('open-sub-agent', ref)
}

// ── 消息入场动效（motion-enter prop）：初始批次（挂载时已在列表中的消息）不播，
//    之后新到达的消息（新 turn 的用户消息/助手回复）挂载时淡入。集合在 setup
//    期捕获、只读，不引入任何流式 tick 响应式状态，v-memo 依赖不变。
//    注意：不能做成 directive 挂在 MessageView 上——该组件是多根（div + Teleport），
//    运行时 directive 不生效（Vue warn），动画在 MessageView 内部 onMounted 执行。
const initialMessageIds = new Set(props.messages.map((m) => m.id))
</script>

<style>
/* Message rendering styles are global (see MessageView.vue); this component
   keeps the historical style block so the chat-thread container chrome and
   the shared part styles keep their exact previous cascade. */
</style>
<style src="../styles/chat-thread-shell.css"></style>
<style src="../styles/chat-thread-tools.css"></style>
<style src="../styles/chat-thread-cards.css"></style>
<style src="../styles/chat-thread-process.css"></style>
<style src="../styles/chat-thread-reasoning.css"></style>
<style src="../styles/chat-thread-editing.css"></style>

