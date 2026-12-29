<template>
  <button type="button" class="personal-status-card" data-sunday-status-card :data-state="state" :aria-expanded="expanded" @click="openLedger">
    <strong class="personal-status-card__name" :title="name">{{ name }}</strong>
    <span class="personal-status-card__state" role="status" aria-live="polite">
      <i class="personal-status-card__dot" aria-hidden="true"></i>{{ label }}
    </span>
    <span class="personal-status-card__task" v-if="tasks !== undefined || ledgerError || remoteOffline">
      <span v-if="currentTask && !ledgerError && !remoteOffline" :title="currentTask.summary">{{ taskEmoji(delegationDisplayStatus(currentTask)) }} {{ currentTask.summary }}</span>
      <span v-else>{{ remoteOffline || ledgerError ? t('delegationUnavailable') : t('delegationEmpty') }}</span>
      <span aria-hidden="true">›</span>
    </span>
  </button>
  <SundayAppDialog :open="expanded" mode="notice" variant="ledger" :title="t('delegationBoard')" :confirm-label="t('delegationClose')"
    @confirm="expanded = false" @cancel="expanded = false">
    <template #content>
      <div class="delegation-ledger" data-delegation-ledger>
        <p v-if="ledgerError || remoteOffline" class="delegation-ledger__notice">{{ t('delegationUnavailable') }} <button type="button" @click="emit('refresh')">{{ t('delegationRefresh') }}</button></p>
        <p v-else-if="tasks === undefined" class="delegation-ledger__notice">{{ t('delegationLoading') }}</p>
        <p v-else-if="!boardRows.length" class="delegation-ledger__notice">{{ t('delegationEmpty') }}</p>

        <button v-for="task in boardRows" :key="task.id" type="button" class="delegation-ledger__row" :data-status="delegationDisplayStatus(task)" @click="selectedId = task.id">
          <strong class="delegation-ledger__title">{{ task.summary }}</strong>
          <span class="delegation-ledger__tag">{{ displayTaskLabel(task) }}</span>
        </button>
        <button v-if="hasMore" type="button" class="delegation-ledger__more" @click="emit('more')">{{ t('delegationMore') }}</button>
        <div v-if="boardRows.length && !hasMore && !ledgerError && !remoteOffline" class="delegation-ledger__footer" :aria-label="`${taskLabel('completed')} ${completedCount} / ${boardRows.length}`">
          <span class="delegation-ledger__count"><b>{{ completedCount }}</b><span> / </span>{{ boardRows.length }}</span>
        </div>
      </div>
    </template>
  </SundayAppDialog>
  <SundayAppDialog :open="!!selectedTask && expanded" mode="notice" variant="ledger" ledger-detail
    :title="selectedTask?.summary || ''" :confirm-label="t('delegationBack')"
    @confirm="selectedId = null" @cancel="selectedId = null">
    <template #heading-prefix><span class="task-detail__emoji" aria-hidden="true">📋</span></template>
    <template #ledger-toolbar><button v-if="selectedTask && selectedTask.target_available !== false" class="task-detail__open" type="button" @click="openTask(selectedTask.thread_id)">{{ t('delegationOpenSession') }}</button></template>
    <template #content>
      <div v-if="selectedTask" class="task-detail" data-task-detail>
        <p class="task-detail__status" :data-status="delegationDisplayStatus(selectedTask)">{{ displayTaskLabel(selectedTask) }}</p>
        <p v-if="latestOutcome?.summary && (latestOutcome.stage || latestOutcome.kind === 'completed')" class="task-detail__summary">{{ latestOutcome.summary }}</p>
        <h3>{{ t('delegationProgress') }}</h3>
        <ol class="task-detail__timeline">
          <li class="task-detail__event" data-event="created">
            <span class="task-detail__marker" aria-hidden="true">✓</span>
            <div><strong>{{ t('delegationCreated') }}</strong><time v-if="formatDate(selectedTask.created_at)" :datetime="selectedTask.created_at">{{ formatDate(selectedTask.created_at) }}</time></div>
          </li>
          <li v-for="outcome in taskOutcomes" :key="outcome.id" class="task-detail__event" :data-event="outcome.kind">
            <span class="task-detail__marker" aria-hidden="true">✓</span>
            <div><strong>{{ outcome.stage || (outcome.kind === 'completed' ? taskLabel(outcome.kind) : outcome.summary) }}</strong><p v-if="outcome.summary && (outcome.stage || outcome.kind === 'completed') && outcome.id !== latestOutcome?.id">{{ outcome.summary }}</p><time v-if="formatDate(outcome.created_at)" :datetime="outcome.created_at">{{ formatDate(outcome.created_at) }}</time></div>
          </li>
          <li v-if="!latestOutcome || (latestOutcome.kind !== 'completed' && delegationDisplayStatus(selectedTask) !== latestOutcome.kind)" class="task-detail__event is-current" :data-status="delegationDisplayStatus(selectedTask)">
            <span class="task-detail__marker" aria-hidden="true">{{ ['outcome_pending','waiting','failed','paused'].includes(delegationDisplayStatus(selectedTask)) ? '!' : '•' }}</span>
            <div><strong>{{ displayTaskLabel(selectedTask) }}</strong></div>
          </li>
        </ol>
      </div>
    </template>
  </SundayAppDialog>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import SundayAppDialog from './SundayAppDialog.vue'
