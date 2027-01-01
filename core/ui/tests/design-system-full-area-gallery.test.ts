import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import CoreArrangeManager from '../src/components/CoreArrangeManager.vue'
import CoreRunModeCapsule from '../src/components/CoreRunModeCapsule.vue'
import Gallery from '../src/design-system/Gallery.vue'

enableAutoUnmount(afterEach)

describe('session decisions and schedule previews', () => {
  // user:“优化现有的，但是不加新功能”+(按现行会话入口处理旧模式，审批由会话决策卡承接。)
  it('restores a legacy Super Agent session in locked work mode', async () => {
    const capsule = mount(CoreRunModeCapsule, { props: { modelValue: 'superagent', selectable: false } })
    expect(capsule.get('[data-run-mode-locked]').text()).toBe('工作')
    await capsule.get('[data-run-mode-locked]').trigger('click')
    expect(capsule.emitted('update:modelValue')).toBeUndefined()
  })

  it('opens the in-session decision card and records a local response', async () => {
    const wrapper = mount(Gallery)
    const search = wrapper.get('input[aria-label="搜索组件"]')
    await search.setValue('CoreSuperAgentPanel')
    expect(wrapper.findAll('.specimen')).toHaveLength(0)
    await search.setValue('CorePendingDecisionPanel')
    await wrapper.get('[data-pending-decision-item="sample-approval"]').trigger('click')
    await wrapper.get('[data-decision-option-id="deny"]').trigger('click')
    expect(wrapper.get('[data-decision-gallery-result]').text()).toContain('deny')
    await wrapper.get('[data-pending-decision-item="sample-question"]').trigger('click')
    await wrapper.get('[data-pending-decision-guide]').setValue('先给出计划')
    await wrapper.get('[data-pending-decision-guide-submit]').trigger('click')
    expect(wrapper.get('[data-decision-gallery-result]').text()).toContain('先给出计划')
  })

  it('opens the desktop create form from the empty schedule preview', async () => {
    const wrapper = mount(Gallery)
    await wrapper.get('input[aria-label="搜索组件"]').setValue('CoreArrangeManager')
    await vi.waitFor(() => expect(wrapper.find('[data-arrange-empty]').exists()).toBe(true))
    await wrapper.get('.arrange-view .primary-button').trigger('click')
    await wrapper.get('.arrange-view textarea').setValue('本地示例')
    expect(wrapper.get('.arrange-create-actions .primary-button').attributes('disabled')).toBeDefined()
    expect(wrapper.find('.form-tabs').exists()).toBe(false)
    await wrapper.get('.arrange-back').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-arrange-empty]').exists()).toBe(true)
  })

  it('loads history only when the history tab of an existing schedule is opened', async () => {
    const requestRpc = vi.fn(async (method: string) => {
      if (method === 'arrange.list') return { jobs: [{
        id: 'example', status: 'scheduled', title: '已有任务', run_count: 1,
        payload: { message: '本地示例' }, trigger: { type: 'interval', every_seconds: 3600 },
      }] }
      if (method === 'arrange.occurrence.list') return { occurrences: [{
        id: 'run', status: 'completed', scheduled_at: '2026-01-01T09:00:00Z', attempt_count: 1,
      }] }
      return {}
    })
    const wrapper = mount(CoreArrangeManager, { props: { requestRpc } })
    await flushPromises()
    await wrapper.get('.arrange-card').trigger('click')
    const tabs = wrapper.findAll('.form-tabs [role="tab"]')
    expect(tabs.map(tab => tab.text())).toEqual(['设置', '历史'])
    expect(requestRpc.mock.calls.some(([method]) => method === 'arrange.occurrence.list')).toBe(false)
    await tabs[1].trigger('click')
    await flushPromises()
    expect(requestRpc).toHaveBeenCalledWith('arrange.occurrence.list', { job_id: 'example', include_result: false })
    expect(wrapper.get('.history-status').text()).toBe('完成')
    await tabs[0].trigger('click')
    expect(wrapper.get<HTMLTextAreaElement>('textarea').element.value).toBe('本地示例')
  })
})
