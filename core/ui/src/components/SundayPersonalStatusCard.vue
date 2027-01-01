<template>
  <button type="button" class="personal-status-card" data-sunday-status-card :data-state="state" :aria-expanded="centerOpen || expanded" @click="openCenter">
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
  <SundayPersonalCenter v-if="requestRpc" :open="centerOpen" :status="label" :running-count="active.length"
    :platform="platform || 'desktop'" :request-rpc="requestRpc" @close="centerOpen = false"  :tasks="tasks" :active-tasks="activeTasks" :ledger-error="ledgerError" :remote-offline="remoteOffline" :has-more="hasMore" :history-thread-id="historyThreadId" :transport="transport" :project-id="projectId" :work-root="workRoot" @refresh="emit('refresh')" @more="emit('more')" @open="openTask" />
  <SundayDelegationPanel v-if="!requestRpc" :open="expanded" :tasks="tasks" :active-tasks="activeTasks" :ledger-error="ledgerError" :remote-offline="remoteOffline" :has-more="hasMore" @close="expanded=false" @open="openTask" @refresh="emit('refresh')" @more="emit('more')" />
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import SundayDelegationPanel from './SundayDelegationPanel.vue'
import type { LamToolsTransport } from '@/transport'
import SundayPersonalCenter from './SundayPersonalCenter.vue'
import { delegationDisplayStatus, type SundayDelegation } from '@/composables/useSundayDelegations'
import { t } from '@/i18n/index.ts'
import { assistantDisplayPreferences } from '@/composables/useAssistantDisplayPreferences'
import type { CoreAppThreadStatus } from '@/appServer/protocol.ts'

const props = defineProps<{ status: CoreAppThreadStatus; remoteOffline?: boolean; awaitingSubAgents?: boolean; typing?: boolean; tasks?: SundayDelegation[]; activeTasks?: SundayDelegation[]; ledgerError?: boolean; hasMore?: boolean; requestRpc?: (method: string, params?: Record<string, unknown>) => Promise<Record<string, unknown>>; platform?: 'desktop' | 'mobile' | 'web'; historyThreadId?:string; transport?:LamToolsTransport; projectId?:string|null; workRoot?:string|null }>()
const emit = defineEmits<{ refresh: []; more: []; open: [threadId: string]; history: [mode: 'archives' | 'reset'] }>()
const expanded = ref(false)
const centerOpen = ref(false)
const index = ref(0)
const active = computed(() => props.activeTasks ?? (props.tasks || []).filter(row => !['completed', 'failed', 'cancelled', 'skipped'].includes(delegationDisplayStatus(row))))
const currentTask = computed(() => active.value[index.value % active.value.length])
let rotation: ReturnType<typeof setInterval> | undefined
watch(() => active.value.length, count => {
  index.value = 0
  if (rotation) clearInterval(rotation)
  rotation = count > 1 ? setInterval(() => { if (!expanded.value) index.value++ }, 4000) : undefined
}, { immediate: true })
onBeforeUnmount(() => { if (rotation) clearInterval(rotation) })
function openCenter() { if (props.requestRpc) { centerOpen.value = true; emit('refresh') } else openLedger() }
function openLedger() { expanded.value = true; emit('refresh') }
function openTask(threadId: string) { expanded.value = false; centerOpen.value = false; emit('open', threadId) }
function taskEmoji(status: string) { return ({ outcome_pending: '🔎', stage_completed: '📍', completed: '✅', failed: '⚠️', cancelled: '⛔', skipped: '⏭️', paused: '⏸️', waiting: '💬', queued: '🕓', unconfirmed: '❔' } as Record<string,string>)[status] || '⏳' }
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
  border-radius: 30px;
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
</style>