import { delegationDisplayStatus, type SundayDelegation } from '@/composables/useSundayDelegations'
import { t } from '@/i18n/index.ts'
import { assistantDisplayPreferences } from '@/composables/useAssistantDisplayPreferences'
import type { CoreAppThreadStatus } from '@/appServer/protocol.ts'

const props = defineProps<{ status: CoreAppThreadStatus; remoteOffline?: boolean; awaitingSubAgents?: boolean; typing?: boolean; tasks?: SundayDelegation[]; activeTasks?: SundayDelegation[]; ledgerError?: boolean; hasMore?: boolean }>()
const emit = defineEmits<{ refresh: []; more: []; open: [threadId: string] }>()
const expanded = ref(false)
const index = ref(0)
const active = computed(() => props.activeTasks ?? (props.tasks || []).filter(row => !['completed', 'failed', 'cancelled', 'skipped'].includes(delegationDisplayStatus(row))))
const boardRows = computed(() => {
  const history = props.tasks || []
  const visible = new Set(history.map(row => row.id))
  return [...active.value.filter(row => !visible.has(row.id)), ...history]
})
const selectedId = ref<string | null>(null)
const selectedTask = computed(() => boardRows.value.find(row => row.id === selectedId.value))
const taskOutcomes = computed(() => [...(selectedTask.value?.outcomes || [])].sort((a,b) => a.created_at.localeCompare(b.created_at)))
const latestOutcome = computed(() => taskOutcomes.value.at(-1))
function formatDate(value?: string) {
  if (!value) return ''
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? '' : new Intl.DateTimeFormat(document.documentElement.lang || undefined,{year:'numeric',month:'long',day:'numeric',hour:'numeric',minute:'2-digit'}).format(date)
}
watch(expanded, value => { if (!value) selectedId.value = null })
const completedCount = computed(() => boardRows.value.filter(row => delegationDisplayStatus(row) === 'completed').length)
const currentTask = computed(() => active.value[index.value % active.value.length])
let rotation: ReturnType<typeof setInterval> | undefined
watch(() => active.value.length, count => {
  index.value = 0
  if (rotation) clearInterval(rotation)
  rotation = count > 1 ? setInterval(() => { if (!expanded.value) index.value++ }, 4000) : undefined
}, { immediate: true })
onBeforeUnmount(() => { if (rotation) clearInterval(rotation) })
function openLedger() { expanded.value = true; emit('refresh') }
function openTask(threadId: string) { selectedId.value = null; expanded.value = false; emit('open', threadId) }
function taskEmoji(status: string) { return ({ outcome_pending: '🔎', stage_completed: '📍', completed: '✅', failed: '⚠️', cancelled: '⛔', skipped: '⏭️', paused: '⏸️', waiting: '💬', queued: '🕓', unconfirmed: '❔' } as Record<string,string>)[status] || '⏳' }
function displayTaskLabel(task: SundayDelegation) {
  const status = delegationDisplayStatus(task)
  return taskLabel(status === 'stage_completed' ? task.status : status)
}
function taskLabel(status: string) { return t((({ outcome_pending: 'delegationOutcomePending', stage_completed: 'delegationStageComplete', completed: 'delegationComplete', failed: 'delegationFailed', cancelled: 'delegationCancelled', skipped: 'delegationSkipped', paused: 'delegationPaused', waiting: 'delegationWaiting', queued: 'delegationQueued', unconfirmed: 'delegationUnconfirmed', accepted: 'delegationAccepted', running: 'delegationRunning' } as Record<string,string>)[status]) || 'delegationUnconfirmed') }
const name = computed(() => assistantDisplayPreferences.name.trim() || 'Sunday')
// The label follows the actual active session's state. Do not infer a failed
// request from elapsed time, or label an independently running N as a task of 1.
const state = computed(() => props.remoteOffline ? 'offline'
  : props.status === 'waiting' ? 'waiting'
  : props.status === 'paused' ? 'paused'
  : props.status === 'running' && props.typing ? 'typing'
  : props.status === 'running' || props.awaitingSubAgents ? 'running'
  : props.status === 'failed' ? 'failed' : 'idle')
