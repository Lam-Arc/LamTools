import { afterEach, describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import SundayPersonalStatusCard from '@/components/SundayPersonalStatusCard.vue'
import SundayDelegationReceipt from '@/components/SundayDelegationReceipt.vue'
import SundayOutcomeReceipt from '@/components/SundayOutcomeReceipt.vue'
import { t } from '@/i18n/index.ts'
import type { SundayOutcome } from '@/composables/useSundayDelegations'
import SundayProtagonistEntry from '@/components/SundayProtagonistEntry.vue'
import MobileChatHeader from '@/components/MobileChatHeader.vue'
import { ASSISTANT_DISPLAY_DEFAULTS, setAssistantDisplayPreferences } from '@/composables/useAssistantDisplayPreferences'
import type { CoreAppThreadStatus } from '@/appServer/protocol.ts'

afterEach(() => setAssistantDisplayPreferences(ASSISTANT_DISPLAY_DEFAULTS))

describe('Sunday personal status card', () => {
  it('uses the same live display name as the entry, without changing session identity', async () => {
    const card = mount(SundayPersonalStatusCard, { props: { status: 'idle' } })
    const entry = mount(SundayProtagonistEntry, { props: { session: { id: 'sunday:protagonist:abc' } } })
    expect(card.get('strong').text()).toBe('Sunday')
    setAssistantDisplayPreferences({ name: 'Aurora QA' })
    await nextTick()
    expect(card.get('strong').text()).toBe('Aurora QA')
    expect(entry.get('strong').text()).toBe('Aurora QA')
    await entry.get('button').trigger('click')
    expect(entry.emitted('open')).toHaveLength(1)
    card.unmount(); entry.unmount()
  })
  it('follows the actual turn status, shows typing only on actual answer streaming, and preserves offline and pause', async () => {
    const card = mount(SundayPersonalStatusCard, { props: { status: 'idle' } })
    for (const [status, state] of [['idle','idle'], ['running','running'], ['waiting','waiting'], ['paused','paused'], ['failed','failed'], ['completed','idle'], ['cancelled','idle']] as const) {
      await card.setProps({ status: status as CoreAppThreadStatus })
      expect(card.get('[data-sunday-status-card]').attributes('data-state')).toBe(state)
    }
    await card.setProps({ status: 'running', typing: true })
    expect(card.get('[data-sunday-status-card]').attributes('data-state')).toBe('typing')
    await card.setProps({ remoteOffline: true })
    expect(card.get('[data-sunday-status-card]').attributes('data-state')).toBe('offline')
    await card.setProps({ remoteOffline: false, status: 'completed', typing: false, awaitingSubAgents: true })
    expect(card.get('[data-sunday-status-card]').attributes('data-state')).toBe('running')
    card.unmount()
  })
  it('keeps back navigation for N but not the top-level personal assistant', async () => {
    const wrapper = mount(MobileChatHeader, { props: { title: 'Sunday', deviceLabel: '本机', tabsCount: 1 }, slots: { 'personal-status': '<div data-test-personal>Sunday</div>' } })
    expect(wrapper.find('[data-test-personal]').exists()).toBe(true)
    expect(wrapper.find('[data-mobile-chat-header-title]').exists()).toBe(false)
    expect(wrapper.find('[data-mobile-chat-back]').exists()).toBe(false)
    await wrapper.get('[data-mobile-chat-more]').trigger('click')
    await wrapper.get('[data-mobile-chat-tabs]').trigger('click')
    expect(wrapper.emitted('back')).toBeUndefined()
    expect(wrapper.emitted('more')).toHaveLength(1)
    expect(wrapper.emitted('tabs')).toHaveLength(1)
    wrapper.unmount()
    const ordinary = mount(MobileChatHeader, { props: { title: 'Project', deviceLabel: 'PC' } })
    await ordinary.get('[data-mobile-chat-back]').trigger('click')
    expect(ordinary.emitted('back')).toHaveLength(1)
    ordinary.unmount()
  })
})

it('shows only active delegated work on the card and opens the actual task list', async () => {
  const active = { id: 'one', thread_id: 'project-one', title: 'Project A', summary: 'Active task', status: 'running', mode: 'started', turn_id: 'turn-1', queue_item_id: '' }
  const completed = { ...active, id: 'two', thread_id: 'project-two', summary: 'Completed task', status: 'completed' }
  const wrapper = mount(SundayPersonalStatusCard, { attachTo: document.body, props: { status: 'idle', tasks: [completed, active] } })
  expect(wrapper.get('[data-sunday-status-card]').text()).toContain('Active task')
  expect(wrapper.get('[data-sunday-status-card]').text()).not.toContain('Completed task')
  await wrapper.get('[data-sunday-status-card]').trigger('click')
  expect(wrapper.emitted('refresh')).toHaveLength(1)
  await nextTick()
  const row = document.querySelector<HTMLButtonElement>('[data-delegation-ledger] .delegation-ledger__row')!
  expect(row.textContent).toContain('Completed task')
  row.click()
  await nextTick()
  expect(document.querySelector('[data-task-detail]')).not.toBeNull()
  expect(wrapper.emitted('open')).toBeUndefined()
  document.querySelector<HTMLButtonElement>('.task-detail__open')!.click()
  expect(wrapper.emitted('open')).toEqual([['project-two']])
  wrapper.unmount()
})
it('does not present skipped work or stale offline tasks as live', async () => {
  const active = { id: 'one', thread_id: 'project-one', title: 'Project A', summary: 'Active task', status: 'running', mode: 'started', turn_id: 'turn-1', queue_item_id: '' }
  const skipped = { ...active, id: 'two', summary: 'Skipped task', status: 'skipped' }
  const wrapper = mount(SundayPersonalStatusCard, { props: { status: 'idle', tasks: [skipped, active] } })
  try {
    const card = wrapper.get('[data-sunday-status-card]')
    expect(card.text()).not.toContain('Skipped task')
    expect(card.text()).toContain('Active task')
    await wrapper.setProps({ ledgerError: true })
    expect(card.text()).not.toContain('Active task')
  } finally { wrapper.unmount() }
})

it('includes an unfinished older delegation beyond the visible page without duplicating it', async () => {
  const old = { id: 'old', thread_id: 'project-old', title: 'Old project', summary: 'Old active work', status: 'running', mode: 'started', turn_id: 'turn-old', queue_item_id: '' }
  const recent = { ...old, id: 'recent', summary: 'Recent completed', status: 'completed' }
  const wrapper = mount(SundayPersonalStatusCard, { attachTo: document.body, props: { status: 'idle', tasks: [recent], activeTasks: [old] } })
  try {
    expect(wrapper.get('[data-sunday-status-card]').text()).toContain('Old active work')
    await wrapper.get('[data-sunday-status-card]').trigger('click')
    await nextTick()
    expect(document.querySelectorAll('[data-delegation-ledger] .delegation-ledger__row')).toHaveLength(2)
    await wrapper.setProps({ tasks: [recent, old] })
    expect(document.querySelectorAll('[data-delegation-ledger] .delegation-ledger__row')).toHaveLength(2)
    await wrapper.setProps({ tasks: [recent], activeTasks: [] })
    expect(wrapper.get('[data-sunday-status-card]').text()).not.toContain('Old active work')
  } finally { wrapper.unmount() }
})


it('retains milestone results without the redundant milestone-complete label', async () => {
  const outcome: SundayOutcome = { id: 'stage-1', delegation_id: 'one', thread_id: 'project-one', title: 'Project A', summary: 'Verified 12 records', stage: '', kind: 'stage_completed', created_at: '2026-12-27T10:00:00Z' }
  const task = { id: 'one', thread_id: 'project-one', title: 'Project A', summary: 'Active task', status: 'running', mode: 'started', turn_id: 'turn-1', queue_item_id: '', outcome_status: 'stage_completed', outcomes: [outcome] }
  const receipt = mount(SundayOutcomeReceipt, { props: { receipt: outcome } })
  const wrapper = mount(SundayPersonalStatusCard, { attachTo: document.body, props: { status: 'idle', tasks: [task] } })
  try {
    expect(receipt.find('.outcome-status').exists()).toBe(false)
    expect(receipt.text()).toContain(outcome.summary)
    await wrapper.get('[data-sunday-status-card]').trigger('click')
    await nextTick()
    const row = document.querySelector<HTMLButtonElement>('.delegation-ledger__row')!
    expect(row.textContent).toContain(t('delegationRunning'))
    row.click()
    await nextTick()
    const detail = document.querySelector('[data-task-detail]')!
    expect(detail.textContent).not.toContain(t('delegationStageComplete'))
    expect(detail.querySelector('[data-event=stage_completed] strong')?.textContent).toBe(outcome.summary)
    expect(detail.querySelector('[data-event=stage_completed] time')?.getAttribute('datetime')).toBe(outcome.created_at)
    await receipt.setProps({receipt: {...outcome, kind: 'completed'}})
    expect(receipt.get('.outcome-mark').text()).toContain(t('delegationComplete'))
    expect(receipt.get('.outcome-time').attributes('datetime')).toBe(outcome.created_at)
    expect(receipt.get('.outcome-subtitle').text()).toBe(outcome.summary)
    await receipt.get('button').trigger('click')
    expect(receipt.emitted('open')).toEqual([['project-one']])
  } finally { wrapper.unmount(); receipt.unmount() }
})

it('preserves deleted project receipts but never opens the removed destination', async () => {
  const outcome: SundayOutcome = { id:'outcome', delegation_id:'one', thread_id:'deleted', title:'Project A', kind:'completed', summary:'Verified history', stage:'', created_at:'2026-12-28T00:00:00Z', target_available:false }
  const task = { id:'one', thread_id:'deleted', title:'Project A', summary:'Finished task', status:'completed', mode:'started', turn_id:'turn-1', queue_item_id:'', outcomes:[outcome], target_available:false, outcome_status:'confirmed' }
  const wrapper = mount(SundayPersonalStatusCard, { attachTo:document.body, props:{status:'idle',tasks:[task],activeTasks:[]} })
  const receipt = mount(SundayOutcomeReceipt,{props:{receipt:outcome}})
  const delegation = mount(SundayDelegationReceipt,{props:{task}})
  try {
    expect(receipt.text()).toContain(outcome.summary)
    expect(delegation.text()).toContain(task.title)
    expect(receipt.get('button').attributes('disabled')).toBeDefined()
    expect(delegation.get('button').attributes('disabled')).toBeDefined()
    expect(delegation.find('.sunday-delegation-arrow').exists()).toBe(false)
    await receipt.get('button').trigger('click')
    await delegation.get('button').trigger('click')
    expect(receipt.emitted('open')).toBeUndefined()
    expect(delegation.emitted('open')).toBeUndefined()
    await wrapper.get('[data-sunday-status-card]').trigger('click')
    await nextTick()
    document.querySelector<HTMLButtonElement>('.delegation-ledger__row')!.click()
    await nextTick()
    expect(document.querySelector('[data-task-detail]')?.textContent).toContain(outcome.summary)
    expect(document.querySelector('.task-detail__open')).toBeNull()
  } finally { wrapper.unmount(); receipt.unmount(); delegation.unmount() }
})