const label = computed(() => ({
  offline: t('电脑离线'),
  waiting: t('等待你确认'),
  paused: t('已暂停'),
  running: t('正在工作中'),
  typing: t('正在输入中'),
  failed: t('运行失败'),
  idle: t('空闲中'),
}[state.value]))
</script>

<style scoped>
.personal-status-card {
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 3px;
  min-width: 0;
  width: max-content;
  max-width: min(100%, 360px);
  padding: 8px 18px;
  border: 1px solid color-mix(in srgb, var(--theme-main-text, currentColor) 9%, transparent);
  border-radius: 22px;
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: color-mix(in srgb, var(--theme-main-background, var(--background)) 96%, var(--theme-main-text, currentColor));
  color: var(--theme-main-text, currentColor);
  box-shadow: 0 2px 5px color-mix(in srgb, currentColor 4%, transparent), 0 9px 24px color-mix(in srgb, currentColor 3%, transparent);
  text-align: center;
  cursor: pointer;
  font: inherit;
}
.personal-status-card__name {
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 15px;
  font-weight: 620;
  line-height: 1.25;
  letter-spacing: -.02em;
}
.personal-status-card__state {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  font-size: 11px;
  line-height: 1.4;
  color: color-mix(in srgb, var(--theme-main-text, currentColor) 70%, transparent);
}
.personal-status-card__dot {
  display: block;
  flex: none;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
  opacity: .52;
}
.personal-status-card:is([data-state="running"], [data-state="typing"]) .personal-status-card__dot { background: var(--green, #397f5b); opacity: 1; }
.personal-status-card[data-state="waiting"] .personal-status-card__dot,
.personal-status-card[data-state="paused"] .personal-status-card__dot { background: var(--yellow, #b47a24); opacity: 1; }
.personal-status-card[data-state="failed"] .personal-status-card__dot,
.personal-status-card[data-state="offline"] .personal-status-card__dot { background: var(--red, #b64d4d); opacity: 1; }
.personal-status-card:focus-visible { outline: 2px solid currentColor; outline-offset: 3px; }
.personal-status-card__task { display: flex; gap: 8px; align-items: center; max-width: 100%; font-size: 11px; line-height: 1.5; opacity: .78; }
.personal-status-card__task span:first-child { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.personal-status-card__task > span:last-child { flex: none; }
/* Editorial task index: text and spacing are the only visual hierarchy. */
.delegation-ledger {
  --ink:var(--theme-main-text,currentColor);
  max-height:min(65dvh,600px);overflow:auto;display:grid;gap:10px;
  text-align:start;scrollbar-width:thin;
}
.delegation-ledger__row {
  display:grid;grid-template-columns:minmax(0,1fr) minmax(64px,auto);
  align-items:baseline;gap:16px;width:100%;min-height:48px;
  text-align:start;color:inherit;background:transparent;border:0;
  padding:8px 0;cursor:pointer;
  border-radius:12px;corner-shape:var(--sunday-g2-corner,superellipse(2));
  transition:background-color 180ms cubic-bezier(.22,1,.36,1);
}
.delegation-ledger__row:hover {background:color-mix(in srgb,var(--ink) 4%,transparent);}
.delegation-ledger__row:active {background:color-mix(in srgb,var(--ink) 7%,transparent);}
.delegation-ledger__row:focus-visible {outline:2px solid currentColor;outline-offset:-2px;}
.delegation-ledger__title {
  min-width:0;font:600 21px/1.55 "Georgia","Noto Serif CJK SC","Source Han Serif SC","Songti SC","SimSun",serif;
  letter-spacing:-.025em;overflow-wrap:anywhere;
}
.delegation-ledger__tag {
  font:500 13px/1.4 system-ui,sans-serif;white-space:normal;
  text-align:right;color:color-mix(in srgb,var(--ink) 72%,transparent);
  overflow-wrap:anywhere;
}
.delegation-ledger__row[data-status="completed"] .delegation-ledger__title {color:color-mix(in srgb,var(--ink) 67%,transparent);font-weight:400;}
.delegation-ledger__row[data-status="completed"] .delegation-ledger__tag {color:color-mix(in srgb,var(--green,#397f5b) 75%,var(--ink));}
.delegation-ledger__row:is([data-status="stage_completed"],[data-status="running"],[data-status="accepted"]) .delegation-ledger__tag {font-weight:650;color:color-mix(in srgb,var(--blue,#4679b9) 60%,var(--ink));}
.delegation-ledger__row:is([data-status="outcome_pending"],[data-status="waiting"],[data-status="paused"]) .delegation-ledger__tag {font-weight:650;color:color-mix(in srgb,var(--yellow,#b47a24) 70%,var(--ink));}
.delegation-ledger__footer{display:grid;place-items:center;margin-top:22px;padding:0 0 6px;}
.delegation-ledger__count{white-space:nowrap;font:italic 18px/1.2 Georgia,"Times New Roman",serif;color:color-mix(in srgb,var(--ink) 76%,transparent);}
.delegation-ledger__count b{font-size:36px;font-weight:400;color:var(--ink);}
.delegation-ledger__notice {font-size:14px;text-align:center;padding:24px 10px;}
.delegation-ledger__notice button,.delegation-ledger__more {cursor:pointer;font:inherit;color:inherit;border:0;background:transparent;padding:12px 8px;}
@media(max-width:350px){.delegation-ledger__row{gap:10px;grid-template-columns:minmax(0,1fr) minmax(57px,auto)}.delegation-ledger__title{font-size:19px}.delegation-ledger__tag{font-size:12px}}
@media(prefers-reduced-motion:reduce){.delegation-ledger__row{transition:none;}}

.task-detail__emoji {display:grid;place-items:center;width:54px;height:54px;font-size:30px;background:color-mix(in srgb,currentColor 6%,transparent);border-radius:16px;corner-shape:var(--sunday-g2-corner,superellipse(2));}
.task-detail__open {position:absolute;right:18px;top:18px;min-height:44px;padding:8px 12px;border:0;border-radius:16px;corner-shape:var(--sunday-g2-corner,superellipse(2));background:color-mix(in srgb,currentColor 7%,transparent);color:inherit;font:500 13px/1.4 system-ui,sans-serif;cursor:pointer;max-width:30%;overflow-wrap:anywhere;}
.task-detail {display:grid;gap:24px;min-width:0;font:400 16px/1.55 system-ui,sans-serif;text-align:start;}
.task-detail__status {margin:0;text-align:center;font-weight:550;font-size:16px;color:color-mix(in srgb,currentColor 65%,transparent);}
.task-detail__status:is([data-status="outcome_pending"],[data-status="waiting"],[data-status="failed"],[data-status="paused"]) {color:var(--yellow,#b47a24);}
.task-detail__status[data-status="completed"] {color:var(--green,#397f5b);}
.task-detail__status:is([data-status="running"],[data-status="stage_completed"],[data-status="accepted"]) {color:var(--blue,#4679b9);}
.task-detail__summary {margin:0;color:color-mix(in srgb,currentColor 70%,transparent);overflow-wrap:anywhere;font-size:16px;line-height:1.6;}
.task-detail h3 {margin:8px 0 0;font-size:19px;font-weight:600;letter-spacing:-.02em;}
.task-detail__timeline {list-style:none;margin:0;padding:0;display:grid;gap:0;}
.task-detail__event {position:relative;display:grid;grid-template-columns:24px minmax(0,1fr);align-items:start;gap:16px;padding-bottom:32px;}
.task-detail__event:not(:last-child)::before {content:"";position:absolute;left:11px;top:24px;bottom:0;width:2px;background:color-mix(in srgb,currentColor 13%,transparent);}
.task-detail__event:last-child {padding-bottom:0;}
.task-detail__marker {position:relative;display:grid;place-items:center;width:24px;height:24px;border-radius:50%;background:var(--theme-main-text,currentColor);color:var(--theme-main-background);font-size:15px;font-weight:700;}
.task-detail__event.is-current .task-detail__marker {background:color-mix(in srgb,currentColor 15%,transparent);color:inherit;}
.task-detail__event.is-current:is([data-status="outcome_pending"],[data-status="waiting"],[data-status="failed"],[data-status="paused"]) .task-detail__marker {background:var(--yellow,#b47a24);color:#111;}
.task-detail__event strong {display:block;font-size:18px;font-weight:500;line-height:1.42;overflow-wrap:anywhere;}
.task-detail__event p,.task-detail__event time {display:block;margin:6px 0 0;font-size:15px;line-height:1.55;color:color-mix(in srgb,currentColor 68%,transparent);overflow-wrap:anywhere;}
.task-detail__event time {font-size:13px;}
@media(max-width:600px){.task-detail__open{top:max(18px,calc(env(safe-area-inset-top,0px) + 8px),calc(var(--native-safe-area-top,0px) + 8px))}}
</style>
